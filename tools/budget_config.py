"""Configurable budget constants for tool result persistence.

Per-tool resolution: pinned > config overrides > registry > default.

Stage B TK-02 扩展：
- 保留既有单工具结果阈值 / turn 预算行为（Layer 2 / Layer 3）；
- 新增按 ``(tenant, profile, session)`` 隔离的
  ``session_budget`` / ``chat_budget`` / ``mcp_cost_cap`` 与未知成本保守计入；
- 超限统一抛出 :class:`BudgetExceededError`（错误码 ``budget_exceeded``），
  调用方在真正执行工具/MCP 调用前提前拒绝；
- 预算令牌仅由 scope 哈希派生（``bt_v1_<sha256>``），不含 prompt/凭据原文，
  模型参数不能修改。
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

# Tools whose thresholds must never be overridden.
# read_file=inf prevents infinite persist->read->persist loops.
PINNED_THRESHOLDS: Dict[str, float] = {
    "read_file": float("inf"),
}

# Defaults matching the current hardcoded values in tool_result_storage.py.
# Kept here as the single source of truth; tool_result_storage.py imports these.
DEFAULT_RESULT_SIZE_CHARS: int = 100_000
DEFAULT_TURN_BUDGET_CHARS: int = 200_000
DEFAULT_PREVIEW_SIZE_CHARS: int = 1_500

# T-C5: MCP tools (`mcp_<server>_<tool>`) get a tight per-result gate so a
# verbose MCP tool cannot balloon the context. Priority: PINNED >
# tool_overrides > mcp_ prefix (this) > registry > default (deep-dive §8).
MCP_RESULT_SIZE_CHARS: int = 50_000

# ── Stage B TK-02: session/chat/MCP cost budgets ────────────────────────────
BUDGET_EXCEEDED_CODE = "budget_exceeded"
BUDGET_SCOPE_DENIED_CODE = "budget_scope_denied"
DEFAULT_SESSION_BUDGET: float = 1000.0
DEFAULT_CHAT_BUDGET: float = 500.0
DEFAULT_MCP_COST_CAP: float = 100.0
# 未知/非法成本按保守上限计入，避免绕过预算。
DEFAULT_UNKNOWN_COST: float = 1.0

_BUDGET_TOKEN_PREFIX = "bt_v1_"
_BUDGET_TOKEN_RE = re.compile(r"^bt_v1_[0-9a-f]{24}$")


class BudgetConfigError(ValueError):
    """非法预算配置（负值/非数值/NaN/Inf 等，统一 fail-closed）。"""


class BudgetAccessError(PermissionError):
    """跨租户/跨会话预算访问被拒绝（不可见）。"""

    code = BUDGET_SCOPE_DENIED_CODE


class BudgetExceededError(RuntimeError):
    """预算超限统一错误（提前拒绝，错误码 ``budget_exceeded``）。"""

    code = BUDGET_EXCEEDED_CODE

    def __init__(
        self,
        message: str,
        *,
        dimension: str = "session",
        scope: Optional["BudgetScope"] = None,
        budget_token: Optional[str] = None,
        limit: Optional[float] = None,
        used: Optional[float] = None,
        cost: Optional[float] = None,
    ) -> None:
        self.dimension = dimension
        self.scope = scope
        self.budget_token = budget_token or (scope.budget_token() if scope else None)
        self.limit = limit
        self.used = used
        self.cost = cost
        super().__init__(message)


def _coerce_limit(value: Any, name: str, default: float) -> float:
    """Validate a budget limit (non-negative finite number)."""
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BudgetConfigError(f"invalid budget value for '{name}'")
    f = float(value)
    if not math.isfinite(f) or f < 0:
        raise BudgetConfigError(f"invalid budget value for '{name}'")
    return f


def make_budget_token(
    tenant_id: Optional[str] = None,
    profile: Optional[str] = None,
    session_id: Optional[str] = None,
) -> str:
    """Derive an opaque budget token from the scope (never contains raw IDs)."""
    raw = f"{tenant_id or ''}|{profile or ''}|{session_id or ''}"
    digest = hashlib.sha256(("intellect-budget-v1:" + raw).encode("utf-8")).hexdigest()[:24]
    return f"{_BUDGET_TOKEN_PREFIX}{digest}"


def is_valid_budget_token(token: Any) -> bool:
    return isinstance(token, str) and bool(_BUDGET_TOKEN_RE.match(token))


@dataclass(frozen=True)
class BudgetLimits:
    """Resolved cost limits for one scope."""

    session_budget: float = DEFAULT_SESSION_BUDGET
    chat_budget: float = DEFAULT_CHAT_BUDGET
    mcp_cost_cap: float = DEFAULT_MCP_COST_CAP
    unknown_cost: float = DEFAULT_UNKNOWN_COST

    def to_dict(self) -> dict:
        return {
            "session_budget": self.session_budget,
            "chat_budget": self.chat_budget,
            "mcp_cost_cap": self.mcp_cost_cap,
            "unknown_cost": self.unknown_cost,
        }


@dataclass(frozen=True)
class BudgetScope:
    """预算隔离域：``(tenant, profile, session)`` + 可选 chat。"""

    tenant_id: str = ""
    profile: str = ""
    session_id: str = ""
    chat_id: str = ""

    def session_key(self) -> Tuple[str, str, str]:
        return (self.tenant_id, self.profile, self.session_id)

    def chat_key(self) -> Tuple[str, str, str]:
        return (self.tenant_id, self.profile, self.chat_id or self.session_id)

    def budget_token(self) -> str:
        return make_budget_token(self.tenant_id, self.profile, self.session_id)

    def to_dict(self) -> dict:
        return {
            "tenant_id": self.tenant_id,
            "profile": self.profile,
            "session_id": self.session_id,
            "chat_id": self.chat_id,
        }


def _nested_override(
    config: dict,
    scope: dict,
) -> dict:
    """Collect nested tenant/profile/session overrides (most specific last)."""
    merged: dict = {}
    tenants = config.get("tenants")
    if not isinstance(tenants, dict):
        return merged
    tenant = scope.get("tenant_id")
    if not tenant or not isinstance(tenants.get(tenant), dict):
        return merged
    tenant_cfg = tenants[tenant]
    for key in ("session_budget", "chat_budget", "mcp_cost_cap", "unknown_cost"):
        if key in tenant_cfg:
            merged[key] = tenant_cfg[key]
    profiles = tenant_cfg.get("profiles")
    profile = scope.get("profile")
    if isinstance(profiles, dict) and profile and isinstance(profiles.get(profile), dict):
        profile_cfg = profiles[profile]
        for key in ("session_budget", "chat_budget", "mcp_cost_cap", "unknown_cost"):
            if key in profile_cfg:
                merged[key] = profile_cfg[key]
        sessions = profile_cfg.get("sessions")
        session = scope.get("session_id")
        if isinstance(sessions, dict) and session and isinstance(sessions.get(session), dict):
            session_cfg = sessions[session]
            for key in ("session_budget", "chat_budget", "mcp_cost_cap", "unknown_cost"):
                if key in session_cfg:
                    merged[key] = session_cfg[key]
    return merged


def resolve_budget_limits(
    config: Any = None,
    *,
    tenant_id: Optional[str] = None,
    profile: Optional[str] = None,
    session_id: Optional[str] = None,
) -> BudgetLimits:
    """Resolve ``session_budget/chat_budget/mcp_cost_cap`` for a scope.

    ``config`` may be ``None`` (safe defaults), a :class:`BudgetConfig`, or a
    mapping with optional top-level keys and ``tenants -> profiles -> sessions``
    overrides.  Invalid values raise :class:`BudgetConfigError` (fail-closed).
    """
    if config is None:
        return BudgetLimits()
    if isinstance(config, BudgetConfig):
        return BudgetLimits(
            session_budget=_coerce_limit(config.session_budget, "session_budget", DEFAULT_SESSION_BUDGET),
            chat_budget=_coerce_limit(config.chat_budget, "chat_budget", DEFAULT_CHAT_BUDGET),
            mcp_cost_cap=_coerce_limit(config.mcp_cost_cap, "mcp_cost_cap", DEFAULT_MCP_COST_CAP),
            unknown_cost=_coerce_limit(config.unknown_cost, "unknown_cost", DEFAULT_UNKNOWN_COST),
        )
    if not isinstance(config, dict):
        raise BudgetConfigError("budget config must be a mapping")
    values = {
        "session_budget": DEFAULT_SESSION_BUDGET,
        "chat_budget": DEFAULT_CHAT_BUDGET,
        "mcp_cost_cap": DEFAULT_MCP_COST_CAP,
        "unknown_cost": DEFAULT_UNKNOWN_COST,
    }
    for key in values:
        if key in config:
            values[key] = config[key]
    values.update(
        _nested_override(
            config,
            {"tenant_id": tenant_id, "profile": profile, "session_id": session_id},
        )
    )
    return BudgetLimits(
        session_budget=_coerce_limit(values["session_budget"], "session_budget", DEFAULT_SESSION_BUDGET),
        chat_budget=_coerce_limit(values["chat_budget"], "chat_budget", DEFAULT_CHAT_BUDGET),
        mcp_cost_cap=_coerce_limit(values["mcp_cost_cap"], "mcp_cost_cap", DEFAULT_MCP_COST_CAP),
        unknown_cost=_coerce_limit(values["unknown_cost"], "unknown_cost", DEFAULT_UNKNOWN_COST),
    )


def validate_budget_config(config: Any) -> list[str]:
    """Return validation errors (empty means valid); 不回显具体值/凭据。"""
    errors: list[str] = []
    if isinstance(config, dict):
        tenants = config.get("tenants")
        if tenants is not None and not isinstance(tenants, dict):
            errors.append("budget 'tenants' must be a mapping")
        elif isinstance(tenants, dict):
            for tname, tcfg in tenants.items():
                if not isinstance(tname, str) or not tname:
                    errors.append("invalid tenant key in budget config")
                    continue
                if not isinstance(tcfg, dict):
                    errors.append("tenant budget config must be a mapping")
                    continue
                errors.extend(validate_budget_config(tcfg))
                profiles = tcfg.get("profiles")
                if profiles is None:
                    continue
                if not isinstance(profiles, dict):
                    errors.append("budget 'profiles' must be a mapping")
                    continue
                for pname, pcfg in profiles.items():
                    if not isinstance(pname, str) or not pname:
                        errors.append("invalid profile key in budget config")
                        continue
                    if not isinstance(pcfg, dict):
                        errors.append("profile budget config must be a mapping")
                        continue
                    errors.extend(validate_budget_config(pcfg))
                    sessions = pcfg.get("sessions")
                    if sessions is None:
                        continue
                    if not isinstance(sessions, dict):
                        errors.append("budget 'sessions' must be a mapping")
                        continue
                    for sname, scfg in sessions.items():
                        if not isinstance(sname, str) or not sname or not isinstance(scfg, dict):
                            errors.append("invalid session budget config")
                            continue
                        errors.extend(validate_budget_config(scfg))
    try:
        resolve_budget_limits(config)
    except BudgetConfigError as exc:
        msg = str(exc)
        if msg not in errors:
            errors.append(msg)
    return errors


@dataclass(frozen=True)
class BudgetConfig:
    """Immutable budget constants for the 3-layer tool result persistence system.

    Layer 2 (per-result): resolve_threshold(tool_name) -> threshold in chars.
    Layer 3 (per-turn):   turn_budget -> aggregate char budget across all tool
                          results in a single assistant turn.
    Preview:              preview_size -> inline snippet size after persistence.
    """

    default_result_size: int = DEFAULT_RESULT_SIZE_CHARS
    turn_budget: int = DEFAULT_TURN_BUDGET_CHARS
    preview_size: int = DEFAULT_PREVIEW_SIZE_CHARS
    tool_overrides: Dict[str, int] = field(default_factory=dict)
    # Stage B TK-02 cost budgets (per tenant/profile/session via BudgetLedger).
    session_budget: float = DEFAULT_SESSION_BUDGET
    chat_budget: float = DEFAULT_CHAT_BUDGET
    mcp_cost_cap: float = DEFAULT_MCP_COST_CAP
    unknown_cost: float = DEFAULT_UNKNOWN_COST

    def resolve_threshold(self, tool_name: str) -> int | float:
        """Resolve the persistence threshold for a tool.

        Priority (T-C5): pinned -> tool_overrides -> mcp_ prefix (50K) ->
        registry per-tool -> default. The mcp_ layer sits between explicit
        overrides and the registry so a verbose MCP tool is tightly gated by
        default while still letting a user pin/override it explicitly.
        """
        if tool_name in PINNED_THRESHOLDS:
            return PINNED_THRESHOLDS[tool_name]
        if tool_name in self.tool_overrides:
            return self.tool_overrides[tool_name]
        if (tool_name or "").startswith("mcp_"):
            return MCP_RESULT_SIZE_CHARS
        from tools.registry import registry
        return registry.get_max_result_size(tool_name, default=self.default_result_size)


# Default config -- matches current hardcoded behavior exactly.
DEFAULT_BUDGET = BudgetConfig()


class BudgetLedger:
    """按 ``(tenant, profile, session)``/chat 隔离的成本预算账本（线程安全）。

    职责：
    - 读取/解析 scope 预算（支持按 tenant/profile/session 覆盖）；
    - ``charge`` 前先检查 session/chat/mcp 上限，超限统一抛出
      :class:`BudgetExceededError`（``budget_exceeded``）提前拒绝；
    - 未知/非法成本按 ``unknown_cost`` 保守上限计入并标记
      ``cost_attribution="unknown_cost"``；
    - 绑定 tenant 时拒绝跨租户读写（不可见/拒绝）。
    """

    def __init__(
        self,
        config: Any = None,
        *,
        tenant_id: Optional[str] = None,
        profile: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> None:
        self._config = config
        self._bound_tenant = tenant_id
        self._default_profile = profile
        self._default_session = session_id
        self._lock = threading.RLock()
        self._session_usage: Dict[Tuple[str, str, str], Dict[str, float]] = {}
        self._chat_usage: Dict[Tuple[str, str, str], float] = {}

    # ── scope / limits ────────────────────────────────────────────────
    def _check_tenant(self, tenant_id: Optional[str]) -> None:
        if self._bound_tenant and tenant_id != self._bound_tenant:
            raise BudgetAccessError("cross-tenant budget access denied")

    def _fill_scope(self, scope: BudgetScope) -> BudgetScope:
        filled = BudgetScope(
            tenant_id=scope.tenant_id or self._bound_tenant or "",
            profile=scope.profile or self._default_profile or "",
            session_id=scope.session_id or self._default_session or "",
            chat_id=scope.chat_id or "",
        )
        if not (filled.tenant_id or filled.profile or filled.session_id):
            raise BudgetAccessError("missing budget scope identity")
        return filled

    def limits_for(
        self,
        tenant_id: Optional[str] = None,
        profile: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> BudgetLimits:
        self._check_tenant(tenant_id if tenant_id is not None else self._bound_tenant)
        return resolve_budget_limits(
            self._config,
            tenant_id=tenant_id if tenant_id is not None else self._bound_tenant,
            profile=profile,
            session_id=session_id,
        )

    def configure(
        self,
        config: Any = None,
        *,
        tenant_id: Optional[str] = None,
        profile: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> None:
        with self._lock:
            self._config = config
            if tenant_id is not None:
                self._bound_tenant = tenant_id
            if profile is not None:
                self._default_profile = profile
            if session_id is not None:
                self._default_session = session_id

    def reset(self) -> None:
        with self._lock:
            self._session_usage.clear()
            self._chat_usage.clear()

    # ── charging ──────────────────────────────────────────────────────
    def _resolve_cost(
        self,
        cost: Any,
        limits: BudgetLimits,
    ) -> Tuple[float, bool]:
        """Return (amount, is_unknown_cost). 非法/未知成本按保守上限计入。"""
        if cost is None or isinstance(cost, bool) or not isinstance(cost, (int, float)):
            return limits.unknown_cost, True
        amount = float(cost)
        if not math.isfinite(amount) or amount < 0:
            return limits.unknown_cost, True
        return amount, False

    def _ensure_within_locked(
        self,
        scope: BudgetScope,
        amount: float,
        limits: BudgetLimits,
        *,
        mcp: bool,
    ) -> Tuple[float, float, float]:
        usage = self._session_usage.get(scope.session_key(), {})
        session_used = float(usage.get("total", 0.0))
        mcp_used = float(usage.get("mcp", 0.0))
        chat_used = float(self._chat_usage.get(scope.chat_key(), 0.0))
        token = scope.budget_token()
        if session_used + amount > limits.session_budget:
            raise BudgetExceededError(
                f"session budget exceeded ({token}): "
                f"used={session_used:.6g} cost={amount:.6g} limit={limits.session_budget:.6g}",
                dimension="session",
                scope=scope,
                budget_token=token,
                limit=limits.session_budget,
                used=session_used,
                cost=amount,
            )
        if chat_used + amount > limits.chat_budget:
            raise BudgetExceededError(
                f"chat budget exceeded ({token}): "
                f"used={chat_used:.6g} cost={amount:.6g} limit={limits.chat_budget:.6g}",
                dimension="chat",
                scope=scope,
                budget_token=token,
                limit=limits.chat_budget,
                used=chat_used,
                cost=amount,
            )
        if mcp and mcp_used + amount > limits.mcp_cost_cap:
            raise BudgetExceededError(
                f"mcp cost cap exceeded ({token}): "
                f"used={mcp_used:.6g} cost={amount:.6g} limit={limits.mcp_cost_cap:.6g}",
                dimension="mcp_cost_cap",
                scope=scope,
                budget_token=token,
                limit=limits.mcp_cost_cap,
                used=mcp_used,
                cost=amount,
            )
        return session_used, mcp_used, chat_used

    def ensure_within(
        self,
        scope: BudgetScope,
        cost: Any = None,
        *,
        mcp: bool = False,
    ) -> Tuple[float, bool]:
        """Pre-check without mutating usage; raises BudgetExceededError."""
        scope = self._fill_scope(scope)
        self._check_tenant(scope.tenant_id)
        limits = self.limits_for(scope.tenant_id, scope.profile, scope.session_id)
        amount, unknown = self._resolve_cost(cost, limits)
        with self._lock:
            self._ensure_within_locked(scope, amount, limits, mcp=mcp)
        return amount, unknown

    def charge(
        self,
        scope: BudgetScope,
        cost: Any = None,
        *,
        mcp: bool = False,
        tool: Optional[str] = None,
        unit: str = "cost",
    ) -> dict:
        """Atomically validate limits and charge the scope.

        Raises :class:`BudgetExceededError` before mutating usage when any
        dimension would exceed its limit; concurrent charges are serialized.
        """
        scope = self._fill_scope(scope)
        self._check_tenant(scope.tenant_id)
        limits = self.limits_for(scope.tenant_id, scope.profile, scope.session_id)
        amount, unknown = self._resolve_cost(cost, limits)
        with self._lock:
            self._ensure_within_locked(scope, amount, limits, mcp=mcp)
            usage = self._session_usage.setdefault(
                scope.session_key(), {"total": 0.0, "mcp": 0.0}
            )
            usage["total"] = float(usage.get("total", 0.0)) + amount
            if mcp:
                usage["mcp"] = float(usage.get("mcp", 0.0)) + amount
            chat_key = scope.chat_key()
            self._chat_usage[chat_key] = float(self._chat_usage.get(chat_key, 0.0)) + amount
            session_used = usage["total"]
            mcp_used = usage["mcp"]
            chat_used = self._chat_usage[chat_key]
        attribution = "unknown_cost" if unknown else "known"
        return {
            "schema_version": "1",
            "tool": tool or "",
            "scope": scope.to_dict(),
            "budget_token": scope.budget_token(),
            "cost": {
                "amount": round(amount, 6),
                "unit": unit,
                "attribution": attribution,
                "unknown_cost": unknown,
                "mcp_cost": round(amount if mcp else 0.0, 6),
            },
            "cost_attribution": attribution,
            "unknown_cost": unknown,
            "mcp_cost": round(amount if mcp else 0.0, 6),
            "session_used": round(session_used, 6),
            "chat_used": round(chat_used, 6),
            "mcp_used": round(mcp_used, 6),
            "limits": limits.to_dict(),
            "budget_exceeded": False,
        }

    def check(
        self,
        scope: BudgetScope,
        cost: Any = None,
        *,
        mcp: bool = False,
    ) -> bool:
        """Return True when the charge fits; False when it would exceed."""
        try:
            self.ensure_within(scope, cost, mcp=mcp)
            return True
        except BudgetExceededError:
            return False

    def get_usage(
        self,
        tenant_id: Optional[str] = None,
        profile: Optional[str] = None,
        session_id: Optional[str] = None,
        *,
        chat_id: Optional[str] = None,
    ) -> dict:
        """Scoped usage read; cross-tenant reads are denied."""
        tenant = tenant_id if tenant_id is not None else (self._bound_tenant or "")
        profile = profile if profile is not None else (self._default_profile or "")
        session = session_id if session_id is not None else (self._default_session or "")
        self._check_tenant(tenant)
        if not (tenant or profile or session):
            raise BudgetAccessError("missing budget scope identity")
        scope = BudgetScope(
            tenant_id=tenant, profile=profile, session_id=session, chat_id=chat_id or ""
        )
        limits = self.limits_for(tenant, profile, session)
        with self._lock:
            usage = self._session_usage.get(scope.session_key(), {})
            session_used = float(usage.get("total", 0.0))
            mcp_used = float(usage.get("mcp", 0.0))
            chat_used = float(self._chat_usage.get(scope.chat_key(), 0.0))
        return {
            "scope": scope.to_dict(),
            "budget_token": scope.budget_token(),
            "session_used": round(session_used, 6),
            "chat_used": round(chat_used, 6),
            "mcp_used": round(mcp_used, 6),
            "limits": limits.to_dict(),
        }
