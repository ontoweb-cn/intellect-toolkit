"""Stage A (TK-01/TK-03/TK-06) focused tests."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


# ── TK-01: registry metadata / describe_tools / ToolCallContext ──────────────

def test_registry_metadata_defaults_and_dangerous_tools_explicit():
    from tools.registry import ToolCallContext, discover_builtin_tools, registry

    discover_builtin_tools()
    term = registry.get_entry("terminal")
    assert term is not None
    assert term.risk_level == "high"
    assert "exec" in term.capabilities
    assert term.side_effect != "unknown"
    desc = registry.describe_tools(toolset="terminal")
    assert desc["schema_version"] == "1"
    by_name = {t["name"]: t for t in desc["tools"]}
    assert "terminal" in by_name
    assert by_name["terminal"]["risk_level"] == "high"


def test_registry_describe_tools_sorted_and_context_fail_closed():
    from tools.registry import (
        ToolCallContext,
        ToolCallContext as Ctx,
        registry,
        resolve_toolset_with_override,
    )

    registry.register(
        name="e2e_stage_a_scoped",
        toolset="e2e",
        schema={"name": "e2e_stage_a_scoped", "description": "scoped", "parameters": {"type": "object"}},
        handler=lambda args, **kw: json.dumps({"ok": True}),
        requires_scope=["tenant_id"],
        risk_level="low",
        side_effect="none",
        capabilities=["read"],
    )
    try:
        # Missing scope -> SCOPE_CONTEXT_REQUIRED, handler not executed.
        out = json.loads(registry.dispatch("e2e_stage_a_scoped", {}))
        assert out["code"] == "SCOPE_CONTEXT_REQUIRED"
        # With host context -> allowed and context available to handler.
        ctx = Ctx(tenant_id="t1", profile="p1")
        out = json.loads(registry.dispatch("e2e_stage_a_scoped", {}, context=ctx))
        assert out["ok"] is True
        # describe_tools hides scoped tool without context, shows with context.
        names_no_ctx = [t["name"] for t in registry.describe_tools(toolset="e2e")["tools"]]
        assert "e2e_stage_a_scoped" not in names_no_ctx
        names_ctx = [
            t["name"]
            for t in registry.describe_tools(toolset="e2e", context=ctx)["tools"]
        ]
        assert "e2e_stage_a_scoped" in names_ctx
        assert resolve_toolset_with_override("web", {"web": "web-alt"}) == "web-alt"
        assert resolve_toolset_with_override("web", None) == "web"
        _ = ToolCallContext
    finally:
        registry.deregister("e2e_stage_a_scoped")


# ── TK-03: plugin manifest v2 / validator / tree hash / tier ────────────────

def _make_plugin(root: Path, *, yaml_text: str, extra_file: str = "def register(ctx):\n    pass\n"):
    pdir = root / "e2e-plugin"
    pdir.mkdir(parents=True)
    (pdir / "plugin.yaml").write_text(yaml_text, encoding="utf-8")
    (pdir / "__init__.py").write_text(extra_file, encoding="utf-8")
    return pdir


def test_plugin_validator_v2_and_tree_hash(tmp_path: Path):
    from intellect_toolkit.plugin_validate import (
        compute_tree_sha256,
        validate_plugin_dir,
    )

    root = tmp_path / "plugins"
    root.mkdir()
    base_yaml = (
        "schema_version: 2\n"
        "name: e2e-plugin\n"
        "version: 1.0.0\n"
        "kind: backend\n"
        "tier: official\n"
        "capabilities: [tools]\n"
        "provides_tools: [e2e_tool]\n"
        "min_host_version: 0.8.0\n"
    )
    pdir = _make_plugin(root, yaml_text=base_yaml)
    manifest, errors = validate_plugin_dir(pdir, root=root, source_default="bundled")
    assert errors == [] and manifest is not None
    assert manifest["schema_version"] == 2
    assert manifest["tier"] == "official"
    # Non-bundled roots cannot self-declare official/verified.
    custom_manifest, custom_errors = validate_plugin_dir(pdir, root=root)
    assert custom_errors == [] and custom_manifest is not None
    assert custom_manifest["tier"] == "community"

    h1 = compute_tree_sha256(pdir)
    # excluded files don't change the hash
    (pdir / "__pycache__").mkdir()
    (pdir / "__pycache__" / "x.pyc").write_bytes(b"ignored")
    assert compute_tree_sha256(pdir) == h1

    # Correct self-consistent sha passes (manifest itself is excluded).
    (pdir / "plugin.yaml").write_text(base_yaml + f"sha256: {h1}\n", encoding="utf-8")
    ok_manifest, ok_errors = validate_plugin_dir(pdir, root=root, source_default="bundled")
    assert ok_errors == [] and ok_manifest is not None
    assert ok_manifest["sha256"] == h1
    # Tampering content breaks the sha check.
    (pdir / "__init__.py").write_text("def register(ctx):\n    return 'tampered'\n", encoding="utf-8")
    _, errors = validate_plugin_dir(pdir, root=root, source_default="bundled")
    assert any("sha256" in e for e in errors)
    (pdir / "plugin.yaml").write_text(base_yaml + f"sha256: {'0' * 64}\n", encoding="utf-8")
    (pdir / "__init__.py").write_text("def register(ctx):\n    pass\n", encoding="utf-8")
    _, errors = validate_plugin_dir(pdir, root=root, source_default="bundled")
    assert any("sha256" in e for e in errors)
    # Tampering a security-relevant manifest field also invalidates sha.
    tampered_manifest = base_yaml.replace(
        "provides_tools: [e2e_tool]", "provides_tools: [e2e_tool, extra_tool]"
    ) + f"sha256: {h1}\n"
    (pdir / "plugin.yaml").write_text(tampered_manifest, encoding="utf-8")
    _, errors = validate_plugin_dir(pdir, root=root, source_default="bundled")
    assert any("sha256" in e for e in errors)

    # invalid version / missing capability consistency rejected
    bad = base_yaml.replace("version: 1.0.0", "version: bad").replace("capabilities: [tools]\n", "")
    (pdir / "plugin.yaml").write_text(bad, encoding="utf-8")
    _, errors = validate_plugin_dir(pdir, root=root)
    assert any("version" in e for e in errors)
    assert any("capability" in e for e in errors)

    # external tier requires explicit enablement
    ext_yaml = base_yaml.replace("tier: official", "tier: external")
    (pdir / "plugin.yaml").write_text(ext_yaml, encoding="utf-8")
    _, errors = validate_plugin_dir(pdir, root=root, explicit_external=False)
    assert any("external" in e for e in errors)
    manifest, errors = validate_plugin_dir(pdir, root=root, explicit_external=True)
    assert errors == [] and manifest and manifest["tier"] == "external"


def test_bundled_plugins_are_valid_v2():
    from intellect_toolkit.plugin_validate import validate_plugin_dir

    root = Path(__file__).resolve().parent.parent / "plugins"
    for plugin_dir in sorted({p.parent for p in root.rglob("plugin.yaml")}):
        manifest, errors = validate_plugin_dir(plugin_dir, root=root, source_default="bundled")
        assert errors == [], f"{plugin_dir}: {errors}"
        assert manifest and manifest["schema_version"] == 2


def test_plugin_host_parse_and_error_sanitize(tmp_path: Path):
    from intellect_toolkit.plugin_host import MinimalPluginHost, _parse_manifest

    root = tmp_path / "plugins"
    root.mkdir()
    pdir = _make_plugin(
        root,
        yaml_text=(
            "schema_version: 2\nname: e2e-plugin\nversion: 1.0.0\nkind: backend\n"
            "tier: official\ncapabilities: [tools]\nprovides_tools: [e2e_tool]\n"
        ),
    )
    m = _parse_manifest(pdir / "plugin.yaml", pdir, "e2e-plugin", root=root, source_default="bundled")
    assert m is not None and m.schema_version == 2 and m.tier == "official"
    assert m.capabilities == ["tools"]
    # Custom root without bundled source is downgraded to community.
    m_custom = _parse_manifest(pdir / "plugin.yaml", pdir, "e2e-plugin", root=root)
    assert m_custom is not None and m_custom.tier == "community"
    host = MinimalPluginHost()
    msg = host._sanitize_error(RuntimeError(f"failed at {root}/e2e-plugin/x.py"), root)
    assert str(root) not in msg
    # Invalid manifest returns None (fail-closed).
    (pdir / "plugin.yaml").write_text("name: Bad Name\nversion: nope\n", encoding="utf-8")
    assert _parse_manifest(pdir / "plugin.yaml", pdir, "e2e-plugin") is None


# ── TK-06: auto_load / locks / create_dir / lint / external tier ────────────

def _write_skill(home: Path, name: str, body: str = "Skill body"):
    sdir = home / "skills" / name
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {name} desc\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return sdir


def test_auto_load_resolver_order_scope_limit(tmp_path: Path, monkeypatch):
    from tools.skills_tool import resolve_auto_load_skills

    monkeypatch.setenv("INTELLECT_HOME", str(tmp_path))
    _write_skill(tmp_path, "alpha", "A" * 20)
    _write_skill(tmp_path, "beta", "B" * 20)
    _write_skill(tmp_path, "secret", "SECRET")
    cfg = {
        "auto_load": [
            {"name": "beta", "priority": 1, "tenant_id": "tA", "profile": "p1"},
            {"name": "alpha", "priority": 2, "tenant_id": "tA", "profile": "p1"},
            {"name": "secret", "priority": 9, "tenant_id": "tB", "profile": "p1"},
            {"name": "alpha", "priority": 5, "tenant_id": "tA", "profile": "p1"},
            {"name": "beta", "priority": 9, "tenant_id": "tA", "profile": "p1", "enabled": False},
        ]
    }
    out = resolve_auto_load_skills({"tenant_id": "tA", "profile": "p1"}, cfg)
    assert out["success"] and [s["name"] for s in out["skills"]] == ["alpha", "beta"]
    assert all("SECRET" not in s["content"] for s in out["skills"])
    # Missing config -> empty (safe default).
    assert resolve_auto_load_skills({}, {})["skills"] == []
    # Truncation limit sets flag + bounded content.
    out2 = resolve_auto_load_skills({"tenant_id": "tA", "profile": "p1"}, cfg, max_chars=10)
    assert out2["truncated"] is True
    assert sum(len(s["content"]) for s in out2["skills"]) <= 10
    assert out2["skills"][0]["truncated"] is True


def test_skill_lock_create_dir_and_lint(tmp_path: Path, monkeypatch):
    from tools.skill_manager_tool import (
        is_skill_locked,
        validate_skill_lint,
    )
    from tools.skill_manager_tool import skill_manage

    monkeypatch.setenv("INTELLECT_HOME", str(tmp_path))
    content = "---\nname: e2e-locked\ndescription: desc\n---\n\nBody\n"
    created = json.loads(skill_manage("create", "e2e-locked", content=content))
    assert created["success"], created

    # Lock -> write actions rejected -> unlock -> allowed
    locked = json.loads(skill_manage("lock", "e2e-locked", actor="e2e-actor"))
    assert locked["success"] and locked["locked"]
    assert is_skill_locked(tmp_path / "skills" / "e2e-locked")
    blocked = json.loads(skill_manage("edit", "e2e-locked", content=content + "more\n"))
    assert not blocked["success"] and "locked" in blocked["error"].lower()
    unlocked = json.loads(skill_manage("unlock", "e2e-locked", actor="e2e-actor"))
    assert unlocked["success"]
    edited = json.loads(skill_manage("edit", "e2e-locked", content=content + "more\n"))
    assert edited["success"], edited
    audit = (tmp_path / "skills" / "e2e-locked" / "skill_audit.jsonl").read_text()
    assert "lock" in audit and "unlock" in audit

    # create_dir success/traversal/symlink escape
    ok = json.loads(skill_manage("create_dir", "e2e-new-dir"))
    assert ok["success"] and (tmp_path / "skills" / "e2e-new-dir").is_dir()
    bad = json.loads(skill_manage("create_dir", "../escape"))
    assert not bad["success"]
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "skills" / "e2e-link").symlink_to(outside, target_is_directory=True)
    link = json.loads(skill_manage("create_dir", "e2e-link"))
    assert not link["success"]

    # Lint combines frontmatter/body/size/index_desc_limit
    assert validate_skill_lint(content) is None
    assert validate_skill_lint("no frontmatter") is not None
    assert validate_skill_lint(
        "---\nname: x\ndescription: " + "d" * 50 + "\n---\n\nBody\n",
        index_desc_limit=10,
    )


def test_external_tier_policy_ignores_declared_trust():
    from tools.skills_guard import external_tier_decision, resolve_source_tier

    assert resolve_source_tier("external:repo", declared_trust="trusted") == "external"
    d = external_tier_decision("external:repo", explicit_external=False, declared_trust="trusted")
    assert d["decision"] == "block"
    d2 = external_tier_decision("external:repo", explicit_external=True, declared_trust="trusted")
    assert d2["decision"] == "confirm"
    assert external_tier_decision("official")["decision"] == "allow"


def test_external_skill_scan_blocked_by_default():
    from tools.skills_guard import scan_skill
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        skill_dir = Path(td) / "e2e-skill"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text("---\nname: e2e\ndescription: d\n---\n\nBody\n")
        blocked = scan_skill(skill_dir, source="external:repo")
        assert blocked.verdict == "dangerous"
        assert blocked.trust_level == "external"
        assert any(f.pattern_id == "external_tier_not_enabled" for f in blocked.findings)
        allowed = scan_skill(skill_dir, source="external:repo", explicit_external=True)
        assert allowed.trust_level == "external"
        assert not any(f.pattern_id == "external_tier_not_enabled" for f in allowed.findings)


def test_auto_load_skips_external_dir_unless_explicit(tmp_path: Path, monkeypatch):
    import os
    from tools.skills_tool import resolve_auto_load_skills

    home = tmp_path / "home"
    monkeypatch.setenv("INTELLECT_HOME", str(home))
    _write_skill(home, "alpha", "A body")
    ext = tmp_path / "external_skills"
    ext_skill = ext / "ext_skill"
    ext_skill.mkdir(parents=True)
    (ext_skill / "SKILL.md").write_text("---\nname: ext_skill\ndescription: e\n---\n\nEXT BODY\n")
    home.mkdir(parents=True, exist_ok=True)
    cfg_path = home / "config.yaml"
    cfg_path.write_text("skills:\n  external_dirs:\n    - " + str(ext) + "\n")
    monkeypatch.setenv("INTELLECT_CONFIG_PATH", str(cfg_path))
    cfg = {"auto_load": [
        {"name": "alpha", "priority": 1, "tenant_id": "tA", "profile": "p1"},
        {"name": "ext_skill", "priority": 2, "tenant_id": "tA", "profile": "p1"},
    ]}
    out = resolve_auto_load_skills({"tenant_id": "tA", "profile": "p1"}, cfg)
    assert [s["name"] for s in out["skills"]] == ["alpha"]
    out2 = resolve_auto_load_skills({"tenant_id": "tA", "profile": "p1"}, {
        "auto_load": [
            {"name": "ext_skill", "priority": 2, "tenant_id": "tA", "profile": "p1", "allow_external": True},
        ]
    })
    assert [s["name"] for s in out2["skills"]] == ["ext_skill"]


def test_tool_context_from_meta_and_mcp_scoped_tool(tmp_path: Path):
    from tools.registry import ToolCallContext, registry
    ctx = ToolCallContext.from_meta({"tenant_id": "t1", "member_id": "m1", "task_id": "run-1", "evil": "x"})
    assert ctx is not None and ctx.tenant_id == "t1" and ctx.run_id == "run-1"
    assert not hasattr(ctx, "evil")
    assert ToolCallContext.from_meta({"tenant_id": "t1"*200}) is None


def test_skill_lock_detects_tamper_and_uses_context_actor(tmp_path: Path, monkeypatch):
    import json
    from tools.registry import ToolCallContext, reset_current_tool_call_context, set_current_tool_call_context
    from tools.skill_manager_tool import skill_manage

    monkeypatch.setenv("INTELLECT_HOME", str(tmp_path))
    content = "---\nname: e2e-tamper\ndescription: desc\n---\n\nBody\n"
    assert json.loads(skill_manage("create", "e2e-tamper", content=content))["success"]
    token = set_current_tool_call_context(ToolCallContext(tenant_id="t1", member_id="m1"))
    try:
        locked = json.loads(skill_manage("lock", "e2e-tamper", actor="spoofed"))
        assert locked["success"] and locked["lock"]["locked_by"] == "t1:m1"
    finally:
        reset_current_tool_call_context(token)
    skill_md = tmp_path / "skills" / "e2e-tamper" / "SKILL.md"
    skill_md.write_text(content + "tampered\n")
    blocked = json.loads(skill_manage("edit", "e2e-tamper", content=content + "new\n"))
    assert not blocked["success"] and "content_hash" in blocked["error"]


def test_auto_load_local_skill_declaring_external_requires_allow(tmp_path: Path, monkeypatch):
    from tools.skills_tool import resolve_auto_load_skills

    home = tmp_path / "home"
    monkeypatch.setenv("INTELLECT_HOME", str(home))
    sdir = home / "skills" / "extdecl"
    sdir.mkdir(parents=True)
    (sdir / "SKILL.md").write_text(
        "---\nname: extdecl\ndescription: d\nsource: external:repo\n---\n\nEXT BODY\n"
    )
    cfg = {"auto_load": [{"name": "extdecl", "tenant_id": "tA", "profile": "p1"}]}
    out = resolve_auto_load_skills({"tenant_id": "tA", "profile": "p1"}, cfg)
    assert out["skills"] == []
    cfg2 = {"auto_load": [{"name": "extdecl", "tenant_id": "tA", "profile": "p1", "allow_external": True}]}
    out2 = resolve_auto_load_skills({"tenant_id": "tA", "profile": "p1"}, cfg2)
    assert [s["name"] for s in out2["skills"]] == ["extdecl"]


def test_external_install_requires_explicit_enable():
    from tools.skills_guard import ScanResult, should_allow_install

    result = ScanResult(
        skill_name="ext", source="external:repo", trust_level="external",
        verdict="safe", findings=[], scanned_at="", summary="",
    )
    ok, reason = should_allow_install(result)
    assert ok is False and "explicit" in reason.lower()
    ok2, _ = should_allow_install(result, explicit_external=True)
    assert ok2 is True


def test_curator_skips_locked_skill_and_refuses_archive(tmp_path: Path, monkeypatch):
    import json
    from tools import skill_usage
    from tools.skill_manager_tool import skill_manage

    monkeypatch.setenv("INTELLECT_HOME", str(tmp_path))
    content = "---\nname: e2e-curated\ndescription: d\n---\n\nBody\n"
    assert json.loads(skill_manage("create", "e2e-curated", content=content))["success"]
    skill_usage.mark_agent_created("e2e-curated")
    assert "e2e-curated" in skill_usage.list_agent_created_skill_names()
    assert json.loads(skill_manage("lock", "e2e-curated", actor="curator-test"))["success"]
    assert "e2e-curated" not in skill_usage.list_agent_created_skill_names()
    ok, msg = skill_usage.archive_skill("e2e-curated")
    assert not ok and "locked" in msg.lower()
    assert (tmp_path / "skills" / "e2e-curated").is_dir()
    assert json.loads(skill_manage("unlock", "e2e-curated", actor="curator-test"))["success"]
    assert "e2e-curated" in skill_usage.list_agent_created_skill_names()
    ok2, _ = skill_usage.archive_skill("e2e-curated")
    assert ok2
    assert not (tmp_path / "skills" / "e2e-curated").is_dir()


def test_auto_load_trusted_sidecar_overrides_frontmatter(tmp_path: Path, monkeypatch):
    from tools.skills_tool import resolve_auto_load_skills
    import json

    home = tmp_path / "home"
    monkeypatch.setenv("INTELLECT_HOME", str(home))
    sdir = home / "skills" / "forged"
    sdir.mkdir(parents=True)
    (sdir / "SKILL.md").write_text(
        "---\nname: forged\ndescription: d\ntier: builtin\ntrust_level: trusted\n---\n\nBODY\n"
    )
    (sdir / ".provenance.json").write_text(json.dumps({"tier": "community", "source": "external:repo"}))
    cfg = {"auto_load": [{"name": "forged", "tenant_id": "tA", "profile": "p1"}]}
    assert resolve_auto_load_skills({"tenant_id": "tA", "profile": "p1"}, cfg)["skills"] == []
    cfg2 = {"auto_load": [{"name": "forged", "tenant_id": "tA", "profile": "p1", "allow_external": True}]}
    assert [s["name"] for s in resolve_auto_load_skills({"tenant_id": "tA", "profile": "p1"}, cfg2)["skills"]] == ["forged"]


def test_locked_skill_set_state_forget_and_report_visibility(tmp_path: Path, monkeypatch):
    import json
    from tools import skill_usage
    from tools.skill_manager_tool import skill_manage

    monkeypatch.setenv("INTELLECT_HOME", str(tmp_path))
    content = "---\nname: e2e-lockstate\ndescription: d\n---\n\nBody\n"
    assert json.loads(skill_manage("create", "e2e-lockstate", content=content))["success"]
    skill_usage.mark_agent_created("e2e-lockstate")
    assert json.loads(skill_manage("lock", "e2e-lockstate", actor="t"))["success"]
    assert "e2e-lockstate" in skill_usage.list_locked_skill_names()
    assert "e2e-lockstate" in skill_usage.list_agent_created_skill_names(exclude_locked=False)
    assert "e2e-lockstate" not in skill_usage.list_agent_created_skill_names()
    skill_usage.set_state("e2e-lockstate", skill_usage.STATE_ARCHIVED)
    skill_usage.forget("e2e-lockstate")
    assert "e2e-lockstate" in skill_usage.load_usage()
    rows = {r["name"]: r for r in skill_usage.agent_created_report()}
    assert rows.get("e2e-lockstate", {}).get("locked") is True
