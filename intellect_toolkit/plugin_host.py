"""最小插件宿主（standalone 模式）
=====================================

工具层被单独安装（Rust 容器 / 独立 wheel）时没有 ``intellect_cli.plugins``。
没有宿主，随包分发的 web / browser provider 插件就永远不会执行
``register(ctx)``，于是 ``web_search`` / ``web_extract`` / ``browser_*``
虽然注册在工具表里，运行时却找不到任何后端。

本模块提供：随包插件的最小发现与加载，以及一个只依赖 toolkit 的
:class:`PluginContext`。它**不是**主程序 PluginManager 的替代品：

- 只扫描随包分发的 ``plugins/``（``INTELLECT_BUNDLED_PLUGINS`` 可覆盖），
  不处理用户目录、项目目录与 entry-point 插件；
- 只自动加载 ``kind: backend`` / ``kind: platform`` 的插件（与主程序
  「随包后端自动加载」规则一致），其余 kind 需要 ``plugins.enabled``
  配置，留给主程序；
- 不派发生命周期 hook、不注册 slash / CLI 命令、不加载 memory /
  RAG / model-provider 子系统。

主程序在 sys.path 上时，:func:`discover_plugins` /
:func:`ensure_plugins_discovered` 直接委托给它，行为与改造前完全一致；
只有主程序缺失时才启用最小宿主。两侧 ``PluginContext`` 的公开方法集合
由 ``tests/tools/test_toolkit_plugin_host.py`` 做契约守卫。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import importlib
import importlib.util
import inspect
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

logger = logging.getLogger(__name__)

# 随包插件自动加载的 kind 集合 —— 与 intellect_cli/plugins.py 的
# `manifest.source == "bundled" and manifest.kind in {"backend", "platform"}`
# 规则保持一致。
_AUTO_LOAD_KINDS = frozenset({"backend", "platform"})

# Stage B TK-04/TK-05 constants.
PLUGIN_RELOAD_EVENT_SCHEMA = "t10.v1"
PLUGIN_RELOAD_EVENT_TYPES = frozenset({"plugin.reloaded", "plugin.unloaded"})
PLUGIN_CONFIG_FILENAME = "plugin-config.json"
PLUGIN_LIFECYCLE_EVENTS = frozenset({"start", "stop", "reload", "unload", "config_change"})
# 插件可声明的宿主能力集合；未声明/不可用能力 fail-closed。
HOST_CAPABILITIES = frozenset({
    "tools",
    "hooks",
    "commands",
    "web_provider",
    "browser_provider",
    "config",
    "budget",
    "lifecycle",
    "host_config",
    "meta",
    "llm",
    "dispatch_tool",
    "subprocess_context",
    "capability_rpc",
})
_SENSITIVE_KEY_HINTS = ("secret", "token", "password", "api_key", "apikey", "credential", "private_key")
_SAFE_FIELD_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def get_bundled_plugins_dir() -> Optional[Path]:
    """返回随包插件目录；不存在时返回 None。

    与主程序同名函数同语义：``INTELLECT_BUNDLED_PLUGINS`` 优先（打包安装 /
    Nix store），否则取本模块上一级目录（源码布局是仓库根，wheel 安装是
    site-packages）。
    """
    override = os.getenv("INTELLECT_BUNDLED_PLUGINS")
    if override:
        return Path(override)
    candidate = Path(__file__).resolve().parent.parent / "plugins"
    return candidate if candidate.is_dir() else None


@dataclass
class PluginManifest:
    """``plugin.yaml`` 的子集字段 —— 与主程序 PluginManifest 同名对齐。"""

    name: str = ""
    version: str = ""
    description: str = ""
    author: str = ""
    requires_env: List[str] = field(default_factory=list)
    provides_tools: List[str] = field(default_factory=list)
    provides_hooks: List[str] = field(default_factory=list)
    provides_commands: List[str] = field(default_factory=list)
    legacy_names: List[str] = field(default_factory=list)
    source: str = "bundled"
    path: str = ""
    kind: str = "backend"
    key: str = ""
    # Stage A manifest v2 fields.
    schema_version: int = 1
    tier: str = "community"
    sha256: str = ""
    capabilities: List[str] = field(default_factory=list)
    config_schema: dict = field(default_factory=dict)
    requires_dependencies: List[str] = field(default_factory=list)
    min_host_version: str = ""
    data_flow: List[str] = field(default_factory=list)
    default: bool = True


@dataclass
class LoadedPlugin:
    """单个插件的加载结果（最小字段集，供日志与排查使用）。"""

    manifest: PluginManifest
    module: Any = None
    tools_registered: List[str] = field(default_factory=list)
    hooks_registered: List[str] = field(default_factory=list)
    enabled: bool = False
    status: Optional[str] = None
    error: Optional[str] = None
    # Stage B TK-04: generation / 配置 / 生命周期 / 回滚快照。
    generation: int = 0
    plugin_dir: str = ""
    root: str = ""
    config: Dict[str, Any] = field(default_factory=dict)
    config_schema: Dict[str, Any] = field(default_factory=dict)
    budget: Dict[str, Any] = field(default_factory=dict)
    lifecycle_hooks: Dict[str, List[Callable]] = field(default_factory=dict)


def _coerce_str_list(value: Any) -> List[str]:
    """``str`` / ``list`` / ``None`` → ``List[str]``（与主程序同口径）。"""
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple, set)):
        return []
    return [str(v).strip() for v in value if str(v).strip()]


def _parse_manifest(
    manifest_file: Path,
    plugin_dir: Path,
    key: str,
    *,
    root: Path | None = None,
    source_default: str = "community",
    explicit_external: bool = False,
) -> Optional[PluginManifest]:
    try:
        import yaml
    except ImportError:  # pragma: no cover - pyyaml 是 toolkit 基础依赖
        logger.warning("PyYAML 未安装，无法读取 %s", manifest_file)
        return None
    try:
        data = yaml.safe_load(manifest_file.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("解析 %s 失败：%s", manifest_file, exc)
        return None
    if not isinstance(data, dict):
        return None
    from intellect_toolkit.plugin_validate import validate_plugin_dir

    norm, errors = validate_plugin_dir(
        plugin_dir,
        root=root or plugin_dir.parent,
        explicit_external=explicit_external,
        source_default=source_default,
        data=data,
    )
    if errors or norm is None:
        logger.warning(
            "插件清单校验失败 %s: %s",
            manifest_file.name,
            "; ".join(errors or ["invalid manifest"]),
        )
        return None
    return _manifest_from_norm(norm, plugin_dir, key)


def _manifest_from_norm(norm: dict, plugin_dir: Path, key: str) -> PluginManifest:
    """Build :class:`PluginManifest` from a validated v2 manifest dict."""
    kind = norm.get("kind") or "backend"
    source = "bundled" if norm.get("tier") == "official" else str(norm.get("tier") or "community")
    return PluginManifest(
        name=norm.get("name") or plugin_dir.name,
        version=norm.get("version", ""),
        description=norm.get("description", ""),
        author=norm.get("author", ""),
        requires_env=_coerce_str_list(norm.get("requires_env")),
        provides_tools=_coerce_str_list(norm.get("provides_tools")),
        provides_hooks=_coerce_str_list(norm.get("provides_hooks")),
        provides_commands=_coerce_str_list(norm.get("provides_commands")),
        legacy_names=_coerce_str_list(norm.get("legacy_names")),
        source=source,
        path=str(plugin_dir),
        kind=str(kind),
        key=key,
        schema_version=int(norm.get("schema_version", 2)),
        tier=str(norm.get("tier") or "community"),
        sha256=str(norm.get("sha256") or ""),
        capabilities=list(norm.get("capabilities") or []),
        config_schema=dict(norm.get("config_schema") or {}),
        requires_dependencies=list(norm.get("requires_dependencies") or []),
        min_host_version=str(norm.get("min_host_version") or ""),
        data_flow=list(norm.get("data_flow") or []),
        default=bool(norm.get("default", True)),
    )


# ---------------------------------------------------------------------------
# Stage B TK-04/TK-05: plugin config schema / lifecycle helpers
# ---------------------------------------------------------------------------


def _is_sensitive_key(key: str) -> bool:
    lowered = str(key).lower()
    return any(hint in lowered for hint in _SENSITIVE_KEY_HINTS)


def sanitize_plugin_error(message: Any, root: Optional[Path] = None, limit: int = 300) -> str:
    """Remove absolute plugin/host paths and credential-like values."""
    msg = str(message or "")
    if root is not None:
        try:
            msg = msg.replace(str(root.resolve()), "<plugin_root>")
            msg = msg.replace(str(root), "<plugin_root>")
        except Exception:
            pass
    msg = re.sub(
        r"([A-Za-z][A-Za-z0-9+.\-]*://)([^/\s@]+)@",
        r"\1***@",
        msg,
    )
    msg = re.sub(
        r"(?:\b(?:sk|ghp|gho|ghu|xoxb|xoxp)-[A-Za-z0-9_-]{6,}|Bearer\s+\S+|"
        r"(?:api[_-]?key|password|secret|token)\s*[=:]\s*\S+)",
        "[REDACTED]",
        msg,
        flags=re.IGNORECASE,
    )
    return msg[:limit]


def _validate_config_value(path: str, value: Any, schema: dict) -> list[str]:
    """Validate a single config value against a small JSON-schema subset."""
    errors: list[str] = []
    expected = schema.get("type")
    if expected == "object":
        if not isinstance(value, dict):
            return [f"config.{path} must be an object"]
        return _validate_config_against_schema(schema, value, prefix=path)
    if expected == "string":
        if not isinstance(value, str):
            return [f"config.{path} must be a string"]
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            errors.append(f"config.{path} is shorter than minLength")
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            errors.append(f"config.{path} exceeds maxLength")
        pattern = schema.get("pattern")
        if isinstance(pattern, str):
            try:
                if re.search(pattern, value) is None:
                    errors.append(f"config.{path} does not match pattern")
            except re.error:
                errors.append(f"config.{path} schema pattern is invalid")
    elif expected == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return [f"config.{path} must be an integer"]
    elif expected == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return [f"config.{path} must be a number"]
    elif expected == "boolean":
        if not isinstance(value, bool):
            return [f"config.{path} must be a boolean"]
    elif expected == "array":
        if not isinstance(value, list):
            return [f"config.{path} must be an array"]
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(value):
                errors.extend(_validate_config_value(f"{path}[{idx}]", item, item_schema))
        return errors
    elif expected is not None:
        errors.append(f"config.{path} has unsupported schema type")
    if "enum" in schema and isinstance(schema.get("enum"), list):
        if value not in schema.get("enum"):
            # 不回显值，避免敏感配置泄漏到错误/日志。
            errors.append(f"config.{path} is not an allowed value")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"config.{path} is below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"config.{path} exceeds maximum")
    return errors


def _validate_config_against_schema(
    schema: Optional[dict],
    values: Any,
    *,
    prefix: str = "",
) -> list[str]:
    """Validate plugin config values against manifest ``config_schema``."""
    if schema is None:
        schema = {}
    if not isinstance(schema, dict):
        return ["config_schema must be an object"]
    if not isinstance(values, dict):
        return ["plugin config must be an object"]
    if not schema:
        return []
    errors: list[str] = []
    required = schema.get("required")
    if isinstance(required, list):
        for key in required:
            if isinstance(key, str) and key not in values:
                errors.append(f"config.{prefix + key if prefix else key} is required")
    properties = schema.get("properties")
    props = properties if isinstance(properties, dict) else {}
    for key, value in values.items():
        field_path = f"{prefix}{key}" if prefix else str(key)
        if not _SAFE_FIELD_RE.match(str(key)):
            errors.append(f"config.{field_path} has invalid key")
            continue
        if key in props and isinstance(props[key], dict):
            errors.extend(_validate_config_value(field_path, value, props[key]))
        elif schema.get("additionalProperties") is False and props:
            errors.append(f"config.{field_path} is not allowed")
    return errors


def _apply_config_defaults(schema: Optional[dict], values: Optional[dict]) -> dict:
    """Merge schema defaults with provided values (does not mutate inputs)."""
    result: dict = {}
    if isinstance(schema, dict):
        props = schema.get("properties")
        if isinstance(props, dict):
            for key, spec in props.items():
                if isinstance(spec, dict) and "default" in spec:
                    result[str(key)] = spec["default"]
    if isinstance(values, dict):
        for key, value in values.items():
            if isinstance(key, str):
                result[key] = value
    return result


def resolve_plugin_config_schema(manifest_or_schema: Any) -> dict:
    """Return the plugin config schema (accepts manifest object or schema dict)."""
    if manifest_or_schema is None:
        return {}
    if isinstance(manifest_or_schema, dict):
        if "config_schema" in manifest_or_schema and isinstance(manifest_or_schema.get("config_schema"), dict):
            return dict(manifest_or_schema.get("config_schema") or {})
        return dict(manifest_or_schema)
    schema = getattr(manifest_or_schema, "config_schema", None)
    return dict(schema) if isinstance(schema, dict) else {}


def validate_plugin_config(
    manifest_or_schema: Any,
    config: Optional[dict] = None,
    *,
    apply_defaults: bool = True,
) -> tuple[dict, list[str]]:
    """Validate plugin config against its schema; returns ``(config, errors)``."""
    schema = resolve_plugin_config_schema(manifest_or_schema)
    if config is None:
        config = {}
    if not isinstance(config, dict):
        return {}, ["plugin config must be an object"]
    merged = _apply_config_defaults(schema, config) if apply_defaults else dict(config)
    errors = _validate_config_against_schema(schema, merged)
    return merged, errors


def _plugin_config_home(home: Optional[Any] = None) -> Path:
    if home is not None:
        return Path(home)
    try:
        from intellect_toolkit.intellect_constants import get_intellect_home

        return Path(get_intellect_home())
    except Exception:
        return Path(os.environ.get("INTELLECT_HOME") or (Path.home() / ".intellect"))


def _plugin_config_path(home: Optional[Any] = None) -> Path:
    return _plugin_config_home(home) / PLUGIN_CONFIG_FILENAME


PLUGIN_CONFIG_KEY_ENV = "INTELLECT_PLUGIN_CONFIG_KEY"
PLUGIN_CONFIG_KEY_FILENAME = ".plugin-config.key"
_ENCRYPTED_PREFIX = "enc:v1:"


def _decode_config_key(raw: str) -> bytes:
    text = raw.strip()
    if len(text) == 64:
        try:
            key = bytes.fromhex(text)
            if len(key) == 32:
                return key
        except ValueError:
            pass
    try:
        padded = text + "=" * (-len(text) % 4)
        key = base64.urlsafe_b64decode(padded.encode("ascii"))
    except Exception as exc:
        raise ValueError("invalid plugin config key encoding") from exc
    if len(key) != 32:
        raise ValueError("plugin config key must be 32 bytes")
    return key


def _config_key_path(home: Optional[Any] = None) -> Path:
    return _plugin_config_home(home) / PLUGIN_CONFIG_KEY_FILENAME


def _load_config_key(home: Optional[Any] = None, *, create: bool = False) -> bytes:
    env_key = os.environ.get(PLUGIN_CONFIG_KEY_ENV)
    if env_key:
        return _decode_config_key(env_key)
    key_path = _config_key_path(home)
    if key_path.is_file():
        try:
            key = bytes.fromhex(key_path.read_text(encoding="utf-8").strip())
        except Exception as exc:
            raise ValueError("plugin config key unreadable") from exc
        if len(key) != 32:
            raise ValueError("plugin config key invalid length")
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        return key
    if not create:
        raise ValueError("plugin config key missing")
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    try:
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        # Another process/thread created the key first; load its key.
        return _load_config_key(home, create=False)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(key.hex())
            fh.flush()
            os.fsync(fh.fileno())
        return key
    except Exception:
        raise


def _keystream_xor(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    counter = 0
    pos = 0
    while pos < len(data):
        block = hmac.new(enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        chunk = data[pos : pos + len(block)]
        for i, b in enumerate(chunk):
            out[pos + i] = b ^ block[i]
        pos += len(chunk)
        counter += 1
    return bytes(out)


def _encrypt_config_value(key: bytes, plaintext: str) -> str:
    nonce = os.urandom(16)
    enc_key = hmac.new(key, b"plugin-config-enc-v1", hashlib.sha256).digest()
    mac_key = hmac.new(key, b"plugin-config-mac-v1", hashlib.sha256).digest()
    ciphertext = _keystream_xor(enc_key, nonce, plaintext.encode("utf-8"))
    tag = hmac.new(mac_key, b"v1" + nonce + ciphertext, hashlib.sha256).digest()
    blob = base64.urlsafe_b64encode(nonce + tag + ciphertext).decode("ascii")
    return _ENCRYPTED_PREFIX + blob


def _decrypt_config_value(key: bytes, token: str) -> str:
    if not token.startswith(_ENCRYPTED_PREFIX):
        return token
    try:
        blob = base64.urlsafe_b64decode(token[len(_ENCRYPTED_PREFIX):].encode("ascii"))
    except Exception as exc:
        raise ValueError("invalid encrypted plugin config value") from exc
    if len(blob) < 48:
        raise ValueError("invalid encrypted plugin config value")
    nonce, tag, ciphertext = blob[:16], blob[16:48], blob[48:]
    enc_key = hmac.new(key, b"plugin-config-enc-v1", hashlib.sha256).digest()
    mac_key = hmac.new(key, b"plugin-config-mac-v1", hashlib.sha256).digest()
    expected = hmac.new(mac_key, b"v1" + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("encrypted plugin config authentication failed")
    try:
        return _keystream_xor(enc_key, nonce, ciphertext).decode("utf-8")
    except Exception as exc:
        raise ValueError("encrypted plugin config decode failed") from exc


def _encrypt_config_tree(
    key: bytes,
    value: Any,
    *,
    _key_name: Optional[str] = None,
    _sensitive_ancestor: bool = False,
) -> Any:
    sensitive = _sensitive_ancestor or (
        _key_name is not None and _is_sensitive_key(_key_name)
    )
    if isinstance(value, dict):
        return {
            k: _encrypt_config_tree(
                key,
                v,
                _key_name=k if isinstance(k, str) else None,
                _sensitive_ancestor=sensitive,
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [
            _encrypt_config_tree(
                key,
                v,
                _key_name=_key_name,
                _sensitive_ancestor=sensitive,
            )
            for v in value
        ]
    if isinstance(value, str):
        if (sensitive or bool(_SENSITIVE_VALUE_RE.search(value))) and not value.startswith(
            _ENCRYPTED_PREFIX
        ):
            return _encrypt_config_value(key, value)
    return value


def _decrypt_config_tree(key: Optional[bytes], value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _decrypt_config_tree(key, v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decrypt_config_tree(key, v) for v in value]
    if isinstance(value, str) and value.startswith(_ENCRYPTED_PREFIX):
        if key is None:
            raise ValueError("encrypted plugin config requires a key")
        return _decrypt_config_value(key, value)
    return value


_PLUGIN_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_SENSITIVE_VALUE_RE = re.compile(
    r"(?:\b(?:sk|ghp|gho|ghu|xoxb|xoxp)-[A-Za-z0-9_-]{6,}|Bearer\s+\S+|"
    r"(?:api[_-]?key|password|secret|token)\s*[=:]\s*\S+)",
    re.IGNORECASE,
)


def _redact_config_values(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if isinstance(key, str) and _is_sensitive_key(key):
                out[key] = "[redacted]"
            else:
                out[key] = _redact_config_values(item)
        return out
    if isinstance(value, list):
        return [_redact_config_values(item) for item in value]
    if isinstance(value, str) and _SENSITIVE_VALUE_RE.search(value):
        return "[redacted]"
    return value


def load_plugin_configs(home: Optional[Any] = None) -> dict:
    path = _plugin_config_path(home)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        # Only load the key when at least one encrypted value is present.
        has_encrypted = False

        def _scan(v: Any) -> None:
            nonlocal has_encrypted
            if isinstance(v, str) and v.startswith(_ENCRYPTED_PREFIX):
                has_encrypted = True
            elif isinstance(v, dict):
                for item in v.values():
                    _scan(item)
            elif isinstance(v, list):
                for item in v:
                    _scan(item)

        _scan(data)
        key = _load_config_key(home, create=False) if has_encrypted else None
        decrypted = _decrypt_config_tree(key, data)
        return decrypted if isinstance(decrypted, dict) else {}
    except Exception:
        logger.warning("插件配置读取/解密失败：%s（fail-closed，返回空配置）", path.name)
        return {}


def load_plugin_config(plugin_key: str, home: Optional[Any] = None) -> dict:
    configs = load_plugin_configs(home)
    value = configs.get(plugin_key)
    return dict(value) if isinstance(value, dict) else {}


def save_plugin_config(
    plugin_key: str,
    values: dict,
    *,
    manifest_or_schema: Any = None,
    home: Optional[Any] = None,
) -> dict:
    """Validate + persist plugin config; returns summary (never echoes values)."""
    if not isinstance(plugin_key, str) or not _PLUGIN_KEY_RE.match(plugin_key):
        raise ValueError("invalid plugin_key")
    if not isinstance(values, dict):
        raise ValueError("plugin config must be an object")
    merged, errors = validate_plugin_config(manifest_or_schema, values)
    if errors:
        # 仅返回字段级错误，不回显配置值/凭据。
        raise ValueError("invalid plugin config: " + "; ".join(errors))
    path = _plugin_config_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    configs = load_plugin_configs(home)
    configs[plugin_key] = merged
    key = _load_config_key(home, create=True)
    stored = _encrypt_config_tree(key, configs)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}.{os.urandom(6).hex()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(stored, ensure_ascii=False, indent=2, sort_keys=True))
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    return {"ok": True, "plugin": plugin_key, "keys": sorted(merged.keys())}


def sanitize_host_config(value: Any, *, depth: int = 0) -> Any:
    """Return a copy of host config with sensitive keys/values removed."""
    if depth > 6:
        return None
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if not isinstance(key, str):
                continue
            if _is_sensitive_key(key):
                continue
            cleaned = sanitize_host_config(item, depth=depth + 1)
            if cleaned is not None:
                out[key] = cleaned
        return out
    if isinstance(value, list):
        items = []
        for item in value[:100]:
            cleaned = sanitize_host_config(item, depth=depth + 1)
            if cleaned is not None:
                items.append(cleaned)
        return items
    if isinstance(value, str):
        if _SENSITIVE_VALUE_RE.search(value):
            return "[redacted]"
        return value
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return None


def reload_diff(
    before: Iterable[str] | dict,
    after: Iterable[str] | dict,
    *,
    generation_before: Optional[int] = None,
    generation_after: Optional[int] = None,
) -> dict:
    """Compute tool/hook/command cache invalidation diff on reload/rollback."""
    before_names = set(before.keys() if isinstance(before, dict) else before)
    after_names = set(after.keys() if isinstance(after, dict) else after)
    return {
        "added": sorted(after_names - before_names),
        "removed": sorted(before_names - after_names),
        "unchanged": sorted(before_names & after_names),
        "generation_before": generation_before,
        "generation_after": generation_after,
    }


def preflight_plugin(
    plugin_dir: str | Path,
    *,
    root: Optional[str | Path] = None,
    config: Optional[dict] = None,
    explicit_external: bool = False,
    host_version: str = "0.8.20",
) -> dict:
    """Preflight a plugin directory without importing/registering anything.

    Reuses Stage A :mod:`plugin_validate`, then validates plugin config
    against manifest ``config_schema``.  All errors are sanitized and
    fail-closed (``ok`` is False on any manifest/path/hash/config error).
    """
    from intellect_toolkit.plugin_validate import validate_plugin_dir

    pdir = Path(plugin_dir)
    proot = Path(root) if root is not None else pdir.parent
    bundled_root = (Path(__file__).resolve().parent.parent / "plugins").resolve()
    try:
        is_bundled = proot.resolve() == bundled_root
    except OSError:
        is_bundled = False
    source_default = "bundled" if is_bundled else "community"
    norm, errors = validate_plugin_dir(
        pdir,
        root=proot,
        host_version=host_version,
        explicit_external=explicit_external,
        source_default=source_default,
    )
    result: dict = {
        "ok": False,
        "dir_name": pdir.name,
        "manifest": None,
        "manifest_norm": None,
        "errors": [sanitize_plugin_error(e, proot) for e in errors],
        "config": {},
        "config_errors": [],
    }
    if errors or norm is None:
        return result
    key = pdir.name
    manifest = _manifest_from_norm(norm, pdir, key)
    merged, config_errors = validate_plugin_config(manifest, config)
    result["manifest"] = manifest
    result["manifest_norm"] = norm
    result["config"] = _redact_config_values(merged)
    result["config_keys"] = sorted(merged.keys())
    result["config_errors"] = [sanitize_plugin_error(e, proot) for e in config_errors]
    result["errors"] = result["errors"] + result["config_errors"]
    result["ok"] = not result["errors"]
    return result


def capability_guard(manifest: PluginManifest, capability: str) -> None:
    """Module-level capability guard (fail-closed HostCapabilityUnavailable)."""
    from intellect_toolkit.host_api import HostCapabilityUnavailable

    if capability not in HOST_CAPABILITIES:
        raise HostCapabilityUnavailable(capability, "unknown host capability")
    declared = set(getattr(manifest, "capabilities", None) or [])
    if capability not in declared:
        raise HostCapabilityUnavailable(
            capability,
            f"plugin '{getattr(manifest, 'name', '')}' did not declare capability '{capability}'",
        )


# ---------------------------------------------------------------------------
# PluginContext
# ---------------------------------------------------------------------------


class PluginContext:
    """交给插件 ``register(ctx)`` 的最小宿主门面。

    公开方法与主程序 :class:`intellect_cli.plugins.PluginContext` 同名同签名；
    依赖主程序子系统的部分在独立模式下记录一条 warning 后返回（插件不会因为
    宿主能力缺失而导入失败）。
    """

    def __init__(self, manifest: PluginManifest, host: "MinimalPluginHost"):
        self.manifest = manifest
        self._host = host

    # -- 宿主共享资源 --------------------------------------------------------

    @property
    def host_pools(self) -> Dict[str, ThreadPoolExecutor]:
        return self._host.host_pools

    @property
    def llm(self) -> Any:
        """独立模式没有宿主托管模型，访问即抛 ``FeatureUnavailable``。"""
        from tools.lazy_deps import FeatureUnavailable

        raise FeatureUnavailable(
            "plugin_llm",
            ("main_program",),
            "plugin LLM access requires the main program (ctx.llm is unavailable "
            "in standalone toolkit mode)",
        )

    # -- 工具注册 ------------------------------------------------------------

    def register_tool(
        self,
        name: str,
        toolset: str,
        schema: dict,
        handler: Callable,
        check_fn: Callable | None = None,
        requires_env: list | None = None,
        is_async: bool = False,
        description: str = "",
        emoji: str = "",
        override: bool = False,
    ) -> None:
        from tools.registry import registry

        registry.register(
            name=name,
            toolset=toolset,
            schema=schema,
            handler=handler,
            check_fn=check_fn,
            requires_env=requires_env,
            is_async=is_async,
            description=description,
            emoji=emoji,
            override=override,
        )
        self._host.tool_names.add(name)
        logger.debug("插件 %s 注册工具：%s", self.manifest.name, name)

    # -- provider 注册（独立模式的核心用途）---------------------------------

    def register_web_search_provider(self, provider) -> None:
        from intellect_toolkit.agent.web_search_provider import WebSearchProvider
        from intellect_toolkit.agent.web_search_registry import (
            register_provider as _register_web_provider,
        )

        if not isinstance(provider, WebSearchProvider):
            logger.warning(
                "插件 '%s' 注册的 web provider 未继承 WebSearchProvider，已忽略。",
                self.manifest.name,
            )
            return
        _register_web_provider(provider)
        logger.info("插件 '%s' 注册 web provider：%s", self.manifest.name, provider.name)

    def register_browser_provider(self, provider) -> None:
        from intellect_toolkit.agent.browser_provider import BrowserProvider
        from intellect_toolkit.agent.browser_registry import (
            register_provider as _register_browser_provider,
        )

        if not isinstance(provider, BrowserProvider):
            logger.warning(
                "插件 '%s' 注册的 browser provider 未继承 BrowserProvider，已忽略。",
                self.manifest.name,
            )
            return
        _register_browser_provider(provider)
        logger.info("插件 '%s' 注册 browser provider：%s", self.manifest.name, provider.name)

    # -- hook / 命令注册（记录但不派发）-------------------------------------

    def register_hook(self, hook_name: str, callback: Callable) -> None:
        self._host.hooks.setdefault(hook_name, []).append(callback)
        self._host._plugin_hook_bindings.setdefault(self.plugin_key, []).append(
            (hook_name, callback)
        )
        logger.debug("插件 %s 注册 hook：%s（独立模式不派发）", self.manifest.name, hook_name)

    def register_command(
        self,
        name: str,
        handler: Callable,
        description: str = "",
        args_hint: str = "",
    ) -> None:
        self._host.commands[name.lower().strip().lstrip("/")] = {
            "handler": handler,
            "description": description,
            "plugin": self.manifest.name,
            "plugin_key": self.plugin_key,
        }
        logger.debug("插件 %s 注册 slash 命令 /%s（独立模式不派发）", self.manifest.name, name)

    def register_cli_command(
        self,
        name: str,
        help: str,
        setup_fn: Callable,
        handler_fn: Callable | None = None,
        description: str = "",
    ) -> None:
        self._host.cli_commands[name] = {
            "help": help,
            "description": description,
            "setup_fn": setup_fn,
            "handler_fn": handler_fn,
            "plugin": self.manifest.name,
            "plugin_key": self.plugin_key,
        }
        logger.debug("插件 %s 注册 CLI 命令 %s（独立模式不派发）", self.manifest.name, name)

    # -- Stage B TK-05: 受控扩展能力（配置/预算/生命周期/能力守卫）------------

    @property
    def plugin_key(self) -> str:
        return self.manifest.key or self.manifest.name

    def require_capability(self, capability: str, detail: str = "") -> str:
        """能力守卫（fail-closed）：未声明/未知能力统一抛明确错误。"""
        from intellect_toolkit.host_api import HostCapabilityUnavailable

        if capability not in HOST_CAPABILITIES:
            raise HostCapabilityUnavailable(capability, "unknown host capability")
        declared = set(self.manifest.capabilities or [])
        if capability not in declared:
            message = (
                f"plugin '{self.manifest.name}' manifest did not declare capability "
                f"'{capability}'"
            )
            if detail:
                message = f"{message} ({detail})"
            raise HostCapabilityUnavailable(capability, message)
        return capability

    def capability_guard(self, capability: str) -> str:
        """Assert a capability before an extended host call; returns capability."""
        return self.require_capability(capability)

    @property
    def plugin_config(self) -> dict:
        """Host-validated plugin config (requires ``config`` capability)."""
        self.require_capability("config")
        return dict(self._host.get_plugin_config(self.plugin_key))

    @property
    def host_config(self) -> dict:
        """Sanitized host config snapshot (requires ``host_config`` capability)."""
        self.require_capability("host_config")
        return self._host.get_host_config()

    def get_host_config(self) -> dict:
        return self.host_config

    def register_config(
        self,
        defaults: Optional[dict] = None,
        schema: Optional[dict] = None,
    ) -> dict:
        """Register plugin config schema/defaults (requires ``config``)."""
        self.require_capability("config")
        merged, errors = validate_plugin_config(schema or {}, defaults or {})
        if errors:
            raise ValueError("invalid plugin config: " + "; ".join(errors))
        return self._host.register_plugin_config(
            self.plugin_key, defaults=merged, schema=dict(schema or {})
        )

    def register_budget(
        self,
        *,
        session_budget: Optional[float] = None,
        chat_budget: Optional[float] = None,
        mcp_cost_cap: Optional[float] = None,
        unknown_cost: Optional[float] = None,
    ) -> dict:
        """Register plugin budget limits (requires ``budget`` capability)."""
        self.require_capability("budget")
        from tools.budget_config import resolve_budget_limits

        values = {
            "session_budget": session_budget,
            "chat_budget": chat_budget,
            "mcp_cost_cap": mcp_cost_cap,
            "unknown_cost": unknown_cost,
        }
        payload = {k: v for k, v in values.items() if v is not None}
        limits = resolve_budget_limits(payload) if payload else resolve_budget_limits(None)
        return self._host.register_plugin_budget(self.plugin_key, limits.to_dict())

    def register_lifecycle(self, event: str, callback: Callable) -> None:
        """Register lifecycle callback (requires ``lifecycle`` capability)."""
        self.require_capability("lifecycle")
        if event not in PLUGIN_LIFECYCLE_EVENTS:
            raise ValueError(f"unsupported lifecycle event: {event}")
        if not callable(callback):
            raise ValueError("lifecycle callback must be callable")
        self._host.register_plugin_lifecycle(self.plugin_key, event, callback)

    # -- 工具派发 ------------------------------------------------------------

    def dispatch_tool(self, tool_name: str, args: dict, **kwargs) -> str:
        from tools.registry import registry

        return registry.dispatch(tool_name, args, **kwargs)

    # -- 独立模式不支持的主程序子系统 ---------------------------------------

    def inject_message(self, content: str, role: str = "user") -> bool:
        self._unsupported("inject_message", "没有会话可注入（独立模式无 agent 循环）")
        return False

    def register_context_engine(self, engine) -> None:
        self._unsupported("register_context_engine", "上下文引擎属于主程序")

    def register_image_gen_provider(self, provider) -> None:
        self._unsupported("register_image_gen_provider", "image_gen 注册表属于主程序")

    def register_video_gen_provider(self, provider) -> None:
        self._unsupported("register_video_gen_provider", "video_gen 注册表属于主程序")

    def register_tts_provider(self, provider) -> None:
        self._unsupported("register_tts_provider", "TTS 注册表属于主程序")

    def register_transcription_provider(self, provider) -> None:
        self._unsupported("register_transcription_provider", "STT 注册表属于主程序")

    def register_platform(
        self,
        name: str,
        label: str,
        adapter_factory: Callable,
        check_fn: Callable,
        validate_config: Callable | None = None,
        required_env: list | None = None,
        install_hint: str = "",
        **entry_kwargs: Any,
    ) -> None:
        self._unsupported("register_platform", "gateway 平台适配器属于主程序")

    def register_auxiliary_task(
        self,
        key: str,
        *,
        display_name: str,
        description: str,
        defaults: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._unsupported("register_auxiliary_task", "辅助模型任务路由属于主程序")

    def register_skill(self, name: str, path: Path, description: str = "") -> None:
        self._unsupported("register_skill", "插件技能索引属于主程序")

    def _unsupported(self, method: str, detail: str) -> None:
        logger.warning(
            "插件 '%s' 调用了 %s()，独立模式不支持：%s。已忽略。",
            self.manifest.name,
            method,
            detail,
        )


# ---------------------------------------------------------------------------
# MinimalPluginHost
# ---------------------------------------------------------------------------


class MinimalPluginHost:
    """扫描随包 ``plugins/`` 并调用 ``register(ctx)`` 的最小加载器。"""

    def __init__(self) -> None:
        self.plugins: Dict[str, LoadedPlugin] = {}
        self.hooks: Dict[str, List[Callable]] = {}
        self.commands: Dict[str, Dict[str, Any]] = {}
        self.cli_commands: Dict[str, Dict[str, Any]] = {}
        self.tool_names: Set[str] = set()
        self._discovered = False
        self._pools: Dict[str, ThreadPoolExecutor] = {}
        self._pools_lock = threading.Lock()
        # Stage B TK-04: generation / reload events / config / history.
        self.generation: int = 0
        self.plugin_generations: Dict[str, int] = {}
        self.reload_events: List[dict] = []
        self.plugin_history: Dict[str, List[dict]] = {}
        self.plugin_configs: Dict[str, dict] = {}
        self.plugin_config_schemas: Dict[str, dict] = {}
        self.plugin_budgets: Dict[str, dict] = {}
        self.plugin_lifecycle: Dict[str, Dict[str, List[Callable]]] = {}
        self._plugin_hook_bindings: Dict[str, List[tuple[str, Callable]]] = {}
        self._state_lock = threading.RLock()

    # -- Stage B TK-04: generation / events / config / budgets ---------------

    def _next_generation(self) -> int:
        with self._state_lock:
            self.generation += 1
            return self.generation

    def plugin_generation(self, plugin_key: str) -> int:
        return int(self.plugin_generations.get(plugin_key, 0))

    def _emit_reload_event(self, event: str, plugin_key: str, generation: int) -> dict:
        if event not in PLUGIN_RELOAD_EVENT_TYPES:
            raise ValueError(f"unsupported plugin reload event: {event}")
        payload = {
            "event": event,
            "generation": int(generation),
            "plugin": plugin_key,
        }
        with self._state_lock:
            self.reload_events.append(payload)
        logger.info("插件事件：%s %s generation=%s", event, plugin_key, generation)
        return payload

    def export_reload_events(self) -> dict:
        with self._state_lock:
            return {
                "schema_version": PLUGIN_RELOAD_EVENT_SCHEMA,
                "events": [dict(e) for e in self.reload_events],
            }

    def get_reload_events(self) -> List[dict]:
        with self._state_lock:
            return [dict(e) for e in self.reload_events]

    def get_plugin_config(self, plugin_key: str) -> dict:
        with self._state_lock:
            return dict(self.plugin_configs.get(plugin_key, {}))

    def get_host_config(self) -> dict:
        """Return a sanitized host config snapshot (no credentials)."""
        try:
            from intellect_toolkit.config import load_config

            raw = load_config()
        except Exception:
            raw = {}
        return sanitize_host_config(raw) if isinstance(raw, dict) else {}

    def register_plugin_config(
        self,
        plugin_key: str,
        *,
        defaults: Optional[dict] = None,
        schema: Optional[dict] = None,
    ) -> dict:
        with self._state_lock:
            if schema is not None:
                self.plugin_config_schemas[plugin_key] = dict(schema)
            existing = dict(self.plugin_configs.get(plugin_key, {}))
            for key, value in (defaults or {}).items():
                existing.setdefault(key, value)
            self.plugin_configs[plugin_key] = existing
            return dict(existing)

    def register_plugin_budget(self, plugin_key: str, limits: dict) -> dict:
        payload = {
            "session_budget": limits.get("session_budget"),
            "chat_budget": limits.get("chat_budget"),
            "mcp_cost_cap": limits.get("mcp_cost_cap"),
            "unknown_cost": limits.get("unknown_cost"),
        }
        with self._state_lock:
            self.plugin_budgets[plugin_key] = payload
        return dict(payload)

    def register_plugin_lifecycle(
        self, plugin_key: str, event: str, callback: Callable
    ) -> None:
        with self._state_lock:
            self.plugin_lifecycle.setdefault(plugin_key, {}).setdefault(event, []).append(callback)
            loaded = self.plugins.get(plugin_key)
            if loaded is not None:
                loaded.lifecycle_hooks.setdefault(event, []).append(callback)

    def _invoke_lifecycle(self, plugin_key: str, event: str, **kwargs) -> None:
        callbacks = list(self.plugin_lifecycle.get(plugin_key, {}).get(event, []))
        for callback in callbacks:
            try:
                params = inspect.signature(callback).parameters
                if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
                    callback(**kwargs)
                elif not params:
                    callback()
                else:
                    accepted = {k: v for k, v in kwargs.items() if k in params}
                    callback(**accepted)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "插件 '%s' 生命周期回调 %s 失败：%s",
                    plugin_key,
                    event,
                    sanitize_plugin_error(exc),
                )

    def preflight(
        self,
        plugin_dir: str | Path,
        *,
        root: Optional[str | Path] = None,
        config: Optional[dict] = None,
        explicit_external: bool = False,
    ) -> dict:
        result = preflight_plugin(
            plugin_dir,
            root=root,
            config=config,
            explicit_external=explicit_external,
        )
        if result.get("ok") and result.get("manifest") is not None:
            key = result["manifest"].key or result["manifest"].name
            result["manifest"].key = key
        return result

    # -- 共享线程池 ----------------------------------------------------------

    @property
    def host_pools(self) -> Dict[str, ThreadPoolExecutor]:
        with self._pools_lock:
            if not self._pools:
                for key, workers in (
                    ("host_cpu_pool", min(4, os.cpu_count() or 1)),
                    ("host_io_pool", 8),
                    ("host_thread_pool", 4),
                ):
                    self._pools[key] = ThreadPoolExecutor(
                        max_workers=workers, thread_name_prefix=key
                    )
            return dict(self._pools)

    def shutdown_pools(self) -> None:
        with self._pools_lock:
            for pool in self._pools.values():
                pool.shutdown(wait=False)
            self._pools.clear()

    # -- 发现与加载 ----------------------------------------------------------

    def discover_and_load(self, force: bool = False) -> None:
        if self._discovered and not force:
            return
        with self._state_lock:
            if force:
                # Detach loaded plugins (deregister their tools/hooks/commands)
                # before clearing host state so force discovery leaves no stale
                # registry entries.
                for key, loaded in list(self.plugins.items()):
                    self._detach_plugin(key, loaded)
                self.plugins.clear()
                self.hooks.clear()
                self.commands.clear()
                self.cli_commands.clear()
                self.tool_names.clear()
                self._plugin_hook_bindings.clear()
        self._discovered = True

        root = get_bundled_plugins_dir()
        if root is None:
            logger.debug("未找到随包插件目录，跳过插件发现")
            return

        for manifest in self._scan(root):
            if manifest.kind not in _AUTO_LOAD_KINDS:
                logger.debug(
                    "跳过插件 '%s'（kind=%s，需要主程序的 plugins.enabled）",
                    manifest.key,
                    manifest.kind,
                )
                continue
            self._load(manifest, root)

        if self.plugins:
            logger.info(
                "随包插件发现完成：%d 个，%d 个已加载",
                len(self.plugins),
                sum(1 for p in self.plugins.values() if p.enabled),
            )

    def _scan(self, root: Path) -> List[PluginManifest]:
        """支持 flat（``<root>/<name>/plugin.yaml``）与 category
        （``<root>/<category>/<name>/plugin.yaml``）两种布局。"""
        bundled_root = (Path(__file__).resolve().parent.parent / "plugins").resolve()
        try:
            is_bundled = root.resolve() == bundled_root
        except OSError:
            is_bundled = False
        source_default = "bundled" if is_bundled else "community"
        manifests: List[PluginManifest] = []
        for entry in sorted(root.iterdir()):
            if not entry.is_dir() or entry.name.startswith((".", "_")):
                continue
            flat = entry / "plugin.yaml"
            if flat.is_file():
                manifest = _parse_manifest(
                    flat, entry, entry.name, root=root, source_default=source_default
                )
                if manifest is not None:
                    manifests.append(manifest)
                continue
            for sub in sorted(entry.iterdir()):
                nested = sub / "plugin.yaml"
                if sub.is_dir() and nested.is_file():
                    manifest = _parse_manifest(
                        nested,
                        sub,
                        f"{entry.name}/{sub.name}",
                        root=root,
                        source_default=source_default,
                    )
                    if manifest is not None:
                        manifests.append(manifest)
        return manifests

    @staticmethod
    def _sanitize_error(exc: Exception, root: Path) -> str:
        msg = f"{type(exc).__name__}: {exc}"
        try:
            msg = msg.replace(str(root.resolve()), "<plugin_root>")
            msg = msg.replace(str(root), "<plugin_root>")
        except Exception:
            pass
        return msg[:500]

    def _rollback_tools(self, before: Set[str]) -> None:
        # Backwards-compatible helper: deregister tools added after `before`.
        extra = set(self.tool_names) - before
        if extra:
            try:
                from tools.registry import registry
                for name in extra:
                    registry.deregister(name)
            except Exception:
                pass
            self.tool_names.difference_update(extra)

    def _snapshot_runtime_state(self) -> dict:
        from tools.registry import registry

        entries = {
            e.name: self._capture_entry(e)
            for e in registry._snapshot_entries()
        }
        return {
            "entries": entries,
            "hooks": {k: list(v) for k, v in self.hooks.items()},
            "commands": {k: dict(v) for k, v in self.commands.items()},
            "cli_commands": {k: dict(v) for k, v in self.cli_commands.items()},
            "hook_bindings": {k: list(v) for k, v in self._plugin_hook_bindings.items()},
            "configs": {k: dict(v) for k, v in self.plugin_configs.items()},
            "config_schemas": {k: dict(v) for k, v in self.plugin_config_schemas.items()},
            "budgets": {k: dict(v) for k, v in self.plugin_budgets.items()},
            "lifecycle": {
                k: {ev: list(cbs) for ev, cbs in evs.items()}
                for k, evs in self.plugin_lifecycle.items()
            },
            "tool_names": set(self.tool_names),
        }

    def _restore_runtime_state(self, snapshot: dict) -> None:
        from tools.registry import registry

        current = {
            e.name: self._capture_entry(e)
            for e in registry._snapshot_entries()
        }
        before_entries = snapshot.get("entries") or {}
        for name in set(current) - set(before_entries):
            try:
                registry.deregister(name)
            except Exception:
                pass
        for name, spec in before_entries.items():
            if current.get(name) != spec:
                try:
                    registry.register(**spec, override=True)
                except Exception:
                    pass
        self.tool_names = set(snapshot.get("tool_names") or set())
        self.hooks = {k: list(v) for k, v in (snapshot.get("hooks") or {}).items()}
        self.commands = {k: dict(v) for k, v in (snapshot.get("commands") or {}).items()}
        self.cli_commands = {k: dict(v) for k, v in (snapshot.get("cli_commands") or {}).items()}
        self._plugin_hook_bindings = {
            k: list(v) for k, v in (snapshot.get("hook_bindings") or {}).items()
        }
        self.plugin_configs = {k: dict(v) for k, v in (snapshot.get("configs") or {}).items()}
        self.plugin_config_schemas = {
            k: dict(v) for k, v in (snapshot.get("config_schemas") or {}).items()
        }
        self.plugin_budgets = {k: dict(v) for k, v in (snapshot.get("budgets") or {}).items()}
        self.plugin_lifecycle = {
            k: {ev: list(cbs) for ev, cbs in evs.items()}
            for k, evs in (snapshot.get("lifecycle") or {}).items()
        }

    # -- Stage B TK-04: 快照 / 分离 / 恢复 / reload / update / rollback -------

    @staticmethod
    def _capture_entry(entry: Any) -> dict:
        return {
            "name": entry.name,
            "toolset": entry.toolset,
            "schema": entry.schema,
            "handler": entry.handler,
            "check_fn": entry.check_fn,
            "requires_env": list(entry.requires_env),
            "is_async": entry.is_async,
            "description": entry.description,
            "emoji": entry.emoji,
            "max_result_size_chars": entry.max_result_size_chars,
            "dynamic_schema_overrides": entry.dynamic_schema_overrides,
            "capabilities": list(entry.capabilities),
            "side_effect": entry.side_effect,
            "cost": entry.cost,
            "risk_level": entry.risk_level,
            "requires_scope": list(entry.requires_scope),
            "schema_version": entry.schema_version,
            "default_enabled": entry.default_enabled,
        }

    def _capture_snapshot(self, loaded: LoadedPlugin) -> dict:
        from tools.registry import registry

        key = loaded.manifest.key or loaded.manifest.name
        tools: Dict[str, dict] = {}
        for name in loaded.tools_registered:
            entry = registry.get_entry(name)
            if entry is not None:
                tools[name] = self._capture_entry(entry)
        return {
            "generation": loaded.generation,
            "manifest": loaded.manifest,
            "module": loaded.module,
            "plugin_dir": loaded.plugin_dir or str(loaded.manifest.path),
            "root": loaded.root,
            "config": dict(loaded.config),
            "config_schema": dict(loaded.config_schema),
            "budget": dict(loaded.budget),
            "tools": tools,
            "hooks": list(self._plugin_hook_bindings.get(key, [])),
            "commands": {
                name: dict(cmd)
                for name, cmd in self.commands.items()
                if cmd.get("plugin_key") == key
            },
            "cli_commands": {
                name: dict(cmd)
                for name, cmd in self.cli_commands.items()
                if cmd.get("plugin_key") == key
            },
        }

    def _detach_plugin(self, plugin_key: str, loaded: LoadedPlugin) -> None:
        """Deregister a plugin's tools/hooks/commands (generation cache eviction)."""
        try:
            from tools.registry import registry

            for name in list(loaded.tools_registered):
                registry.deregister(name)
                self.tool_names.discard(name)
        except Exception:
            pass
        for hook_name, callback in list(self._plugin_hook_bindings.get(plugin_key, [])):
            callbacks = self.hooks.get(hook_name)
            if callbacks:
                self.hooks[hook_name] = [cb for cb in callbacks if cb is not callback]
                if not self.hooks[hook_name]:
                    self.hooks.pop(hook_name, None)
        self._plugin_hook_bindings.pop(plugin_key, None)
        for name in [
            n for n, cmd in self.commands.items()
            if cmd.get("plugin_key") == plugin_key or cmd.get("plugin") == loaded.manifest.name
        ]:
            self.commands.pop(name, None)
        for name in [
            n for n, cmd in self.cli_commands.items()
            if cmd.get("plugin_key") == plugin_key or cmd.get("plugin") == loaded.manifest.name
        ]:
            self.cli_commands.pop(name, None)

    def _restore_snapshot(
        self,
        plugin_key: str,
        snapshot: dict,
        *,
        new_generation: Optional[int] = None,
        preserve_generation: bool = False,
    ) -> LoadedPlugin:
        from tools.registry import registry

        current = self.plugins.get(plugin_key)
        if current is not None:
            self._detach_plugin(plugin_key, current)
        for name, spec in (snapshot.get("tools") or {}).items():
            registry.register(**spec, override=True)
            self.tool_names.add(name)
        for hook_name, callback in snapshot.get("hooks") or []:
            self.hooks.setdefault(hook_name, []).append(callback)
            self._plugin_hook_bindings.setdefault(plugin_key, []).append((hook_name, callback))
        for name, cmd in (snapshot.get("commands") or {}).items():
            self.commands[name] = dict(cmd)
        for name, cmd in (snapshot.get("cli_commands") or {}).items():
            self.cli_commands[name] = dict(cmd)
        generation = (
            int(snapshot.get("generation", 0))
            if preserve_generation
            else int(new_generation if new_generation is not None else self._next_generation())
        )
        manifest: PluginManifest = snapshot["manifest"]
        loaded = LoadedPlugin(
            manifest=manifest,
            module=snapshot.get("module"),
            tools_registered=sorted((snapshot.get("tools") or {}).keys()),
            hooks_registered=[h for h, _ in (snapshot.get("hooks") or [])],
            enabled=True,
            status="loaded",
            generation=generation,
            plugin_dir=snapshot.get("plugin_dir") or str(manifest.path),
            root=snapshot.get("root") or "",
            config=dict(snapshot.get("config") or {}),
            config_schema=dict(snapshot.get("config_schema") or {}),
            budget=dict(snapshot.get("budget") or {}),
            lifecycle_hooks={
                event: list(cbs)
                for event, cbs in self.plugin_lifecycle.get(plugin_key, {}).items()
            },
        )
        self.plugins[plugin_key] = loaded
        self.plugin_generations[plugin_key] = generation
        return loaded

    def reload_plugin(
        self,
        plugin_key: str,
        plugin_dir: Optional[str | Path] = None,
        *,
        root: Optional[str | Path] = None,
        config: Optional[dict] = None,
    ) -> dict:
        """Hot reload a plugin; on failure keep the old generation intact."""
        loaded = self.plugins.get(plugin_key)
        if loaded is None or not loaded.enabled:
            return {
                "ok": False,
                "error": "plugin_not_loaded",
                "plugin": plugin_key,
                "generation": self.plugin_generation(plugin_key),
            }
        target_dir = Path(plugin_dir) if plugin_dir is not None else Path(loaded.manifest.path)
        target_root = (
            Path(root)
            if root is not None
            else (Path(loaded.root) if loaded.root else target_dir.parent)
        )
        effective_config = (
            dict(config)
            if config is not None
            else dict(self.plugin_configs.get(plugin_key) or loaded.config or {})
        )
        preflight = self.preflight(
            target_dir, root=target_root, config=effective_config
        )
        old_generation = loaded.generation
        old_tools = list(loaded.tools_registered)
        if not preflight.get("ok"):
            return {
                "ok": False,
                "plugin": plugin_key,
                "error": "preflight_failed",
                "errors": list(preflight.get("errors") or []),
                "generation": old_generation,
                "reload_diff": reload_diff(
                    old_tools,
                    old_tools,
                    generation_before=old_generation,
                    generation_after=old_generation,
                ),
            }
        old_snapshot = self._capture_snapshot(loaded)
        self._detach_plugin(plugin_key, loaded)
        self.plugins.pop(plugin_key, None)
        new_manifest: PluginManifest = preflight["manifest"]
        new_manifest.key = plugin_key
        new_loaded = self._load(
            new_manifest,
            target_root,
            config=effective_config,
        )
        if new_loaded is None or not new_loaded.enabled:
            # 失败：恢复旧 generation（工具/钩子/命令完整回滚，无残留）。
            self._restore_snapshot(plugin_key, old_snapshot, preserve_generation=True)
            error = new_loaded.error if new_loaded is not None else "reload failed"
            return {
                "ok": False,
                "plugin": plugin_key,
                "error": sanitize_plugin_error(error, target_root),
                "generation": old_generation,
                "reload_diff": reload_diff(
                    old_tools,
                    old_tools,
                    generation_before=old_generation,
                    generation_after=old_generation,
                ),
            }
        self.plugin_history.setdefault(plugin_key, []).append(old_snapshot)
        new_generation = new_loaded.generation
        event = self._emit_reload_event("plugin.reloaded", plugin_key, new_generation)
        self._invoke_lifecycle(
            plugin_key, "reload", plugin=new_loaded.manifest, generation=new_generation
        )
        diff = reload_diff(
            old_tools,
            new_loaded.tools_registered,
            generation_before=old_generation,
            generation_after=new_generation,
        )
        return {
            "ok": True,
            "plugin": plugin_key,
            "generation": new_generation,
            "event": event,
            "reload_diff": diff,
            "tools": list(new_loaded.tools_registered),
            "config_keys": sorted(new_loaded.config.keys()),
        }

    def update_plugin(
        self,
        plugin_key: str,
        plugin_dir: str | Path,
        *,
        root: Optional[str | Path] = None,
        config: Optional[dict] = None,
    ) -> dict:
        """Load or update a plugin to a new directory/version; rollback keeps old."""
        loaded = self.plugins.get(plugin_key)
        if loaded is None or not loaded.enabled:
            target_dir = Path(plugin_dir)
            target_root = Path(root) if root is not None else target_dir.parent
            preflight = self.preflight(target_dir, root=target_root, config=config)
            if not preflight.get("ok"):
                return {
                    "ok": False,
                    "plugin": plugin_key,
                    "error": "preflight_failed",
                    "errors": list(preflight.get("errors") or []),
                    "generation": 0,
                }
            manifest: PluginManifest = preflight["manifest"]
            manifest.key = plugin_key
            new_loaded = self._load(
                manifest, target_root, config=config if config is not None else {}
            )
            return {
                "ok": bool(new_loaded and new_loaded.enabled),
                "plugin": plugin_key,
                "generation": new_loaded.generation if new_loaded else 0,
                "tools": list(new_loaded.tools_registered) if new_loaded else [],
                "error": new_loaded.error if new_loaded else "update failed",
            }
        target_root = Path(root) if root is not None else Path(plugin_dir).parent
        return self.reload_plugin(plugin_key, plugin_dir, root=target_root, config=config)

    def rollback_plugin(
        self,
        plugin_key: str,
        generation: Optional[int] = None,
    ) -> dict:
        """Rollback to a previously loaded generation (default: latest history)."""
        history = list(self.plugin_history.get(plugin_key) or [])
        loaded = self.plugins.get(plugin_key)
        current_generation = loaded.generation if loaded else self.plugin_generation(plugin_key)
        if not history:
            return {
                "ok": False,
                "plugin": plugin_key,
                "error": "no_rollback_target",
                "generation": current_generation,
            }
        if generation is not None:
            target = next(
                (snap for snap in reversed(history) if snap.get("generation") == generation),
                None,
            )
            if target is None:
                return {
                    "ok": False,
                    "plugin": plugin_key,
                    "error": "generation_not_found",
                    "generation": current_generation,
                }
        else:
            target = history[-1]
        current_tools = list(loaded.tools_registered) if loaded else []
        self.plugins.pop(plugin_key, None)
        new_generation = self._next_generation()
        restored = self._restore_snapshot(
            plugin_key, target, new_generation=new_generation
        )
        event = self._emit_reload_event("plugin.reloaded", plugin_key, new_generation)
        self._invoke_lifecycle(
            plugin_key, "reload", plugin=restored.manifest, generation=new_generation
        )
        diff = reload_diff(
            current_tools,
            restored.tools_registered,
            generation_before=current_generation,
            generation_after=new_generation,
        )
        return {
            "ok": True,
            "plugin": plugin_key,
            "generation": new_generation,
            "rolled_back_to": target.get("generation"),
            "event": event,
            "reload_diff": diff,
            "tools": list(restored.tools_registered),
        }

    def unload_plugin(self, plugin_key: str) -> dict:
        loaded = self.plugins.get(plugin_key)
        if loaded is None:
            return {
                "ok": False,
                "plugin": plugin_key,
                "error": "plugin_not_loaded",
                "generation": self.plugin_generation(plugin_key),
            }
        self._detach_plugin(plugin_key, loaded)
        self.plugins.pop(plugin_key, None)
        new_generation = self._next_generation()
        self.plugin_generations[plugin_key] = new_generation
        event = self._emit_reload_event("plugin.unloaded", plugin_key, new_generation)
        self._invoke_lifecycle(
            plugin_key, "unload", plugin=loaded.manifest, generation=new_generation
        )
        return {
            "ok": True,
            "plugin": plugin_key,
            "generation": new_generation,
            "event": event,
        }

    def _load(
        self,
        manifest: PluginManifest,
        root: Path,
        *,
        config: Optional[dict] = None,
    ) -> LoadedPlugin:
        key = manifest.key or manifest.name
        loaded = LoadedPlugin(
            manifest=manifest,
            plugin_dir=str(manifest.path),
            root=str(root),
        )
        effective_config = (
            dict(config)
            if config is not None
            else dict(self.plugin_configs.get(key, {}) or {})
        )
        merged_config, config_errors = validate_plugin_config(manifest, effective_config)
        if config_errors:
            loaded.status = "failed"
            loaded.error = sanitize_plugin_error(
                "invalid plugin config: " + "; ".join(config_errors), root
            )
            logger.warning("插件 '%s' 配置校验失败：%s", key, loaded.error)
            self.plugins[key] = loaded
            return loaded
        loaded.config = merged_config
        loaded.config_schema = dict(manifest.config_schema or {})
        runtime_snapshot = self._snapshot_runtime_state()
        before = set(self.tool_names)
        try:
            module = self._import_plugin_module(Path(manifest.path), root)
        except ImportError as exc:
            # wheel 未携带该插件的代码，或插件依赖的第三方 SDK 未安装。
            loaded.status = "skipped_not_packaged"
            loaded.error = self._sanitize_error(exc, root)
            logger.debug("跳过插件 '%s'：%s", key, loaded.error)
            self.plugins[key] = loaded
            return loaded
        except Exception as exc:  # noqa: BLE001
            self._restore_runtime_state(runtime_snapshot)
            loaded.status = "failed"
            loaded.error = self._sanitize_error(exc, root)
            logger.warning("插件 '%s' 导入失败：%s", key, loaded.error)
            self.plugins[key] = loaded
            return loaded

        loaded.module = module
        register_fn = getattr(module, "register", None)
        if register_fn is None:
            loaded.status = "skipped_no_register"
            logger.debug("插件 '%s' 没有 register()，跳过", key)
            self.plugins[key] = loaded
            return loaded

        try:
            register_fn(PluginContext(manifest, self))
        except Exception as exc:  # noqa: BLE001
            self._restore_runtime_state(runtime_snapshot)
            loaded.status = "failed"
            loaded.error = self._sanitize_error(exc, root)
            logger.warning("插件 '%s' 的 register() 失败：%s", key, loaded.error)
            self.plugins[key] = loaded
            return loaded

        loaded.tools_registered = sorted(self.tool_names - before)
        loaded.enabled = True
        loaded.status = "loaded"
        loaded.generation = self._next_generation()
        loaded.lifecycle_hooks = {
            event: list(cbs) for event, cbs in self.plugin_lifecycle.get(key, {}).items()
        }
        loaded.budget = dict(self.plugin_budgets.get(key, {}))
        # 合并插件注册的配置默认值（显式配置优先）。
        stored = dict(self.plugin_configs.get(key, {}))
        loaded.config = {**stored, **merged_config}
        if loaded.config or manifest.config_schema:
            self.plugin_configs[key] = dict(loaded.config)
        self.plugin_generations[key] = loaded.generation
        logger.debug("插件 '%s' 已加载（generation=%d，%d 个工具）", key, loaded.generation, len(loaded.tools_registered))
        self.plugins[key] = loaded
        self._invoke_lifecycle(key, "start", plugin=manifest, generation=loaded.generation)
        return loaded

    def _import_plugin_module(self, plugin_dir: Path, root: Path):
        """按点分包名导入插件模块（``plugins.web.exa``）。

        路径不在可导入包内时回退到按文件加载，模块名加 ``intellect_toolkit_plugins.``
        前缀避免与主机模块冲突。热重载时使用 importlib.reload / 新 spec 重新执行模块。
        """
        importlib.invalidate_caches()
        try:
            rel = plugin_dir.relative_to(root.parent)
        except ValueError:
            rel = None
        if rel is not None and rel.parts and all(p.isidentifier() for p in rel.parts):
            dotted = ".".join(rel.parts)
            existing = sys.modules.get(dotted)
            if existing is not None:
                return importlib.reload(existing)
            return importlib.import_module(dotted)

        slug = f"{root.name}__{plugin_dir.name}" if plugin_dir.parent == root else (
            f"{root.name}__{plugin_dir.parent.name}__{plugin_dir.name}"
        )
        module_name = f"intellect_toolkit_plugins.{slug}"
        init_file = plugin_dir / "__init__.py"
        spec = importlib.util.spec_from_file_location(
            module_name, init_file, submodule_search_locations=[str(plugin_dir)]
        )
        if spec is None or spec.loader is None:
            raise ImportError(f"无法为 {init_file} 构造模块 spec")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module


# ---------------------------------------------------------------------------
# 模块级入口
# ---------------------------------------------------------------------------

_host: Optional[MinimalPluginHost] = None
_host_lock = threading.Lock()


def get_plugin_host() -> MinimalPluginHost:
    """返回（并惰性创建）最小宿主单例。"""
    global _host
    with _host_lock:
        if _host is None:
            _host = MinimalPluginHost()
        return _host


def _main_host_module():
    """主程序插件框架可用时返回其模块，否则返回 None。"""
    try:
        import intellect_cli.plugins as _main  # noqa: PLC0415
    except ImportError:
        return None
    return _main


def discover_plugins(force: bool = False) -> None:
    """发现并加载插件；主程序在线时委托给它。"""
    global _runtime_last_discovery_generation
    generation = _read_runtime_generation()
    main = _main_host_module()
    if main is not None:
        main.discover_plugins(force=force)
        _runtime_last_discovery_generation = generation
        write_runtime_status_snapshot(generation=generation)
        return
    get_plugin_host().discover_and_load(force=force)
    _runtime_last_discovery_generation = generation
    write_runtime_status_snapshot(generation=generation)


def ensure_plugins_discovered(force: bool = False):
    """同 :func:`discover_plugins`，返回宿主对象（主程序返回 PluginManager）。"""
    global _runtime_last_discovery_generation
    generation = _read_runtime_generation()
    main = _main_host_module()
    if main is not None:
        manager = main._ensure_plugins_discovered(force=force)
        _runtime_last_discovery_generation = generation
        write_runtime_status_snapshot(generation=generation)
        return manager
    host = get_plugin_host()
    host.discover_and_load(force=force)
    _runtime_last_discovery_generation = generation
    write_runtime_status_snapshot(generation=generation)
    return host


# ---------------------------------------------------------------------------
# C1-Rust runtime refresh: Rust Gateway is the management authority and writes
# `$INTELLECT_HOME/.cache/plugin_admin_generation` after every plugin state
# change. Python is only the execution loader; this hook invalidates its
# loaded-plugin cache when the marker changes (no management business here).
# ---------------------------------------------------------------------------

_runtime_gen_lock = threading.Lock()
_runtime_reload_lock = threading.Lock()
_runtime_last_generation: Optional[str] = None
_runtime_last_discovery_generation: Optional[str] = None
_runtime_gen_initialized = False


def runtime_generation_path() -> Path:
    """Return the Rust-owned plugin runtime generation marker path."""
    from intellect_toolkit.intellect_constants import get_intellect_home

    return get_intellect_home() / ".cache" / "plugin_admin_generation"


def _read_runtime_generation() -> str:
    try:
        return runtime_generation_path().read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def runtime_status_path() -> Path:
    """Return the loader-owned runtime plugin status snapshot path."""
    from intellect_toolkit.intellect_constants import get_intellect_home

    return get_intellect_home() / ".cache" / "plugin_runtime_status.json"


def _collect_runtime_plugin_statuses() -> Dict[str, Dict[str, Any]]:
    """Collect loader-observed plugin status/error rows (no management logic)."""
    rows: Dict[str, Dict[str, Any]] = {}
    main = _main_host_module()
    if main is not None:
        try:
            manager = main.get_plugin_manager()
            for row in manager.list_plugins() or []:
                if not isinstance(row, dict):
                    continue
                key = row.get("key") or row.get("name")
                if not key:
                    continue
                error = row.get("error")
                source_path = row.get("source_path") or ""
                root = Path(source_path) if source_path else None
                rows[str(key)] = {
                    "status": str(row.get("status") or ""),
                    "error": (
                        sanitize_plugin_error(error, root) if error else None
                    ),
                }
        except Exception as exc:  # noqa: BLE001
            logger.debug("plugin_host: collect main host statuses failed: %s", exc)
        return rows
    host = get_plugin_host()
    for key, loaded in (host.plugins or {}).items():
        error = loaded.error
        root_str = loaded.plugin_dir or loaded.manifest.path or loaded.root or ""
        rows[str(key)] = {
            "status": str(loaded.status or ""),
            "error": (
                sanitize_plugin_error(error, Path(root_str) if root_str else None)
                if error
                else None
            ),
        }
    return rows


def write_runtime_status_snapshot(generation: Optional[str] = None) -> Optional[Path]:
    """Atomically publish runtime plugin status for Gateway's failed overlay.

    Records the loader's observed status/error per plugin together with the
    admin generation captured when discovery started (falls back to reading
    the marker when called directly). Gateway only applies the snapshot when
    the generation matches, so stale failures never override newer config.
    """
    try:
        path = runtime_status_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        snapshot_generation = (
            generation if generation is not None else _read_runtime_generation()
        )
        payload = {
            "schema": 1,
            "generation": snapshot_generation,
            "updated_at": int(time.time()),
            "plugins": _collect_runtime_plugin_statuses(),
        }
        tmp = path.with_name(f".plugin_runtime_status.{os.getpid()}.tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, sort_keys=True), encoding="utf-8"
        )
        os.replace(tmp, path)
        return path
    except Exception as exc:  # noqa: BLE001
        logger.debug("plugin_host: write runtime status snapshot failed: %s", exc)
        return None


def _collect_main_host_plugin_tools(main_module) -> Set[str]:
    """Collect runtime tool names currently registered by plugins (best effort)."""
    tools: Set[str] = set()
    try:
        manager = main_module.get_plugin_manager()
        for row in manager.list_plugins() or []:
            key = row.get("key") or row.get("name")
            if not key:
                continue
            try:
                detail = manager.get_plugin_detail(key)
            except Exception:
                continue
            for tool_name in detail.get("provides_tools") or []:
                if isinstance(tool_name, str):
                    tools.add(tool_name)
    except Exception as exc:  # noqa: BLE001
        logger.debug("plugin_host: collect plugin tools failed: %s", exc)
    return tools


def mark_runtime_generation_baseline() -> None:
    """Capture the current generation marker after startup plugin discovery.

    Call this right after the process performed its initial
    :func:`discover_plugins` so any later Rust-side mutation is detected on
    the very next refresh check (even before the first tools/list call).
    """
    global _runtime_last_generation, _runtime_gen_initialized
    with _runtime_gen_lock:
        baseline = _runtime_last_discovery_generation
        _runtime_last_generation = (
            baseline if baseline is not None else _read_runtime_generation()
        )
        _runtime_gen_initialized = True


def ensure_runtime_fresh() -> bool:
    """Refresh loaded plugins when the Rust-owned generation marker changed.

    Returns ``True`` when a reload was performed. If the caller never called
    :func:`mark_runtime_generation_baseline`, the first check records the
    baseline (startup discovery already ran). The generation marker is only
    committed after a successful reload so transient failures are retried on
    subsequent checks.
    """
    global _runtime_last_generation, _runtime_gen_initialized
    generation = _read_runtime_generation()
    with _runtime_gen_lock:
        if not _runtime_gen_initialized:
            _runtime_last_generation = generation
            _runtime_gen_initialized = True
            return False
        if generation == _runtime_last_generation:
            return False
    with _runtime_reload_lock:
        with _runtime_gen_lock:
            if generation == _runtime_last_generation:
                return False
        try:
            main = _main_host_module()
            before: Set[str] = set()
            if main is not None:
                before = _collect_main_host_plugin_tools(main)
            discover_plugins(force=True)
            if main is not None:
                after = _collect_main_host_plugin_tools(main)
                stale = before - after
                if stale:
                    try:
                        from tools.registry import registry

                        for tool_name in stale:
                            registry.deregister(tool_name)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "plugin_host: deregister stale plugin tools failed: %s", exc
                        )
            with _runtime_gen_lock:
                _runtime_last_generation = generation
            logger.info(
                "plugin runtime refreshed (generation=%s, plugin_tools_before=%d)",
                generation,
                len(before),
            )
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "plugin_host: runtime refresh failed (will retry on next check): %s", exc
            )
            return False


# ---------------------------------------------------------------------------
# Stage B TK-04: 模块级生命周期入口（默认作用于最小宿主单例）
# ---------------------------------------------------------------------------


def reload_plugin(
    plugin_key: str,
    plugin_dir: Optional[str | Path] = None,
    *,
    host: Optional[MinimalPluginHost] = None,
    root: Optional[str | Path] = None,
    config: Optional[dict] = None,
) -> dict:
    """热重载插件；失败保留旧 generation（模块级别名）。"""
    active = host or get_plugin_host()
    return active.reload_plugin(plugin_key, plugin_dir, root=root, config=config)


def update_plugin(
    plugin_key: str,
    plugin_dir: str | Path,
    *,
    host: Optional[MinimalPluginHost] = None,
    root: Optional[str | Path] = None,
    config: Optional[dict] = None,
) -> dict:
    """更新插件版本；失败保留旧版本，可回滚。"""
    active = host or get_plugin_host()
    return active.update_plugin(plugin_key, plugin_dir, root=root, config=config)


def rollback_plugin(
    plugin_key: str,
    generation: Optional[int] = None,
    *,
    host: Optional[MinimalPluginHost] = None,
) -> dict:
    """回滚插件到上一 generation/指定 generation。"""
    active = host or get_plugin_host()
    return active.rollback_plugin(plugin_key, generation=generation)


def unload_plugin(
    plugin_key: str,
    *,
    host: Optional[MinimalPluginHost] = None,
) -> dict:
    """卸载插件并产出 ``plugin.unloaded`` 事件。"""
    active = host or get_plugin_host()
    return active.unload_plugin(plugin_key)


def plugin_generation(
    plugin_key: str,
    *,
    host: Optional[MinimalPluginHost] = None,
) -> int:
    """Return the current generation for a plugin (0 if not loaded)."""
    active = host or get_plugin_host()
    return active.plugin_generation(plugin_key)


def plugin_reload_events(
    *,
    host: Optional[MinimalPluginHost] = None,
) -> dict:
    """Export reload events aligned with team contract plugin_reload_events.v1."""
    active = host or get_plugin_host()
    return active.export_reload_events()
