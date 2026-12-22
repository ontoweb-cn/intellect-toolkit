#!/usr/bin/env bash
# Hermes Toolkit Stage B (TK-02/TK-04/TK-05/TK-07) pre-fix baseline checks.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../../.." && pwd)"
OUT_DIR="$ROOT/tests/e2e-tests/results/hermes-toolkit-stage-b"
mkdir -p "$OUT_DIR"
log() { printf '%s\n' "$*"; }
grep_code() { grep -rnE "$@" | grep -vE '^[^:]+:[0-9]+:[[:space:]]*(#|//|/\*|\*)' ; }
chk() { if [ "$2" -eq 0 ]; then log "CHECK $1=PASS"; else log "CHECK $1=FAIL"; fi; }
cd "$ROOT" || exit 1

run_tk02() {
  local out="$OUT_DIR/step5-tk02.log"; : > "$out"
  {
    log "=== Stage B TK-02 结果治理/预算 ($(date -u +%FT%TZ)) ==="
    log "--- 基线：既有结果/预算基础 ---"
    grep -n "class BudgetConfig\|mcp_\|DEFAULT_BUDGET" tools/budget_config.py | head -12
    [ "$(grep -c "class BudgetConfig" tools/budget_config.py)" -gt 0 ]
    chk tk02_budget_config_baseline $?
    [ "$(grep -cE "def maybe_persist_tool_result|def enforce_turn_budget" tools/tool_result_storage.py)" -ge 2 ]
    chk tk02_result_storage_baseline $?
    log "--- 目标能力检查 ---"
    [ "$(grep_code "session_budget|chat_budget|mcp_cost_cap|budget_exceeded" tools --include='*.py' | wc -l | tr -d ' ')" -gt 0 ]
    chk tk02_session_chat_cost_budget_exists $?
    [ "$(grep_code "budget_token|result_metadata|cost_attribution|unknown_cost|mcp_cost" tools --include='*.py' | wc -l | tr -d ' ')" -gt 0 ]
    chk tk02_cost_attribution_metadata_exists $?
    [ "$(grep_code "session_budget|chat_budget|budget_exceeded" tools/budget_config.py tools/tool_result_storage.py tools/mcp_tool.py | wc -l | tr -d ' ')" -gt 0 ]
    chk tk02_budget_enforced_in_mcp_path $?
  } >> "$out" 2>&1
  log "wrote $out"
}

run_tk04() {
  local out="$OUT_DIR/step5-tk04.log"; : > "$out"
  {
    log "=== Stage B TK-04 插件生命周期 ($(date -u +%FT%TZ)) ==="
    log "--- 基线：Stage A 插件校验 ---"
    [ -f intellect_toolkit/plugin_validate.py ] && [ -f intellect_toolkit/plugin_host.py ]
    chk tk04_plugin_validator_baseline $?
    log "--- 目标能力检查 ---"
    [ -f intellect_toolkit/subprocess_host.py ]
    chk tk04_subprocess_host_exists $?
    [ "$(grep_code "def (reload|rollback|update|preflight)_plugin|plugin_generation|generation.*reload" intellect_toolkit/plugin_host.py | wc -l | tr -d ' ')" -gt 0 ]
    chk tk04_reload_rollback_generation_exists $?
    [ "$(grep_code "plugin\.reloaded|plugin_reload|reload_diff" intellect_toolkit python_tool_server tools --include='*.py' | wc -l | tr -d ' ')" -gt 0 ]
    chk tk04_reload_events_exists $?
    [ "$(grep_code "def .*plugin_config|plugin.*config.*schema|config_schema.*plugin" intellect_toolkit/plugin_host.py python_tool_server/server.py | wc -l | tr -d ' ')" -gt 0 ]
    chk tk04_plugin_config_lifecycle_exists $?
  } >> "$out" 2>&1
  log "wrote $out"
}

run_tk05() {
  local out="$OUT_DIR/step5-tk05.log"; : > "$out"
  {
    log "=== Stage B TK-05 PluginContext/能力守卫 ($(date -u +%FT%TZ)) ==="
    log "--- 基线 ---"
    [ "$(grep -c "class PluginContext" intellect_toolkit/plugin_host.py)" -gt 0 ]
    chk tk05_plugin_context_baseline $?
    [ "$(grep -c "class HostCapabilityUnavailable" intellect_toolkit/host_api.py)" -gt 0 ]
    chk tk05_host_capability_baseline $?
    log "--- 目标能力检查 ---"
    [ "$(grep_code "def register_budget|def register_config|def register_lifecycle|host_config|plugin_config|capability_guard|require_capability" intellect_toolkit/plugin_host.py intellect_toolkit/host_api.py --include='*.py' | wc -l | tr -d ' ')" -gt 0 ]
    chk tk05_plugin_context_extended_exists $?
    [ "$(grep_code "subprocess.*context|capability.*rpc|allowed_methods|method_whitelist" intellect_toolkit --include='*.py' | wc -l | tr -d ' ')" -gt 0 ]
    chk tk05_subprocess_capability_guard_exists $?
  } >> "$out" 2>&1
  log "wrote $out"
}

run_tk07() {
  local out="$OUT_DIR/step5-tk07.log"; : > "$out"
  {
    log "=== Stage B TK-07 MCP 协议加固 ($(date -u +%FT%TZ)) ==="
    log "--- 基线：Stage A 协议/上下文 ---"
    [ "$(grep -c "MCP_PROTOCOL_VERSION" python_tool_server/server.py)" -gt 0 ]
    chk tk07_initialize_protocol_baseline $?
    [ "$(grep -c "ToolCallContext" python_tool_server/server.py)" -gt 0 ]
    chk tk07_context_baseline $?
    log "--- 目标能力检查 ---"
    [ "$(grep_code "fail-closed|fail_closed" python_tool_server/server.py tools/mcp_tool.py | wc -l | tr -d ' ')" -gt 0 ]
    chk tk07_fail_closed_mode_exists $?
    [ "$(grep_code "notifications/progress|progressToken|notifications/cancelled.*cancel|cancel_request" python_tool_server/server.py | wc -l | tr -d ' ')" -gt 0 ]
    chk tk07_progress_cancel_support_exists $?
    [ "$(grep_code "mcp>=1\.26|mcp>=|mcp_sdk_version|SDK_VERSION|MCP_SDK" tools/lazy_deps.py tools/mcp_tool.py pyproject.toml | wc -l | tr -d ' ')" -gt 0 ]
    chk tk07_client_sdk_version_locked $?
    [ "$(grep_code "reload_diff|issuer|discover_first|discover-first|client_config.*valid|oauth.*manifest" tools/mcp_tool.py tools/mcp_oauth.py | wc -l | tr -d ' ')" -gt 0 ]
    chk tk07_client_governance_exists $?
  } >> "$out" 2>&1
  log "wrote $out"
}

case "${1:-all}" in
  tk02) run_tk02 ;;
  tk04) run_tk04 ;;
  tk05) run_tk05 ;;
  tk07) run_tk07 ;;
  all) run_tk02; run_tk04; run_tk05; run_tk07 ;;
  *) echo "usage: $0 tk02|tk04|tk05|tk07|all"; exit 2 ;;
esac
