#!/usr/bin/env python3
"""
Skills Sync -- Manifest-based seeding and updating of bundled skills.

Copies bundled skills from the repo's skills/ directory into ~/.intellect/skills/
and uses a manifest to track which skills have been synced and their origin hash.

Manifest format (v2): each line is "skill_name:origin_hash" where origin_hash
is the MD5 of the bundled skill at the time it was last synced to the user dir.
Old v1 manifests (plain names without hashes) are auto-migrated.

Update logic:
  - NEW skills (not in manifest): copied to user dir, origin hash recorded.
  - EXISTING skills (in manifest, present in user dir):
      * If user copy matches origin hash: user hasn't modified it → safe to
        update from bundled if bundled changed. New origin hash recorded.
      * If user copy differs from origin hash: user customized it → SKIP.
  - DELETED by user (in manifest, absent from user dir): respected, not re-added.
  - REMOVED from bundled (in manifest, gone from repo): cleaned from manifest.

The manifest lives at ~/.intellect/skills/.bundled_manifest.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from intellect_toolkit.intellect_constants import get_bundled_skills_dir, get_intellect_home, get_intellect_home_override, get_optional_skills_dir
from intellect_toolkit.agent.skill_utils import is_excluded_skill_path
from typing import Dict, List, Tuple
from intellect_toolkit.utils import atomic_replace

logger = logging.getLogger(__name__)


_INITIAL_INTELLECT_HOME = get_intellect_home()
_INITIAL_SKILLS_DIR = _INITIAL_INTELLECT_HOME / "skills"


def _skills_dir() -> Path:
    """Resolve the active skills directory dynamically (profile/context aware)."""
    override = get_intellect_home_override()
    if override:
        return Path(override) / "skills"
    return get_intellect_home() / "skills"


def _manifest_file() -> Path:
    return _skills_dir() / ".bundled_manifest"


def __getattr__(name: str):
    mapping = {
        "INTELLECT_HOME": get_intellect_home,
        "SKILLS_DIR": _skills_dir,
        "MANIFEST_FILE": _manifest_file,
    }
    getter = mapping.get(name)
    if getter is not None:
        return getter()
    raise AttributeError(name)


def _get_bundled_dir() -> Path:
    """Locate the bundled skills/ directory.

    Checks INTELLECT_BUNDLED_SKILLS env var first (set by Nix wrapper),
    then a wheel-installed data dir, then falls back to the relative
    path from this source file.
    """
    return get_bundled_skills_dir(Path(__file__).parent.parent / "skills")


def _get_optional_dir() -> Path:
    """Locate the official optional-skills/ directory."""
    return get_optional_skills_dir(Path(__file__).parent.parent / "optional-skills")


def _read_manifest_strict(path: Path) -> Tuple[Dict[str, str], str]:
    """Parse manifest for read-only verification; returns (entries, status)."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}, "manifest_unreadable"
    entries: Dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if ":" in line:
            name, _, hash_val = line.partition(":")
            name = name.strip()
            hash_val = hash_val.strip().lower()
            if not name or not re.fullmatch(r"[0-9a-f]{64}", hash_val):
                return {}, "manifest_invalid"
            if name in entries:
                return {}, "manifest_invalid"
            entries[name] = hash_val
        else:
            if line in entries:
                return {}, "manifest_invalid"
            entries[line] = ""
    return entries, "ok"


def _read_manifest() -> Dict[str, str]:
    """
    Read the manifest as a dict of {skill_name: origin_hash}.

    Handles both v1 (plain names) and v2 (name:hash) formats.
    v1 entries get an empty hash string which triggers migration on next sync.
    """
    if not _manifest_file().exists():
        return {}
    try:
        result = {}
        for line in _manifest_file().read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            if ":" in line:
                # v2 format: name:hash
                name, _, hash_val = line.partition(":")
                result[name.strip()] = hash_val.strip()
            else:
                # v1 format: plain name — empty hash triggers migration
                result[line] = ""
        return result
    except (OSError, IOError):
        return {}


def _write_manifest(entries: Dict[str, str]):
    """Write the manifest file atomically in v2 format under the profile lock."""
    from tools.skills_hub import profile_lock
    with profile_lock():
        _write_manifest_locked(entries)


def _write_manifest_locked(entries: Dict[str, str]):
    import tempfile

    _manifest_file().parent.mkdir(parents=True, exist_ok=True)
    data = "\n".join(f"{name}:{hash_val}" for name, hash_val in sorted(entries.items())) + "\n"
    fd, tmp_path = tempfile.mkstemp(
        dir=str(_manifest_file().parent),
        prefix=".bundled_manifest_",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        atomic_replace(tmp_path, _manifest_file())
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _read_skill_name(skill_md: Path, fallback: str) -> str:
    """Read the name field from SKILL.md YAML frontmatter, falling back to *fallback*."""
    try:
        content = skill_md.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return fallback
    in_frontmatter = False
    for line in content.split("\n"):
        stripped = line.strip()
        if stripped == "---":
            if in_frontmatter:
                break
            in_frontmatter = True
            continue
        if in_frontmatter and stripped.startswith("name:"):
            value = stripped.split(":", 1)[1].strip().strip("\"'")
            if value:
                return value
    return fallback


def _discover_bundled_skills(bundled_dir: Path) -> List[Tuple[str, Path]]:
    """
    Find all SKILL.md files in the bundled directory.
    Returns list of (skill_name, skill_directory_path) tuples.
    """
    skills = []
    if not bundled_dir.exists():
        return skills

    for skill_md in bundled_dir.rglob("SKILL.md"):
        if is_excluded_skill_path(skill_md):
            continue
        skill_dir = skill_md.parent
        skill_name = _read_skill_name(skill_md, skill_dir.name)
        skills.append((skill_name, skill_dir))

    return skills


def _compute_relative_dest(skill_dir: Path, bundled_dir: Path) -> Path:
    """
    Compute the destination path in _skills_dir() preserving the category structure.
    e.g., bundled/skills/mlops/axolotl -> ~/.intellect/skills/mlops/axolotl
    """
    rel = skill_dir.relative_to(bundled_dir)
    return _skills_dir() / rel


def _dir_hash(directory: Path) -> str:
    """Compute a hash of all file contents in a directory for change detection."""
    hasher = hashlib.sha256()
    try:
        for fpath in sorted(directory.rglob("*")):
            if fpath.is_file():
                rel = fpath.relative_to(directory)
                hasher.update(str(rel).encode("utf-8"))
                hasher.update(fpath.read_bytes())
    except (OSError, IOError):
        pass
    return hasher.hexdigest()


def _safe_rel_install_path(path: Path, base: Path) -> str:
    """Return a normalized relative POSIX path, rejecting traversal/absolute paths."""
    rel = path.relative_to(base)
    posix = rel.as_posix()
    pure = PurePosixPath(posix)
    parts = [part for part in pure.parts if part not in {"", "."}]
    if pure.is_absolute() or not parts or any(part == ".." for part in parts):
        raise ValueError(f"Unsafe optional skill path: {posix}")
    return "/".join(parts)


def _skill_file_list(skill_dir: Path) -> List[str]:
    """List files inside a skill directory in lock-file format."""
    files: List[str] = []
    for fpath in sorted(skill_dir.rglob("*")):
        if fpath.is_file():
            files.append(fpath.relative_to(skill_dir).as_posix())
    return files


def _content_hash(directory: Path) -> str:
    """Return the same hash style the skills hub lock uses, falling back locally."""
    try:
        from tools.skills_guard import content_hash

        return content_hash(directory)
    except Exception:
        # Hashing is provenance metadata only; keep sync resilient if guard
        # dependencies are unavailable in a packaged/update context.
        return _dir_hash(directory)


def _optional_skill_index() -> Dict[str, Tuple[str, str, Path]]:
    """Return official optional skills keyed by folder name and frontmatter name.

    Values are ``(folder_name, install_path, source_dir)``. Multiple keys may
    point to the same skill so callers can accept either the folder slug used
    by the hub lock or the user-facing frontmatter name.
    """
    optional_dir = _get_optional_dir()
    index: Dict[str, Tuple[str, str, Path]] = {}
    if not optional_dir.exists():
        return index
    for skill_md in sorted(optional_dir.rglob("SKILL.md")):
        if is_excluded_skill_path(skill_md):
            continue
        src = skill_md.parent
        try:
            install_path = _safe_rel_install_path(src, optional_dir)
        except ValueError:
            continue
        folder_name = src.name
        frontmatter_name = _read_skill_name(skill_md, folder_name)
        value = (folder_name, install_path, src)
        index[folder_name] = value
        index[frontmatter_name] = value
    return index


def _move_to_restore_backup(path: Path, backup_root: Path) -> str:
    """Move an existing skill directory into a restore backup, preserving rel path."""
    rel = path.relative_to(_skills_dir())
    target = backup_root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        suffix = 1
        while target.with_name(f"{target.name}-{suffix}").exists():
            suffix += 1
        target = target.with_name(f"{target.name}-{suffix}")
    shutil.move(str(path), str(target))
    return rel.as_posix()


def restore_official_optional_skill(name: str, *, restore: bool = False) -> dict:
    from tools.skills_hub import profile_lock
    with profile_lock():
        return _restore_official_optional_skill_locked(name, restore=restore)


def _restore_official_optional_skill_locked(name: str, *, restore: bool = False) -> dict:
    """Restore one or all official optional skills from repo source.

    ``restore=False`` only performs exact-match provenance backfill. ``restore=True``
    repairs already-mutated/reorganized skills by backing up matching active
    copies and copying the official optional source into its canonical path.
    """
    index = _optional_skill_index()
    if not index:
        return {"ok": False, "message": "No official optional skills directory found.", "restored": [], "backfilled": [], "backed_up": []}

    targets = sorted(set(index.values()), key=lambda item: item[1]) if name in {"all", "*"} else []
    if not targets:
        target = index.get(name)
        if target is None:
            return {"ok": False, "message": f"Official optional skill not found: {name}", "restored": [], "backfilled": [], "backed_up": []}
        targets = [target]

    restored: List[str] = []
    backed_up: List[str] = []
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    backup_root = _skills_dir() / ".restore-backups" / f"official-optional-{timestamp}"

    for folder_name, install_path, src in targets:
        dest = _skills_dir() / Path(*install_path.split("/"))
        src_hash = _dir_hash(src)
        canonical_ok = dest.exists() and _dir_hash(dest) == src_hash

        # Find already-active copies of this official skill by frontmatter name
        # or folder slug, even if curator moved it into another category.
        src_frontmatter = _read_skill_name(src / "SKILL.md", folder_name)
        matches: List[Path] = []
        if _skills_dir().exists():
            for skill_md in sorted(_skills_dir().rglob("SKILL.md")):
                if is_excluded_skill_path(skill_md):
                    continue
                candidate = skill_md.parent
                try:
                    candidate.relative_to(_skills_dir())
                except ValueError:
                    continue
                candidate_name = _read_skill_name(skill_md, candidate.name)
                if candidate == dest:
                    continue
                if candidate.name == folder_name or candidate_name in {folder_name, src_frontmatter}:
                    matches.append(candidate)

        if restore:
            for match in matches:
                if match.exists():
                    backed_up.append(_move_to_restore_backup(match, backup_root))
            if dest.exists() and not canonical_ok:
                backed_up.append(_move_to_restore_backup(dest, backup_root))
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(src, dest)
                restored.append(folder_name)
        elif not canonical_ok:
            continue

    backfilled = _backfill_optional_provenance(quiet=True)
    return {
        "ok": True,
        "message": "Official optional skill repair complete.",
        "restored": restored,
        "backfilled": backfilled,
        "backed_up": backed_up,
        "backup_dir": str(backup_root) if backed_up else "",
    }


def _full_dir_sha256(directory: Path) -> str:
    h = hashlib.sha256()
    try:
        for fpath in sorted(directory.rglob("*")):
            if fpath.is_file():
                rel = fpath.relative_to(directory).as_posix()
                h.update(rel.encode("utf-8"))
                h.update(b"\x00")
                h.update(fpath.read_bytes())
    except (OSError, IOError):
        pass
    return h.hexdigest()


def _backfill_optional_provenance(quiet: bool = False) -> List[str]:
    """Mark byte-identical official optional skills in the active profile lock (v2)."""
    optional_dir = _get_optional_dir()
    if not optional_dir.exists():
        return []

    from tools.skills_hub import HubLockFile, LockFileError, profile_lock
    lock = HubLockFile()
    with profile_lock():
        try:
            data = lock.load()
        except LockFileError as exc:
            logger.warning("Skipping optional provenance backfill: %s", exc)
            return []
        installed = data.setdefault("installed", {})
        existing_paths = {
            entry.get("install_path")
            for entry in installed.values()
            if isinstance(entry, dict)
        }
        backfilled: List[str] = []
        changed = False
        for skill_md in sorted(optional_dir.rglob("SKILL.md")):
            if is_excluded_skill_path(skill_md):
                continue
            src = skill_md.parent
            try:
                install_path = _safe_rel_install_path(src, optional_dir)
            except ValueError as e:
                logger.debug("Skipping optional skill with unsafe path %s: %s", src, e)
                continue
            dest = _skills_dir() / Path(*install_path.split("/"))
            if not dest.exists() or not dest.is_dir():
                continue
            if _dir_hash(dest) != _dir_hash(src):
                continue
            lock_name = src.name
            if lock_name in installed or install_path in existing_paths:
                continue
            try:
                prov_path = dest / ".provenance.json"
                if not prov_path.exists():
                    from tools.skills_hub import _atomic_write_text
                    _atomic_write_text(prov_path, json.dumps({
                        "schema_version": 1,
                        "source": "official",
                        "tier": "official",
                        "identifier": f"official/{install_path}",
                        "recorded_at": int(datetime.now(timezone.utc).timestamp()),
                    }, ensure_ascii=False))
            except OSError as exc:
                logger.warning("Skipping optional provenance backfill for %s: sidecar failed: %s", lock_name, exc)
                continue
            timestamp = datetime.now(timezone.utc).isoformat()
            installed[lock_name] = {
                "source": "official",
                "url": "",
                "tier": "official",
                "identifier": f"official/{install_path}",
                "trust_level": "builtin",
                "scan_verdict": "backfilled",
                "sha256": _full_dir_sha256(dest),
                "content_hash": _content_hash(dest),
                "install_path": install_path,
                "files": _skill_file_list(dest),
                "metadata": {"backfilled_from": "optional-skills"},
                "installed_at": timestamp,
                "updated_at": timestamp,
                "verified_at": timestamp,
            }
            existing_paths.add(install_path)
            backfilled.append(lock_name)
            changed = True
            if not quiet:
                print(f"  = {lock_name} (official optional provenance backfilled)")
        if changed:
            data["version"] = 2
            lock.save(data)
        return backfilled


def sync_skills(quiet: bool = False) -> dict:
    """Sync bundled skills under a per-profile lock."""
    from tools.skills_hub import profile_lock
    with profile_lock():
        return _sync_skills_locked(quiet=quiet)


def _sync_skills_locked(quiet: bool = False) -> dict:
    """
    Sync bundled skills into ~/.intellect/skills/ using the manifest.

    Returns:
        dict with keys: copied (list), updated (list), skipped (int),
                        user_modified (list), cleaned (list), total_bundled (int)
    """
    bundled_dir = _get_bundled_dir()
    if not bundled_dir.exists():
        return {
            "copied": [], "updated": [], "skipped": 0,
            "user_modified": [], "cleaned": [], "total_bundled": 0,
            "optional_provenance_backfilled": [],
        }

    _skills_dir().mkdir(parents=True, exist_ok=True)
    manifest = _read_manifest()
    bundled_skills = _discover_bundled_skills(bundled_dir)
    bundled_names = {name for name, _ in bundled_skills}

    copied = []
    updated = []
    user_modified = []
    skipped = 0

    for skill_name, skill_src in bundled_skills:
        dest = _compute_relative_dest(skill_src, bundled_dir)
        bundled_hash = _dir_hash(skill_src)

        if skill_name not in manifest:
            # ── New skill — never offered before ──
            try:
                if dest.exists():
                    # User already has a skill with the same name — don't overwrite.
                    # Only baseline in the manifest when the on-disk copy is
                    # byte-identical to bundled (e.g. a reset that re-syncs, or
                    # a coincidentally identical install); that case is harmless
                    # to track. If the copy differs (custom skill, hub-installed,
                    # or user-edited) skip the manifest write: recording
                    # bundled_hash there would poison update detection by making
                    # user_hash != origin_hash read as "user-modified" on every
                    # subsequent sync, permanently blocking bundled updates.
                    skipped += 1
                    if _dir_hash(dest) == bundled_hash:
                        manifest[skill_name] = bundled_hash
                    elif not quiet:
                        print(
                            f"  ⚠ {skill_name}: bundled version shipped but you "
                            f"already have a local skill by this name — yours "
                            f"was kept. Run `intellect skills reset {skill_name}` "
                            f"to replace it with the bundled version."
                        )
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(skill_src, dest)
                    copied.append(skill_name)
                    manifest[skill_name] = bundled_hash
                    if not quiet:
                        print(f"  + {skill_name}")
            except (OSError, IOError) as e:
                if not quiet:
                    print(f"  ! Failed to copy {skill_name}: {e}")
                # Do NOT add to manifest — next sync should retry

        elif dest.exists():
            # ── Existing skill — in manifest AND on disk ──
            origin_hash = manifest.get(skill_name, "")
            user_hash = _dir_hash(dest)

            if not origin_hash:
                # v1 migration: no origin hash recorded. Set baseline from
                # user's current copy so future syncs can detect modifications.
                manifest[skill_name] = user_hash
                if user_hash == bundled_hash:
                    skipped += 1  # already in sync
                else:
                    # Can't tell if user modified or bundled changed — be safe
                    skipped += 1
                continue

            if user_hash != origin_hash:
                # User modified this skill — don't overwrite their changes
                user_modified.append(skill_name)
                if not quiet:
                    print(f"  ~ {skill_name} (user-modified, skipping)")
                continue

            # User copy matches origin — check if bundled has a newer version
            if bundled_hash != origin_hash:
                try:
                    # Move old copy to a backup so we can restore on failure
                    backup = dest.with_suffix(".bak")
                    shutil.move(str(dest), str(backup))
                    try:
                        shutil.copytree(skill_src, dest)
                        manifest[skill_name] = bundled_hash
                        updated.append(skill_name)
                        if not quiet:
                            print(f"  ↑ {skill_name} (updated)")
                        # Remove backup after successful copy
                        try:
                            _rmtree_writable(backup)
                        except (OSError, IOError):
                            logger.debug("Could not remove backup %s", backup, exc_info=True)
                    except (OSError, IOError):
                        # Restore from backup
                        if backup.exists() and not dest.exists():
                            shutil.move(str(backup), str(dest))
                        raise
                except (OSError, IOError) as e:
                    if not quiet:
                        print(f"  ! Failed to update {skill_name}: {e}")
            else:
                skipped += 1  # bundled unchanged, user unchanged

        else:
            # ── In manifest but not on disk — user deleted it ──
            skipped += 1

    # Clean stale manifest entries (skills removed from bundled dir)
    cleaned = sorted(set(manifest.keys()) - bundled_names)
    for name in cleaned:
        del manifest[name]

    # Also copy DESCRIPTION.md files for categories (if not already present)
    for desc_md in bundled_dir.rglob("DESCRIPTION.md"):
        rel = desc_md.relative_to(bundled_dir)
        dest_desc = _skills_dir() / rel
        if not dest_desc.exists():
            try:
                dest_desc.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(desc_md, dest_desc)
            except (OSError, IOError) as e:
                logger.debug("Could not copy %s: %s", desc_md, e)

    _write_manifest(manifest)
    optional_provenance_backfilled = _backfill_optional_provenance(quiet=quiet)

    return {
        "copied": copied,
        "updated": updated,
        "skipped": skipped,
        "user_modified": user_modified,
        "cleaned": cleaned,
        "total_bundled": len(bundled_skills),
        "optional_provenance_backfilled": optional_provenance_backfilled,
    }


def _rmtree_writable(path: Path) -> None:
    """Remove a directory tree, making read-only entries writable first.

    Handles immutable package sources (Nix store, deb/rpm installs) that
    preserve read-only permissions on copied files *and* directories
    (``r-xr-xr-x``).  Removing a child requires write permission on its
    parent directory, so the retry handler makes the failing path **and its
    parent** writable before re-attempting.  See #34860, #34972.
    """
    import stat

    def _on_error(func, fpath, exc_info):
        # Unlinking a child requires the parent dir to be writable, so chmod
        # the parent as well as the failing path, then retry.
        for target in (os.path.dirname(fpath), fpath):
            try:
                os.chmod(target, stat.S_IRWXU)
            except OSError:
                pass
        func(fpath)

    shutil.rmtree(path, onerror=_on_error)


VERIFY_MAX_RETRIES = 2
VERIFY_RETRY_DELAY = 0.05


def _path_fingerprint(path: Path):
    try:
        st = path.stat()
        return (st.st_size, st.st_mtime_ns, getattr(st, "st_ino", 0))
    except OSError:
        return None


def _verify_synced_skills_once(skill_names: List[str] | None = None, *, include_hub: bool = True) -> dict:
    skills_dir = _skills_dir()
    manifest_path = _manifest_file()
    bundled_dir = _get_bundled_dir()
    name_filter = set(skill_names) if skill_names is not None else None
    items: List[dict] = []
    errors: List[str] = []

    manifest: Dict[str, str] = {}
    manifest_status = "ok"
    if manifest_path.exists():
        manifest, manifest_status = _read_manifest_strict(manifest_path)
        if manifest_status != "ok":
            errors.append(manifest_status)

    bundled = _discover_bundled_skills(bundled_dir) if bundled_dir.exists() else []
    for skill_name, skill_src in bundled:
        if name_filter is not None and skill_name not in name_filter:
            continue
        rel = skill_src.relative_to(bundled_dir)
        dest = skills_dir / rel
        bundled_hash = _dir_hash(skill_src)
        item = {
            "name": skill_name,
            "kind": "bundled",
            "status": "ok",
            "bundled_hash": bundled_hash,
            "manifest_hash": manifest.get(skill_name, ""),
            "actual_hash": "",
            "install_path": rel.as_posix(),
            "errors": [],
        }
        if not dest.exists():
            item["status"] = "missing"
            item["errors"].append("missing")
        else:
            actual_hash = _dir_hash(dest)
            item["actual_hash"] = actual_hash
            if skill_name not in manifest:
                item["status"] = "manifest_mismatch"
                item["errors"].append("manifest_mismatch")
            elif not manifest.get(skill_name):
                item["status"] = "manifest_mismatch"
                item["errors"].append("manifest_mismatch")
            elif actual_hash != manifest.get(skill_name):
                item["status"] = "hash_mismatch"
                item["errors"].append("hash_mismatch")
            elif bundled_hash != manifest.get(skill_name):
                item["status"] = "update_available"
                item["errors"].append("update_available")
        if item["status"] != "ok":
            errors.append(f"{skill_name}:{item['status']}")
        items.append(item)

    if include_hub:
        from tools.skills_hub import verify_hub_skills
        hub = verify_hub_skills(skill_names=skill_names)
        if hub.get("status") == "lock_invalid":
            items.append({
                "name": "*",
                "kind": "hub",
                "status": "lock_invalid",
                "errors": ["lock_invalid"],
            })
            errors.append("hub:lock_invalid")
        elif hub.get("status") == "concurrent_modification":
            items.append({
                "name": "*",
                "kind": "hub",
                "status": "concurrent_modification",
                "errors": ["concurrent_modification"],
            })
            errors.append("hub:concurrent_modification")
        else:
            for entry in hub.get("items", []):
                if name_filter is not None and entry.get("name") not in name_filter:
                    continue
                item = {
                    **entry,
                    "kind": "hub",
                    "bundled_hash": "",
                    "manifest_hash": "",
                    "actual_hash": entry.get("actual_hash", ""),
                }
                items.append(item)
                if item.get("status") != "ok":
                    errors.append(f"{item.get('name')}:{item.get('status')}")

    ok = all(item.get("status") == "ok" for item in items) and not errors
    return {
        "ok": ok,
        "status": "ok" if ok else "drift",
        "read_only": True,
        "network": False,
        "manifest_status": manifest_status,
        "items": items,
        "errors": errors,
        "summary": {
            "total": len(items),
            "ok": sum(1 for item in items if item.get("status") == "ok"),
            "failed": sum(1 for item in items if item.get("status") != "ok"),
        },
    }


def verify_synced_skills(
    skill_names: List[str] | None = None,
    *,
    include_hub: bool = True,
    max_retries: int = VERIFY_MAX_RETRIES,
    retry_delay: float = VERIFY_RETRY_DELAY,
) -> dict:
    """Read-only verification with transient-drift retry (no writes/network)."""
    manifest_path = _manifest_file()
    max_retries = max(0, int(max_retries))
    attempts = 0
    last_result = None
    last_changed = False
    for attempt in range(max_retries + 1):
        attempts = attempt + 1
        fp_before = _path_fingerprint(manifest_path)
        result = _verify_synced_skills_once(skill_names, include_hub=include_hub)
        fp_after = _path_fingerprint(manifest_path)
        changed = fp_before != fp_after
        last_result = result
        last_changed = changed
        if result.get("ok") and not changed:
            result["attempts"] = attempts
            result["concurrent_modification"] = False
            return result
        if result.get("manifest_status") in {"manifest_invalid", "manifest_unreadable"} and not changed:
            result["attempts"] = attempts
            result["concurrent_modification"] = False
            return result
        if attempt < max_retries:
            time.sleep(max(0.0, retry_delay))
    result = dict(last_result or {})
    result["attempts"] = attempts
    if last_changed:
        result["ok"] = False
        result["status"] = "concurrent_modification"
        result["concurrent_modification"] = True
        errors = list(result.get("errors") or [])
        if "concurrent_modification" not in errors:
            errors.append("concurrent_modification")
        result["errors"] = errors
    else:
        result["concurrent_modification"] = False
    return result


def reset_bundled_skill(name: str, restore: bool = False) -> dict:
    from tools.skills_hub import profile_lock
    with profile_lock():
        return _reset_bundled_skill_locked(name, restore=restore)


def _reset_bundled_skill_locked(name: str, restore: bool = False) -> dict:
    """
    Reset a bundled skill's manifest tracking so future syncs work normally.

    When a user edits a bundled skill, subsequent syncs mark it as
    ``user_modified`` and skip it forever — even if the user later copies
    the bundled version back into place, because the manifest still holds
    the *old* origin hash. This function breaks that loop.

    Args:
        name: The skill name (matches the manifest key / skill frontmatter name).
        restore: If True, also delete the user's copy in _skills_dir() and let
                 the next sync re-copy the current bundled version. If False
                 (default), only clear the manifest entry — the user's
                 current copy is preserved but future updates work again.

    Returns:
        dict with keys:
          - ok: bool, whether the reset succeeded
          - action: one of "manifest_cleared", "restored", "not_in_manifest",
                    "bundled_missing"
          - message: human-readable description
          - synced: dict from sync_skills() if a sync was triggered, else None
    """
    manifest = _read_manifest()
    bundled_dir = _get_bundled_dir()
    bundled_skills = _discover_bundled_skills(bundled_dir)
    bundled_by_name = dict(bundled_skills)

    in_manifest = name in manifest
    is_bundled = name in bundled_by_name

    if not in_manifest and not is_bundled:
        return {
            "ok": False,
            "action": "not_in_manifest",
            "message": (
                f"'{name}' is not a tracked bundled skill. Nothing to reset. "
                f"(Hub-installed skills use `intellect skills uninstall`.)"
            ),
            "synced": None,
        }

    # Step 1 (optional): delete the user's copy so next sync re-copies bundled.
    # Must happen BEFORE manifest deletion so that a failed rmtree does not
    # leave the skill in a manifest-less limbo state (see #34972).
    deleted_user_copy = False
    if restore:
        if not is_bundled:
            return {
                "ok": False,
                "action": "bundled_missing",
                "message": (
                    f"'{name}' has no bundled source — manifest entry preserved "
                    f"but cannot restore from bundled (skill was removed upstream)."
                ),
                "synced": None,
            }
        dest = _compute_relative_dest(bundled_by_name[name], bundled_dir)
        if dest.exists():
            try:
                _rmtree_writable(dest)
                deleted_user_copy = True
            except (OSError, IOError) as e:
                return {
                    "ok": False,
                    "action": "not_reset",
                    "message": (
                        f"Could not delete user copy at {dest}: {e}. "
                        f"Manifest entry preserved — nothing was changed."
                    ),
                    "synced": None,
                }

    # Step 2: drop the manifest entry so next sync treats it as new
    if in_manifest:
        del manifest[name]
        _write_manifest(manifest)

    # Step 3: run sync to re-baseline (or re-copy if we deleted)
    synced = sync_skills(quiet=True)

    if restore and deleted_user_copy:
        action = "restored"
        message = f"Restored '{name}' from bundled source."
    elif restore:
        # Nothing on disk to delete, but we re-synced — acts like a fresh install
        action = "restored"
        message = f"Restored '{name}' (no prior user copy, re-copied from bundled)."
    else:
        action = "manifest_cleared"
        message = (
            f"Cleared manifest entry for '{name}'. Future `intellect update` runs "
            f"will re-baseline against your current copy and accept upstream changes."
        )

    return {"ok": True, "action": action, "message": message, "synced": synced}


if __name__ == "__main__":
    print("Syncing bundled skills into ~/.intellect/skills/ ...")
    result = sync_skills(quiet=False)
    parts = [
        f"{len(result['copied'])} new",
        f"{len(result['updated'])} updated",
        f"{result['skipped']} unchanged",
    ]
    if result["user_modified"]:
        names = result["user_modified"]
        MAX_SHOW = 5
        shown = ", ".join(names[:MAX_SHOW])
        if len(names) > MAX_SHOW:
            shown += f", +{len(names) - MAX_SHOW} more"
        parts.append(f"{len(names)} user-modified (kept): {shown}")
    if result["cleaned"]:
        parts.append(f"{len(result['cleaned'])} cleaned from manifest")
    if result.get("optional_provenance_backfilled"):
        parts.append(f"{len(result['optional_provenance_backfilled'])} official optional backfilled")
    print(f"\nDone: {', '.join(parts)}. {result['total_bundled']} total bundled.")
