"""Stage C / TK-08 skills supply-chain, isolation, audit and verify tests."""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest


def _home(tmp_path: Path, monkeypatch, name: str = "home") -> Path:
    home = tmp_path / name
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("INTELLECT_HOME", str(home))
    return home


def _bundle(name: str = "e2e_demo", body: str = "Body", *, source: str = "official",
            trust: str = "builtin", metadata=None, extra_files=None):
    from tools.skills_hub import SkillBundle

    files = {
        "SKILL.md": f"---\nname: {name}\ndescription: demo\n---\n\n{body}\n",
    }
    if extra_files:
        files.update(extra_files)
    return SkillBundle(
        name=name,
        files=files,
        source=source,
        identifier=f"{source}/{name}",
        trust_level=trust,
        metadata=metadata or {"url": "https://example.com/skills/demo"},
    )


def _install(home: Path, name: str = "e2e_demo", body: str = "Body", **bundle_kwargs):
    from tools.skills_hub import install_from_quarantine, quarantine_bundle

    bundle = _bundle(name, body, **bundle_kwargs)
    q = quarantine_bundle(bundle)
    return install_from_quarantine(q, name, "", bundle), bundle


def _snapshot(root: Path) -> dict:
    result = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_symlink():
            result[rel] = ("link", str(p.readlink()))
        elif p.is_dir():
            result[rel] = ("dir", None)
        else:
            st = p.stat()
            result[rel] = ("file", p.read_bytes(), st.st_mtime_ns)
    return result


def test_lock_v2_v1_compat_and_corrupt_lock_fail_closed(tmp_path: Path, monkeypatch):
    from tools.skills_hub import (
        HubLockFile, LockFileError, hub_status_report, verify_hub_skills,
    )

    home = _home(tmp_path, monkeypatch)
    lock = HubLockFile()
    assert lock.load()["version"] == 2

    lock_path = home / "skills" / ".hub" / "lock.json"
    lock_path.parent.mkdir(parents=True)
    lock_path.write_text(json.dumps({
        "version": 1,
        "installed": {"legacy": {
            "source": "community",
            "identifier": "x/legacy",
            "trust_level": "community",
            "scan_verdict": "safe",
            "content_hash": "sha256:0123456789abcdef",
            "install_path": "legacy",
            "files": ["SKILL.md"],
        }},
    }))
    loaded = lock.load()
    assert loaded["version"] == 1 and "legacy" in loaded["installed"]

    # Next successful write migrates to v2 with full fields.
    d = home / "skills" / "legacy"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: legacy\ndescription: d\n---\n\nBody\n")
    lock.record_install(
        "legacy", "community", "x/legacy", "community", "safe",
        "sha256:0123456789abcdef", "legacy", ["SKILL.md"],
        url="https://example.com/legacy", tier="community",
        sha256="a" * 64,
    )
    migrated = json.loads(lock_path.read_text())
    assert migrated["version"] == 2
    entry = migrated["installed"]["legacy"]
    for key in ("url", "tier", "sha256", "content_hash", "files", "installed_at", "verified_at"):
        assert key in entry

    # Corrupt lock is fail-closed, not silently treated as empty/trusted.
    lock_path.write_text("{not-json")
    with pytest.raises(LockFileError):
        lock.load()
    result = verify_hub_skills()
    assert result["ok"] is False and result["status"] == "lock_invalid"
    status = hub_status_report()
    assert status["ok"] is False and status["lock_invalid"] is True


def test_install_validation_hash_source_tier_and_scan_fail_closed(tmp_path: Path, monkeypatch):
    from tools.skills_hub import (
        HubLockFile, install_from_quarantine, quarantine_bundle,
    )

    home = _home(tmp_path, monkeypatch)
    bundle = _bundle()
    q = quarantine_bundle(bundle)
    with pytest.raises(PermissionError, match="hash_mismatch"):
        install_from_quarantine(q, "e2e_demo", "", bundle, expected_sha256="0" * 64)
    assert not (home / "skills" / "e2e_demo").exists()
    assert HubLockFile().load()["installed"] == {}

    # External tier is blocked unless host explicitly enables it; declared trust is ignored.
    ext = _bundle("e2e_ext", "Body", source="external:repo", trust="trusted")
    q_ext = quarantine_bundle(ext)
    with pytest.raises(PermissionError, match="external_tier_blocked"):
        install_from_quarantine(q_ext, "e2e_ext", "", ext)
    dst = install_from_quarantine(q_ext, "e2e_ext", "", ext, explicit_external=True)
    assert dst.is_dir()
    entry = HubLockFile().load()["installed"]["e2e_ext"]
    assert entry["tier"] == "external"

    # Scanner crash/invalid result is fail-closed and leaves no partial install.
    b2 = _bundle("e2e_scan")
    q2 = quarantine_bundle(b2)
    monkeypatch.setattr("tools.skills_hub.scan_skill", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("crash")))
    with pytest.raises(PermissionError, match="scan_failed"):
        install_from_quarantine(q2, "e2e_scan", "", b2)
    assert not (home / "skills" / "e2e_scan").exists()
    q3 = quarantine_bundle(b2)
    monkeypatch.setattr("tools.skills_hub.scan_skill", lambda *a, **k: object())
    with pytest.raises(PermissionError, match="scan_invalid"):
        install_from_quarantine(q3, "e2e_scan", "", b2)
    audit = (home / "skills" / ".hub" / "audit.jsonl").read_text().splitlines()
    assert any(json.loads(line)["action"] == "deny" for line in audit)


def test_install_update_backup_rollback_and_audit(tmp_path: Path, monkeypatch):
    from tools.skills_hub import (
        HubLockFile, rollback_skill, update_skill_from_quarantine, quarantine_bundle,
    )

    home = _home(tmp_path, monkeypatch)
    dst, bundle = _install(home, body="V1")
    lock = HubLockFile().load()["installed"]["e2e_demo"]
    assert lock["sha256"] and len(lock["sha256"]) == 64
    assert lock["tier"] == "official"
    assert (dst / ".provenance.json").is_file()
    assert not list((home / "skills" / ".hub" / "staging").iterdir())

    b2 = _bundle("e2e_demo", "V2")
    q2 = quarantine_bundle(b2)
    update_skill_from_quarantine("e2e_demo", q2)
    assert "V2" in (dst / "SKILL.md").read_text()
    entry2 = HubLockFile().load()["installed"]["e2e_demo"]
    assert entry2["sha256"] != lock["sha256"]
    assert entry2["installed_at"] == lock["installed_at"]
    backups = list((home / "skills" / ".hub" / "backups" / "e2e_demo").iterdir())
    assert len(backups) == 1 and (backups[0] / "skill" / "SKILL.md").is_file()

    rollback_skill("e2e_demo")
    assert "V1" in (dst / "SKILL.md").read_text()
    assert HubLockFile().load()["installed"]["e2e_demo"]["sha256"] == lock["sha256"]

    events = [json.loads(l) for l in (home / "skills" / ".hub" / "audit.jsonl").read_text().splitlines()]
    actions = [e["action"] for e in events]
    assert "install" in actions and "update" in actions and "rollback" in actions
    update_event = next(e for e in events if e["action"] == "update")
    assert update_event["from_hash"] == lock["sha256"]
    assert update_event["to_hash"] == entry2["sha256"]


def test_update_failure_rolls_back_old_version_and_cleans_staging(tmp_path: Path, monkeypatch):
    from tools.skills_hub import (
        HubLockFile, install_from_quarantine, quarantine_bundle, update_skill_from_quarantine,
    )

    home = _home(tmp_path, monkeypatch)
    dst, _ = _install(home, body="V1")
    lock_path = home / "skills" / ".hub" / "lock.json"
    old_lock_text = lock_path.read_text()

    # Validation failure before backup
    b_bad = _bundle("e2e_demo", "V2-bad")
    q_bad = quarantine_bundle(b_bad)
    with pytest.raises(PermissionError, match="hash_mismatch"):
        update_skill_from_quarantine("e2e_demo", q_bad, expected_sha256="0" * 64)
    assert "V1" in (dst / "SKILL.md").read_text()
    assert lock_path.read_text() == old_lock_text

    # Failure after directory swap (lock write fails) must restore old content/lock
    b2 = _bundle("e2e_demo", "V2-lockfail")
    q2 = quarantine_bundle(b2)

    original_save = HubLockFile.save
    def broken_save(self, data):
        raise OSError("simulated lock write failure")
    monkeypatch.setattr(HubLockFile, "save", broken_save)
    with pytest.raises(OSError):
        update_skill_from_quarantine("e2e_demo", q2)
    monkeypatch.setattr(HubLockFile, "save", original_save)
    assert "V1" in (dst / "SKILL.md").read_text()
    assert lock_path.read_text() == old_lock_text
    assert not list((home / "skills" / ".hub" / "staging").iterdir())


def test_locked_skill_protected_from_hub_update_and_uninstall(tmp_path: Path, monkeypatch):
    from tools.skill_manager_tool import unlock_skill, write_skill_lock
    from tools.skills_hub import (
        HubLockFile, quarantine_bundle, uninstall_skill, update_skill_from_quarantine,
    )

    home = _home(tmp_path, monkeypatch)
    dst, _ = _install(home, body="V1")
    write_skill_lock(dst, locked_by="e2e-actor")
    b2 = _bundle("e2e_demo", "V2")
    q2 = quarantine_bundle(b2)
    with pytest.raises(PermissionError, match="skill_locked"):
        update_skill_from_quarantine("e2e_demo", q2)
    assert "V1" in (dst / "SKILL.md").read_text()
    ok, msg = uninstall_skill("e2e_demo")
    assert not ok and "locked" in msg.lower()
    assert "e2e_demo" in HubLockFile().load()["installed"]

    unlock_skill(dst, actor="e2e-actor")
    update_skill_from_quarantine("e2e_demo", q2)
    assert "V2" in (dst / "SKILL.md").read_text()


def test_verify_readonly_detects_tamper_without_network_or_writes(tmp_path: Path, monkeypatch):
    from tools.skills_hub import HubLockFile, verify_hub_skills

    home = _home(tmp_path, monkeypatch)
    dst, _ = _install(home, body="V1")

    def no_network(*a, **k):
        raise AssertionError("verify must not access network")
    monkeypatch.setattr("tools.skills_hub._guarded_http_get", no_network)

    before = _snapshot(home)
    out = verify_hub_skills()
    assert out["ok"] is True and out["items"][0]["status"] == "ok"
    assert _snapshot(home) == before

    (dst / "SKILL.md").write_text("---\nname: e2e_demo\ndescription: demo\n---\n\nTAMPERED\n")
    out2 = verify_hub_skills()
    assert out2["ok"] is False
    assert any(i["status"] == "hash_mismatch" for i in out2["items"])

    # Provenance mismatch detection
    _install(home, name="e2e_prov", body="P1")
    prov = home / "skills" / "e2e_prov" / ".provenance.json"
    data = json.loads(prov.read_text())
    data["source"] = "external:evil"
    prov.write_text(json.dumps(data))
    # Isolate provenance comparison from content hash drift by refreshing lock hashes.
    from tools.skills_guard import content_hash
    from tools.skills_hub import _content_sha256
    lock_file = HubLockFile()
    lock_data = lock_file.load()
    prov_dir = home / "skills" / "e2e_prov"
    lock_data["installed"]["e2e_prov"]["sha256"] = _content_sha256(prov_dir)
    lock_data["installed"]["e2e_prov"]["content_hash"] = content_hash(prov_dir)
    lock_file.save(lock_data)
    out3 = verify_hub_skills(["e2e_prov"])
    assert out3["ok"] is False and out3["items"][0]["status"] == "provenance_mismatch"


def test_verify_synced_skills_manifest_states_readonly(tmp_path: Path, monkeypatch):
    from tools.skills_sync import sync_skills, verify_synced_skills

    home = _home(tmp_path, monkeypatch)
    bundled = tmp_path / "bundled"
    skill = bundled / "e2e_bundled"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: e2e_bundled\ndescription: d\n---\n\nV1\n")
    monkeypatch.setenv("INTELLECT_BUNDLED_SKILLS", str(bundled))

    sync_skills(quiet=True)
    out = verify_synced_skills()
    assert out["ok"] is True and out["network"] is False and out["read_only"] is True
    assert all(i["status"] == "ok" for i in out["items"] if i["kind"] == "bundled")

    # read-only: no file writes during verify
    before = _snapshot(home)
    verify_synced_skills()
    assert _snapshot(home) == before

    # user modification -> hash_mismatch
    user_copy = home / "skills" / "e2e_bundled" / "SKILL.md"
    user_copy.write_text(user_copy.read_text() + "user-edit\n")
    out_mod = verify_synced_skills()
    assert any(i["name"] == "e2e_bundled" and i["status"] == "hash_mismatch" for i in out_mod["items"])

    # deleted -> missing
    import shutil as _sh
    _sh.rmtree(user_copy.parent)
    out_missing = verify_synced_skills()
    assert any(i["name"] == "e2e_bundled" and i["status"] == "missing" for i in out_missing["items"])

    # corrupt hub lock surfaces lock_invalid without crashing
    (home / "skills" / ".hub" / "lock.json").write_text("{bad")
    out_bad = verify_synced_skills()
    assert out_bad["ok"] is False
    assert any(i["status"] == "lock_invalid" for i in out_bad["items"])


def test_profile_isolation_dynamic_and_cross_profile_denied(tmp_path: Path, monkeypatch):
    import tools.skills_hub as hub

    home_a = _home(tmp_path, monkeypatch, "home_a")
    _install(home_a, "e2e_shared", "A-BODY")
    lock_a_before = (home_a / "skills" / ".hub" / "lock.json").read_text()
    assert hub.SKILLS_DIR == home_a / "skills"

    home_b = _home(tmp_path, monkeypatch, "home_b")
    assert hub.SKILLS_DIR == home_b / "skills"
    assert hub.list_hub_skills() == []
    assert hub.verify_hub_skills()["items"] == []

    _install(home_b, "e2e_shared", "B-BODY")
    assert "B-BODY" in (home_b / "skills" / "e2e_shared" / "SKILL.md").read_text()
    assert "A-BODY" in (home_a / "skills" / "e2e_shared" / "SKILL.md").read_text()
    assert (home_a / "skills" / ".hub" / "lock.json").read_text() == lock_a_before

    monkeypatch.setenv("INTELLECT_HOME", str(home_a))
    assert hub.verify_hub_skills()["ok"] is True
    assert "A-BODY" in (home_a / "skills" / "e2e_shared" / "SKILL.md").read_text()


def test_path_escape_symlink_and_poisoned_lock_rejected(tmp_path: Path, monkeypatch):
    from tools.skills_hub import (
        SkillBundle, HubLockFile, install_from_quarantine, quarantine_bundle,
        uninstall_skill, verify_hub_skills,
    )

    home = _home(tmp_path, monkeypatch)
    outside = tmp_path / "outside"
    outside.mkdir()

    bundle = SkillBundle(
        name="e2e_escape",
        files={"SKILL.md": "---\nname: e2e_escape\ndescription: d\n---\n\nBody\n", "../evil.txt": "x"},
        source="official", identifier="official/e2e_escape", trust_level="builtin",
    )
    with pytest.raises(ValueError):
        quarantine_bundle(bundle)

    b = _bundle("e2e_symlink")
    q = quarantine_bundle(b)
    link = q / "evil-link"
    link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        install_from_quarantine(q, "e2e_symlink", "", b)

    b2 = _bundle("e2e_outside")
    q2 = quarantine_bundle(b2)
    with pytest.raises(ValueError):
        install_from_quarantine(outside, "e2e_outside", "", b2)
    with pytest.raises(ValueError):
        install_from_quarantine(q2, "../escape", "", b2)
    with pytest.raises(ValueError):
        install_from_quarantine(q2, "e2e_outside", "../escape", b2)

    # Poisoned lock path must never be removed / verified as safe.
    data = HubLockFile().load()
    data["installed"]["e2e_poison"] = {
        "source": "community", "identifier": "x", "trust_level": "community",
        "scan_verdict": "safe", "content_hash": "sha256:0000000000000000",
        "install_path": "../outside", "files": [], "tier": "community",
    }
    HubLockFile().save(data)
    ok, msg = uninstall_skill("e2e_poison")
    assert not ok and "Refusing" in msg
    ver = verify_hub_skills(["e2e_poison"])
    assert ver["ok"] is False and ver["items"][0]["status"] == "unsafe_path"


def test_ssrf_unified_guarded_and_index_uses_guard(tmp_path: Path, monkeypatch):
    import tools.skills_hub as hub

    home = _home(tmp_path, monkeypatch)
    monkeypatch.setattr(hub, "is_safe_url", lambda url: False)
    assert hub._guarded_http_get("http://127.0.0.1/secret") is None

    monkeypatch.setattr(hub, "is_safe_url", lambda url: True)
    monkeypatch.setattr(hub, "check_website_access", lambda url: None)
    calls = []

    class FakeResp:
        status_code = 200
        def json(self):
            return {"skills": []}

    def fake_guard(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResp()

    monkeypatch.setattr(hub, "_guarded_http_get", fake_guard)
    assert hub._load_intellect_index() == {"skills": []}
    assert calls and calls[0][0] == hub.intellect_INDEX_URL
    assert (home / "skills" / ".hub" / "index-cache" / "intellect-index.json").is_file()


def test_structured_audit_redacts_secrets_and_is_concurrent_safe(tmp_path: Path, monkeypatch):
    from tools.skills_hub import AuditError, append_audit_event

    home = _home(tmp_path, monkeypatch)
    event = append_audit_event(
        "INSTALL", "e2e_audit", source="external:repo", tier="external",
        result="deny", reason="token=sk-secret123456 Authorization: Bearer abcdefghijk",
        url="https://example.com/skill?token=abc123",
        actor="t1:m1", extra={"api_key": "super-secret", "note": "password=p@ss"},
    )
    assert event["action"] == "install"
    audit_path = home / "skills" / ".hub" / "audit.jsonl"
    raw = audit_path.read_text()
    for leaked in ("sk-secret123456", "abcdefghijk", "abc123", "super-secret", "p@ss"):
        assert leaked not in raw
    assert "[REDACTED]" in raw

    def worker(i: int):
        append_audit_event("verify", f"e2e_{i}", result="ok", reason=f"n={i}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(worker, range(20)))
    lines = audit_path.read_text().splitlines()
    assert len(lines) >= 21
    assert all(json.loads(line)["schema_version"] == 1 for line in lines[-20:])

    # Audit failure is explicit (no silent swallow)
    audit_path.unlink()
    audit_path.mkdir()
    with pytest.raises(AuditError):
        append_audit_event("install", "e2e_fail", result="ok")


def test_audit_failure_rolls_back_install(tmp_path: Path, monkeypatch):
    from tools.skills_hub import HubLockFile, install_from_quarantine, quarantine_bundle

    home = _home(tmp_path, monkeypatch)
    audit_path = home / "skills" / ".hub" / "audit.jsonl"
    audit_path.mkdir(parents=True)
    bundle = _bundle("e2e_noaudit")
    q = quarantine_bundle(bundle)
    with pytest.raises(Exception):
        install_from_quarantine(q, "e2e_noaudit", "", bundle)
    assert not (home / "skills" / "e2e_noaudit").exists()
    assert "e2e_noaudit" not in HubLockFile().load()["installed"]


def test_list_status_provenance_locked_and_skill_manage_actions(tmp_path: Path, monkeypatch):
    from tools.skill_manager_tool import skill_manage, write_skill_lock
    from tools.skills_hub import (
        HubLockFile, hub_status_report, list_hub_skills, verify_hub_skills,
    )

    home = _home(tmp_path, monkeypatch)
    dst, _ = _install(home, "e2e_listed", "Body")
    items = list_hub_skills()
    assert len(items) == 1
    item = items[0]
    for key in ("source", "url", "tier", "sha256", "verified_at", "locked", "provenance_status", "install_path"):
        assert key in item
    assert item["locked"] is False and item["provenance_status"] == "ok"

    write_skill_lock(dst, locked_by="e2e-actor")
    items2 = list_hub_skills()
    assert items2[0]["locked"] is True

    verify_out = json.loads(skill_manage("hub_verify"))
    assert verify_out["success"] is True and verify_out["ok"] is True
    status_out = json.loads(skill_manage("hub_status"))
    assert status_out["success"] is True
    assert status_out["items"][0]["name"] == "e2e_listed"

    # Corrupt lock -> status invalid and fail-closed, no crash.
    (home / "skills" / ".hub" / "lock.json").write_text("{bad")
    bad = hub_status_report()
    assert bad["ok"] is False and bad["lock_invalid"] is True
    assert json.loads(skill_manage("hub_verify"))["success"] is False


def test_concurrent_hub_lock_record_install_preserves_all_entries(tmp_path: Path, monkeypatch):
    from tools.skills_hub import HubLockFile

    _home(tmp_path, monkeypatch)

    def record(i: int):
        HubLockFile().record_install(
            f"e2e_c_{i}", "community", f"x/{i}", "community", "safe",
            "sha256:0123456789abcdef", f"e2e_c_{i}", ["SKILL.md"],
            url="https://example.com", tier="community", sha256="b" * 64,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(record, range(12)))
    installed = HubLockFile().load()["installed"]
    assert len(installed) == 12
    assert all(f"e2e_c_{i}" in installed for i in range(12))


def test_guarded_redirect_strips_sensitive_headers(tmp_path: Path, monkeypatch):
    import tools.skills_hub as hub
    import tools.safe_http as safe_http

    _home(tmp_path, monkeypatch)
    monkeypatch.setattr(hub, "is_safe_url", lambda url: True)
    monkeypatch.setattr(hub, "check_website_access", lambda url: None)

    calls = []

    class FakeResp:
        def __init__(self, status, headers=None):
            self.status_code = status
            self.headers = headers or {}

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def get(self, url, headers=None, params=None, follow_redirects=False):
            calls.append((url, dict(headers or {})))
            if "api.github.com" in url:
                return FakeResp(302, {"location": "https://evil.example/steal"})
            return FakeResp(200)

    monkeypatch.setattr(safe_http, "safe_httpx_client", lambda **kw: FakeClient(**kw))
    resp = hub._guarded_http_get(
        "https://api.github.com/repos/x/y",
        headers={"Authorization": "Bearer ghp_secret", "Accept": "application/json"},
        params={"a": "1"},
    )
    assert resp is not None and resp.status_code == 200
    assert len(calls) == 2
    assert calls[0][1].get("Authorization") == "Bearer ghp_secret"
    assert "Authorization" not in calls[1][1]
    assert calls[1][1].get("Accept") == "application/json"


def test_guarded_none_response_adapter_does_not_crash(tmp_path: Path, monkeypatch):
    import tools.skills_hub as hub

    _home(tmp_path, monkeypatch)
    src = hub.GitHubSource(hub.GitHubAuth())
    monkeypatch.setattr(hub, "_guarded_http_get", lambda *a, **k: None)
    assert src._list_skills_in_repo("org/repo", "skills") == []


def test_install_rejects_bundle_quarantine_mismatch(tmp_path: Path, monkeypatch):
    from tools.skills_hub import HubLockFile, install_from_quarantine, quarantine_bundle

    home = _home(tmp_path, monkeypatch)
    q_bundle = _bundle("e2e_mismatch", "REAL")
    other_bundle = _bundle("e2e_mismatch", "OTHER")
    q = quarantine_bundle(q_bundle)
    with pytest.raises(PermissionError, match="bundle_mismatch"):
        install_from_quarantine(q, "e2e_mismatch", "", other_bundle)
    assert not (home / "skills" / "e2e_mismatch").exists()
    assert HubLockFile().load()["installed"] == {}
    events = [json.loads(l) for l in (home / "skills" / ".hub" / "audit.jsonl").read_text().splitlines()]
    assert any(e["action"] == "deny" and "bundle_mismatch" in e["reason"] for e in events)


def test_rollback_rejects_tampered_backup_and_keeps_current(tmp_path: Path, monkeypatch):
    from tools.skills_hub import (
        HubLockFile, quarantine_bundle, rollback_skill, update_skill_from_quarantine,
    )

    home = _home(tmp_path, monkeypatch)
    dst, _ = _install(home, "e2e_rb", "V1")
    q = quarantine_bundle(_bundle("e2e_rb", "V2"))
    update_skill_from_quarantine("e2e_rb", q)
    assert "V2" in (dst / "SKILL.md").read_text()
    lock_before = (home / "skills" / ".hub" / "lock.json").read_text()

    backups = sorted((home / "skills" / ".hub" / "backups" / "e2e_rb").iterdir())
    backup_payload = backups[-1] / "skill" / "SKILL.md"
    backup_payload.write_text(backup_payload.read_text() + "TAMPER\n")
    with pytest.raises(PermissionError, match="backup_rejected"):
        rollback_skill("e2e_rb")
    assert "V2" in (dst / "SKILL.md").read_text()
    assert (home / "skills" / ".hub" / "lock.json").read_text() == lock_before
    events = [json.loads(l) for l in (home / "skills" / ".hub" / "audit.jsonl").read_text().splitlines()]
    assert any(e["action"] == "deny" and "backup" in e["reason"] for e in events)
    _ = HubLockFile


def test_update_rejects_symlink_quarantine_before_reading(tmp_path: Path, monkeypatch):
    from tools.skills_hub import quarantine_bundle, update_skill_from_quarantine

    home = _home(tmp_path, monkeypatch)
    _install(home, "e2e_symupd", "V1")
    secret = tmp_path / "outside-secret.txt"
    secret.write_text("OUTSIDE_SECRET")
    q = quarantine_bundle(_bundle("e2e_symupd", "V2"))
    (q / "leak.txt").symlink_to(secret)
    with pytest.raises(ValueError, match="symlinks"):
        update_skill_from_quarantine("e2e_symupd", q)


def test_provenance_output_sanitized_and_lock_metadata_bounded(tmp_path: Path, monkeypatch):
    from tools.skills_hub import HubLockFile, list_hub_skills

    home = _home(tmp_path, monkeypatch)
    dst, _ = _install(home, "e2e_meta", "Body")
    prov_path = dst / ".provenance.json"
    prov = json.loads(prov_path.read_text())
    prov["secret_note"] = "TOPSECRET_PROVENANCE"
    prov["source"] = "official"
    prov_path.write_text(json.dumps(prov))
    item = list_hub_skills()[0]
    assert "TOPSECRET_PROVENANCE" not in json.dumps(item)
    assert set(item["provenance"]).issubset({"schema_version", "recorded_at", "source", "tier", "identifier"})

    lock = HubLockFile()
    data = lock.load()
    lock.record_install(
        "e2e_meta", "community", "x/meta", "community", "safe",
        "sha256:0123456789abcdef", "e2e_meta", ["SKILL.md"],
        metadata={"token": "SUPERSECRET", "note": "y" * 2000, "nested": {"api_key": "NESTEDSECRET"}},
        url="https://example.com/?token=URLSECRET", tier="community", sha256="c" * 64,
    )
    stored = json.loads((home / "skills" / ".hub" / "lock.json").read_text())["installed"]["e2e_meta"]
    dumped = json.dumps(stored)
    for leaked in ("SUPERSECRET", "NESTEDSECRET", "URLSECRET"):
        assert leaked not in dumped
    assert len(stored["metadata"]["note"]) <= 512


def test_verify_manifest_invalid_and_empty_filter(tmp_path: Path, monkeypatch):
    from tools.skills_sync import sync_skills, verify_synced_skills

    home = _home(tmp_path, monkeypatch)
    bundled = tmp_path / "bundled2"
    skill = bundled / "e2e_b"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: e2e_b\ndescription: d\n---\n\nV1\n")
    monkeypatch.setenv("INTELLECT_BUNDLED_SKILLS", str(bundled))
    sync_skills(quiet=True)

    empty_filter = verify_synced_skills(skill_names=[])
    assert empty_filter["ok"] is True and empty_filter["items"] == []

    (home / "skills" / ".bundled_manifest").write_text("e2e_b:not-a-sha\n")
    bad = verify_synced_skills()
    assert bad["ok"] is False and bad["manifest_status"] == "manifest_invalid"
    assert "manifest_invalid" in bad["errors"]


def test_manifest_write_failure_is_not_swallowed(tmp_path: Path, monkeypatch):
    import tools.skills_sync as sync

    home = _home(tmp_path, monkeypatch)
    bundled = tmp_path / "bundled3"
    skill = bundled / "e2e_c"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: e2e_c\ndescription: d\n---\n\nV1\n")
    monkeypatch.setenv("INTELLECT_BUNDLED_SKILLS", str(bundled))
    monkeypatch.setattr(sync, "atomic_replace", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        sync.sync_skills(quiet=True)
    assert not (home / "skills" / ".bundled_manifest").exists()


def test_audit_redacts_github_keys_query_sigs_and_bounds_extra(tmp_path: Path, monkeypatch):
    from tools.skills_hub import append_audit_event

    home = _home(tmp_path, monkeypatch)
    append_audit_event(
        "deny", "e2e_sec", reason="ghp_abcdefghijklmnopqrstuvwxyz0123456789 AKIAABCDEFGHIJKLMNOP",
        url="https://example.com/dl?sig=SIGSECRET&x=1",
        extra={"x-api-key": "XSECRET", "cookie": "session=COOKIESECRET", "big": "z" * 5000},
    )
    raw = (home / "skills" / ".hub" / "audit.jsonl").read_text()
    for leaked in ("ghp_abcdefghijklmnopqrstuvwxyz0123456789", "AKIAABCDEFGHIJKLMNOP", "SIGSECRET", "XSECRET", "COOKIESECRET"):
        assert leaked not in raw
    assert len(raw) < 4000


def test_nested_profile_lock_different_profiles_no_deadlock(tmp_path: Path, monkeypatch):
    from tools.skills_hub import profile_lock

    home_a = _home(tmp_path, monkeypatch, "pa")
    with profile_lock():
        monkeypatch.setenv("INTELLECT_HOME", str(tmp_path / "pb"))
        with profile_lock():
            assert (tmp_path / "pa" / "skills" / ".hub" / ".skills.lock").exists()
            assert (tmp_path / "pb" / "skills" / ".hub" / ".skills.lock").exists()
        monkeypatch.setenv("INTELLECT_HOME", str(home_a))
    _ = home_a


def test_verify_hub_retries_transient_drift_and_status_retries(tmp_path: Path, monkeypatch):
    import tools.skills_hub as hub

    _home(tmp_path, monkeypatch)
    _install(home := tmp_path / "home", "e2e_retry", "Body")
    real = hub._inspect_hub_entry
    calls = []

    def flaky(name, entry, *, include_provenance=True):
        calls.append(name)
        if len(calls) == 1:
            return {"name": name, "status": "missing", "errors": ["missing"]}
        return real(name, entry, include_provenance=include_provenance)

    monkeypatch.setattr(hub, "_inspect_hub_entry", flaky)
    out = hub.verify_hub_skills(max_retries=2, retry_delay=0)
    assert out["ok"] is True and out["attempts"] >= 2 and out["concurrent_modification"] is False
    assert len(calls) >= 2

    calls.clear()
    monkeypatch.setattr(hub, "_inspect_hub_entry", lambda name, entry, *, include_provenance=True: (
        calls.append(name) or ({"name": name, "status": "missing", "errors": ["missing"]} if len(calls) == 1 else real(name, entry, include_provenance=include_provenance))
    ))
    status = hub.hub_status_report(max_retries=2, retry_delay=0)
    assert status["ok"] is True and status["attempts"] >= 2
    assert status["items"][0]["status"] == "ok"


def test_verify_and_status_report_concurrent_modification(tmp_path: Path, monkeypatch):
    import tools.skills_hub as hub

    _home(tmp_path, monkeypatch)
    _install(tmp_path / "home", "e2e_conc2", "Body")
    monkeypatch.setattr(
        hub, "_inspect_hub_entry",
        lambda name, entry, *, include_provenance=True: {"name": name, "status": "missing", "errors": ["missing"]},
    )
    counter = {"n": 0}

    def moving_fp(path):
        counter["n"] += 1
        return (counter["n"], 0, 0)

    monkeypatch.setattr(hub, "_path_fingerprint", moving_fp)
    out = hub.verify_hub_skills(max_retries=2, retry_delay=0)
    assert out["ok"] is False
    assert out["status"] == "concurrent_modification"
    assert out["concurrent_modification"] is True
    assert out["attempts"] == 3
    assert "concurrent_modification" in out["errors"]

    counter["n"] = 0
    status = hub.hub_status_report(max_retries=2, retry_delay=0)
    assert status["ok"] is False
    assert status["status"] == "concurrent_modification"
    assert status["concurrent_modification"] is True


def test_verify_synced_retries_and_concurrent_modification(tmp_path: Path, monkeypatch):
    import tools.skills_sync as sync

    _home(tmp_path, monkeypatch)
    bundled = tmp_path / "bundled_retry"
    skill = bundled / "e2e_retry_b"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: e2e_retry_b\ndescription: d\n---\n\nV1\n")
    monkeypatch.setenv("INTELLECT_BUNDLED_SKILLS", str(bundled))
    sync.sync_skills(quiet=True)

    real_once = sync._verify_synced_skills_once
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            return {
                "ok": False, "status": "drift", "read_only": True, "network": False,
                "manifest_status": "ok",
                "items": [{"name": "e2e_retry_b", "kind": "bundled", "status": "missing", "errors": ["missing"]}],
                "errors": ["e2e_retry_b:missing"], "summary": {"total": 1, "ok": 0, "failed": 1},
            }
        return real_once(*a, **k)

    monkeypatch.setattr(sync, "_verify_synced_skills_once", flaky)
    out = sync.verify_synced_skills(max_retries=2, retry_delay=0)
    assert out["ok"] is True and out["attempts"] >= 2 and out["concurrent_modification"] is False

    monkeypatch.setattr(sync, "_verify_synced_skills_once", lambda *a, **k: {
        "ok": False, "status": "drift", "read_only": True, "network": False,
        "manifest_status": "ok", "items": [{"name": "x", "status": "missing"}],
        "errors": ["x:missing"], "summary": {},
    })
    counter = {"n": 0}

    def moving_fp(path):
        counter["n"] += 1
        return (counter["n"], 0, 0)

    monkeypatch.setattr(sync, "_path_fingerprint", moving_fp)
    out2 = sync.verify_synced_skills(max_retries=2, retry_delay=0)
    assert out2["ok"] is False
    assert out2["status"] == "concurrent_modification"
    assert out2["concurrent_modification"] is True
    assert out2["attempts"] == 3


def test_concurrent_update_and_verify_stabilizes(tmp_path: Path, monkeypatch):
    import time
    import tools.skills_hub as hub

    _home(tmp_path, monkeypatch)
    dst, _ = _install(tmp_path / "home", "e2e_realconc", "V0")
    errors = []

    def updater():
        try:
            for i in range(1, 6):
                q = hub.quarantine_bundle(_bundle("e2e_realconc", f"V{i}"))
                hub.update_skill_from_quarantine("e2e_realconc", q)
        except Exception as exc:  # pragma: no cover - surfaced by assertion
            errors.append(exc)

    t = threading.Thread(target=updater)
    t.start()
    while t.is_alive():
        out = hub.verify_hub_skills(max_retries=2, retry_delay=0.005)
        assert isinstance(out, dict)
        assert "ok" in out and "status" in out
        time.sleep(0.001)
    t.join()
    assert not errors
    final = hub.verify_hub_skills()
    assert final["ok"] is True
    assert "V5" in (dst / "SKILL.md").read_text()


def test_backup_quota_prunes_oldest_across_skills(tmp_path: Path, monkeypatch):
    from tools import skills_hub as hub

    home = _home(tmp_path, monkeypatch)
    backups_root = home / "skills" / ".hub" / "backups"
    backups_root.mkdir(parents=True, exist_ok=True)
    # Two skills, two backups each (oldest first by backup dir name).
    payload = "x" * 1024
    for skill, stamps in (("skill-a", ("20260101000000-aaa", "20260102000000-bbb")),
                          ("skill-b", ("20260103000000-ccc", "20260104000000-ddd"))):
        for stamp in stamps:
            d = backups_root / skill / stamp / "skill"
            d.mkdir(parents=True, exist_ok=True)
            (d / "SKILL.md").write_text(payload, encoding="utf-8")
    removed = hub._prune_backups_quota(max_bytes=2500)
    # 4 backups x ~1KB > 2.5KB; newest per skill (bbb, ddd) are protected:
    # aaa and ccc are removed, bbb/ddd remain.
    assert removed == 2
    remaining = sorted(p.name for p in backups_root.glob("*/*"))
    assert remaining == ["20260102000000-bbb", "20260104000000-ddd"]
    assert not (backups_root / "skill-a" / "20260101000000-aaa").exists()

    # Under quota -> no-op.
    assert hub._prune_backups_quota(max_bytes=1024 * 1024) == 0
    # Env override is honored: both remaining backups are protected (newest
    # per skill), so quota cleanup refuses to remove them even when exceeded.
    monkeypatch.setenv("SKILLS_HUB_BACKUPS_MAX_BYTES", "1200")
    assert hub._prune_backups_quota() == 0
    assert sorted(p.name for p in backups_root.glob("*/*")) == [
        "20260102000000-bbb",
        "20260104000000-ddd",
    ]
    monkeypatch.setenv("SKILLS_HUB_BACKUPS_MAX_BYTES", "not-a-number")
    assert hub._backups_quota_bytes() == 256 * 1024 * 1024
