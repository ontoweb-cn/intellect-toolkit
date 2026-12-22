"""Stage B (TK-02/TK-04/TK-05/TK-07) focused behavior tests."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


# ── helpers ─────────────────────────────────────────────────────────────────

class _FakeEnv:
    def __init__(self, ok: bool = True):
        self.ok = ok
        self.writes: list[tuple[str, str]] = []

    def get_temp_dir(self) -> str:
        return "/tmp/e2e-stage-b-results"

    def execute(self, cmd, timeout=30, stdin_data=""):
        self.writes.append((cmd, stdin_data))
        return {"returncode": 0 if self.ok else 1}


def _cleanup_registry(names):
    from tools.registry import registry

    for name in names:
        registry.deregister(name)


def _make_plugin_dir(
    root: Path,
    dirname: str,
    *,
    manifest_extra: dict | None = None,
    code: str = "def register(ctx):\n    pass\n",
) -> Path:
    pdir = root / dirname
    pdir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": 2,
        "name": dirname,
        "version": "1.0.0",
        "kind": "backend",
        "tier": "community",
        "capabilities": ["tools"],
        "provides_tools": ["e2e_tool"],
    }
    if manifest_extra:
        manifest.update(manifest_extra)
    # 确保依赖 capability 声明一致（validator 会在缺少时拒绝）。
    caps = list(manifest.get("capabilities") or [])
    if manifest.get("provides_tools") and "tools" not in caps:
        caps.append("tools")
    for key, cap in (
        ("provides_hooks", "hooks"),
        ("provides_commands", "commands"),
        ("provides_web_providers", "web_provider"),
        ("provides_browser_providers", "browser_provider"),
    ):
        if manifest.get(key) and cap not in caps:
            caps.append(cap)
    manifest["capabilities"] = caps
    (pdir / "plugin.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    (pdir / "__init__.py").write_text(code, encoding="utf-8")
    return pdir


# ── TK-02: budget config / result metadata / MCP cost attribution ───────────

def test_budget_config_defaults_and_existing_threshold_behavior():
    from tools.budget_config import (
        DEFAULT_CHAT_BUDGET,
        DEFAULT_MCP_COST_CAP,
        DEFAULT_SESSION_BUDGET,
        DEFAULT_UNKNOWN_COST,
        MCP_RESULT_SIZE_CHARS,
        BudgetConfig,
        BudgetLimits,
        resolve_budget_limits,
    )

    cfg = BudgetConfig()
    assert cfg.resolve_threshold("read_file") == float("inf")
    assert cfg.resolve_threshold("mcp_server_tool") == MCP_RESULT_SIZE_CHARS
    assert cfg.turn_budget == 200_000
    assert cfg.session_budget == DEFAULT_SESSION_BUDGET
    assert cfg.chat_budget == DEFAULT_CHAT_BUDGET
    assert cfg.mcp_cost_cap == DEFAULT_MCP_COST_CAP
    assert cfg.unknown_cost == DEFAULT_UNKNOWN_COST
    limits = resolve_budget_limits(cfg)
    assert isinstance(limits, BudgetLimits)
    assert limits.session_budget == DEFAULT_SESSION_BUDGET


def test_budget_limits_resolution_scope_override_and_invalid_rejected():
    from tools.budget_config import (
        BudgetConfigError,
        resolve_budget_limits,
        validate_budget_config,
    )

    cfg = {
        "session_budget": 10.0,
        "chat_budget": 5.0,
        "mcp_cost_cap": 4.0,
        "unknown_cost": 0.5,
        "tenants": {
            "tA": {
                "session_budget": 7.0,
                "profiles": {
                    "p1": {
                        "chat_budget": 2.0,
                        "sessions": {
                            "s1": {"session_budget": 1.5, "mcp_cost_cap": 0.75},
                        },
                    }
                },
            }
        },
    }
    assert validate_budget_config(cfg) == []
    default_limits = resolve_budget_limits(cfg)
    assert default_limits.session_budget == 10.0
    assert default_limits.chat_budget == 5.0
    assert default_limits.mcp_cost_cap == 4.0
    t1 = resolve_budget_limits(cfg, tenant_id="tA", profile="p1", session_id="s1")
    assert t1.session_budget == 1.5
    assert t1.chat_budget == 2.0
    assert t1.mcp_cost_cap == 0.75
    assert t1.unknown_cost == 0.5
    # 跨租户解析互不串配置。
    t_other = resolve_budget_limits(cfg, tenant_id="tB", profile="p1", session_id="s1")
    assert t_other.session_budget == 10.0

    for bad in (
        {"session_budget": -1},
        {"chat_budget": "many"},
        {"mcp_cost_cap": float("nan")},
        {"session_budget": True},
    ):
        errors = validate_budget_config(bad)
        assert errors, bad
        with pytest.raises(BudgetConfigError):
            resolve_budget_limits(bad)
    # 错误信息不回显配置值。
    assert "many" not in " ".join(validate_budget_config({"chat_budget": "SECRET_VALUE"}))


def test_budget_ledger_session_unknown_cost_and_early_rejection():
    from tools.budget_config import (
        BudgetExceededError,
        BudgetLedger,
        BudgetScope,
    )

    ledger = BudgetLedger(
        {"session_budget": 2.0, "chat_budget": 10.0, "mcp_cost_cap": 10.0, "unknown_cost": 0.75}
    )
    scope = BudgetScope(tenant_id="t1", profile="p1", session_id="s1")
    first = ledger.charge(scope, 1.0, mcp=True, tool="echo")
    assert first["cost"]["amount"] == 1.0
    assert first["cost_attribution"] == "known"
    assert first["unknown_cost"] is False
    assert first["budget_token"].startswith("bt_v1_")
    # 未知成本按保守上限 0.75 计入并标记 unknown_cost。
    second = ledger.charge(scope, None, mcp=True, tool="echo")
    assert second["unknown_cost"] is True
    assert second["cost_attribution"] == "unknown_cost"
    assert second["cost"]["amount"] == 0.75
    assert second["session_used"] == 1.75
    # 剩余 0.25，再扣 0.3 必须提前拒绝且不改变 usage。
    assert ledger.check(scope, 0.2) is True
    assert ledger.check(scope, 0.3) is False
    with pytest.raises(BudgetExceededError) as exc:
        ledger.charge(scope, 0.3)
    assert exc.value.code == "budget_exceeded"
    assert exc.value.dimension == "session"
    usage = ledger.get_usage("t1", "p1", "s1")
    assert usage["session_used"] == 1.75


def test_budget_ledger_chat_mcp_cap_and_tenant_isolation():
    from tools.budget_config import (
        BudgetAccessError,
        BudgetExceededError,
        BudgetLedger,
        BudgetScope,
        is_valid_budget_token,
        make_budget_token,
    )

    scope_a = BudgetScope(tenant_id="tA", profile="p1", session_id="s1")
    scope_b = BudgetScope(tenant_id="tB", profile="p1", session_id="s1")
    scope_s2 = BudgetScope(tenant_id="tA", profile="p1", session_id="s2")
    ledger = BudgetLedger(
        {
            "tenants": {
                "tA": {"session_budget": 10.0, "chat_budget": 0.8, "mcp_cost_cap": 0.9},
                "tB": {"session_budget": 10.0, "chat_budget": 10.0, "mcp_cost_cap": 10.0},
            }
        }
    )
    ledger.charge(scope_a, 0.5)
    # chat 维度超限。
    with pytest.raises(BudgetExceededError) as exc:
        ledger.charge(scope_a, 0.4)
    assert exc.value.dimension == "chat"
    # MCP 成本上限维度（独立于 chat budget）。
    ledger2 = BudgetLedger(
        {"session_budget": 20.0, "chat_budget": 20.0, "mcp_cost_cap": 1.0}
    )
    ledger2.charge(scope_a, 0.6, mcp=True)
    with pytest.raises(BudgetExceededError) as exc2:
        ledger2.charge(scope_a, 0.6, mcp=True)
    assert exc2.value.dimension == "mcp_cost_cap"
    # 非 MCP 调用不受 mcp_cost_cap 约束。
    assert ledger2.check(scope_a, 10.0, mcp=False) is True
    # 会话/租户隔离：tB/s2 看不到 tA/s1 的用量。
    assert ledger.get_usage("tB", "p1", "s1")["session_used"] == 0.0
    assert ledger.get_usage("tA", "p1", "s2")["session_used"] == 0.0
    ledger.charge(scope_b, 1.0)
    assert ledger.get_usage("tA", "p1", "s1")["session_used"] == 0.5
    assert ledger.get_usage("tB", "p1", "s1")["session_used"] == 1.0
    assert ledger.get_usage("tA", "p1", "s2")["session_used"] == 0.0
    # 绑定租户的账本拒绝跨租户读写。
    bound = BudgetLedger({"session_budget": 5.0}, tenant_id="tA")
    bound.charge(scope_a, 1.0)
    with pytest.raises(BudgetAccessError):
        bound.charge(scope_b, 1.0)
    with pytest.raises(BudgetAccessError):
        bound.get_usage("tB", "p1", "s1")
    # 预算令牌不含原始 tenant/profile/session 文本，不可伪造。
    token = make_budget_token("tA", "p1", "s1")
    assert is_valid_budget_token(token)
    assert "tA" not in token and "p1" not in token and "s1" not in token
    assert not is_valid_budget_token("bt_v1_forged")
    _ = scope_s2


def test_result_storage_metadata_passthrough_and_no_sensitive_text():
    from tools.budget_config import make_budget_token
    from tools.tool_result_storage import (
        build_result_metadata,
        maybe_persist_tool_result,
        maybe_persist_tool_result_with_metadata,
        sanitize_result_metadata,
    )

    env = _FakeEnv()
    token = make_budget_token("t1", "p1", "s1")
    content = ("PROMPT_SECRET_RAW b64 " + "A" * 600)
    out, meta = maybe_persist_tool_result_with_metadata(
        content,
        "mcp_demo_tool",
        "call-1",
        env=env,
        threshold=100,
        budget_metadata={
            "budget_token": token,
            "cost": {
                "amount": 0.5,
                "unit": "mcp_cost",
                "attribution": "known",
                "unknown_cost": False,
                "mcp_cost": 0.5,
            },
            "cost_attribution": "known",
            "unknown_cost": False,
            "mcp_cost": 0.5,
        },
    )
    assert "<persisted-output>" in out
    assert meta["truncated"] is True
    assert meta["persisted"] is True
    assert meta["budget_token"] == token
    assert meta["cost"]["amount"] == 0.5
    assert meta["cost_attribution"] == "known"
    assert meta["mcp_cost"] == 0.5
    assert meta["original_chars"] == len(content)
    assert meta["returned_chars"] == len(out)
    assert "PROMPT_SECRET_RAW" not in json.dumps(meta)
    # 旧 API 维持一致行为。
    plain = maybe_persist_tool_result(content, "mcp_demo_tool", "call-2", env=env, threshold=100)
    assert "<persisted-output>" in plain
    # 小结果不截断。
    small_out, small_meta = maybe_persist_tool_result_with_metadata(
        "ok", "read_file", "call-3", env=env, threshold=100
    )
    assert small_out == "ok"
    assert small_meta["truncated"] is False and small_meta["persisted"] is False

    # Sanitizer 丢弃 prompt/凭据/非法令牌/未知键与超长文本。
    dirty = {
        "tool": "mcp_demo_tool",
        "truncated": True,
        "prompt": "SECRET_PROMPT",
        "api_key": "sk-1234567890abcdef",
        "budget_token": "forged-token",
        "result_id": "x" * 500,
        "cost": {"amount": 1.0, "attribution": "known", "secret": "nope"},
        "unknown_key": "whatever",
    }
    clean = sanitize_result_metadata(dirty)
    assert "prompt" not in clean and "api_key" not in clean and "unknown_key" not in clean
    assert "budget_token" not in clean and "result_id" not in clean
    assert clean["cost"] == {"amount": 1.0, "attribution": "known"}
    assert build_result_metadata("t", "id", persisted=True)["persisted"] is True


def test_result_storage_budget_exceeded_helper():
    from tools.budget_config import BudgetExceededError, BudgetScope
    from tools.tool_result_storage import (
        budget_exceeded,
        budget_exceeded_from_error,
        budget_exceeded_payload,
    )

    scope = BudgetScope(tenant_id="t1", profile="p1", session_id="s1")
    exc = BudgetExceededError(
        "limit hit sk-secret1234567890",
        dimension="mcp_cost_cap",
        scope=scope,
        limit=1.0,
        used=0.8,
        cost=0.4,
    )
    payload = budget_exceeded_payload(
        "mcp_demo_tool",
        dimension="mcp_cost_cap",
        budget_token=scope.budget_token(),
        limit=1.0,
        used=0.8,
        cost=0.4,
    )
    assert payload["error"] == "budget_exceeded"
    assert payload["code"] == "budget_exceeded"
    assert payload["budget_token"].startswith("bt_v1_")
    assert payload["limit"] == 1.0 and payload["used"] == 0.8 and payload["cost"] == 0.4
    parsed = json.loads(budget_exceeded("x", dimension="chat", message="secret=abc"))
    assert parsed["code"] == "budget_exceeded"
    assert "message" not in parsed
    parsed2 = json.loads(budget_exceeded_from_error("mcp_demo_tool", exc))
    assert parsed2["dimension"] == "mcp_cost_cap"
    assert parsed2["budget_token"] == scope.budget_token()
    assert "sk-secret" not in json.dumps(parsed2)


def test_mcp_cost_attribution_unknown_cost_and_model_args_cannot_override():
    from tools.budget_config import BudgetLedger, BudgetScope
    from tools.mcp_tool import (
        _mcp_result_metadata,
        attribute_mcp_cost,
        check_mcp_cost_budget,
    )
    from tools.registry import ToolCallContext

    ledger = BudgetLedger(
        {"session_budget": 10.0, "chat_budget": 10.0, "mcp_cost_cap": 1.5, "unknown_cost": 1.0}
    )
    ctx = ToolCallContext(tenant_id="t1", profile="p1", session_id="s1", run_id="run-1")
    allowed, first = check_mcp_cost_budget(
        "demo", "search", ctx, cost=None, ledger=ledger
    )
    assert allowed is True
    assert first["unknown_cost"] is True
    assert first["cost_attribution"] == "unknown_cost"
    assert first["mcp_cost"] == 1.0
    assert first["budget_token"] == BudgetScope("t1", "p1", "s1").budget_token()
    allowed2, second = check_mcp_cost_budget(
        "demo", "search", ctx, cost=0.4, ledger=ledger
    )
    assert allowed2 is True and second["cost"]["attribution"] == "known"
    assert second["mcp_used"] == 1.4
    allowed3, rejected = check_mcp_cost_budget(
        "demo", "search", ctx, cost=0.2, ledger=ledger
    )
    assert allowed3 is False
    assert rejected["error"] == "budget_exceeded"
    assert rejected["code"] == "budget_exceeded"
    assert ledger.get_usage("t1", "p1", "s1")["mcp_used"] == 1.4
    # 直接 attribution 也在超限时返回 budget_exceeded。
    payload = attribute_mcp_cost("demo", "search", ctx, cost=0.2, ledger=ledger)
    assert payload["budget_exceeded"] is True and payload["code"] == "budget_exceeded"
    # 其他租户/session 不共享用量。
    other = ToolCallContext(tenant_id="t2", profile="p1", session_id="s1")
    allowed_other, _ = check_mcp_cost_budget("demo", "search", other, cost=1.0, ledger=ledger)
    assert allowed_other is True

    # metadata 只使用宿主 scope 令牌；模型参数里注入的 budget_token 不生效。
    injected = {"budget_token": "bt_v1_forged", "tenant_id": "t2", "prompt": "SECRET"}
    meta = _mcp_result_metadata("demo", "search", second, tool_call_id="model-arg")
    assert meta["budget_token"] == second["budget_token"]
    assert meta["result_metadata"]["budget_token"] == second["budget_token"]
    assert meta["budget_token"] != injected["budget_token"]
    assert "SECRET" not in json.dumps(meta)
    assert "forged" not in json.dumps(meta)


# ── TK-04 / TK-05: plugin lifecycle, config, capability guards, subprocess ──

def _registry_has(name: str) -> bool:
    from tools.registry import registry

    return registry.get_entry(name) is not None


def test_plugin_preflight_valid_invalid_config_and_no_partial_registration(tmp_path: Path):
    from intellect_toolkit.plugin_host import MinimalPluginHost, preflight_plugin

    root = tmp_path / "plugins"
    root.mkdir()
    pdir = _make_plugin_dir(
        root,
        "e2e-plugin",
        manifest_extra={
            "capabilities": ["tools", "config"],
            "config_schema": {
                "type": "object",
                "required": ["api_key"],
                "properties": {
                    "api_key": {"type": "string", "minLength": 4},
                    "mode": {"type": "string", "enum": ["safe", "fast"], "default": "safe"},
                },
                "additionalProperties": False,
            },
        },
        code="def register(ctx):\n    import tools.registry\n    raise AssertionError('preflight must not import/register')\n",
    )
    ok = preflight_plugin(pdir, root=root, config={"api_key": "abcd"})
    assert ok["ok"] is True
    assert ok["config"]["mode"] == "safe"
    assert ok["manifest"].name == "e2e-plugin"

    missing = preflight_plugin(pdir, root=root, config={"mode": "safe"})
    assert missing["ok"] is False
    assert any("api_key" in e for e in missing["errors"])
    bad_secret = preflight_plugin(pdir, root=root, config={"api_key": "SECRET_VALUE", "mode": "bogus"})
    assert bad_secret["ok"] is False
    assert "SECRET_VALUE" not in " ".join(bad_secret["errors"])

    # manifest 校验失败（版本非法）且无注册/无残留。
    bad_dir = _make_plugin_dir(
        root, "e2e-bad", manifest_extra={"version": "not-semver"}
    )
    failed = preflight_plugin(bad_dir, root=root, config={})
    assert failed["ok"] is False
    assert any("version" in e for e in failed["errors"])
    assert not _registry_has("e2e_tool")
    host = MinimalPluginHost()
    assert host.plugins == {}
    _ = pdir.name


def test_plugin_load_config_extensions_and_legacy_compat(tmp_path: Path, monkeypatch):
    from intellect_toolkit.host_api import HostCapabilityUnavailable
    from intellect_toolkit.plugin_host import (
        HOST_CAPABILITIES,
        MinimalPluginHost,
        PluginContext,
        PluginManifest,
    )

    monkeypatch.setenv("INTELLECT_HOME", str(tmp_path / "home"))
    host = MinimalPluginHost()
    lifecycle_calls = []
    # 直接构造 PluginContext 验证扩展能力（合法 capability）。
    manifest = PluginManifest(
        name="e2e_ext",
        key="ext",
        path=str(tmp_path),
        capabilities=["tools", "config", "budget", "lifecycle", "host_config"],
        config_schema={
            "type": "object",
            "properties": {"greeting": {"type": "string", "default": "hi"}},
        },
    )
    ctx = PluginContext(manifest, host)
    assert "config" in HOST_CAPABILITIES
    cfg = ctx.register_config(defaults={"greeting": "hello"}, schema=manifest.config_schema)
    assert cfg["greeting"] == "hello"
    assert ctx.plugin_config["greeting"] == "hello"
    budget = ctx.register_budget(session_budget=3.0, mcp_cost_cap=1.0)
    assert budget["session_budget"] == 3.0
    ctx.register_lifecycle("reload", lambda **kw: lifecycle_calls.append(("reload", kw.get("generation"))))
    assert ctx.require_capability("config") == "config"
    assert ctx.capability_guard("budget") == "budget"
    # host_config 脱敏（不返回敏感键）。
    host_cfg = ctx.host_config
    assert isinstance(host_cfg, dict)
    assert ctx.get_host_config() == host_cfg
    # 缺声明/未知 capability fail-closed。
    plain = PluginContext(
        PluginManifest(name="e2e_plain", key="plain", path=str(tmp_path), capabilities=[]),
        host,
    )
    for call in (
        lambda: plain.require_capability("config"),
        lambda: plain.plugin_config,
        lambda: plain.host_config,
        lambda: plain.register_config({}, {}),
        lambda: plain.register_budget(),
        lambda: plain.register_lifecycle("reload", lambda: None),
        lambda: plain.require_capability("unknown_cap"),
    ):
        with pytest.raises(HostCapabilityUnavailable) as exc:
            call()
        assert exc.value.code == "HOST_CAPABILITY_UNAVAILABLE"

    # 旧插件兼容：无新 capabilities/无扩展调用仍可 register_tool。
    root = tmp_path / "plugins"
    root.mkdir()
    legacy_code = (
        "def register(ctx):\n"
        "    ctx.register_tool(\n"
        "        name='e2e_legacy_tool', toolset='e2e',\n"
        "        schema={'name': 'e2e_legacy_tool', 'description': 'legacy', 'parameters': {'type': 'object'}},\n"
        "        handler=lambda args, **kw: 'legacy-ok',\n"
        "    )\n"
    )
    pdir = _make_plugin_dir(root, "e2e-legacy", code=legacy_code)
    pf = host.preflight(pdir, root=root)
    assert pf["ok"], pf["errors"]
    loaded = host._load(pf["manifest"], root)
    try:
        assert loaded.enabled is True
        assert loaded.generation == 1
        assert "e2e_legacy_tool" in loaded.tools_registered
        from tools.registry import registry
        assert registry.dispatch("e2e_legacy_tool", {}) == "legacy-ok"
    finally:
        _cleanup_registry(["e2e_legacy_tool"])


def test_plugin_config_validation_and_save_no_secret_echo(tmp_path: Path):
    from intellect_toolkit.plugin_host import (
        load_plugin_config,
        save_plugin_config,
        validate_plugin_config,
    )

    schema = {
        "type": "object",
        "required": ["endpoint", "api_secret"],
        "properties": {
            "endpoint": {"type": "string", "pattern": "^https://"},
            "api_secret": {"type": "string", "minLength": 6},
            "retries": {"type": "integer", "minimum": 0, "maximum": 5, "default": 2},
            "mode": {"type": "string", "enum": ["a", "b"]},
        },
        "additionalProperties": False,
    }
    merged, errors = validate_plugin_config(schema, {"endpoint": "http://bad", "api_secret": "SECRET123"})
    assert errors
    assert any("endpoint" in e for e in errors)
    assert "SECRET123" not in " ".join(errors)
    _, extra_errors = validate_plugin_config(schema, {
        "endpoint": "https://ok", "api_secret": "SECRET123", "unknown": 1,
    })
    assert any("unknown" in e for e in extra_errors)
    ok_cfg, ok_errors = validate_plugin_config(schema, {"endpoint": "https://ok", "api_secret": "SECRET123"})
    assert ok_errors == [] and ok_cfg["retries"] == 2
    # discover_first disables dynamic message_handler (legacy one-shot discovery).
    from tools.mcp_tool import MCPServerTask

    srv = MCPServerTask("e2e-srv")
    srv._configure_discovery_policy({"discover_first": False})
    assert srv._discover_first is False
    assert srv._make_message_handler() is None
    srv._configure_discovery_policy({"discover_first": True})
    assert srv._discover_first is True

    home = tmp_path / "home"
    with pytest.raises(ValueError) as exc:
        save_plugin_config(
            "e2e-plugin",
            {"endpoint": "ftp://bad", "api_secret": "TOPSECRET999"},
            manifest_or_schema=schema,
            home=home,
        )
    assert "TOPSECRET999" not in str(exc.value)
    saved = save_plugin_config(
        "e2e-plugin",
        {"endpoint": "https://ok", "api_secret": "TOPSECRET999"},
        manifest_or_schema=schema,
        home=home,
    )
    assert saved["ok"] and saved["keys"] == ["api_secret", "endpoint", "retries"]
    assert "TOPSECRET999" not in json.dumps(saved)
    # Credentials are encrypted at rest (key file 0600); raw file must not hold plaintext.
    cfg_file = home / "plugin-config.json"
    assert "TOPSECRET999" not in cfg_file.read_text(encoding="utf-8")
    key_file = home / ".plugin-config.key"
    assert key_file.is_file()
    assert (key_file.stat().st_mode & 0o777) == 0o600
    loaded = load_plugin_config("e2e-plugin", home=home)
    assert loaded["endpoint"] == "https://ok" and loaded["retries"] == 2
    assert loaded["api_secret"] == "TOPSECRET999"
    # Tampered ciphertext fails closed (returns empty config, never plaintext).
    raw = json.loads(cfg_file.read_text(encoding="utf-8"))
    raw["e2e-plugin"]["api_secret"] = raw["e2e-plugin"]["api_secret"][:-4] + "AAAA"
    cfg_file.write_text(json.dumps(raw), encoding="utf-8")
    assert load_plugin_config("e2e-plugin", home=home) == {}


def test_plugin_reload_success_failure_rollback_update_and_events(tmp_path: Path):
    from intellect_toolkit.host_api import HostCapabilityUnavailable
    from intellect_toolkit.plugin_host import MinimalPluginHost, reload_diff

    root = tmp_path / "plugins"
    root.mkdir()
    code_v1 = (
        "def register(ctx):\n"
        "    ctx.register_tool(\n"
        "        name='e2e_reload_tool', toolset='e2e',\n"
        "        schema={'name': 'e2e_reload_tool', 'description': 'v1', 'parameters': {'type': 'object'}},\n"
        "        handler=lambda args, **kw: 'v1',\n"
        "    )\n"
        "    ctx.register_hook('pre_tool_call', lambda *a, **k: None)\n"
    )
    pdir = _make_plugin_dir(root, "e2e-reload", code=code_v1)
    host = MinimalPluginHost()
    loaded = host._load(host.preflight(pdir, root=root)["manifest"], root)
    assert loaded.enabled and host.plugin_generation("e2e-reload") == 1
    from tools.registry import registry

    try:
        assert registry.dispatch("e2e_reload_tool", {}) == "v1"

        # 重载成功：新 generation、工具缓存失效、事件 plugin.reloaded。
        code_v2 = code_v1.replace("'v1'", "'v2'").replace(
            "        handler=lambda args, **kw: 'v2',\n",
            "        handler=lambda args, **kw: 'v2',\n"
            "    )\n"
            "    ctx.register_tool(\n"
            "        name='e2e_reload_tool_extra', toolset='e2e',\n"
            "        schema={'name': 'e2e_reload_tool_extra', 'description': 'v2', 'parameters': {'type': 'object'}},\n"
            "        handler=lambda args, **kw: 'extra',\n",
        )
        (pdir / "__init__.py").write_text(code_v2, encoding="utf-8")
        res = host.reload_plugin("e2e-reload")
        assert res["ok"] is True, res
        assert res["generation"] == 2
        assert res["event"] == {"event": "plugin.reloaded", "generation": 2, "plugin": "e2e-reload"}
        assert registry.dispatch("e2e_reload_tool", {}) == "v2"
        assert "e2e_reload_tool_extra" in res["tools"]
        assert res["reload_diff"]["added"] == ["e2e_reload_tool_extra"]
        assert res["reload_diff"]["generation_after"] == 2

        # 重载失败（先注册部分工具再抛错）：保留旧 generation/旧工具，无部分注册/错误脱敏。
        code_fail = (
            "def register(ctx):\n"
            "    ctx.register_tool(\n"
            "        name='e2e_partial_tool', toolset='e2e',\n"
            "        schema={'name': 'e2e_partial_tool', 'description': 'partial', 'parameters': {'type': 'object'}},\n"
            "        handler=lambda args, **kw: 'partial',\n"
            "    )\n"
            f"    raise RuntimeError('boom at {pdir}' + ' sk-secret1234567890')\n"
        )
        (pdir / "__init__.py").write_text(code_fail, encoding="utf-8")
        failed = host.reload_plugin("e2e-reload")
        assert failed["ok"] is False
        assert failed["generation"] == 2
        assert host.plugin_generation("e2e-reload") == 2
        assert registry.dispatch("e2e_reload_tool", {}) == "v2"
        assert _registry_has("e2e_reload_tool_extra")
        assert not _registry_has("e2e_partial_tool")
        assert str(pdir) not in failed["error"]
        assert "sk-secret" not in failed["error"]

        # 预检失败（manifest 损坏）也不破坏旧 generation。
        (pdir / "plugin.yaml").write_text("name: bad name\nversion: nope\n", encoding="utf-8")
        pf_fail = host.reload_plugin("e2e-reload")
        assert pf_fail["ok"] is False and pf_fail["error"] == "preflight_failed"
        assert pf_fail["generation"] == 2
        assert registry.dispatch("e2e_reload_tool", {}) == "v2"

        # 恢复 manifest 以便 update 到 v3 目录、再回滚。
        (pdir / "plugin.yaml").write_text(
            yaml.safe_dump({
                "schema_version": 2, "name": "e2e-reload", "version": "1.0.0",
                "kind": "backend", "tier": "community",
                "capabilities": ["tools", "hooks"], "provides_tools": ["e2e_reload_tool"],
                "provides_hooks": ["pre_tool_call"],
            }, sort_keys=False),
            encoding="utf-8",
        )
        (pdir / "__init__.py").write_text(code_v2, encoding="utf-8")
        v3dir = _make_plugin_dir(
            root,
            "e2e-reload-v3",
            manifest_extra={
                "name": "e2e-reload", "version": "3.0.0",
                "capabilities": ["tools"], "provides_tools": ["e2e_reload_tool"],
            },
            code=code_v1.replace("'v1'", "'v3'"),
        )
        upd = host.update_plugin("e2e-reload", v3dir, root=root)
        assert upd["ok"] is True, upd
        assert registry.dispatch("e2e_reload_tool", {}) == "v3"
        gen_after_update = upd["generation"]
        rb = host.rollback_plugin("e2e-reload")
        assert rb["ok"] is True, rb
        assert registry.dispatch("e2e_reload_tool", {}) == "v2"
        assert rb["generation"] > gen_after_update
        assert "e2e_reload_tool_extra" in rb["tools"]
        assert _registry_has("e2e_reload_tool_extra")

        # 卸载：工具移除，产出 plugin.unloaded 事件。
        unloaded = host.unload_plugin("e2e-reload")
        assert unloaded["ok"] is True
        assert unloaded["event"]["event"] == "plugin.unloaded"
        assert not _registry_has("e2e_reload_tool")
        assert not _registry_has("e2e_reload_tool_extra")

        # 事件与 team 契约 plugin_reload_events.v1 结构对齐。
        exported = host.export_reload_events()
        assert exported["schema_version"] == "t10.v1"
        events = exported["events"]
        assert [e["event"] for e in events].count("plugin.reloaded") >= 2
        assert events[-1]["event"] == "plugin.unloaded"
        assert all(set(e.keys()) == {"event", "generation", "plugin"} for e in events)
        assert all(e["generation"] > 0 for e in events)
        contract = (
            Path(__file__).resolve().parents[1]
            / "tests/e2e-tests/fixtures/hermes-toolkit-contracts/plugin_reload_events.v1.json"
        )
        assert contract.is_file(), f"missing frozen contract mirror: {contract}"
        c = json.loads(contract.read_text(encoding="utf-8"))
        assert c["schema_version"] == exported["schema_version"]
        assert set(c["events"][0].keys()) == set(events[0].keys())
        diff = reload_diff(["a", "b"], ["b", "c"])
        assert diff == {
            "added": ["c"], "removed": ["a"], "unchanged": ["b"],
            "generation_before": None, "generation_after": None,
        }
        _ = HostCapabilityUnavailable
    finally:
        _cleanup_registry([
            "e2e_reload_tool", "e2e_reload_tool_extra", "e2e_partial_tool",
        ])


def test_subprocess_plugin_initialize_call_cancel_timeout_crash_and_whitelist(tmp_path: Path):
    from intellect_toolkit.subprocess_host import (
        CapabilityDeniedError,
        SubprocessCancelledError,
        SubprocessCrashedError,
        SubprocessPluginHost,
        SubprocessProtocolError,
        SubprocessTimeoutError,
    )

    pdir = tmp_path / "sub_plugin"
    pdir.mkdir()
    (pdir / "__init__.py").write_text(
        "import time\n"
        "CALLS = []\n"
        "def initialize(params):\n"
        "    return {'supports_progress': True, 'echo': 'ok'}\n"
        "def register():\n"
        "    return [{'type': 'tool', 'name': 'echo', 'toolset': 'sub', 'schema': {'type': 'object'}}]\n"
        "def invoke_tool(name, args, context, cancel_event=None, progress_callback=None):\n"
        "    if name == 'echo':\n"
        "        if progress_callback:\n"
        "            progress_callback(1, 2)\n"
        "        return f\"echo:{args.get('text')}:{context.get('tenant_id')}\"\n"
        "    if name == 'wait_cancel':\n"
        "        if cancel_event is not None:\n"
        "            cancel_event.wait(5)\n"
        "        return 'finished'\n"
        "    if name == 'sleep':\n"
        "        time.sleep(5)\n"
        "        return 'woke'\n"
        "    if name == 'crash':\n"
        "        import os\n"
        "        os._exit(7)\n"
        "    return 'unknown'\n"
        "def invoke_hook(hook, payload, cancel_event=None):\n"
        "    return {'hook': hook, 'ok': True}\n"
        "def invoke_command(name, raw_args, cancel_event=None):\n"
        "    return f'cmd:{name}:{raw_args}'\n",
        encoding="utf-8",
    )

    host = SubprocessPluginHost(pdir, timeout=4.0)
    try:
        host.start()
        init = host.initialize()
        assert init["protocol_version"] == "1.0"
        assert host.capabilities["supports_progress"] is True
        regs = host.register()
        assert regs[0]["type"] == "tool" and regs[0]["name"] == "echo"
        assert host.generation == 1
        assert host.invoke_tool("echo", {"text": "hi"}, {"tenant_id": "t1", "evil": "x"}, progress_token="pt-sub") == "echo:hi:t1"
        assert host.invoke_hook("pre_tool_call", {"a": 1}) == {"hook": "pre_tool_call", "ok": True}
        assert host.invoke_command("run", "abc") == "cmd:run:abc"
        assert host.ping()["ok"] is True
        assert any(n["method"] == "notifications/progress" for n in host._notifications)

        # 越权方法在发送前被 allowed_methods 白名单拒绝。
        restricted = SubprocessPluginHost(pdir, allowed_methods={"ping"}, timeout=1.0)
        restricted.start()
        try:
            with pytest.raises(CapabilityDeniedError):
                restricted.request("invoke_tool", {})
            # 反向请求 capability RPC：host.evil 被 method_whitelist 拒绝。
            captured: list[dict] = []
            restricted._write_message = lambda msg: captured.append(msg)  # type: ignore[method-assign]
            restricted._handle_reverse_request({"jsonrpc": "2.0", "id": 9, "method": "host.evil", "params": {}})
            assert captured[-1]["error"]["code"] == -32601
            assert restricted._capability_denials
            restricted._handle_reverse_request({"jsonrpc": "2.0", "id": 10, "method": "host.ping", "params": {}})
            assert captured[-1]["result"]["ok"] is True
        finally:
            restricted.stop(force=True)

        # 取消：协作式等待 cancel_event，经 notifications/cancelled 取消并清理 pending。
        errors: list[BaseException] = []

        def _run_wait():
            try:
                host.invoke_tool("wait_cancel", {}, timeout=5.0)
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        t = threading.Thread(target=_run_wait)
        t.start()
        deadline = time.monotonic() + 2.0
        req_ids = []
        while time.monotonic() < deadline:
            with host._pending_lock:
                req_ids = list(host._pending.keys())
            if req_ids:
                break
            time.sleep(0.01)
        assert req_ids, "request id should be registered"
        host.cancel(req_ids[-1], reason="test cancel")
        t.join(timeout=3.0)
        assert errors and isinstance(errors[0], SubprocessCancelledError)
        assert not host._pending

        # 崩溃：子进程 os._exit -> CrashedError + 清理死进程状态。
        with pytest.raises(SubprocessCrashedError):
            host.invoke_tool("crash", {}, timeout=3.0)
        assert host.is_alive() is False
        with pytest.raises(SubprocessCrashedError):
            host.invoke_tool("echo", {}, timeout=1.0)
        assert not host._pending
    finally:
        host.stop(force=True)

    # 超时：清理子进程（进程终止）并抛 SubprocessTimeoutError。
    host2 = SubprocessPluginHost(pdir, timeout=0.4)
    try:
        host2.start()
        host2.initialize()
        with pytest.raises(SubprocessTimeoutError):
            host2.invoke_tool("sleep", {}, timeout=0.25)
        assert host2.is_alive() is False
        assert host2._proc is not None and host2._proc.poll() is not None
    finally:
        host2.stop(force=True)

    # 协议版本不兼容 -> fail-closed 并终止子进程。
    script = (
        "import json,sys\n"
        "for line in sys.stdin:\n"
        "    msg=json.loads(line)\n"
        "    if msg.get('method')=='initialize':\n"
        "        print(json.dumps({'jsonrpc':'2.0','id':msg['id'],'result':{'protocol_version':'9.9','capabilities':{}}}), flush=True)\n"
        "        break\n"
    )
    bad_host = SubprocessPluginHost(command=sys.executable, args=["-c", script], timeout=2.0)
    try:
        with pytest.raises(SubprocessProtocolError):
            bad_host.initialize()
        assert bad_host._alive is False
    finally:
        bad_host.stop(force=True)

    # 非法握手（缺 protocol_version / 非法返回）也被拒绝。
    script2 = (
        "import json,sys\n"
        "for line in sys.stdin:\n"
        "    msg=json.loads(line)\n"
        "    if msg.get('method')=='initialize':\n"
        "        print(json.dumps({'jsonrpc':'2.0','id':msg['id'],'error':{'code':-32602,'message':'Missing protocol_version'}}), flush=True)\n"
        "        break\n"
    )
    bad_host2 = SubprocessPluginHost(command=sys.executable, args=["-c", script2], timeout=2.0)
    try:
        with pytest.raises(Exception):
            bad_host2.initialize()
        assert bad_host2._alive is False
    finally:
        bad_host2.stop(force=True)


# ── TK-07: python_tool_server hardening / MCP client governance ─────────────

def _capture_server(monkeypatch, **kwargs):
    from python_tool_server.server import MCPToolServer

    server = MCPToolServer(**kwargs)
    sent: list[dict] = []
    lock = threading.Lock()

    def _capture(msg):
        with lock:
            sent.append(msg)

    monkeypatch.setattr(server, "_send_message", _capture)
    return server, sent, lock


def _wait_for(predicate, timeout=2.0, interval=0.01):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def test_server_initialize_validation_initialized_state_and_fail_closed(monkeypatch):
    from python_tool_server.server import MCPToolServer, MCP_PROTOCOL_VERSION

    server, sent, _ = _capture_server(monkeypatch, fail_closed=True, toolset_filter=["meta"])
    # 非法版本
    assert server._handle_initialize({"protocolVersion": "1999-01-01", "capabilities": {}, "clientInfo": {"name": "c"}}, 1) is None
    assert sent[-1]["error"]["code"] == -32602
    assert server._initialized is False
    # 缺字段
    assert server._handle_initialize({"protocolVersion": "2024-11-05"}, 2) is None
    assert sent[-1]["error"]["code"] == -32602
    assert "capabilities" in json.dumps(sent[-1]["error"]["data"])
    # 未初始化时 tools/list 被拒绝
    assert server._handle_tools_list({}, 3) is None
    assert sent[-1]["error"]["code"] == -32600
    assert "not initialized" in sent[-1]["error"]["message"].lower()
    # 兼容 2024-11-05 与 2025-03-26（Stage A 客户端使用 2024-11-05）
    res = server._handle_initialize(
        {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "stage-a", "version": "1"}},
        4,
    )
    assert res["protocolVersion"] == "2024-11-05"
    assert res["serverInfo"]["name"] == "intellect-tools"
    assert server._initialized is True
    # 已初始化状态校验：二次 initialize 拒绝
    assert server._handle_initialize(
        {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "x"}},
        5,
    ) is None
    assert sent[-1]["error"]["code"] == -32600
    assert "already initialized" in sent[-1]["error"]["message"].lower()

    # fail-closed 启动：插件发现失败 -> 拒绝启动。
    import intellect_toolkit.plugin_host as ph

    monkeypatch.setattr(ph, "discover_plugins", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        MCPToolServer(fail_closed=True, toolset_filter=["meta"])
    # 非 fail-closed 可显式关闭（告警后继续）。
    open_server = MCPToolServer(fail_closed=False, toolset_filter=["meta"])
    assert open_server._fail_closed is False


def test_server_progress_cancel_timeout_and_error_sanitize(monkeypatch):
    from tools.registry import registry
    from python_tool_server.server import MCPToolServer

    registered: list[str] = []

    def _reg(name, handler, requires_scope=None):
        registry.register(
            name=name,
            toolset="e2e_stage_b",
            schema={"name": name, "description": "e2e", "parameters": {"type": "object"}},
            handler=handler,
            requires_scope=requires_scope,
        )
        registered.append(name)

    def _progress_handler(args, context=None, progress_callback=None, **kw):
        if progress_callback:
            progress_callback(5, 10, "half")
        return json.dumps({"tenant": getattr(context, "tenant_id", None), "ok": True})

    def _cancel_handler(args, cancel_event=None, **kw):
        if cancel_event is not None:
            cancel_event.wait(3)
        return json.dumps({"done": True})

    def _error_handler(args, **kw):
        raise RuntimeError("boom /Users/secret/file.py token=sk-secret1234567890")

    _reg("e2e_progress_tool", _progress_handler)
    _reg("e2e_cancel_tool", _cancel_handler)
    _reg("e2e_error_tool", _error_handler)
    _reg("e2e_scoped_tool", lambda args, context=None, **kw: json.dumps({"ok": True}), requires_scope=["tenant_id"])
    try:
        server, sent, lock = _capture_server(monkeypatch, fail_closed=False, toolset_filter=None)
        # 进度通知 + 宿主 _meta 上下文 + 模型 arguments 不能注入身份。
        result = server._handle_tools_call(
            {
                "name": "e2e_progress_tool",
                "arguments": {"tenant_id": "evil-model-arg", "budget_token": "bt_v1_forged"},
                "_meta": {
                    "intellect": {"tenant_id": "t-host", "member_id": "m1", "session_id": "s1"},
                    "progressToken": "pt-1",
                },
            },
            10,
        )
        assert result is not None and not result.get("isError")
        payload = json.loads(result["content"][0]["text"])
        assert payload == {"tenant": "t-host", "ok": True}
        progress_notes = [
            m for m in sent
            if m.get("method") == "notifications/progress" and m["params"]["progressToken"] == "pt-1"
        ]
        assert any(n["params"]["progress"] == 0 and n["params"]["total"] == 1 for n in progress_notes)
        assert any(n["params"]["progress"] == 5 and n["params"]["total"] == 10 for n in progress_notes)
        assert any(n["params"]["progress"] == 1 for n in progress_notes)
        # 模型参数不能提供 scoped 身份（无宿主 _meta -> SCOPE_CONTEXT_REQUIRED）。
        scoped = server._handle_tools_call(
            {"name": "e2e_scoped_tool", "arguments": {"tenant_id": "evil"}}, 11
        )
        assert scoped["isError"] is True
        assert json.loads(scoped["content"][0]["text"])["code"] == "SCOPE_CONTEXT_REQUIRED"
        # 有宿主 _meta 时允许。
        scoped_ok = server._handle_tools_call(
            {
                "name": "e2e_scoped_tool",
                "arguments": {},
                "_meta": {"intellect": {"tenant_id": "t-host"}},
            },
            12,
        )
        assert not scoped_ok.get("isError", False)
        # 错误脱敏：不含路径/凭据/内部栈。
        err = server._handle_tools_call({"name": "e2e_error_tool", "arguments": {}}, 13)
        text = err["content"][0]["text"]
        assert err["isError"] is True
        assert "/Users/secret" not in text
        assert "sk-secret" not in text
        assert "Traceback" not in text
        assert "<path>" in text and "[REDACTED]" in text

        # 取消：in-flight 状态被清理，原请求收到 -32800。
        state = {
            "cancel": threading.Event(),
            "responded": False,
            "cancelled": False,
            "timed_out": False,
            "timeout": 5.0,
        }
        with server._inflight_lock:
            server._inflight[21] = state
        worker = threading.Thread(
            target=server._run_tool_call_worker,
            args=(21, {"name": "e2e_cancel_tool", "arguments": {}}, state),
            daemon=True,
        )
        worker.start()
        time.sleep(0.05)
        # Malformed/non-scalar requestId must be ignored, not crash the server.
        server._handle_cancelled({"requestId": []})
        server._handle_cancelled({"requestId": {"bad": 1}})
        server._handle_cancelled({"requestId": 21, "reason": "user cancelled"})
        worker.join(timeout=2.0)
        with lock:
            cancel_errors = [m for m in sent if m.get("id") == 21 and "error" in m]
        assert cancel_errors and cancel_errors[-1]["error"]["code"] == -32800
        assert 21 not in server._inflight
        assert 21 in list(server._cancelled_requests)

        # 超时：慢工具触发 Request timed out，并清理 inflight。
        state2 = {
            "cancel": threading.Event(),
            "responded": False,
            "cancelled": False,
            "timed_out": False,
            "timeout": 0.15,
        }
        with server._inflight_lock:
            server._inflight[22] = state2
        worker2 = threading.Thread(
            target=server._run_tool_call_worker,
            args=(22, {"name": "e2e_cancel_tool", "arguments": {}}, state2),
            daemon=True,
        )
        worker2.start()
        assert _wait_for(
            lambda: any(m.get("id") == 22 and "error" in m for m in sent), timeout=1.5
        )
        with lock:
            timeout_msg = next(m for m in sent if m.get("id") == 22 and "error" in m)
        assert timeout_msg["error"]["code"] == -32001
        assert "timed out" in timeout_msg["error"]["message"].lower()
        assert 22 not in server._inflight
        worker2.join(timeout=2.0)
        # 超时/取消后服务仍可响应 ping 与新请求。
        assert server._handle_ping({}, 23) == {}
        assert server._handle_tools_call(
            {"name": "e2e_progress_tool", "arguments": {}}, 24
        ) is not None
    finally:
        _cleanup_registry(registered)


def test_server_real_stdio_handshake_fail_closed_and_progress():
    import subprocess

    proc = subprocess.Popen(
        [sys.executable, "-m", "python_tool_server", "--fail-closed", "--toolset", "meta"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    def send(msg):
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()

    def recv():
        line = proc.stdout.readline()
        assert line, "server closed unexpectedly"
        return json.loads(line)

    try:
        # 非法握手被拒绝，且不会进入已初始化状态。
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999-01-01", "capabilities": {}, "clientInfo": {"name": "x"}}})
        bad = recv()
        assert bad["id"] == 1 and bad["error"]["code"] == -32602
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        uninit = recv()
        assert uninit["id"] == 2 and uninit["error"]["code"] == -32600
        # 合法握手（2024-11-05 兼容）。
        send({"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "stage-b", "version": "1"}}})
        init = recv()
        assert init["id"] == 3 and init["result"]["serverInfo"]["name"] == "intellect-tools"
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})
        listed = recv()
        names = {t["name"] for t in listed["result"]["tools"]}
        assert {"describe_tools", "resolve_auto_load_skills"} <= names
        # 进度通知 + meta 工具调用（真实 stdio）。
        send({
            "jsonrpc": "2.0", "id": 5, "method": "tools/call",
            "params": {
                "name": "describe_tools",
                "arguments": {"toolset": "meta"},
                "_meta": {"progressToken": "pt-real", "intellect": {"tenant_id": "t1"}},
            },
        })
        progress_seen = False
        call_result = None
        while True:
            msg = recv()
            if msg.get("method") == "notifications/progress":
                if msg["params"].get("progressToken") == "pt-real":
                    progress_seen = True
                continue
            if msg.get("id") == 5:
                call_result = msg
                break
        assert progress_seen is True
        assert not call_result["result"].get("isError")
        content = json.loads(call_result["result"]["content"][0]["text"])
        assert content["schema_version"] == "1"
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
            proc.wait(timeout=5)


def test_lazy_deps_mcp_sdk_version_lock_and_check(monkeypatch):
    import importlib.metadata as md

    from tools import lazy_deps

    assert lazy_deps.MCP_SDK_SPEC == "mcp>=1.26.0,<2"
    assert lazy_deps.MCP_SDK_VERSION_LOCK == lazy_deps.MCP_SDK_SPEC
    assert lazy_deps.LAZY_DEPS["tool.mcp"] == (lazy_deps.MCP_SDK_SPEC,)
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    assert 'mcp = ["mcp>=1.26.0,<2"]' in text

    def _fake_version(ver):
        def _v(name):
            if name != "mcp":
                raise md.PackageNotFoundError(name)
            if isinstance(ver, Exception):
                raise ver
            return ver
        return _v

    monkeypatch.setattr(md, "version", _fake_version("1.26.0"))
    info = lazy_deps.check_mcp_sdk_version()
    assert info["ok"] is True and info["installed"] == "1.26.0"
    assert lazy_deps.mcp_sdk_compatible() is True
    monkeypatch.setattr(md, "version", _fake_version("1.25.9"))
    assert lazy_deps.check_mcp_sdk_version()["ok"] is False
    monkeypatch.setattr(md, "version", _fake_version("2.0.0"))
    assert lazy_deps.check_mcp_sdk_version()["ok"] is False
    monkeypatch.setattr(md, "version", _fake_version(md.PackageNotFoundError("mcp")))
    assert lazy_deps.check_mcp_sdk_version()["ok"] is False


def test_server_timeout_kills_spawned_child_process(monkeypatch, tmp_path: Path):
    import subprocess

    from tools.registry import registry
    from python_tool_server.server import MCPToolServer

    pid_file = tmp_path / "child.pid"

    def _spawn_handler(args, **kw):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        pid_file.write_text(str(proc.pid), encoding="utf-8")
        proc.wait()
        return json.dumps({"ok": True})

    registry.register(
        name="e2e_spawn_tool",
        toolset="e2e_stage_b",
        schema={"name": "e2e_spawn_tool", "description": "spawn", "parameters": {"type": "object"}},
        handler=_spawn_handler,
    )
    try:
        server, sent, lock = _capture_server(monkeypatch, fail_closed=False, toolset_filter=None)
        state = {
            "cancel": threading.Event(),
            "responded": False,
            "cancelled": False,
            "timed_out": False,
            "timeout": 0.3,
            "slot": True,
        }
        with lock:
            server._active_calls = 1
            server._inflight[31] = state
        worker = threading.Thread(
            target=server._run_tool_call_worker,
            args=(31, {"name": "e2e_spawn_tool", "arguments": {}}, state),
            daemon=True,
        )
        worker.start()
        assert _wait_for(lambda: pid_file.is_file() and pid_file.read_text().strip(), timeout=2.0)
        child_pid = int(pid_file.read_text().strip())
        assert _wait_for(
            lambda: any(m.get("id") == 31 and "error" in m for m in sent), timeout=2.0
        )
        with lock:
            timeout_msg = next(m for m in sent if m.get("id") == 31 and "error" in m)
        assert timeout_msg["error"]["code"] == -32001
        assert _wait_for(lambda: not _pid_alive(child_pid), timeout=3.0)
        worker.join(timeout=2.0)
    finally:
        try:
            if pid_file.is_file():
                pid = int(pid_file.read_text().strip())
                if _pid_alive(pid):
                    import psutil

                    psutil.Process(pid).kill()
        except Exception:
            pass
        _cleanup_registry(["e2e_spawn_tool"])


def _pid_alive(pid: int) -> bool:
    try:
        import psutil

        return psutil.pid_exists(pid)
    except Exception:
        return False


def test_budget_ledger_atomic_charge_and_missing_scope_fail_closed():
    import threading

    from tools.budget_config import (
        BudgetAccessError,
        BudgetExceededError,
        BudgetLedger,
        BudgetScope,
    )

    ledger = BudgetLedger({"session_budget": 1.0, "chat_budget": 1.0, "mcp_cost_cap": 1.0})
    scope = BudgetScope(tenant_id="t1", profile="p1", session_id="s1")
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def _worker():
        barrier.wait()
        try:
            ledger.charge(scope, 0.6)
            outcomes.append("ok")
        except BudgetExceededError:
            outcomes.append("denied")

    threads = [threading.Thread(target=_worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=3.0)
    assert outcomes.count("ok") == 1 and outcomes.count("denied") == 1
    assert ledger.get_usage("t1", "p1", "s1")["session_used"] == 0.6
    # Missing scope identity is fail-closed (cannot share an empty global key).
    with pytest.raises(BudgetAccessError):
        ledger.charge(BudgetScope(), 0.1)
    with pytest.raises(BudgetAccessError):
        ledger.get_usage("", "", "")


def test_plugin_failed_register_rolls_back_hooks_commands_and_keeps_other_tools(tmp_path: Path):
    from intellect_toolkit.plugin_host import MinimalPluginHost

    root = tmp_path / "plugins"
    root.mkdir()
    host = MinimalPluginHost()
    base_code = (
        "def register(ctx):\n"
        "    ctx.register_tool(\n"
        "        name='e2e_rollback_base', toolset='e2e_rb',\n"
        "        schema={'name': 'e2e_rollback_base', 'description': 'base', 'parameters': {'type': 'object'}},\n"
        "        handler=lambda args, **kw: 'base',\n"
        "    )\n"
    )
    base_dir = _make_plugin_dir(root, "e2e-rollback-base", code=base_code)
    base_pf = host.preflight(base_dir, root=root)
    assert base_pf["ok"], base_pf["errors"]
    base_loaded = host._load(base_pf["manifest"], root)
    try:
        bad_code = (
            "def register(ctx):\n"
            "    ctx.register_hook('pre_tool_call', lambda *a, **k: None)\n"
            "    ctx.register_command('rbcmd', lambda *a, **k: 'x')\n"
            "    ctx.register_tool(\n"
            "        name='e2e_rollback_partial', toolset='e2e_rb',\n"
            "        schema={'name': 'e2e_rollback_partial', 'description': 'p', 'parameters': {'type': 'object'}},\n"
            "        handler=lambda args, **kw: 'p',\n"
            "    )\n"
            "    raise RuntimeError('register failed')\n"
        )
        bad_dir = _make_plugin_dir(
            root,
            "e2e-rollback-bad",
            manifest_extra={"capabilities": ["tools", "hooks"], "provides_hooks": ["pre_tool_call"]},
            code=bad_code,
        )
        bad_pf = host.preflight(bad_dir, root=root)
        assert bad_pf["ok"], bad_pf["errors"]
        bad_loaded = host._load(bad_pf["manifest"], root)
        assert bad_loaded.enabled is False
        assert "pre_tool_call" not in host.hooks
        assert "rbcmd" not in host.commands
        assert not _registry_has("e2e_rollback_partial")
        assert _registry_has("e2e_rollback_base")
        from tools.registry import registry
        assert registry.dispatch("e2e_rollback_base", {}) == "base"
    finally:
        host._detach_plugin(base_loaded.manifest.key or base_loaded.manifest.name, base_loaded)
        _cleanup_registry(["e2e_rollback_base", "e2e_rollback_partial"])


def test_subprocess_env_allowlist_and_tool_result_path_sanitization(tmp_path: Path):
    from intellect_toolkit.subprocess_host import SubprocessPluginHost
    from tools.tool_result_storage import maybe_persist_tool_result

    pdir = tmp_path / "env_plugin"
    pdir.mkdir()
    (pdir / "__init__.py").write_text(
        "import os\n"
        "def initialize(params):\n"
        "    return {}\n"
        "def register():\n"
        "    return []\n"
        "def invoke_tool(name, args, context, cancel_event=None, progress_callback=None):\n"
        "    return f\"{os.environ.get('E2E_HOST_SECRET', '')}|{os.environ.get('INTELLECT_HOME', '')}\"\n",
        encoding="utf-8",
    )
    import os

    os.environ["E2E_HOST_SECRET"] = "leaked-secret"
    try:
        host = SubprocessPluginHost(pdir, intellect_home="/tmp/e2e-plugin-home", timeout=3.0)
        try:
            host.start()
            host.initialize()
            out = host.invoke_tool("envcheck", {}, {})
            assert out.startswith("|"), out
            assert "leaked-secret" not in out
            assert out.endswith("|/tmp/e2e-plugin-home")
        finally:
            host.stop(force=True)
    finally:
        os.environ.pop("E2E_HOST_SECRET", None)

    class _CaptureEnv:
        def __init__(self):
            self.commands = []

        def execute(self, cmd, timeout=30, stdin_data=""):
            self.commands.append(cmd)
            return {"returncode": 0}

    env = _CaptureEnv()
    maybe_persist_tool_result("A" * 600, "mcp_demo_tool", "../../evil", env=env, threshold=100)
    assert env.commands
    assert ".." not in env.commands[-1]
    assert "/intellect-results/" in env.commands[-1]
    assert env.commands[-1].endswith("evil.txt")


def test_mcp_client_config_oauth_manifest_issuer_and_reload_diff():
    from tools.mcp_oauth import validate_oauth_manifest
    from tools.mcp_tool import (
        client_config_valid,
        reload_diff,
        resolve_discover_policy,
        resolve_oauth_issuer,
        validate_mcp_client_config,
        validate_mcp_server_configs,
    )

    valid_stdio = {"command": "npx", "args": ["-y", "srv"], "timeout": 30, "discover_first": True}
    ok, errors = validate_mcp_client_config("stdio-srv", valid_stdio)
    assert ok and errors == []
    assert client_config_valid("stdio-srv", valid_stdio) is True

    valid_http = {
        "url": "https://mcp.example.com/mcp",
        "auth": "oauth",
        "issuer": "https://issuer.example.com",
        "oauth": {"issuer": "https://issuer.example.com", "redirect_port": 0, "timeout": 120},
        "manifest": {
            "name": "example", "version": "1.0.0",
            "sha256": "a" * 64, "issuer": "https://issuer.example.com",
        },
    }
    ok, errors = validate_mcp_client_config("http-srv", valid_http)
    assert ok, errors
    assert resolve_oauth_issuer("http-srv", valid_http) == "https://issuer.example.com"
    assert validate_oauth_manifest("http-srv", valid_http) == []

    cases = {
        "no transport": {"timeout": 5},
        "bad url": {"url": "ftp://x"},
        "bad timeout": {"url": "https://mcp.example.com/mcp", "timeout": 0},
        "bad transport": {"url": "https://mcp.example.com/mcp", "transport": "carrier-pigeon"},
        "bad manifest version": {"url": "https://mcp.example.com/mcp", "manifest": {"name": "x", "version": "bad", "sha256": "a" * 64}},
        "issuer mismatch": {
            "url": "https://mcp.example.com/mcp", "issuer": "https://a.example.com",
            "manifest": {"name": "x", "version": "1.0.0", "sha256": "a" * 64, "issuer": "https://b.example.com"},
        },
        "non https issuer": {"url": "https://mcp.example.com/mcp", "issuer": "http://a.example.com"},
        "oauth without url": {"command": "x", "auth": "oauth"},
    }
    for label, cfg in cases.items():
        ok, errs = validate_mcp_client_config("srv", cfg)
        assert ok is False and errs, label
    # 错误不回显敏感值（header/secret）。
    secret_cfg = {
        "url": "https://mcp.example.com/mcp",
        "headers": {"Authorization": "Bearer sk-secret-header-value"},
        "oauth": {"client_secret": "SUPER_SECRET_CLIENT", "redirect_port": -1},
    }
    ok, errs = validate_mcp_client_config("srv", secret_cfg)
    assert ok is False
    joined = " ".join(errs)
    assert "sk-secret-header-value" not in joined and "SUPER_SECRET_CLIENT" not in joined
    # fail-closed 配置校验：非法 server 被过滤且名/字段可见。
    valid_map, invalid_map = validate_mcp_server_configs(
        {"good": valid_stdio, "bad": {"url": "ftp://x"}}, fail_closed=False
    )
    assert "good" in valid_map and "bad" not in valid_map
    assert "bad" in invalid_map

    # discover_first 降级告警
    assert resolve_discover_policy({})['degrade_warning'] is None
    degraded = resolve_discover_policy({"discover_first": False})
    assert degraded["discover_first"] is False
    assert "degraded" in degraded["degrade_warning"].lower()
    invalid = resolve_discover_policy({"discover_first": "yes"})
    assert invalid["discover_first"] is True and invalid["degrade_warning"]

    # reload_diff 只暴露 server 名与变更字段名，不泄漏值/凭据。
    old = {
        "a": {"url": "https://a", "headers": {"Authorization": "Bearer old-secret"}},
        "b": {"url": "https://b"},
    }
    new = {
        "a": {"url": "https://a", "headers": {"Authorization": "Bearer new-secret"}, "timeout": 60},
        "c": {"url": "https://c"},
    }
    diff = reload_diff(old, new)
    assert diff["added"] == ["c"] and diff["removed"] == ["b"]
    assert diff["changed"] == [{"name": "a", "fields": ["headers", "timeout"]}]
    assert "old-secret" not in json.dumps(diff) and "new-secret" not in json.dumps(diff)
