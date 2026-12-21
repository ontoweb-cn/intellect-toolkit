# REPORT — hermes-toolkit-stage-b（TK-02/TK-04/TK-05/TK-07）实施与回归报告

> **日期**：2026-12-21 ｜ **仓库**：`intellect-toolkit` ｜ **基线**：`6b1537b`（Stage A，version `0.8.20`）
> **状态**：步骤 1–9 完成；**未 commit/push**
> **依据**：[Spec](../spec/hermes-toolkit-stage-b-spec.md) ｜ [大纲](../outline/hermes-toolkit-stage-b.md) ｜ [手册](../../../docs/hermes-toolkit-stage-b-manual.md) ｜ [回归记录](../results/hermes-toolkit-stage-b/regression-2026-12-21.md)

## 1. 结论

Stage B 12 项缺陷（D-TK-TK02-01..03、D-TK-TK04-01..03、D-TK-TK05-01..02、D-TK-TK07-01..04）已按批准 Spec §2 范围完成实现；行为测试与回归夹具全部通过，Stage A 既有行为无回归。

| 验证 | 结果 |
|---|---|
| `uv run --extra dev pytest -q` | **49 passed, 1 skipped**（既有 32 passed/1 skipped 不回归 + 新增 17 passed） |
| `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-b/run_stage_b_checks.sh all` | **20/20 CHECK=PASS**（TK-02 5、TK-04 5、TK-05 4、TK-07 6） |
| `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/run_stage_a_checks.sh all` | **17/17 PASS** |
| `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/release_smoke.sh` | **10/10 PASS**（wheel 构建/隔离安装/真实 MCP stdio 握手/版本配对/无工作区污染） |
| `uv.lock` | 已 `rm -f` 清理 |

## 2. 修改/新增文件

### 源码
- `tools/budget_config.py`：`BudgetLimits/BudgetScope/BudgetLedger`、`session_budget/chat_budget/mcp_cost_cap/unknown_cost` 按 `(tenant, profile, session)` 解析与隔离；`BudgetExceededError(code="budget_exceeded")`、`BudgetAccessError(code="budget_scope_denied")`、哈希派生预算令牌、配置校验（非法值 fail-closed、不回显值）。
- `tools/tool_result_storage.py`：结果 metadata 结构化透传与 allowlist 脱敏（`build_result_metadata`/`sanitize_result_metadata`/`maybe_persist_tool_result_with_metadata`）、`budget_exceeded`/`budget_exceeded_payload`/`budget_exceeded_from_error`；保留原持久化/turn 预算 API 与行为。
- `tools/mcp_tool.py`：MCP 成本归属与预算预检（`check_mcp_cost_budget`/`attribute_mcp_cost`/`charge_mcp_cost`）、未知成本保守计入、模型参数不参与身份/预算令牌；`_make_tool_handler` 成功结果附加脱敏 `result_metadata`；客户端配置/OAuth/manifest/issuer 校验、`discover_first` 降级告警、`reload_diff`、fail-closed 配置过滤接入。
- `tools/mcp_oauth.py`：`validate_oauth_manifest`（oauth block/issuer/manifest 一致性校验，失败不泄漏 secret）；SDK 安装提示更新为 `mcp>=1.26.0,<2`。
- `tools/lazy_deps.py`：`MCP_SDK_SPEC="mcp>=1.26.0,<2"`、`MCP_SDK_VERSION_LOCK`、`tool.mcp` 懒依赖、`check_mcp_sdk_version()`/`mcp_sdk_compatible()`。
- `pyproject.toml`：新增可选依赖 `[project.optional-dependencies].mcp = ["mcp>=1.26.0,<2"]`（基础依赖不变，未影响 wheel 构建与隔离安装）。
- `intellect_toolkit/subprocess_host.py`（新增）：Python 子进程插件宿主 + 版本化 JSON-RPC 协议（`initialize`/`register`/`invoke_tool`/`invoke_hook`/`invoke_command`/`shutdown`/取消），`allowed_methods`/`method_whitelist` 能力门面、超时/崩溃清理、`--serve` 子进程运行器。
- `intellect_toolkit/plugin_host.py`：插件 preflight/config schema 校验与持久化、reload/update/rollback/unload、generation/快照/缓存失效、`reload_diff`、`plugin.reloaded/unloaded` 事件（`t10.v1` 契约对齐）与导出；`PluginContext` 新增 `register_config/register_budget/register_lifecycle/require_capability/capability_guard/plugin_config/host_config`，缺能力抛 `HostCapabilityUnavailable`（fail-closed）；旧插件 API 兼容。
- `python_tool_server/server.py`：`--fail-closed`（默认生产开启，`--no-fail-closed` 可关闭）/`--call-timeout`、initialize 严格版本/字段/已初始化校验、未初始化拒绝、`notifications/progress`+`progressToken`、线程化 tools/call 与 `notifications/cancelled` 跟踪清理、超时(-32001)/取消(-32800)、错误脱敏；保留 Stage A `_meta.intellect`→ToolCallContext/requires_scope/meta 工具。

### 测试与夹具
- `tests/test_stage_b.py`（新增，17 个行为用例）：预算隔离/超限/未知成本/无敏感 metadata、插件 preflight/配置/能力守卫/旧插件兼容/reload 失败保留旧 generation/update/rollback/reload 事件契约、真实子进程插件调用/取消/超时/崩溃/白名单、MCP 握手非法版本/fail-closed/progress/取消/超时/错误脱敏/真实 stdio 元工具、SDK 版本锁定与客户端配置/OAuth/manifest/issuer/reload diff 治理。
- `tests/e2e-tests/fixtures/hermes-toolkit-stage-b/run_stage_b_checks.sh`：修正 `grep_code` 递归自调用为 `grep -rnE`（修复 fork 资源耗尽导致的误判），覆盖生成 `results/hermes-toolkit-stage-b/step5-tk*.log`。
- 基线日志保留：`results/hermes-toolkit-stage-b/step5-baseline-tk{02,04,05,07}.log`。

### 文档
- `tests/e2e-tests/outline/hermes-toolkit-stage-b.md`：追加步骤 8 回归结果表。
- `tests/e2e-tests/results/hermes-toolkit-stage-b/regression-2026-12-21.md`：回归记录与缺陷→修复→证据。
- `tests/e2e-tests/spec/hermes-toolkit-stage-b-spec.md`：状态更新为步骤 1–9 完成，追加实施结果/缺陷修复证据/残余 R6。
- `docs/hermes-toolkit-stage-b-manual.md`：增补实施后行为与诊断说明。
- `tests/e2e-tests/cases/hermes-toolkit-stage-b/*.md`（12 份）：追加步骤 8 回归修订脚注。
- 本报告。

## 3. 破坏性与兼容性

- 不涉及 SQL 迁移/数据删除；未修改 Stage A 已验证行为。
- 插件/工具旧 API 签名保持兼容；新增字段/方法为增量；`BudgetConfig` 仅追加默认字段。
- `server` 生产默认 fail-closed，开发/测试可 `--no-fail-closed` 或 `INTELLECT_TOOL_SERVER_FAIL_CLOSED=0` 关闭；initialize 兼容 Stage A/Rust 客户端使用的 `2024-11-05` 与 `2025-03-26`。
- MCP 客户端成本预算默认启用但默认限额宽松（session 1000 / chat 500 / mcp_cost_cap 100 / unknown_cost 1.0），可按配置覆盖。

## 4. 残余（R6）

- 真实模型推理下的 MCP 成本/取消/进度行为未执行（无模型环境），以协议级/本地子进程/单元行为验证。
- 未安装真实 `mcp` SDK 做联网/双仓 Rust 全量测试；SDK 版本锁定与检查经 `importlib.metadata` 模拟验证；双仓仅验证 reload 事件契约结构对齐、Stage A 发布冒烟版本配对与真实 MCP stdio 握手。
- 未做生产/集群部署验证。
- `run_stage_b_checks.sh` 仍为静态存在性 grep 辅助（已修正并全 PASS），最终验收以 `tests/test_stage_b.py` 行为断言与真实 stdio 子进程证据为主。

## 5. 质量与安全评审修复（2026-12-22）

按评审意见修复 P1/P2 项并回归：

| 评审项 | 修复 | 证据 |
|---|---|---|
| BudgetLedger 检查/扣费竞态与空 scope 共享 | `charge()` 单锁内检查+扣费；空 scope `BudgetAccessError`；错误信息用 `bt_v1_` 令牌；MCP 无 scope 返回 `budget_scope_denied` | `test_budget_ledger_atomic_charge_and_missing_scope_fail_closed`；`test_budget_*` |
| MCP 预算/metadata/校验/SDK | 预算检查后置到连接/熔断后；上游 `result_metadata` 覆盖；嵌套 allowlist；SDK 版本导入时校验且 packaging 缺失 fail-closed；`fail_closed=True` 整批拒绝；OAuth/bearer https 与 issuer 拒绝 userinfo | `test_mcp_cost_*`、`test_mcp_client_config_*`、`test_lazy_deps_mcp_sdk_*` |
| 插件回滚与配置脱敏 | `_snapshot_runtime_state/_restore_runtime_state` 完整恢复工具/旧 handler/hooks/commands/config/budget/lifecycle；preflight/reload 配置脱敏；force discover detach；config 随机临时文件 O_EXCL 0600 + key 校验；host_config 值脱敏 | `test_plugin_failed_register_rolls_back_hooks_commands_and_keeps_other_tools`、`test_plugin_reload_*`、`test_plugin_config_*` |
| 子进程环境/协议/进程组 | 最小环境白名单；POSIX 新会话+进程组 SIGTERM/KILL；自定义 host RPC 工作线程；标量 id 校验；子进程先 initialize；路径脱敏扩展 | `test_subprocess_env_allowlist_and_tool_result_path_sanitization`、`test_subprocess_plugin_*` |
| stdio server | 协商版本回显、空 fail-closed env 不关闭、畸形 cancel/id 安全拒绝、并发上限 16；超时/取消协作式 | `test_server_initialize_*`、`test_server_progress_cancel_*`、真实 stdio 测试 |
| 技能/结果存储 | provenance 写失败回滚安装；`list_locked_skill_names` 修正；持久化文件名清洗 | Stage A 测试 + 新增测试 |
| 回归 | 全量 pytest **53 passed, 1 skipped**；Stage B 夹具 **20/20**；Stage A 夹具 **17/17**；发布冒烟 **10/10**；`uv.lock` 清理 | 终端结果、`results/hermes-toolkit-stage-b/step5-tk*.log`、`results/hermes-toolkit-stage-a/release-smoke.log` |

### 5.1 残余项二次修复（2026-12-22）
- `discover_first`：`MCPServerTask._configure_discovery_policy` 解析策略；`false` 时不挂动态 `message_handler`（关闭 `tools/list_changed` 刷新，legacy 一次性 `list_tools`），`true` 保留动态刷新；`test_plugin_config_validation_and_save_no_secret_echo` 增加 handler 断言。
- 插件配置加密：敏感键/敏感值以 `enc:v1:`（HMAC-SHA256 流加密 + HMAC tag）落盘；密钥来自 `INTELLECT_PLUGIN_CONFIG_KEY`（hex/base64 32B）或 `$INTELLECT_HOME/.plugin-config.key`（0600，原子 O_EXCL 创建）；篡改/缺密钥 fail-closed 返回空配置；`test_plugin_config_validation_and_save_no_secret_echo` 验证文件无明文、密钥权限、解密回读、篡改拒绝。
- 超时/取消清理：stdio server 超时/取消在单活跃调用场景通过 `psutil` 递归 terminate/kill 派生子进程；`test_server_timeout_kills_spawned_child_process` 验证子进程被终止；纯 Python 线程内工作仍无法强制终止（R6）。

残余保留：纯 Python worker 线程协助式取消；插件配置密钥默认与配置同目录（0600，生产建议外置 `INTELLECT_PLUGIN_CONFIG_KEY`）；无生产部署/真实模型推理。
