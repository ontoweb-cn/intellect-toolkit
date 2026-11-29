"""T-D1-③ · delegation live transcript (side-channel tail).

Path: ``<intellect_home>/cache/delegation/live/<delegation_id>/task-<n>.log``
Chosen under ``cache/delegation`` because it is mounted read-only into the
Docker/Modal/SSH terminal backends, so ``tail -f`` works from any backend.

Line format ``HH:MM:SS role | text``, append-per-write (no long-lived handle),
**every line is redacted** (if the redactor is unavailable the line is held
back entirely). A ``manifest.json`` records per-task state. 7-day retention.

Pure side-channel: never affects the conversation messages, so prompt-cache
prefix is untouched.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import intellect_toolkit.intellect_constants as intellect_constants

# Retention window (days) before live transcripts are pruned.
RETAIN_DAYS = 7


def content_dir() -> Path:
    """Base directory for delegation live transcripts."""
    home = intellect_constants.get_intellect_home()
    return home / "cache" / "delegation" / "live"


def task_log_path(delegation_id: str, task_index: int) -> Path:
    return content_dir() / _safe_id(delegation_id) / f"task-{task_index}.log"


def manifest_path(delegation_id: str) -> Path:
    return content_dir() / _safe_id(delegation_id) / "manifest.json"


def _safe_id(delegation_id: str) -> str:
    # Keep it filesystem-safe (allow hex/uuid/slug chars only).
    return "".join(c for c in (delegation_id or "anon") if c.isalnum() or c in "-_.")[:120]


class LiveTranscript:
    """Append-only per-task live transcript with per-line redaction."""

    def __init__(self, delegation_id: str, task_index: int, redactor=None) -> None:
        self.path = task_log_path(delegation_id, task_index)
        self._redactor = redactor or _default_redactor

    def append(self, role: str, text: str) -> None:
        """Append one redacted line. Never raises on IO failure."""
        redacted = self._redact(text)
        if redacted is None:
            # Redactor unavailable / line held back — record nothing (fail-safe).
            return
        line = f"{_now()} {role} | {redacted}\n"
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError:
            pass

    def _redact(self, text: str) -> str | None:
        try:
            out = self._redactor(text)
        except Exception:
            out = None
        if out is None or (not isinstance(out, str)):
            return None  # held back
        return out.strip() or None


def _default_redactor(text: str) -> str | None:
    """Fallback redactor: hold the line back when no real redactor is wired."""
    return None


def _now() -> str:
    return time.strftime("%H:%M:%S")


def _update_manifest(delegation_id: str, status: str) -> None:
    mp = manifest_path(delegation_id)
    try:
        data = {}
        if mp.exists():
            try:
                data = json.loads(mp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
        data["status"] = status
        data["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def prune_old(now: float | None = None) -> int:
    """Delete delegation live transcripts older than RETAIN_DAYS. Returns count."""
    cutoff = (now if now is not None else time.time()) - RETAIN_DAYS * 86400
    root = content_dir()
    removed = 0
    if not root.exists():
        return 0
    for d in root.iterdir():
        if d.is_dir():
            try:
                mtime = d.stat().st_mtime
            except OSError:
                continue
            if mtime < cutoff:
                try:
                    for f in d.rglob("*"):
                        if f.is_file():
                            f.unlink()
                    d.rmdir()
                    removed += 1
                except OSError:
                    pass
    return removed