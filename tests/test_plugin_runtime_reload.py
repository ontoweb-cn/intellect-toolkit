"""C1-Rust runtime refresh hook tests (toolkit side, no management business)."""

from __future__ import annotations

import threading

from intellect_toolkit import plugin_host


def _reset_runtime_state():
    plugin_host._runtime_gen_initialized = False
    plugin_host._runtime_last_generation = None


def test_runtime_generation_baseline_and_change(tmp_path, monkeypatch):
    monkeypatch.setenv("INTELLECT_HOME", str(tmp_path))
    _reset_runtime_state()
    calls = []
    monkeypatch.setattr(plugin_host, "_main_host_module", lambda: None)
    monkeypatch.setattr(
        plugin_host,
        "discover_plugins",
        lambda force=False: calls.append(force),
    )

    gen = tmp_path / ".cache" / "plugin_admin_generation"
    gen.parent.mkdir(parents=True, exist_ok=True)
    gen.write_text("1", encoding="utf-8")

    # First call records baseline only (startup already discovered plugins).
    assert plugin_host.ensure_runtime_fresh() is False
    assert calls == []
    assert plugin_host.ensure_runtime_fresh() is False
    assert calls == []

    gen.write_text("2", encoding="utf-8")
    assert plugin_host.ensure_runtime_fresh() is True
    assert calls == [True]
    assert plugin_host.ensure_runtime_fresh() is False
    assert calls == [True]


def test_explicit_baseline_detects_first_generation_change(tmp_path, monkeypatch):
    monkeypatch.setenv("INTELLECT_HOME", str(tmp_path))
    _reset_runtime_state()
    calls = []
    monkeypatch.setattr(plugin_host, "_main_host_module", lambda: None)
    monkeypatch.setattr(
        plugin_host,
        "discover_plugins",
        lambda force=False: calls.append(force),
    )
    gen = tmp_path / ".cache" / "plugin_admin_generation"
    gen.parent.mkdir(parents=True, exist_ok=True)
    gen.write_text("1", encoding="utf-8")
    # Server init marks baseline after startup discovery.
    plugin_host.mark_runtime_generation_baseline()
    gen.write_text("2", encoding="utf-8")
    assert plugin_host.ensure_runtime_fresh() is True
    assert calls == [True]


def test_failed_refresh_is_retried_until_success(tmp_path, monkeypatch):
    monkeypatch.setenv("INTELLECT_HOME", str(tmp_path))
    _reset_runtime_state()
    gen = tmp_path / ".cache" / "plugin_admin_generation"
    gen.parent.mkdir(parents=True, exist_ok=True)
    gen.write_text("1", encoding="utf-8")
    plugin_host.mark_runtime_generation_baseline()
    monkeypatch.setattr(plugin_host, "_main_host_module", lambda: None)
    calls = []
    state = {"fail": True}

    def fake_discover(force=False):
        calls.append(force)
        if state["fail"]:
            state["fail"] = False
            raise RuntimeError("transient failure")

    monkeypatch.setattr(plugin_host, "discover_plugins", fake_discover)
    gen.write_text("2", encoding="utf-8")
    assert plugin_host.ensure_runtime_fresh() is False
    assert plugin_host._runtime_last_generation == "1"
    assert plugin_host.ensure_runtime_fresh() is True
    assert plugin_host._runtime_last_generation == "2"
    assert calls == [True, True]


def test_runtime_refresh_deregisters_stale_tools_with_main_host(tmp_path, monkeypatch):
    monkeypatch.setenv("INTELLECT_HOME", str(tmp_path))
    _reset_runtime_state()
    gen = tmp_path / ".cache" / "plugin_admin_generation"
    gen.parent.mkdir(parents=True, exist_ok=True)
    gen.write_text("1", encoding="utf-8")

    state = {"phase": "before"}

    class FakeManager:
        def list_plugins(self):
            return [{"key": "e2e-plugin-ping", "name": "e2e-plugin-ping"}]

        def get_plugin_detail(self, key):
            if state["phase"] == "before":
                return {"provides_tools": ["e2e_old_tool", "e2e_kept_tool"]}
            return {"provides_tools": ["e2e_kept_tool", "e2e_new_tool"]}

    class FakeMain:
        @staticmethod
        def get_plugin_manager():
            return FakeManager()

    monkeypatch.setattr(plugin_host, "_main_host_module", lambda: FakeMain)

    def fake_discover(force=False):
        assert force is True
        state["phase"] = "after"

    monkeypatch.setattr(plugin_host, "discover_plugins", fake_discover)

    deregistered = []
    from tools import registry as registry_mod

    monkeypatch.setattr(
        registry_mod.registry,
        "deregister",
        lambda name: deregistered.append(name),
    )

    assert plugin_host.ensure_runtime_fresh() is False  # baseline
    assert deregistered == []
    gen.write_text("2", encoding="utf-8")
    assert plugin_host.ensure_runtime_fresh() is True
    assert deregistered == ["e2e_old_tool"]


def test_mcp_server_rebuilds_index_on_generation_change(monkeypatch):
    from python_tool_server import server as server_mod

    srv = object.__new__(server_mod.MCPToolServer)
    srv._write_lock = threading.RLock()
    srv._tools = {"builtin": {"mcp_spec": {"name": "builtin"}}}
    rebuilt = []

    def fake_build():
        rebuilt.append(True)
        srv._tools = {
            "builtin": {"mcp_spec": {"name": "builtin"}},
            "e2e_plugin_ping": {"mcp_spec": {"name": "e2e_plugin_ping"}},
        }

    srv._build_tool_index = fake_build
    monkeypatch.setattr(
        plugin_host,
        "ensure_runtime_fresh",
        lambda: True,
    )
    srv._maybe_reload_runtime()
    assert rebuilt == [True]
    assert "e2e_plugin_ping" in srv._tools

    # unchanged generation -> no rebuild
    monkeypatch.setattr(plugin_host, "ensure_runtime_fresh", lambda: False)
    srv._maybe_reload_runtime()
    assert rebuilt == [True]
