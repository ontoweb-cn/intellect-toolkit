"""Stage A TK-03: plugin manifest v2 normalization, validation and tree hashing.

Validation is fail-closed: callers must not load/register a plugin whose
manifest/path/hash/tier validation returns errors.  All errors avoid absolute
host paths (sanitized relative paths only).
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any, Iterable

PLUGIN_SCHEMA_VERSION = 2
PLUGIN_SCHEMA_VERSIONS = (1, 2)
PLUGIN_TIERS = ("official", "verified", "community", "external")
DEFAULT_TREE_EXCLUDES = (".git", "__pycache__", "*.pyc", ".DS_Store", "*.tmp")

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class PluginValidationError(ValueError):
    """Raised by helpers that require a hard fail on invalid input."""


def _coerce_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def _version_tuple(value: str) -> tuple[int, ...] | None:
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", str(value).strip())
    if not m:
        return None
    return tuple(int(x) for x in m.groups())


def _walk_for_symlinks(root: Path, errors: list[str]) -> None:
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        for name in list(dirnames) + list(filenames):
            path = base / name
            if path.is_symlink():
                try:
                    rel = path.relative_to(root).as_posix()
                except ValueError:
                    rel = path.name
                errors.append(f"symlink is not allowed inside plugin tree: {rel}")
                if name in dirnames:
                    dirnames.remove(name)


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _sanitize_error(msg: str, root: Path | None = None) -> str:
    if root is not None:
        try:
            msg = msg.replace(str(root.resolve()), "<plugin_root>")
            msg = msg.replace(str(root), "<plugin_root>")
        except Exception:
            pass
    return msg[:500]


def _canonical_manifest_bytes(path: Path) -> bytes:
    """Manifest bytes with sha256 removed and canonical JSON serialization.

    This keeps all security-relevant manifest fields covered by the tree hash
    while avoiding the self-referential `sha256` field.
    """
    raw = path.read_bytes()
    try:
        import json
        import yaml

        data = yaml.safe_load(raw.decode("utf-8")) or {}
        if isinstance(data, dict):
            data = {k: v for k, v in data.items() if k != "sha256"}
            return json.dumps(
                data, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
    except Exception:
        pass
    return raw


def compute_tree_sha256(plugin_dir: Path, excludes: Iterable[str] | None = None) -> str:
    """Deterministic SHA-256 over normalized plugin tree (path + content)."""
    root = Path(plugin_dir)
    patterns = list(DEFAULT_TREE_EXCLUDES if excludes is None else excludes)
    skip_names = {p for p in patterns if "*" not in p}
    skip_globs = [p for p in patterns if "*" in p]

    h = hashlib.sha256()
    files = []
    # Never follow directory symlinks; symlink files are skipped here and
    # rejected outright by validate_plugin_dir (fail-closed).
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        dirnames[:] = [
            d for d in dirnames if not (base / d).is_symlink()
        ]
        for name in filenames:
            path = base / name
            if path.is_symlink() or not path.is_file():
                continue
            rel = path.relative_to(root)
            rel_parts = rel.parts
            if any(p in skip_names for p in rel_parts):
                continue
            if any(name.endswith(g.lstrip("*")) for g in skip_globs):
                continue
            files.append((rel.as_posix(), path))
    for rel_posix, path in sorted(files, key=lambda item: item[0]):
        h.update(rel_posix.encode("utf-8"))
        h.update(b"\0")
        if rel_posix == "plugin.yaml":
            h.update(_canonical_manifest_bytes(path))
        else:
            h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def normalize_manifest(
    data: dict,
    plugin_dir: Path,
    *,
    source_default: str = "community",
) -> dict:
    """Normalize a v1/v2 manifest dict into the canonical v2 shape."""
    if not isinstance(data, dict):
        raise PluginValidationError("manifest must be a mapping")
    raw_schema = data.get("schema_version", 1)
    try:
        schema_version = int(raw_schema)
    except (TypeError, ValueError):
        schema_version = -1
    capabilities = list(dict.fromkeys(_coerce_str_list(data.get("capabilities"))))
    # v1 plugins with provider declarations get implicit capabilities so that
    # existing bundled manifests remain compatible.
    if not capabilities:
        if data.get("provides_web_providers"):
            capabilities.append("web_provider")
        if data.get("provides_browser_providers"):
            capabilities.append("browser_provider")
    tier = str(data.get("tier") or "").strip().lower()
    if not tier:
        tier = "official" if source_default == "bundled" else "community"
    # Non-bundled/custom roots cannot self-declare official/verified provenance.
    if source_default != "bundled" and tier in ("official", "verified"):
        tier = "community"
    return {
        "schema_version": schema_version,
        "name": str(data.get("name") or plugin_dir.name).strip(),
        "version": str(data.get("version", "")).strip(),
        "description": str(data.get("description", "")),
        "author": str(data.get("author", "")),
        "kind": str(data.get("kind", "backend") or "backend").strip().lower(),
        "tier": tier,
        "sha256": (
            str(data.get("sha256")).strip().lower()
            if data.get("sha256") is not None
            else ""
        ),
        "capabilities": capabilities,
        "config_schema": data.get("config_schema") or {},
        "requires_dependencies": _coerce_str_list(data.get("requires_dependencies")),
        "min_host_version": str(data.get("min_host_version", "") or "").strip(),
        "data_flow": _coerce_str_list(data.get("data_flow")),
        "default": bool(data.get("default", True)),
        "requires_env": _coerce_str_list(data.get("requires_env")),
        "provides_tools": _coerce_str_list(data.get("provides_tools")),
        "provides_hooks": (
            _coerce_str_list(data.get("provides_hooks"))
            or _coerce_str_list(data.get("hooks"))
        ),
        "provides_commands": (
            _coerce_str_list(data.get("provides_commands"))
            or _coerce_str_list(data.get("commands"))
        ),
        "provides_web_providers": _coerce_str_list(data.get("provides_web_providers")),
        "provides_browser_providers": _coerce_str_list(data.get("provides_browser_providers")),
        "legacy_names": _coerce_str_list(data.get("legacy_names")),
    }


def validate_manifest_data(
    manifest: dict,
    plugin_dir: Path,
    *,
    root: Path | None = None,
    host_version: str = "0.8.20",
    explicit_external: bool = False,
    actual_sha: str | None = None,
) -> list[str]:
    """Return a list of validation errors (empty means valid)."""
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return ["manifest must be a mapping"]

    schema_version = manifest.get("schema_version", 1)
    if schema_version not in PLUGIN_SCHEMA_VERSIONS:
        errors.append(f"unsupported schema_version: {schema_version}")

    name = manifest.get("name", "")
    if not _NAME_RE.match(name):
        errors.append("invalid plugin name")

    version = manifest.get("version", "")
    if not _VERSION_RE.match(version):
        errors.append("invalid plugin version (expected semver)")

    kind = manifest.get("kind", "")
    if not re.match(r"^[a-z][a-z0-9_-]*$", kind or ""):
        errors.append("invalid plugin kind")

    tier = manifest.get("tier", "")
    if tier not in PLUGIN_TIERS:
        errors.append(f"invalid tier: {tier}")
    if tier == "external" and not explicit_external:
        errors.append("external tier plugin requires explicit enablement")

    caps = set(manifest.get("capabilities") or [])
    declared_pairs = [
        ("provides_tools", "tools"),
        ("provides_hooks", "hooks"),
        ("provides_commands", "commands"),
        ("provides_web_providers", "web_provider"),
        ("provides_browser_providers", "browser_provider"),
    ]
    for key, capability in declared_pairs:
        if manifest.get(key) and capability not in caps:
            errors.append(f"{key} declared but capability '{capability}' missing")

    config_schema = manifest.get("config_schema")
    if config_schema is not None and not isinstance(config_schema, dict):
        errors.append("config_schema must be an object")

    sha256 = manifest.get("sha256", "")
    if sha256:
        if not _SHA256_RE.match(sha256):
            errors.append("sha256 must be 64 lowercase hex chars")
        elif actual_sha is not None and sha256 != actual_sha:
            errors.append("sha256 tree hash mismatch")

    min_host = manifest.get("min_host_version", "")
    if min_host:
        req = _version_tuple(min_host)
        cur = _version_tuple(host_version)
        if req is None:
            errors.append("min_host_version is not a valid semver")
        elif cur is None or cur < req:
            errors.append(
                f"host version {host_version} does not satisfy min_host_version {min_host}"
            )

    if not _is_relative_to(Path(plugin_dir), root or Path(plugin_dir).parent):
        errors.append("plugin path escapes plugin root")
    if Path(plugin_dir).is_symlink():
        errors.append("plugin directory symlink is not allowed")

    return [_sanitize_error(e, root) for e in errors]


def validate_plugin_dir(
    plugin_dir: Path,
    *,
    root: Path | None = None,
    host_version: str = "0.8.20",
    explicit_external: bool = False,
    source_default: str = "community",
    data: dict | None = None,
) -> tuple[dict | None, list[str]]:
    """Parse + normalize + validate a plugin directory's manifest."""
    import yaml

    plugin_dir = Path(plugin_dir)
    manifest_file = plugin_dir / "plugin.yaml"
    if not _is_relative_to(plugin_dir, root or plugin_dir.parent):
        return None, ["plugin path escapes plugin root"]
    if not manifest_file.is_file():
        return None, ["plugin.yaml missing"]
    if manifest_file.is_symlink():
        return None, ["plugin.yaml symlink is not allowed"]
    # Reject symlinks anywhere inside the plugin tree: skipped symlink files
    # could otherwise execute out-of-root code after hash validation passes.
    symlink_error: list[str] = []
    _walk_for_symlinks(plugin_dir, symlink_error)
    if symlink_error:
        return None, symlink_error
    try:
        if data is None:
            data = yaml.safe_load(manifest_file.read_text(encoding="utf-8")) or {}
        norm = normalize_manifest(data, plugin_dir, source_default=source_default)
    except Exception as exc:  # noqa: BLE001
        return None, [_sanitize_error(f"manifest parse error: {exc}", root)]
    actual_sha = None
    if norm.get("sha256"):
        actual_sha = compute_tree_sha256(plugin_dir)
    errors = validate_manifest_data(
        norm,
        plugin_dir,
        root=root,
        host_version=host_version,
        explicit_external=explicit_external,
        actual_sha=actual_sha,
    )
    return (None if errors else norm), errors
