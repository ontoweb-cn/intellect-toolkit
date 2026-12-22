"""Tool result persistence -- preserves large outputs instead of truncating.

Defense against context-window overflow operates at three levels:

1. **Per-tool output cap** (inside each tool): Tools like search_files
   pre-truncate their own output before returning. This is the first line
   of defense and the only one the tool author controls.

2. **Per-result persistence** (maybe_persist_tool_result): After a tool
   returns, if its output exceeds the tool's registered threshold
   (registry.get_max_result_size), the full output is written INTO THE
   SANDBOX temp dir (for example /tmp/intellect-results/{tool_use_id}.txt on
   standard Linux, or $TMPDIR/intellect-results/{tool_use_id}.txt on Termux)
   via env.execute(). The in-context content is replaced with a preview +
   file path reference. The model can read_file to access the full output
   on any backend.

3. **Per-turn aggregate budget** (enforce_turn_budget): After all tool
   results in a single assistant turn are collected, if the total exceeds
   MAX_TURN_BUDGET_CHARS (200K), the largest non-persisted results are
   spilled to disk until the aggregate is under budget. This catches cases
   where many medium-sized results combine to overflow context.
"""

import json
import logging
import math
import os
import re
import shlex
import uuid

from tools.budget_config import (
    BUDGET_EXCEEDED_CODE,
    DEFAULT_PREVIEW_SIZE_CHARS,
    BudgetConfig,
    BudgetExceededError,
    DEFAULT_BUDGET,
    is_valid_budget_token,
)

logger = logging.getLogger(__name__)
PERSISTED_OUTPUT_TAG = "<persisted-output>"
PERSISTED_OUTPUT_CLOSING_TAG = "</persisted-output>"
STORAGE_DIR = "/tmp/intellect-results"
HEREDOC_MARKER = "intellect_PERSIST_EOF"
_BUDGET_TOOL_NAME = "__budget_enforcement__"

# ── Stage B TK-02: structured result metadata (no sensitive text) ──────────
METADATA_SCHEMA_VERSION = "1"
_SAFE_ENUM_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_ALLOWED_METADATA_KEYS = frozenset({
    "schema_version", "tool", "tool_call_id", "result_id",
    "truncated", "persisted", "persisted_id",
    "original_chars", "returned_chars", "preview_chars", "chars",
    "budget_token", "cost", "cost_attribution", "unknown_cost", "mcp_cost",
    "budget", "budget_exceeded", "budget_code", "dimension",
    "limit", "used", "amount", "unit", "attribution", "mcp",
    "scope", "tenant_id", "profile", "session_id", "chat_id",
})
_BOOL_METADATA_KEYS = frozenset({
    "truncated", "persisted", "unknown_cost", "budget_exceeded", "mcp",
})
_NUMERIC_METADATA_KEYS = frozenset({
    "original_chars", "returned_chars", "preview_chars", "chars",
    "mcp_cost", "limit", "used", "amount",
})
_STRING_KEYS = frozenset({"tool", "tool_call_id", "result_id", "persisted_id"})
_ENUM_KEYS = frozenset({
    "schema_version", "cost_attribution", "budget_code", "dimension",
    "unit", "attribution", "tenant_id", "profile", "session_id", "chat_id",
})
_NESTED_KEYS = frozenset({"cost", "budget", "scope"})
_SENSITIVE_VALUE_RE = re.compile(
    r"(?:\b(?:sk|ghp|gho|ghu|xoxb|xoxp)-[A-Za-z0-9_-]{8,}|Bearer\s+\S+|"
    r"(?:api[_-]?key|password|secret|token)\s*[=:]\s*\S+)",
    re.IGNORECASE,
)


def _sanitize_scalar(key: str, value):
    """Only allow documented scalar shapes; drop/redact anything else."""
    if key in _BOOL_METADATA_KEYS:
        return value if isinstance(value, bool) else None
    if key in _NUMERIC_METADATA_KEYS:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        f = float(value)
        if not math.isfinite(f):
            return None
        return value
    if key == "budget_token":
        return value if is_valid_budget_token(value) else None
    if key in _STRING_KEYS:
        if isinstance(value, str) and _SAFE_ID_RE.match(value):
            return value
        return None
    if key in _ENUM_KEYS:
        if isinstance(value, str) and _SAFE_ENUM_RE.match(value):
            return value
        return None
    return None


def sanitize_result_metadata(metadata: dict) -> dict:
    """Allowlist-based sanitizer for result metadata.

    仅保留数值/枚举/受控 ID/预算令牌等结构化字段；prompt、凭据、正文或任何
    其它未知/敏感键都会被丢弃，避免敏感文本经结果 metadata 透传到宿主。
    """
    if not isinstance(metadata, dict):
        return {}
    clean: dict = {}
    for key, value in metadata.items():
        if key not in _ALLOWED_METADATA_KEYS:
            continue
        if key in _NESTED_KEYS:
            if isinstance(value, dict):
                nested = sanitize_result_metadata(value)
                if nested:
                    clean[key] = nested
            continue
        cleaned = _sanitize_scalar(key, value)
        if cleaned is not None:
            clean[key] = cleaned
    return clean


def build_result_metadata(
    tool_name: str,
    tool_use_id: str,
    *,
    truncated: bool = False,
    persisted: bool = False,
    original_chars: int = 0,
    returned_chars: int = 0,
    persisted_id: str | None = None,
    budget_token: str | None = None,
    cost: dict | None = None,
    cost_attribution: str | None = None,
    unknown_cost: bool | None = None,
    mcp_cost: float | None = None,
    budget: dict | None = None,
) -> dict:
    """Build structured, sanitized result metadata for host passthrough."""
    meta: dict = {
        "schema_version": METADATA_SCHEMA_VERSION,
        "tool": tool_name,
        "tool_call_id": tool_use_id,
        "truncated": bool(truncated),
        "persisted": bool(persisted),
        "original_chars": int(original_chars),
        "returned_chars": int(returned_chars),
    }
    if persisted_id:
        meta["persisted_id"] = persisted_id
    if budget_token:
        meta["budget_token"] = budget_token
    if isinstance(cost, dict):
        meta["cost"] = cost
    if cost_attribution:
        meta["cost_attribution"] = cost_attribution
    if unknown_cost is not None:
        meta["unknown_cost"] = bool(unknown_cost)
    if mcp_cost is not None:
        meta["mcp_cost"] = mcp_cost
    if isinstance(budget, dict):
        meta["budget"] = budget
    return sanitize_result_metadata(meta)


def budget_exceeded_payload(
    tool_name: str,
    *,
    dimension: str = "session",
    budget_token: str | None = None,
    limit: float | None = None,
    used: float | None = None,
    cost: float | None = None,
    message: str | None = None,
) -> dict:
    """Structured ``budget_exceeded`` rejection payload (no sensitive text)."""
    payload: dict = {
        "error": BUDGET_EXCEEDED_CODE,
        "code": BUDGET_EXCEEDED_CODE,
        "tool": tool_name,
        "dimension": dimension,
    }
    if budget_token and is_valid_budget_token(budget_token):
        payload["budget_token"] = budget_token
    for key, value in (("limit", limit), ("used", used), ("cost", cost)):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)):
            payload[key] = float(value)
    if message and not _SENSITIVE_VALUE_RE.search(str(message)):
        payload["message"] = str(message)[:200]
    return payload


def budget_exceeded(
    tool_name: str,
    *,
    dimension: str = "session",
    budget_token: str | None = None,
    limit: float | None = None,
    used: float | None = None,
    cost: float | None = None,
    message: str | None = None,
) -> str:
    """Return a JSON string rejecting a tool call before execution."""
    return json.dumps(
        budget_exceeded_payload(
            tool_name,
            dimension=dimension,
            budget_token=budget_token,
            limit=limit,
            used=used,
            cost=cost,
            message=message,
        ),
        ensure_ascii=False,
    )


def budget_exceeded_from_error(tool_name: str, exc: BudgetExceededError) -> str:
    """Convert :class:`BudgetExceededError` into the unified rejection string."""
    return budget_exceeded(
        tool_name,
        dimension=getattr(exc, "dimension", "session"),
        budget_token=getattr(exc, "budget_token", None),
        limit=getattr(exc, "limit", None),
        used=getattr(exc, "used", None),
        cost=getattr(exc, "cost", None),
    )


def _resolve_storage_dir(env) -> str:
    """Return the best temp-backed storage dir for this environment."""
    if env is not None:
        get_temp_dir = getattr(env, "get_temp_dir", None)
        if callable(get_temp_dir):
            try:
                temp_dir = get_temp_dir()
            except Exception as exc:
                logger.debug("Could not resolve env temp dir: %s", exc)
            else:
                if temp_dir:
                    temp_dir = temp_dir.rstrip("/") or "/"
                    return f"{temp_dir}/intellect-results"
    return STORAGE_DIR


def generate_preview(content: str, max_chars: int = DEFAULT_PREVIEW_SIZE_CHARS) -> tuple[str, bool]:
    """Truncate at last newline within max_chars. Returns (preview, has_more)."""
    if len(content) <= max_chars:
        return content, False
    truncated = content[:max_chars]
    last_nl = truncated.rfind("\n")
    if last_nl > max_chars // 2:
        truncated = truncated[:last_nl + 1]
    return truncated, True


def _heredoc_marker(content: str) -> str:
    """Return a heredoc delimiter that doesn't collide with content."""
    if HEREDOC_MARKER not in content:
        return HEREDOC_MARKER
    return f"intellect_PERSIST_{uuid.uuid4().hex[:8]}"


def _write_to_sandbox(content: str, remote_path: str, env) -> bool:
    """Write content into the sandbox via env.execute(). Returns True on success.

    Pushes ``content`` through stdin rather than embedding it in the command
    string. Linux's ``MAX_ARG_STRLEN`` caps any single argv element at 128 KB
    (32 * PAGE_SIZE), so the previous heredoc-in-the-command-string approach
    silently failed with ``OSError: [Errno 7] Argument list too long`` for any
    tool result over ~128 KB — exactly the case persistence exists to handle.
    Routing through stdin removes that ceiling on local + ssh (``_stdin_mode
    == "pipe"``); remote backends with ``_stdin_mode == "heredoc"`` keep their
    existing API-body sized limit, which is orders of magnitude larger than
    the exec-arg ceiling.
    """
    storage_dir = os.path.dirname(remote_path)
    cmd = f"mkdir -p {shlex.quote(storage_dir)} && cat > {shlex.quote(remote_path)}"
    result = env.execute(cmd, timeout=30, stdin_data=content)
    return result.get("returncode", 1) == 0


def _build_persisted_message(
    preview: str,
    has_more: bool,
    original_size: int,
    file_path: str,
) -> str:
    """Build the <persisted-output> replacement block."""
    size_kb = original_size / 1024
    if size_kb >= 1024:
        size_str = f"{size_kb / 1024:.1f} MB"
    else:
        size_str = f"{size_kb:.1f} KB"

    msg = f"{PERSISTED_OUTPUT_TAG}\n"
    msg += f"This tool result was too large ({original_size:,} characters, {size_str}).\n"
    msg += f"Full output saved to: {file_path}\n"
    msg += "Use the read_file tool with offset and limit to access specific sections of this output.\n\n"
    msg += f"Preview (first {len(preview)} chars):\n"
    msg += preview
    if has_more:
        msg += "\n..."
    msg += f"\n{PERSISTED_OUTPUT_CLOSING_TAG}"
    return msg


def _persist_core(
    content: str,
    tool_name: str,
    tool_use_id: str,
    env=None,
    config: BudgetConfig = DEFAULT_BUDGET,
    threshold: int | float | None = None,
) -> tuple[str, bool, bool]:
    """Shared persistence core returning ``(output, truncated, persisted)``."""
    effective_threshold = threshold if threshold is not None else config.resolve_threshold(tool_name)

    if effective_threshold == float("inf"):
        return content, False, False

    if len(content) <= effective_threshold:
        return content, False, False

    storage_dir = _resolve_storage_dir(env)
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", str(tool_use_id or "")).strip("_")
    if not safe_id:
        safe_id = "tool_call"
    safe_id = safe_id[:128]
    remote_path = f"{storage_dir}/{safe_id}.txt"
    preview, has_more = generate_preview(content, max_chars=config.preview_size)

    if env is not None:
        try:
            if _write_to_sandbox(content, remote_path, env):
                logger.info(
                    "Persisted large tool result: %s (%s, %d chars -> %s)",
                    tool_name, tool_use_id, len(content), remote_path,
                )
                return (
                    _build_persisted_message(preview, has_more, len(content), remote_path),
                    True,
                    True,
                )
        except Exception as exc:
            logger.warning("Sandbox write failed for %s: %s", tool_use_id, exc)

    logger.info(
        "Inline-truncating large tool result: %s (%d chars, no sandbox write)",
        tool_name, len(content),
    )
    return (
        f"{preview}\n\n"
        f"[Truncated: tool response was {len(content):,} chars. "
        f"Full output could not be saved to sandbox.]",
        True,
        False,
    )


def maybe_persist_tool_result(
    content: str,
    tool_name: str,
    tool_use_id: str,
    env=None,
    config: BudgetConfig = DEFAULT_BUDGET,
    threshold: int | float | None = None,
) -> str:
    """Layer 2: persist oversized result into the sandbox, return preview + path.

    Writes via env.execute() so the file is accessible from any backend
    (local, Docker, SSH, Modal, Daytona). Falls back to inline truncation
    if write fails or no env is available.

    Args:
        content: Raw tool result string.
        tool_name: Name of the tool (used for threshold lookup).
        tool_use_id: Unique ID for this tool call (used as filename).
        env: The active BaseEnvironment instance, or None.
        config: BudgetConfig controlling thresholds and preview size.
        threshold: Explicit override; takes precedence over config resolution.

    Returns:
        Original content if small, or <persisted-output> replacement.
    """
    output, _truncated, _persisted = _persist_core(
        content, tool_name, tool_use_id, env, config, threshold
    )
    return output


def maybe_persist_tool_result_with_metadata(
    content: str,
    tool_name: str,
    tool_use_id: str,
    env=None,
    config: BudgetConfig = DEFAULT_BUDGET,
    threshold: int | float | None = None,
    *,
    budget_metadata: dict | None = None,
) -> tuple[str, dict]:
    """Persist oversized result and return ``(output, result_metadata)``.

    ``result_metadata`` only carries structured fields (truncated/persisted/
    budget_token/cost/cost_attribution/unknown_cost/mcp_cost) and is passed
    through :func:`sanitize_result_metadata` so no prompt/credential text can
    leak to the host.
    """
    output, truncated, persisted = _persist_core(
        content, tool_name, tool_use_id, env, config, threshold
    )
    budget = budget_metadata if isinstance(budget_metadata, dict) else {}
    cost = budget.get("cost") if isinstance(budget.get("cost"), dict) else None
    metadata = build_result_metadata(
        tool_name,
        tool_use_id,
        truncated=truncated,
        persisted=persisted,
        original_chars=len(content),
        returned_chars=len(output),
        persisted_id=tool_use_id if persisted else None,
        budget_token=budget.get("budget_token"),
        cost=cost,
        cost_attribution=budget.get("cost_attribution"),
        unknown_cost=budget.get("unknown_cost"),
        mcp_cost=budget.get("mcp_cost"),
        budget={
            "budget_exceeded": bool(budget.get("budget_exceeded", False)),
        } if budget else None,
    )
    return output, metadata


def enforce_turn_budget(
    tool_messages: list[dict],
    env=None,
    config: BudgetConfig = DEFAULT_BUDGET,
) -> list[dict]:
    """Layer 3: enforce aggregate budget across all tool results in a turn.

    If total chars exceed budget, persist the largest non-persisted results
    first (via sandbox write) until under budget. Already-persisted results
    are skipped.

    Mutates the list in-place and returns it.
    """
    candidates = []
    total_size = 0
    for i, msg in enumerate(tool_messages):
        content = msg.get("content", "")
        size = len(content)
        total_size += size
        if PERSISTED_OUTPUT_TAG not in content:
            candidates.append((i, size))

    if total_size <= config.turn_budget:
        return tool_messages

    candidates.sort(key=lambda x: x[1], reverse=True)

    for idx, size in candidates:
        if total_size <= config.turn_budget:
            break
        msg = tool_messages[idx]
        content = msg["content"]
        tool_use_id = msg.get("tool_call_id", f"budget_{idx}")

        replacement = maybe_persist_tool_result(
            content=content,
            tool_name=_BUDGET_TOOL_NAME,
            tool_use_id=tool_use_id,
            env=env,
            config=config,
            threshold=0,
        )
        if replacement != content:
            total_size -= size
            total_size += len(replacement)
            tool_messages[idx]["content"] = replacement
            logger.info(
                "Budget enforcement: persisted tool result %s (%d chars)",
                tool_use_id, size,
            )

    return tool_messages
