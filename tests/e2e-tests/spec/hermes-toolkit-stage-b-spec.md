# hermes-toolkit-stage-b 交付 Spec（批准门）

> **日期**：2026-12-21 ｜ **阶段**：Stage B（TK-02/TK-04/TK-05/TK-07）
> **状态**：**步骤 1–9 已完成**（批准后已实施修复、完成回归与归档；未 commit/push）
> **依据**：[toolkit 九步计划](../../../docs/plans/2026-12-21-hermes-toolkit-nine-step-dev-plan.md) 阶段 B；[设计方案](../../../docs/plans/2026-12-21-hermes-tools-plugin-skills-design.md)
> **基线**：`6b1537b`（Stage A 已交付，version `0.8.20`）；实施前 pytest 32 passed/1 skipped；发布冒烟 10/10（实施前脚本 7/7）

## 1. 结论摘要与缺陷清单

步骤 5 基线 12 用例：**FAIL 7 / PARTIAL 5 / PASS 0**；Stage A 基础（budget/result storage、plugin validator、PluginContext/HostCapability、MCP 协议/上下文）PASS。共 12 项缺陷（均 P1）：

| 缺陷 | 切片 | 验收 |
|---|---|---|
| D-TK-TK02-01 结果 metadata 透传/预算扩展不完整 | PR-02 | TK02-01 |
| D-TK-TK02-02 会话/聊天/MCP 成本预算与成本归属缺失 | PR-02 | TK02-02 |
| D-TK-TK02-03 `budget_exceeded`/跨租户/无敏感预算令牌缺失 | PR-02 | TK02-03 |
| D-TK-TK04-01 插件配置生命周期/preflight 缺失 | PR-04 | TK04-01 |
| D-TK-TK04-02 reload/rollback/generation/reload 事件缺失 | PR-04 | TK04-02 |
| D-TK-TK04-03 Python 子进程插件宿主/JSON-RPC 缺失 | PR-04 | TK04-03 |
| D-TK-TK05-01 PluginContext 扩展与能力守卫不完整 | PR-05 | TK05-01 |
| D-TK-TK05-02 子进程能力门面/越权方法白名单缺失 | PR-05 | TK05-02 |
| D-TK-TK07-01 MCP 握手字段校验/fail-closed 启动缺失 | PR-07 | TK07-01 |
| D-TK-TK07-02 progress/取消/超时清理缺失 | PR-07 | TK07-02 |
| D-TK-TK07-03 客户端 SDK 锁定/配置/OAuth/manifest/成本/issuer/reload diff 缺失 | PR-07 | TK07-03 |
| D-TK-TK07-04 并发/恢复/fail-closed/兼容回归缺失 | PR-07 | TK07-04 |

## 2. 修复方案与取舍（步骤 6，仅批准范围）

### 2.1 TK-02（PR-02）
- 扩展 `tools/budget_config.py`：`session_budget/chat_budget/mcp_cost_cap`，按 `(tenant, profile, session)` 解析/隔离；保留单工具阈值/turn 预算既有行为。
- `tools/tool_result_storage.py`：结果 metadata 结构化透传（`truncated/persisted/budget_token/cost` 等，仅数值/枚举/ID/ID 令牌，不含 prompt/凭据）；超预算统一 `budget_exceeded`（提前拒绝）。
- `tools/mcp_tool.py`：MCP 调用成本归属到 scope；未知成本保守按上限计入；预算令牌不可被模型参数修改；跨租户/会话拒绝。
- 测试：多工具结果预算、turn/session/chat/MCP 成本、未知成本、`budget_exceeded`、跨租户隔离、无敏感 metadata。

### 2.2 TK-04（PR-04）
- 新增 `intellect_toolkit/subprocess_host.py`：Python 子进程插件宿主 + JSON-RPC 协议（initialize/能力/调用/取消/卸载/超时/崩溃清理），协议字段参考 Rust `intellect-core/src/plugin/subprocess_protocol.rs`，版本化兼容。
- `intellect_toolkit/plugin_host.py`：预检（复用 `plugin_validate`）、配置 schema 校验/保存、热重载/更新/回滚、插件 generation；重载失败保留旧 generation，工具/钩子/命令缓存按 generation 失效；失败无部分注册/错误脱敏。
- reload 失效事件与 team 契约 `plugin_reload_events.v1.json` 对齐（`plugin.reloaded/unloaded`、generation）。
- 测试：预检/配置/加载/热重载/失败回滚/更新回滚/generation/子进程协议/崩溃超时/事件契约。

### 2.3 TK-05（PR-05）
- 扩展 `PluginContext`（配置/预算/元数据/生命周期/重载等受控方法），与 Stage A manifest capabilities 对齐；能力缺失统一 `HostCapabilityUnavailable`/明确错误并 fail-closed。
- 子进程插件能力门面：RPC 方法白名单/能力声明校验，越权方法拒绝；旧插件 API 保持兼容。
- 测试：扩展能力/旧插件兼容/未声明能力拒绝/子进程越权方法拒绝/参数注入。

### 2.4 TK-07（PR-07）
- `python_tool_server/server.py`：握手协议版本/字段校验、已初始化状态校验、`--fail-closed` 启动/连接拒绝模式、progress 通知与 `notifications/cancelled` 取消/超时清理、错误码/栈信息脱敏；保留 `_meta.intellect`→ToolCallContext、requires_scope 与 meta 工具兼容。
- `tools/mcp_tool.py` / `tools/lazy_deps.py` / `tools/mcp_oauth.py`：SDK 版本调研与锁定（现状 `mcp>=1.26.0` 提示，写入依赖/版本检查）；客户端配置/OAuth/manifest 校验 fail-closed、discover-first/降级告警、成本/issuer/reload diff 治理。
- 测试：协议握手/非法字段/fail-closed、progress/取消/超时/子进程死亡恢复、模型参数注入身份/config 拒绝、SDK/配置/OAuth/manifest 负向、双仓 Rust MCPClient 兼容回归。

## 3. 决策项（请批准）

1. **预算口径**：保留单工具阈值/turn 预算；新增 `session_budget/chat_budget/mcp_cost_cap` 按 `(tenant,profile,session)`；未知成本按保守上限计入；超限统一 `budget_exceeded` —推荐。
2. **预算令牌/结果 metadata**：仅结构化数值/枚举/ID/受控令牌，不含 prompt/凭据；模型参数不可改预算/令牌 —推荐。
3. **SDK 版本**：先做 `mcp>=1.26.0` 现状与 discover-first 支持版本调研，锁定版本区间写入可选依赖/`lazy_deps`；非法/旧服务端 fail-closed（可配置降级告警）—推荐。
4. **fail-closed 默认**：server 支持 `--fail-closed`；生产宿主默认开启 fail-closed，开发/测试可显式关闭 —推荐；需要确认默认开关。
5. **插件生命周期**：热重载失败保留旧 generation；更新/回滚以 generation/事件记录；子进程协议版本化兼容 —推荐。
6. **PluginContext 扩展**：新增能力需 manifest capabilities 声明与宿主门面白名单一致；未知/未声明能力拒绝 —推荐。
7. **跨仓契约**：reload 事件/结果 metadata/预算令牌与 team T-10 契约样例镜像；Stage B 完成后回归 team × toolkit 双仓联调 —推荐。

## 4. 验收映射

| 用例 | 修复后通过标准 |
|---|---|
| TK02-01 | 结果持久化/turn 预算 + 结构化 metadata 透传，无回归 |
| TK02-02 | session/chat/MCP 成本预算隔离；MCP 成本归属；未知成本保守计入 |
| TK02-03 | 超限 `budget_exceeded`；非法配置/跨租户拒绝；无敏感 metadata |
| TK04-01 | 预检/配置校验/无部分注册/错误脱敏 |
| TK04-02 | 热重载/更新回滚/generation 失效/reload 事件契约 |
| TK04-03 | 子进程插件协议握手/调用/取消/超时/崩溃清理 |
| TK05-01 | PluginContext 扩展/能力守卫/旧插件兼容 |
| TK05-02 | 子进程能力门面/越权方法拒绝/参数注入拒绝 |
| TK07-01 | 握手/版本字段校验/fail-closed 启动 |
| TK07-02 | 上下文/元工具/进度/取消/模型参数不参与身份配置 |
| TK07-03 | SDK 版本锁定与配置/OAuth/manifest/成本/issuer/reload diff 治理 |
| TK07-04 | 并发/异常恢复/fail-closed；双仓 Rust MCPClient 兼容回归 |

### 4.1 验收测试要求（评审修订）
- 步骤 5 的 grep/静态检查仅作基线存在性辅助，不能作为最终验收证据；步骤 6 每个修复切片必须新增真实 pytest / 临时 profile / 子进程 MCP stdio / 插件生命周期行为测试（含预算超限、未知成本、跨租户、重载回滚、子进程崩溃、取消超时、配置/SDK 负向）。
- 夹具 grep 已过滤注释行并修正误判；后续优先使用行为断言。

## 5. 迁移与回滚

- 本阶段以 Python 代码/config schema 为主，不涉及 SQL 迁移；配置新增默认安全关闭/兼容旧值；插件协议版本化；SDK 可选依赖锁定需保持 Stage A wheel 发布冒烟 7/7 与双仓 MCP 联调通过。
- 回滚：fail-closed 开关、预算/遥测默认关闭或可配置；插件 reload 失败自动保留旧 generation；客户端降级告警模式可关闭。

## 6. 报告与归档路径

| 产物 | 路径 |
|---|---|
| 调研/手册/大纲 | `tests/e2e-tests/outline/hermes-toolkit-stage-b-research.md`、`docs/hermes-toolkit-stage-b-manual.md`、`tests/e2e-tests/outline/hermes-toolkit-stage-b.md` |
| 用例/夹具 | `tests/e2e-tests/cases/hermes-toolkit-stage-b/`（12）、`tests/e2e-tests/fixtures/hermes-toolkit-stage-b/` |
| 执行/日志 | `tests/e2e-tests/results/hermes-toolkit-stage-b/{execution-2026-12-21.md,step5-tk02.log,step5-tk04.log,step5-tk05.log,step5-tk07.log}` |
| 本 spec | `tests/e2e-tests/spec/hermes-toolkit-stage-b-spec.md` |
| 最终报告（步骤 9） | `tests/e2e-tests/reports/REPORT-hermes-toolkit-stage-b-2026-12-21.md` |

## 7. 风险与受限注记

- R6-B-01：无浏览器 UI；用户等价面=真实 Python/MCP stdio 子进程、临时 profile/插件目录与 pytest。
- R6-B-02：MCP SDK 版本区间需实际调研后锁定；`mcp>=1.26.0` 当前仅在提示文本，不伪造调研结论。
- R6-B-03：真实双仓联调与 Stage A 发布冒烟需在 Stage B 修复后回归；无生产/集群部署权限。
- R6-B-04：真实模型推理下的 MCP 成本/取消行为受无模型环境限制，按协议级/本地子进程验证。

## 8. 批准请求（批准门，已批准并完成）

批准后已按步骤 6→9 连续执行修复、pytest/发布冒烟/双仓联调回归与报告归档。实施结果、缺陷→修复→证据与残余见 §9–§10。

## 9. 步骤 6–9 实施结果（2026-12-21）

### 9.1 回归结果

| 验证 | 结果 | 证据 |
|---|---|---|
| `uv run --extra dev pytest -q` | **49 passed, 1 skipped**（既有 32/1 不回归 + `tests/test_stage_b.py` 17 passed） | `tests/test_stage_b.py` |
| `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-b/run_stage_b_checks.sh all` | **20/20 CHECK=PASS**（TK-02 5、TK-04 5、TK-05 4、TK-07 6） | `results/hermes-toolkit-stage-b/step5-tk{02,04,05,07}.log`（基线备份 `step5-baseline-*.log`） |
| `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/run_stage_a_checks.sh all` | **17/17 PASS** | `results/hermes-toolkit-stage-a/step5-tk{01,03,06}.log` |
| `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/release_smoke.sh` | **10/10 PASS**（含 wheel 构建/隔离安装/真实 MCP stdio 握手/双仓版本配对/无 `uv.lock` 污染） | `results/hermes-toolkit-stage-a/release-smoke.log` |
| `uv.lock` | 已 `rm -f uv.lock` 清理 | 工作区检查 |

### 9.2 缺陷 → 修复 → 证据

| 缺陷 | 修复落点 | 行为证据（pytest） |
|---|---|---|
| D-TK-TK02-01 | `tools/tool_result_storage.py`：`build_result_metadata`/`sanitize_result_metadata`/`maybe_persist_tool_result_with_metadata`（allowlist 仅数值/枚举/ID/预算令牌，丢弃 prompt/凭据/未知键）；保留旧 API | `test_budget_config_defaults_and_existing_threshold_behavior`、`test_result_storage_metadata_passthrough_and_no_sensitive_text` |
| D-TK-TK02-02 | `tools/budget_config.py`：`BudgetLimits/BudgetScope/BudgetLedger` + `session_budget/chat_budget/mcp_cost_cap/unknown_cost` 按 `(tenant, profile, session)` 解析；`tools/mcp_tool.py`：`check_mcp_cost_budget`/`attribute_mcp_cost`/`_mcp_result_metadata`，未知/非法成本按 `unknown_cost` 保守计入 | `test_budget_limits_resolution_scope_override_and_invalid_rejected`、`test_mcp_cost_attribution_unknown_cost_and_model_args_cannot_override` |
| D-TK-TK02-03 | `BudgetExceededError(code="budget_exceeded")`、`BudgetAccessError(code="budget_scope_denied")`、哈希派生 `bt_v1_<sha256>` 令牌；`tool_result_storage.py`：`budget_exceeded/budget_exceeded_payload/budget_exceeded_from_error` | `test_budget_ledger_session_unknown_cost_and_early_rejection`、`test_budget_ledger_chat_mcp_cap_and_tenant_isolation`、`test_result_storage_budget_exceeded_helper` |
| D-TK-TK04-01 | `intellect_toolkit/plugin_host.py`：`preflight_plugin`、`validate_plugin_config`、`load/save_plugin_config`（schema 子集、错误脱敏不回显值）、加载前配置校验/无部分注册 | `test_plugin_preflight_valid_invalid_config_and_no_partial_registration`、`test_plugin_config_validation_and_save_no_secret_echo` |
| D-TK-TK04-02 | `plugin_host.py`：`reload_plugin/update_plugin/rollback_plugin/unload_plugin`、generation/快照/缓存失效、`reload_diff`、`plugin.reloaded/unloaded` 事件与 `t10.v1` 导出（对齐 team `plugin_reload_events.v1.json`）；失败恢复旧 generation/工具/钩子/命令 | `test_plugin_reload_success_failure_rollback_update_and_events` |
| D-TK-TK04-03 | 新增 `intellect_toolkit/subprocess_host.py`：版本化 `1.0` JSON-RPC、initialize/register/invoke_tool/invoke_hook/invoke_command/shutdown/cancel、超时/崩溃清理、`--serve` 运行器 | `test_subprocess_plugin_initialize_call_cancel_timeout_crash_and_whitelist` |
| D-TK-TK05-01 | `PluginContext`：`register_config/register_budget/register_lifecycle/require_capability/capability_guard/plugin_config/host_config`；未声明/未知能力抛 `HostCapabilityUnavailable`（fail-closed）；旧插件 API 兼容 | `test_plugin_load_config_extensions_and_legacy_compat` |
| D-TK-TK05-02 | 子进程宿主 `allowed_methods` + `method_whitelist`/`CAPABILITY_RPC_WHITELIST`；越权发送前拒绝、反向 RPC 返回 `-32601` 并记录拒绝 | `test_subprocess_plugin_initialize_call_cancel_timeout_crash_and_whitelist` |
| D-TK-TK07-01 | `python_tool_server/server.py`：严格 initialize（版本白名单 2024-11-05/2025-03-26、capabilities/clientInfo、重复初始化拒绝）、未初始化请求拒绝、`--fail-closed`/`--no-fail-closed`（生产默认开启；插件发现失败/无工具拒绝启动） | `test_server_initialize_validation_initialized_state_and_fail_closed`、`test_server_real_stdio_handshake_fail_closed_and_progress` |
| D-TK-TK07-02 | server：`notifications/progress`/`progressToken`、线程化 tools/call、`notifications/cancelled` 跟踪/清理、`_meta.intellect.timeout` 超时（-32001）、取消（-32800）、错误脱敏（去路径/凭据/栈）；保留 `_meta.intellect`→ToolCallContext/requires_scope/meta 工具 | `test_server_progress_cancel_timeout_and_error_sanitize`、`test_server_real_stdio_handshake_fail_closed_and_progress` |
| D-TK-TK07-03 | `tools/lazy_deps.py`：`MCP_SDK_SPEC="mcp>=1.26.0,<2"`、`tool.mcp` 懒依赖、`check_mcp_sdk_version()`；`pyproject.toml` 新增 `[mcp]` extra；`tools/mcp_tool.py`：配置/OAuth/manifest/issuer/`discover_first`/`reload_diff`/fail-closed 配置过滤；`tools/mcp_oauth.py`：`validate_oauth_manifest` | `test_lazy_deps_mcp_sdk_version_lock_and_check`、`test_mcp_client_config_oauth_manifest_issuer_and_reload_diff` |
| D-TK-TK07-04 | server 并发 worker + 取消/超时后仍可响应 ping/新请求；fail-closed 启动；Stage A 兼容回归 | `test_server_progress_cancel_timeout_and_error_sanitize`、Stage A 发布冒烟 10/10 |

### 9.3 决策项落地

1. 预算口径：保留单工具/turn 预算；新增 `session_budget/chat_budget/mcp_cost_cap` 按 `(tenant, profile, session)`（含 tenant/profile/session 覆盖）；未知/非法成本按 `unknown_cost` 保守计入；超限统一 `budget_exceeded` 提前拒绝。
2. 结果 metadata：仅结构化数值/枚举/ID/受控预算令牌，allowlist 丢弃 prompt/凭据/未知键；模型参数不能修改预算/令牌。
3. SDK 版本：锁定 `mcp>=1.26.0,<2` 写入 `lazy_deps.MCP_SDK_SPEC` 与 `pyproject.toml [mcp]` extra，`check_mcp_sdk_version()` 校验；未安装/越界返回 `ok=False`，调用方 fail-closed/告警可配。
4. fail-closed 默认：server 生产默认开启；`--no-fail-closed` 或 `INTELLECT_TOOL_SERVER_FAIL_CLOSED=0` 可显式关闭；initialize 兼容 `2024-11-05`/`2025-03-26`。
5. 插件生命周期：热重载失败保留旧 generation；update/rollback/unload 记录 generation 与 `plugin.reloaded/unloaded`；子进程协议版本化（`1.0`）。
6. PluginContext 扩展：新增能力需 manifest capabilities 声明；未声明/未知能力 `HostCapabilityUnavailable` fail-closed；旧 API 兼容。
7. 跨仓契约：reload 事件导出 `t10.v1` 与 team `plugin_reload_events.v1.json` 结构对齐；Stage A 发布冒烟回归双仓版本配对与真实 MCP stdio 握手通过。

### 9.4 文档与归档

- 大纲步骤 8 回归结果表：`tests/e2e-tests/outline/hermes-toolkit-stage-b.md`
- 回归记录：`tests/e2e-tests/results/hermes-toolkit-stage-b/regression-2026-12-21.md`
- 最终报告：`tests/e2e-tests/reports/REPORT-hermes-toolkit-stage-b-2026-12-21.md`
- 手册实施后说明：`docs/hermes-toolkit-stage-b-manual.md`（§8）
- 12 份用例文件已追加步骤 8 回归修订脚注。

## 10. 残余风险与受限注记（步骤 8 更新）

- R6-B-01：无浏览器 UI；验证面=真实 Python 子进程插件/真实 MCP stdio server、临时目录与 pytest。
- R6-B-02：本次未安装真实 `mcp` SDK 做联网联调；SDK 版本锁定与检查经 `importlib.metadata` 模拟版本验证，依赖区间写入 `pyproject.toml [mcp]` 与 `lazy_deps`。
- R6-B-03：未执行生产/集群部署；未执行 team 侧 Rust 全量测试；双仓仅验证 reload 事件契约结构对齐、Stage A 发布冒烟版本配对与真实 MCP stdio 握手。
- R6-B-04：真实模型推理下的 MCP 成本/取消/进度行为未执行，按协议级/本地子进程/单元行为验证。
- 夹具 `run_stage_b_checks.sh` 修正了 `grep_code` 递归自调用（原基线因 fork 资源耗尽误判 FAIL），保留为静态存在性辅助；最终验收以行为断言与真实 stdio 证据为主。

## 11. 质量与安全评审修复（2026-12-22）

按评审意见完成修复并回归（详见 `results/hermes-toolkit-stage-b/regression-2026-12-21.md` §4、手册 §9）：
- 预算：`BudgetLedger.charge` 单锁原子检查+扣费；空 scope `BudgetAccessError`；错误信息使用预算令牌；MCP 预算后置到连接/熔断之后；无 scope 返回 `budget_scope_denied`。
- MCP：SDK 版本导入时 fail-closed 校验（`packaging` 不可用亦拒绝）；上游 `result_metadata` 强制覆盖与嵌套 allowlist；`validate_mcp_server_configs(fail_closed=True)` 整批拒绝；OAuth/bearer 强制 https；issuer 拒绝 userinfo；`discover_first=false` 关闭动态 message_handler/list_changed 刷新（legacy 一次性发现），`true` 保留动态刷新。
- 插件/子进程：失败加载完整快照回滚（工具/hooks/commands/config/budget/lifecycle）；preflight/reload 配置脱敏；force discover detach；config 原子写与 key 校验；host_config 值脱敏；子进程最小环境白名单、进程组清理、自定义 host RPC 线程化、标量 id 校验、子进程需先 initialize；错误路径脱敏扩展。
- stdio server：initialize 回显协商版本；fail-closed 空 env 不改开关；畸形 cancel/请求 id 安全拒绝；并发 tools/call 上限 16；超时/取消时除协作 cancel_event 外，单活跃调用场景强杀派生子进程（`psutil` 递归）；纯 Python 线程内工作仍协作式（R6）。
- 插件配置/技能/结果：插件配置敏感值 `enc:v1:` 认证加密（`INTELLECT_PLUGIN_CONFIG_KEY` 或 0600 密钥文件，校验失败 fail-closed）；provenance sidecar 写入失败回滚安装；`list_locked_skill_names` 修正；持久化文件名清洗防路径穿越。
- 回归：全量 pytest **53 passed, 1 skipped**；Stage B 夹具 **20/20**、Stage A **17/17**、发布冒烟 **10/10**（日志/产物同上）。
