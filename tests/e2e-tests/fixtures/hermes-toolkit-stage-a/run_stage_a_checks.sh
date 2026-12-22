#!/usr/bin/env bash
# Hermes Toolkit Stage A (TK-01/TK-03/TK-06) pre-fix baseline checks.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../../.." && pwd)"
OUT_DIR="$ROOT/tests/e2e-tests/results/hermes-toolkit-stage-a"
mkdir -p "$OUT_DIR"
log() { printf '%s\n' "$*"; }
chk() { if [ "$2" -eq 0 ]; then log "CHECK $1=PASS"; else log "CHECK $1=FAIL"; fi; }
cd "$ROOT" || exit 1

run_tk01() {
  local out="$OUT_DIR/step5-tk01.log"; : > "$out"
  {
    log "=== Stage A TK-01 元数据/上下文 ($(date -u +%FT%TZ)) ==="
    log "--- 基线：工具数量/旧测试 ---"
    uv run python - <<'PY'
import sys
sys.path.insert(0,'.')
from tools.registry import discover_builtin_tools, registry
discover_builtin_tools()
print('registered_tools=', len(registry._tools))
PY
    uv run python - <<'PY' > /dev/null
import sys
sys.path.insert(0,'.')
from tools.registry import discover_builtin_tools, registry
discover_builtin_tools()
assert len(registry._tools) == 75
PY
    chk tk01_tool_count_baseline_75 $?
    uv run --extra dev pytest -q -m "not e2e"
    chk tk01_existing_tests $?
    log "--- 目标能力检查 ---"
    [ "$(grep -cE 'risk_level|requires_scope|schema_version|side_effect|default_enabled' tools/registry.py)" -gt 0 ]
    chk tk01_metadata_fields_in_registry $?
    [ "$(grep -c 'def describe_tools' tools/registry.py)" -gt 0 ]
    chk tk01_describe_tools_exists $?
    [ "$(grep -rnE 'ToolCallContext|SCOPE_CONTEXT_REQUIRED' tools python_tool_server intellect_toolkit | wc -l | tr -d ' ')" -gt 0 ]
    chk tk01_tool_call_context_exists $?
    [ "$(grep -rnE 'risk_level=.(high|low|medium|unknown)' tools --include='*.py' | wc -l | tr -d ' ')" -gt 0 ]
    chk tk01_dangerous_tools_explicit_metadata $?
  } >> "$out" 2>&1
  log "wrote $out"
}

run_tk03() {
  local out="$OUT_DIR/step5-tk03.log"; : > "$out"
  {
    log "=== Stage A TK-03 插件清单 2.0/准入 ($(date -u +%FT%TZ)) ==="
    log "--- 基线 ---"
    uv run python - <<'PY'
from intellect_toolkit.plugin_host import _parse_manifest
print('plugin_host_parse_manifest_available=', callable(_parse_manifest))
PY
    [ "$(grep -c 'def _parse_manifest' intellect_toolkit/plugin_host.py)" -gt 0 ]
    chk tk03_legacy_plugin_parse_present $?
    log "--- 目标能力检查 ---"
    [ "$(grep -cE 'schema_version|tier|sha256|requires_dependencies|min_host_version|data_flow|config_schema' intellect_toolkit/plugin_host.py)" -gt 0 ]
    chk tk03_manifest_v2_fields_present $?
    [ -f intellect_toolkit/plugin_validate.py ]
    chk tk03_validator_module_exists $?
    [ "$(grep -rlE '^(schema_version|tier):' plugins --include='plugin.yaml' 2>/dev/null | wc -l | tr -d ' ')" -gt 0 ]
    chk tk03_bundled_plugin_yaml_v2 $?
    [ "$(grep -rnE 'plugin_validate|validate_plugin' intellect_toolkit python_tool_server --include='*.py' | wc -l | tr -d ' ')" -gt 0 ]
    chk tk03_validator_wired $?
  } >> "$out" 2>&1
  log "wrote $out"
}

run_tk06() {
  local out="$OUT_DIR/step5-tk06.log"; : > "$out"
  {
    log "=== Stage A TK-06 技能治理 ($(date -u +%FT%TZ)) ==="
    log "--- 基线 ---"
    [ -f tools/skills_guard.py ] && [ -f tools/skill_provenance.py ]
    chk tk06_existing_skills_guard_present $?
    log "--- 目标能力检查 ---"
    [ "$(grep -rn 'resolve_auto_load_skills' tools intellect_toolkit --include='*.py' | wc -l | tr -d ' ')" -gt 0 ]
    chk tk06_resolve_auto_load_skills_exists $?
    [ "$(grep -rnE '\.lock\.json|"locked_by"|locked_at' tools/skills_tool.py tools/skill_manager_tool.py tools/skills_guard.py tools/skills_hub.py intellect_toolkit/config.py 2>/dev/null | wc -l | tr -d ' ')" -gt 0 ]
    chk tk06_lock_file_exists $?
    [ "$(grep -rn 'create_dir' tools/skills_tool.py tools/skill_manager_tool.py tools/skills_hub.py --include='*.py' | wc -l | tr -d ' ')" -gt 0 ]
    chk tk06_create_dir_route_exists $?
    [ "$(grep -n 'def _validate_frontmatter' tools/skill_manager_tool.py | wc -l | tr -d ' ')" -gt 0 ]
    chk tk06_frontmatter_validation_present $?
    [ "$(grep -rnE 'external.*trust|trust.*external|tier' tools/skills_guard.py tools/skill_provenance.py --include='*.py' | wc -l | tr -d ' ')" -gt 0 ]
    chk tk06_external_tier_policy_exists $?
  } >> "$out" 2>&1
  log "wrote $out"
}

case "${1:-all}" in
  tk01) run_tk01 ;;
  tk03) run_tk03 ;;
  tk06) run_tk06 ;;
  all) run_tk01; run_tk03; run_tk06 ;;
  *) echo "usage: $0 tk01|tk03|tk06|all"; exit 2 ;;
esac
