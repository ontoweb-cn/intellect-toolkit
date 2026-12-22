# hermes-toolkit-stage-b 测试大纲与执行计划

> **日期**：2026-12-21 ｜ 模块：hermes-toolkit-stage-b ｜ 关联：[调研](./hermes-toolkit-stage-b-research.md) ｜ [手册](../../docs/hermes-toolkit-stage-b-manual.md)
> 用例：`tests/e2e-tests/cases/hermes-toolkit-stage-b/` ｜ 夹具：`tests/e2e-tests/fixtures/hermes-toolkit-stage-b/` ｜ 证据：`tests/e2e-tests/results/hermes-toolkit-stage-b/`

## 0. 组头（硬约束）

| 项 | 声明 |
|---|---|
| 证据目录 | `tests/e2e-tests/results/hermes-toolkit-stage-b/`（pytest/脚本日志、临时 profile/插件/技能目录、真实子进程 MCP 输出；无浏览器，R6-1） |
| 前置依赖 | toolkit `6b1537b`（Stage A 基线，version 0.8.20）；Python 3.15.2 + `uv`（项目 3.13）；pytest 30 passed/1 skipped；发布冒烟 7/7 PASS |
| 隔离（R3/R5） | 数据/临时目录 `e2e-hermes-toolkit-stage-b-20261221-*`；不写真实 `~/.intellect` |
| 原生弹窗 | N/A（用户等价面=真实 Python/MCP stdio 子进程、临时 profile/插件目录） |
| R6 | 步骤 1–5 为修复前基线：缺失/部分能力 FAIL/PARTIAL 并编号，不伪造通过；SDK 版本现状（`mcp>=1.26.0` 提示）需实测调研 |
| 破坏性操作 | 无（仅临时目录/隔离 profile） |

## 1. 五轴矩阵

| 用例组 | 正常 | 边界/并发 | 错误 | 跨模块联动 | 安全负向 |
|---|---|---|---|---|---|
| TK-02 结果/预算 | 大结果持久化/预算控制（TK02-01）、成本归属（TK02-02） | turn/会话预算边界、未知成本保守计入（TK02-01/02） | `budget_exceeded`、非法配置（TK02-03） | tool_result_storage/budget_config/mcp_tool（TK02-01/02） | 跨 session/tenant 预算、敏感 metadata（TK02-03） |
| TK-04 插件生命周期 | v1/v2 加载/预检（TK04-01）、热重载/回滚（TK04-02）、子进程协议（TK04-03） | 重载失败保留旧 generation、超时/取消（TK04-02/03） | 校验失败无残留、协议错误（TK04-01/03） | plugin_host/plugin_validate/generation 失效（TK04-01/02） | 路径/哈希/超权/外部插件（TK04-01/03） |
| TK-05 PluginContext | 扩展能力/旧插件兼容（TK05-01） | 子进程门面能力（TK05-02） | 未声明/不可用能力明确错误（TK05-01/02） | host_api/plugin_host（TK05-01/02） | 越权方法/参数注入（TK05-02） |
| TK-07 MCP 协议 | 握手/版本协商（TK07-01）、上下文/元工具（TK07-02）、客户端治理（TK07-03） | 进度/取消/超时（TK07-02）、并发请求/恢复（TK07-04） | fail-closed/未初始化/非法参数（TK07-01/04） | python_tool_server/server.py + tools/mcp_tool.py + lazy_deps（TK07-01..04） | 模型参数注入身份/config、SDK 版本/配置/OAuth 校验（TK07-02/03/04） |

## 2. 用例清单

| 编号 | 文件 | 目标 |
|---|---|---|
| TC-TK-TK02-01 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK02-01.md) | 结果持久化/turn 预算与结果 metadata 透传 |
| TC-TK-TK02-02 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK02-02.md) | 会话/聊天/MCP 成本预算与 MCP 成本归属/未知成本 |
| TC-TK-TK02-03 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK02-03.md) | `budget_exceeded` 提前拒绝、非法配置/跨租户隔离、无敏感 metadata |
| TC-TK-TK04-01 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK04-01.md) | 插件预检/配置校验/无部分注册 |
| TC-TK-TK04-02 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK04-02.md) | 热重载/更新回滚/generation 失效与 reload 事件 |
| TC-TK-TK04-03 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK04-03.md) | Python 子进程插件宿主 JSON-RPC 协议/崩溃/超时 |
| TC-TK-TK05-01 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK05-01.md) | PluginContext 扩展与能力缺失守卫、旧插件兼容 |
| TC-TK-TK05-02 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK05-02.md) | 子进程能力门面与越权方法拒绝 |
| TC-TK-TK07-01 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK07-01.md) | MCP 握手/版本协商/字段校验/fail-closed 启动 |
| TC-TK-TK07-02 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK07-02.md) | 上下文/元工具/进度与取消/模型参数不参与身份配置 |
| TC-TK-TK07-03 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK07-03.md) | MCP 客户端 SDK 版本锁定/配置/OAuth/manifest 校验/成本/issuer/reload diff |
| TC-TK-TK07-04 | [case](../cases/hermes-toolkit-stage-b/TC-TK-TK07-04.md) | 并发/异常恢复/fail-closed/兼容回归（含 team Rust MCPClient） |

## 3. 步骤 3：手册↔代码双向检视差异清单

| 缺陷 | 级别 | 手册口径 | 代码现状/证据 | 结论 |
|---|---|---|---|---|
| D-TK-TK02-01 | P1 | §2 单工具/turn 预算、结果 metadata 透传 | `budget_config.py` 有 `mcp_` 50K/优先级；`tool_result_storage.py` 有 `maybe_persist_tool_result`/`enforce_turn_budget` 基础（部分满足）；无结果 metadata 结构化透传扩展 | 部分满足 |
| D-TK-TK02-02 | P1 | §2 会话/聊天/MCP 成本预算与成本归属 | 无 `session_budget/chat_budget/mcp_cost_cap`（grep 仅现有 BudgetConfig）；`mcp_tool.py` 无成本/预算令牌/未知成本保守计入 | 缺失 |
| D-TK-TK02-03 | P1 | §2 超限 `budget_exceeded`/跨租户隔离/无敏感 | 无 `budget_exceeded`/租户预算隔离/预算令牌实现 | 缺失 |
| D-TK-TK04-01 | P1 | §3 插件预检/配置/无部分注册 | Stage A 有 validator/失败回滚基础（部分满足）；无配置管理/生命周期预检入口 | 部分满足 |
| D-TK-TK04-02 | P1 | §3 热重载/更新回滚/generation 失效/事件 | `plugin_host.py` 仅 `_scan/_load`，无 reload/update/rollback/generation/事件；无 reload 事件契约实现 | 缺失 |
| D-TK-TK04-03 | P1 | §3 Python 子进程插件宿主 JSON-RPC 协议 | 无 `intellect_toolkit/subprocess_host.py`/子进程插件协议（toolkit 基线） | 缺失 |
| D-TK-TK05-01 | P1 | §4 PluginContext 扩展/能力守卫/旧兼容 | `PluginContext` 已有注册方法（部分满足）；无配置/预算/生命周期扩展；`host_api.HostCapabilityUnavailable` 基础存在 | 部分满足 |
| D-TK-TK05-02 | P1 | §4 子进程能力门面/越权拒绝 | 无子进程插件门面/RPC 方法白名单 | 缺失 |
| D-TK-TK07-01 | P1 | §5 握手/版本协商/字段校验/fail-closed 启动 | `server.py` 有 initialize/tools/list/call 与 `_meta.intellect`/requires_scope（Stage A 基础）；无 `--fail-closed`/严格字段/版本拒绝 | 部分满足 |
| D-TK-TK07-02 | P1 | §5 上下文/进度/取消/模型参数隔离 | 上下文已实现（Stage A）；无 progress 通知/取消请求处理/超时清理 | 部分满足 |
| D-TK-TK07-03 | P1 | §5 客户端 SDK 锁定/配置/OAuth/manifest/成本/issuer/reload diff | `mcp_tool.py` 有重连/超时/LATEST_PROTOCOL_VERSION；`mcp_oauth.py:751` 仅提示 `mcp>=1.26.0`，依赖未锁定；无配置/OAuth/manifest 校验/成本/issuer/reload diff | 缺失 |
| D-TK-TK07-04 | P1 | §5 并发/恢复/fail-closed/兼容回归 | `server.py` 单循环同步处理；无 fail-closed/取消/恢复；兼容回归已有 Stage A 测试基础 | 缺失/部分基础 |

## 4. 步骤 5 执行结果（修复前基线）

> 日志：`results/hermes-toolkit-stage-b/step5-tk02.log`、`step5-tk04.log`、`step5-tk05.log`、`step5-tk07.log`。

| 用例 | 结果 | 证据 |
|---|---|---|
| TC-TK-TK02-01 | PARTIAL | budget_config/result_storage 基线 PASS；结构化 metadata 透传缺失 |
| TC-TK-TK02-02 | FAIL | session/chat/cost budget 与成本归属检查 FAIL |
| TC-TK-TK02-03 | FAIL | 无 budget_exceeded/跨租户预算/预算令牌 |
| TC-TK-TK04-01 | PARTIAL | Stage A validator 基线 PASS；配置生命周期/preflight 缺失 |
| TC-TK-TK04-02 | FAIL | reload/rollback/generation/reload 事件缺失 |
| TC-TK-TK04-03 | FAIL | subprocess_host 缺失 |
| TC-TK-TK05-01 | PARTIAL | PluginContext/HostCapability 基线 PASS；扩展缺失 |
| TC-TK-TK05-02 | FAIL | 无子进程能力门面/白名单 |
| TC-TK-TK07-01 | PARTIAL | protocol/initialize 基线 PASS；fail-closed/严格校验缺失 |
| TC-TK-TK07-02 | PARTIAL | ToolCallContext 基线 PASS；progress/cancel 缺失 |
| TC-TK-TK07-03 | FAIL | SDK 未锁定、客户端治理缺失 |
| TC-TK-TK07-04 | FAIL | 无 fail-closed/取消/恢复；仅 Stage A 兼容基础 |

**汇总**：12 例中 FAIL 7 / PARTIAL 5 / PASS 0；既有 Stage A 基础 PASS，未伪造通过。

## 5. 步骤 8 回归结果（修复后，2026-12-21）

> 基线日志保留：`results/hermes-toolkit-stage-b/step5-baseline-tk{02,04,05,07}.log`；修复后夹具日志：`step5-tk{02,04,05,07}.log`。
> 测试：`tests/test_stage_b.py`（17 个真实 pytest 用例：预算/隔离/未知成本/无敏感 metadata、插件 preflight/reload 保留旧 generation/回滚/配置/reload 事件、子进程 JSON-RPC 调用/取消/超时/崩溃/白名单、MCP 握手非法版本/fail-closed/progress/取消/配置治理）。grep 仅作存在性辅助，最终验收以行为断言与真实 MCP stdio 子进程证据为准。

| 用例 | 步骤 5 基线 | 步骤 8 回归 | 关键证据（pytest/夹具） |
|---|---|---|---|
| TC-TK-TK02-01 | PARTIAL | PASS | `test_budget_config_defaults_and_existing_threshold_behavior`、`test_result_storage_metadata_passthrough_and_no_sensitive_text`；`step5-tk02.log` |
| TC-TK-TK02-02 | FAIL | PASS | `test_budget_limits_resolution_scope_override_and_invalid_rejected`、`test_mcp_cost_attribution_unknown_cost_and_model_args_cannot_override`；`step5-tk02.log` |
| TC-TK-TK02-03 | FAIL | PASS | `test_budget_ledger_session_unknown_cost_and_early_rejection`、`test_budget_ledger_chat_mcp_cap_and_tenant_isolation`、`test_result_storage_budget_exceeded_helper`；`step5-tk02.log` |
| TC-TK-TK04-01 | PARTIAL | PASS | `test_plugin_preflight_valid_invalid_config_and_no_partial_registration`、`test_plugin_config_validation_and_save_no_secret_echo`；`step5-tk04.log` |
| TC-TK-TK04-02 | FAIL | PASS | `test_plugin_reload_success_failure_rollback_update_and_events`（reload 失败保留旧 generation、无部分注册、无残留、update/rollback、`plugin.reloaded/unloaded` 契约对齐）；`step5-tk04.log` |
| TC-TK-TK04-03 | FAIL | PASS | `test_subprocess_plugin_initialize_call_cancel_timeout_crash_and_whitelist`（真实 Python 子进程 JSON-RPC、版本不兼容 fail-closed、取消/超时清理、崩溃检测）；`step5-tk04.log` |
| TC-TK-TK05-01 | PARTIAL | PASS | `test_plugin_load_config_extensions_and_legacy_compat`（register_config/budget/lifecycle/host_config/require_capability/capability_guard + 旧插件兼容 + 未声明能力 fail-closed）；`step5-tk05.log` |
| TC-TK-TK05-02 | FAIL | PASS | `test_subprocess_plugin_initialize_call_cancel_timeout_crash_and_whitelist`（`allowed_methods` 拒绝越权发送、`method_whitelist` 拒绝 `host.evil` 反向 RPC）；`step5-tk05.log` |
| TC-TK-TK07-01 | PARTIAL | PASS | `test_server_initialize_validation_initialized_state_and_fail_closed`、`test_server_real_stdio_handshake_fail_closed_and_progress`；`step5-tk07.log` |
| TC-TK-TK07-02 | PARTIAL | PASS | `test_server_progress_cancel_timeout_and_error_sanitize`、`test_server_real_stdio_handshake_fail_closed_and_progress`（`_meta.intellect`→ToolCallContext、requires_scope、meta 工具、progress、取消/超时、错误脱敏）；`step5-tk07.log` |
| TC-TK-TK07-03 | FAIL | PASS | `test_lazy_deps_mcp_sdk_version_lock_and_check`、`test_mcp_client_config_oauth_manifest_issuer_and_reload_diff`；`step5-tk07.log` |
| TC-TK-TK07-04 | FAIL | PASS | `test_server_progress_cancel_timeout_and_error_sanitize`（并发 worker/取消/超时恢复）、`test_server_initialize_validation_initialized_state_and_fail_closed`（启动 fail-closed）；Stage A 发布冒烟 10/10（含双仓版本配对与真实 MCP stdio 握手）；`step5-tk07.log` |

**汇总**：12 例全部 PASS；`uv run --extra dev pytest -q` = **49 passed, 1 skipped**；`run_stage_b_checks.sh all` 全部 CHECK=PASS；`run_stage_a_checks.sh all` 17/17 PASS；`release_smoke.sh` 10/10 PASS。
**残余（如实记录）**：未执行真实模型推理下的 MCP 成本/取消行为；未做生产/集群部署；未在本次执行中安装真实 `mcp` SDK 做联网联调（SDK 锁定/检查经版本元数据模拟验证，双仓 Rust MCPClient 仅通过 Stage A 发布冒烟版本配对与真实 stdio 握手回归，未执行 team 侧 Rust 全量测试）；详见报告与 Spec R6。
