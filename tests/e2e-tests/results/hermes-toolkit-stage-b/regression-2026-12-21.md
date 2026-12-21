# hermes-toolkit-stage-b 步骤 8 回归记录（2026-12-21）

> 状态：**步骤 1–9 完成**；基线提交 `6b1537b`（Stage A），version `0.8.20`；未 commit/push。
> 环境：macOS（Asia/Shanghai），Python 3.15.2 + `uv`（项目 Python 3.13）；隔离临时目录；未写真实 `~/.intellect`。

## 1. 执行命令与结果

| 命令 | 结果 | 证据 |
|---|---|---|
| `uv run --extra dev pytest -q` | **49 passed, 1 skipped**（既有 32 passed/1 skipped + 新增 `tests/test_stage_b.py` 17 passed） | 终端输出；`tests/test_stage_b.py` |
| `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-b/run_stage_b_checks.sh all` | **全部 CHECK=PASS**（TK-02 5/5、TK-04 5/5、TK-05 4/4、TK-07 6/6，共 20 项） | `step5-tk02.log`、`step5-tk04.log`、`step5-tk05.log`、`step5-tk07.log` |
| `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/run_stage_a_checks.sh all` | **17/17 PASS** | `../hermes-toolkit-stage-a/step5-tk01.log`、`step5-tk03.log`、`step5-tk06.log` |
| `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/release_smoke.sh` | **checks=10 fails=0（10/10 PASS）** | `../hermes-toolkit-stage-a/release-smoke.log` |
| `rm -f uv.lock` | 已清理工作区生成的 `uv.lock` | `git status` 无 `uv.lock` |

> 说明：修复前基线日志已复制为 `step5-baseline-tk{02,04,05,07}.log` 保留；夹具脚本 `run_stage_b_checks.sh` 修正了 `grep_code` 递归自调用（原实现导致 fork 资源耗尽、所有目标检查误判 FAIL）为 `grep -rnE`，再覆盖 `step5-tk*.log`。

## 2. 缺陷 → 修复 → 证据

| 缺陷 | 修复 | 行为证据 |
|---|---|---|
| D-TK-TK02-01 结果 metadata/预算扩展不完整 | `tools/tool_result_storage.py` 新增 `build_result_metadata`/`sanitize_result_metadata`/`maybe_persist_tool_result_with_metadata`（仅数值/枚举/ID/预算令牌，丢弃 prompt/凭据/未知键），保留原 `maybe_persist_tool_result`/`enforce_turn_budget` | `test_result_storage_metadata_passthrough_and_no_sensitive_text`、`test_budget_config_defaults_and_existing_threshold_behavior` |
| D-TK-TK02-02 session/chat/MCP 成本预算与归属缺失 | `tools/budget_config.py` 新增 `BudgetLimits/BudgetScope/BudgetLedger` 与 `session_budget/chat_budget/mcp_cost_cap/unknown_cost` 按 `(tenant,profile,session)` 解析；`tools/mcp_tool.py` 新增 `check_mcp_cost_budget`/`attribute_mcp_cost`/`_mcp_result_metadata`，未知/非法成本保守按 `unknown_cost` 计入 | `test_budget_limits_resolution_scope_override_and_invalid_rejected`、`test_mcp_cost_attribution_unknown_cost_and_model_args_cannot_override` |
| D-TK-TK02-03 `budget_exceeded`/跨租户/无敏感预算令牌缺失 | `BudgetExceededError(code="budget_exceeded")`、`BudgetAccessError(code="budget_scope_denied")`、哈希派生 `bt_v1_<sha256>` 令牌（不含原始 ID/凭据）；`tools/tool_result_storage.py` 新增 `budget_exceeded/budget_exceeded_payload/budget_exceeded_from_error` | `test_budget_ledger_session_unknown_cost_and_early_rejection`、`test_budget_ledger_chat_mcp_cap_and_tenant_isolation`、`test_result_storage_budget_exceeded_helper` |
| D-TK-TK04-01 插件配置生命周期/preflight 缺失 | `intellect_toolkit/plugin_host.py` 新增 `preflight_plugin`、`validate_plugin_config`、`save_plugin_config/load_plugin_config`（schema 子集校验、错误脱敏不回显值）、加载前配置校验/无部分注册 | `test_plugin_preflight_valid_invalid_config_and_no_partial_registration`、`test_plugin_config_validation_and_save_no_secret_echo` |
| D-TK-TK04-02 reload/rollback/generation/reload 事件缺失 | `plugin_host.py` 新增 `MinimalPluginHost.reload_plugin/update_plugin/rollback_plugin/unload_plugin`、generation/快照/`_detach_plugin`/`_restore_snapshot`、`reload_diff`、`plugin.reloaded/unloaded` 事件与 `t10.v1` 导出（对齐 team `plugin_reload_events.v1.json`）；重载失败恢复旧 generation/工具/钩子/命令 | `test_plugin_reload_success_failure_rollback_update_and_events` |
| D-TK-TK04-03 子进程插件宿主 JSON-RPC 缺失 | 新增 `intellect_toolkit/subprocess_host.py`：版本化 `1.0` 协议、initialize/register/invoke_tool/invoke_hook/invoke_command/shutdown/cancel，超时/崩溃清理，`--serve` 子进程运行器 | `test_subprocess_plugin_initialize_call_cancel_timeout_crash_and_whitelist` |
| D-TK-TK05-01 PluginContext 扩展与能力守卫不完整 | `PluginContext` 新增 `register_config/register_budget/register_lifecycle/require_capability/capability_guard/plugin_config/host_config`；未声明/未知能力抛 `HostCapabilityUnavailable`（fail-closed）；旧加载/注册 API 保持兼容 | `test_plugin_load_config_extensions_and_legacy_compat` |
| D-TK-TK05-02 子进程能力门面/越权白名单缺失 | 子进程宿主 `allowed_methods`（宿主→子进程）与 `method_whitelist`/`CAPABILITY_RPC_WHITELIST`（子→宿反向 RPC），越权方法发送前拒绝/反向 `-32601` 并记录拒绝 | `test_subprocess_plugin_initialize_call_cancel_timeout_crash_and_whitelist` |
| D-TK-TK07-01 握手字段校验/fail-closed 启动缺失 | `python_tool_server/server.py` 严格 initialize（版本白名单 2024-11-05/2025-03-26、capabilities/clientInfo、已初始化拒绝）、未初始化请求拒绝、`--fail-closed`/`--no-fail-closed`（默认生产 fail-closed；插件发现/无工具拒绝启动） | `test_server_initialize_validation_initialized_state_and_fail_closed`、`test_server_real_stdio_handshake_fail_closed_and_progress` |
| D-TK-TK07-02 progress/取消/超时清理缺失 | server 新增 `notifications/progress`/`progressToken`、线程化 tools/call 与 `notifications/cancelled` 跟踪/清理、`_meta.intellect.timeout` 超时（-32001）、取消（-32800）、错误脱敏（去路径/凭据/栈）；保留 `_meta.intellect`→ToolCallContext/requires_scope/meta 工具 | `test_server_progress_cancel_timeout_and_error_sanitize`、`test_server_real_stdio_handshake_fail_closed_and_progress` |
| D-TK-TK07-03 SDK 锁定/配置/OAuth/manifest/成本/issuer/reload diff 缺失 | `tools/lazy_deps.py` 新增 `MCP_SDK_SPEC="mcp>=1.26.0,<2"`、`check_mcp_sdk_version`、`tool.mcp` 懒依赖；`pyproject.toml` 新增 `[mcp]` extra；`tools/mcp_tool.py` 新增 `validate_mcp_client_config/client_config_valid/validate_mcp_client_manifest/resolve_oauth_issuer/resolve_discover_policy/reload_diff/validate_mcp_server_configs`；`tools/mcp_oauth.py` 新增 `validate_oauth_manifest`（oauth/issuer/manifest 一致性） | `test_lazy_deps_mcp_sdk_version_lock_and_check`、`test_mcp_client_config_oauth_manifest_issuer_and_reload_diff` |
| D-TK-TK07-04 并发/恢复/fail-closed/兼容回归缺失 | server 并发 worker + 取消/超时后仍可响应 ping/新请求；fail-closed 启动；Stage A 元工具/上下文/stdio 握手回归 | `test_server_progress_cancel_timeout_and_error_sanitize`、`test_server_initialize_validation_initialized_state_and_fail_closed`、Stage A 发布冒烟 10/10 |

## 3. 残余与限制（R6）

- R6-B-01：无浏览器 UI；验证面=真实 Python 子进程（子进程插件/真实 MCP stdio server）、临时目录与 pytest。
- R6-B-02：本次未在开发环境安装真实 `mcp` SDK 做联网联调；SDK 版本区间锁定与检查通过 `importlib.metadata` 模拟版本验证，`pyproject.toml` 可选依赖已声明 `mcp>=1.26.0,<2`。
- R6-B-03：未执行生产/集群部署；未执行 team 侧 Rust 全量测试；双仓契约仅验证 `plugin_reload_events.v1.json` 结构对齐与 Stage A 发布冒烟中的版本配对/真实 MCP stdio 握手。
- R6-B-04：真实模型推理下的 MCP 成本/取消/进度行为未执行，按协议级/本地子进程/单元行为验证。
- 预算默认值（session=1000、chat=500、mcp_cost_cap=100、unknown_cost=1.0）为保守本地口径，生产可按配置覆盖。

## 4. 质量与安全评审修复回归（2026-12-22）

- **修复项**：`BudgetLedger` 原子扣费 + 空 scope fail-closed；MCP 预算检查后置到连接/熔断之后、上游 `result_metadata` 覆盖与嵌套校验、SDK 版本导入时校验且 packaging 缺失 fail-closed、`validate_mcp_server_configs(fail_closed=True)` 整批拒绝、OAuth/bearer 要求 https/issuer 拒绝 userinfo；插件失败完整快照回滚、preflight/reload 配置脱敏、force discover detach、config 安全原子写、host_config 值脱敏；子进程最小环境白名单、进程组清理、自定义 host RPC 线程化、标量 id 校验、子进程先 initialize、错误路径脱敏；stdio server 版本协商、取消畸形输入防护、并发上限 16、空 fail-closed env 按默认 true；skills_hub provenance 写失败回滚；`list_locked_skill_names` 修正；`tool_result_storage` 文件名清洗。
- **回归命令与结果**：
  - 全量 pytest：**53 passed, 1 skipped**（新增 `test_budget_ledger_atomic_charge_and_missing_scope_fail_closed`、`test_plugin_failed_register_rolls_back_hooks_commands_and_keeps_other_tools`、`test_subprocess_env_allowlist_and_tool_result_path_sanitization`、`test_server_timeout_kills_spawned_child_process`；server 测试增加畸形 cancel 断言与协商版本断言；plugin config 测试增加加密/密钥/篡改 fail-closed 断言；discover_first 测试动态 handler 断言）。
  - Stage B 夹具：**20/20 PASS**；Stage A 夹具：**17/17 PASS**。
  - Stage A 发布冒烟：**10/10 PASS**（`release_no_repo_mutation=PASS`，工作区无 `uv.lock`）。
- **残余项二次修复**：`discover_first=false` 关闭动态 message_handler/tools/list_changed 刷新（legacy 一次性 list_tools）；插件配置敏感值 `enc:v1:` 加密（`INTELLECT_PLUGIN_CONFIG_KEY` 或 `$INTELLECT_HOME/.plugin-config.key` 0600，认证失败 fail-closed）；tools/call 超时/取消单活跃调用时强杀派生子进程（`psutil` 递归）。
- **残余**：纯 Python worker 线程内工作仍为协作式（无法安全强杀线程）；插件配置密钥默认与配置同目录（0600）；无生产部署/真实模型推理。
