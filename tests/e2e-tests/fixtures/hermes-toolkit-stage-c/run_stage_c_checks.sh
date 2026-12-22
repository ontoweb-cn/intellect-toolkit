#!/usr/bin/env bash
# Hermes Toolkit Stage C (TK-08) checks: supply-chain/integrity, rollback, isolation, audit/list.
# Step 5 baseline expects missing capabilities to FAIL; do not fake passes.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../../.." && pwd)"
PY="$ROOT/.venv/bin/python"
OUT_DIR="$ROOT/tests/e2e-tests/results/hermes-toolkit-stage-c"
mkdir -p "$OUT_DIR"
log() { printf '%s\n' "$*"; }
chk() { if [ "$2" -eq 0 ]; then log "CHECK $1=PASS"; else log "CHECK $1=FAIL"; fi; }
grep_code() { grep -rnE "$1" "${@:2}" 2>/dev/null | grep -vE '^[^:]+:[0-9]+:[[:space:]]*(#|//|/\*|\*)' ; }
has_code() { grep_code "$@" >/dev/null; }
profile_dir() {
  local tag="$1"
  local d
  d="$(mktemp -d "${TMPDIR:-/tmp}/e2e-hermes-toolkit-stage-c-20261222-${tag}-XXXXXX")"
  printf '%s' "$d"
}
cleanup_profile() { [ -n "${1:-}" ] && rm -rf "$1" 2>/dev/null || true; }
cd "$ROOT" || exit 1

run_c01() {
  local out="$OUT_DIR/step5-tk08-c01.log"; local home; home="$(profile_dir c01)"
  : > "$out"
  {
    log "=== Stage C TC-TK-TK08-01 lock/hash/source/verify ($(date -u +%FT%TZ)) ==="
    log "INTELLECT_HOME=$home"
    log "--- 基线：v1 lock 可读 ---"
    INTELLECT_HOME="$home" "$PY" - <<'PY'
import json, pathlib
from tools.skills_hub import HubLockFile
p = pathlib.Path(__import__("os").environ["INTELLECT_HOME"]) / "v1-lock.json"
p.write_text(json.dumps({"version": 1, "installed": {"legacy": {"content_hash": "sha256:abcd"}}}))
data = HubLockFile(p).load()
assert data.get("version") == 1 and "legacy" in data.get("installed", {})
PY
    chk c01_v1_lock_baseline $?
    log "--- 目标能力检查 ---"
    INTELLECT_HOME="$home" "$PY" - <<'PY'
from tools.skills_hub import HubLockFile
import os, pathlib
p = pathlib.Path(os.environ["INTELLECT_HOME"]) / "empty-lock.json"
data = HubLockFile(p).load()
assert data.get("version") == 2, f"expected lock v2 default, got {data.get('version')}"
PY
    chk c01_lock_v2_schema $?
    has_code 'expected_sha256|expected_hash|verify_bundle|verify_expected_hash|check_expected_hash|tier_policy' tools/skills_hub.py
    chk c01_source_hash_tier_validation $?
    has_code 'def verify_skills|def verify_synced_skills|def verify_hub_skills' tools/skills_hub.py tools/skills_sync.py
    chk c01_readonly_verify_api $?
    has_code 'lock_tampered|hash_mismatch|source_mismatch|tier_mismatch' tools/skills_hub.py tools/skills_sync.py
    chk c01_tamper_detection $?
    if has_code 'def verify_skills|def verify_synced_skills' tools/skills_hub.py tools/skills_sync.py; then
      has_code 'def verify_[a-z_]*\(' tools/skills_hub.py tools/skills_sync.py && ! has_code 'httpx\.get' tools/skills_hub.py
      chk c01_verify_no_raw_network $?
    else
      chk c01_verify_no_raw_network 1
    fi
  } >> "$out" 2>&1
  cleanup_profile "$home"; log "wrote $out"
}

run_c02() {
  local out="$OUT_DIR/step5-tk08-c02.log"; local home; home="$(profile_dir c02)"
  : > "$out"
  {
    log "=== Stage C TC-TK-TK08-02 update/backup/rollback/locked ($(date -u +%FT%TZ)) ==="
    log "INTELLECT_HOME=$home"
    log "--- 基线：Stage A 插件/技能锁基础 ---"
    has_code 'def is_skill_locked|def verify_skill_lock' tools/skill_manager_tool.py
    chk c02_content_lock_baseline $?
    log "--- 目标能力检查 ---"
    has_code 'backup_dir|staging|backup_path|create_backup|_backup' tools/skills_hub.py
    chk c02_staging_backup_exists $?
    has_code 'rollback|restore_backup' tools/skills_hub.py
    chk c02_rollback_restore_exists $?
    has_code 'def update_.*skill|def apply_update|update_skill_from_quarantine' tools/skills_hub.py tools/skills_sync.py
    chk c02_update_apply_exists $?
    has_code 'is_skill_locked|verify_skill_lock' tools/skills_hub.py
    chk c02_locked_skill_protection $?
    has_code 'staging|backup' tools/skills_hub.py && ! grep -qE 'shutil\.rmtree\(install_dir\)' tools/skills_hub.py
    chk c02_no_direct_rmtree_overwrite $?
  } >> "$out" 2>&1
  cleanup_profile "$home"; log "wrote $out"
}

run_c03() {
  local out="$OUT_DIR/step5-tk08-c03.log"; local home; home="$(profile_dir c03)"
  : > "$out"
  {
    log "=== Stage C TC-TK-TK08-03 profile isolation/concurrency/SSRF ($(date -u +%FT%TZ)) ==="
    log "INTELLECT_HOME=$home"
    log "--- 基线：当前动态路径入口（skills_tool/skill_usage） ---"
    has_code 'def _skills_dir' tools/skills_tool.py tools/skill_usage.py
    chk c03_dynamic_skills_dir_baseline $?
    log "--- 目标能力检查 ---"
    if ! grep -qE '^SKILLS_DIR = ' tools/skills_hub.py 2>/dev/null && ! grep -qE '^SKILLS_DIR = ' tools/skills_sync.py 2>/dev/null; then
      chk c03_dynamic_profile_paths 0
    else
      chk c03_dynamic_profile_paths 1
    fi
    has_code 'def _skills_dir|def _skills_root|def _hub_paths|get_intellect_home_override' tools/skills_hub.py tools/skills_sync.py
    chk c03_profile_resolver_exists $?
    has_code 'flock|fcntl|file_lock|profile_lock|lock_timeout' tools/skills_hub.py tools/skills_sync.py
    chk c03_profile_file_lock_exists $?
    if has_code '_guarded_http_get' tools/skills_hub.py && ! has_code 'httpx\.get' tools/skills_hub.py; then
      chk c03_ssrf_unified_guard 0
    else
      chk c03_ssrf_unified_guard 1
    fi
    has_code 'is_relative_to\(.*SKILLS|resolve\(\).*is_relative_to|_resolve_lock_install_path' tools/skills_hub.py tools/skills_sync.py
    chk c03_path_escape_guard_baseline $?
  } >> "$out" 2>&1
  cleanup_profile "$home"; log "wrote $out"
}

run_c04() {
  local out="$OUT_DIR/step5-tk08-c04.log"; local home; home="$(profile_dir c04)"
  : > "$out"
  {
    log "=== Stage C TC-TK-TK08-04 scanner fail-closed/audit/list ($(date -u +%FT%TZ)) ==="
    log "INTELLECT_HOME=$home"
    log "--- 基线：Stage A 扫描器/内容锁 ---"
    has_code 'def scan_skill|def scan_file|def should_allow_install' tools/skills_guard.py
    chk c04_scanner_baseline $?
    log "--- 目标能力检查 ---"
    has_code 'scan_skill\(' tools/skills_hub.py
    chk c04_scanner_crash_fail_closed $?
    has_code 'audit\.jsonl|append_audit_event|jsonl' tools/skills_hub.py
    chk c04_structured_audit_jsonl $?
    has_code 'audit.*redact|redact.*audit|sanitize.*audit|audit.*sanitize|AUDIT_REDACT' tools/skills_hub.py
    chk c04_audit_redaction_exists $?
    has_code 'def list_hub_skills|def list_installed_skills|def hub_list_skills|def list_installed_hub_skills|verified_at' tools/skills_hub.py
    chk c04_list_provenance_status $?
    has_code 'audit.*fail|AuditError|audit_write|audit_error' tools/skills_hub.py
    chk c04_audit_failure_behavior $?
  } >> "$out" 2>&1
  cleanup_profile "$home"; log "wrote $out"
}

case "${1:-all}" in
  c01) run_c01 ;;
  c02) run_c02 ;;
  c03) run_c03 ;;
  c04) run_c04 ;;
  all) run_c01; run_c02; run_c03; run_c04 ;;
  *) echo "usage: $0 c01|c02|c03|c04|all"; exit 2 ;;
esac
