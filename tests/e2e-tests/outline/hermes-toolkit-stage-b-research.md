# hermes-toolkit-stage-b 调研笔记（步骤 1，2026-12-21）

> 模块：hermes-toolkit-stage-b（TK-02 工具结果治理与 MCP 成本/预算、TK-04 插件生命周期、TK-05 PluginContext 扩展与宿主能力守卫、TK-07 MCP/python_tool_server 协议加固）
> 状态：**步骤 1 调研已完成**；步骤 2–5 待继续
> 依据：[toolkit 九步计划](../../../docs/plans/2026-12-21-hermes-toolkit-nine-step-dev-plan.md) 阶段 B；[设计方案](../../../docs/plans/2026-12-21-hermes-tools-plugin-skills-design.md)
> 基线：分支 `docs/hermes-toolkit-design-2026-12-21`@`6b1537b`（含 Stage A），version `0.8.20`；Python 3.15（项目 `uv run` 使用 3.13）；pytest 基线 **30 passed, 1 skipped**；Stage A 发布冒烟 7/7 PASS

## 1. TK-02 工具结果治理与 MCP 成本/预算

### 现有锚点
- `tools/budget_config.py`：`BudgetConfig`/`DEFAULT_BUDGET`，已有 `mcp_` 前缀默认 50K 结果阈值与预算解析优先级（pinned > override > mcp_ > registry > default，约 L21-58）。
- `tools/tool_result_storage.py`：`maybe_persist_tool_result`（L122）超阈值写 sandbox 返回 `<persisted-output>` 预览/路径；`enforce_turn_budget`（L181）按大小优先级持久化未持久化结果，控制单轮总预算；`PERSISTED_OUTPUT_TAG`/`STORAGE_DIR`/heredoc marker。
- `tools/mcp_tool.py`：MCP 工具接入/连接重试/超时（`_DEFAULT_TOOL_TIMEOUT=120`、`_MAX_RECONNECT_RETRIES=5`），但无 MCP 成本归属/预算令牌/session/chat budget；
- `tools/lazy_deps.py`、`tools/schema_sanitizer.py`：可选依赖/工具 schema 清理基础。

### 缺口（初判）
- 无按 `(tenant, profile, session)` 隔离的 `session_budget/chat_budget/mcp_cost_cap` 维度预算与提前拒绝 `budget_exceeded`；
- 结果 metadata 透传/预算令牌/未知成本保守计入缺失；MCP 成本归属与结果存储联动未实现；
- 需要明确成本来源（toolkit 本地计费口径/未知成本策略）。

## 2. TK-04 插件生命周期

### 现有锚点
- `intellect_toolkit/plugin_host.py`：`PluginManifest` v2/validator 已在 Stage A 落地；`MinimalPluginHost._scan/_load` 支持发现/加载/失败回滚，但无预检/reload/update/rollback/配置管理。
- 无 `intellect_toolkit/subprocess_host.py`（Stage B 计划新建），无 Python 子进程插件 JSON-RPC 协议（字段参考 Rust `intellect-core/src/plugin/subprocess_protocol.rs`）。
- `intellect_toolkit/host_api.py` 有 `HostCapabilityUnavailable` 与能力断言基础。

### 缺口（初判）
- 插件预检、热重载、更新/回滚、配置持久化/校验、generation 失效事件未实现；
- 子进程插件宿主/JSON-RPC 协议未实现；插件 reload 与工具注册失效/缓存失效联动缺失；
- 需与 team T-10 契约样例（`plugin_reload_events.v1.json`）对齐。

## 3. TK-05 PluginContext 扩展与宿主能力守卫

### 现有锚点
- `intellect_toolkit/plugin_host.py:184-399`：`PluginContext` 已提供 `register_tool/web_search_provider/browser_provider/hook/command/cli_command/context_engine/image_gen/video_gen/tts/transcription/platform/auxiliary_task/skill` 等；`host_pools`。
- `intellect_toolkit/host_api.py:103-181`：`HostCapabilityUnavailable`/`host_available`/能力断言；`HostCapability` 边界导出。
- `tests/test_standalone_import.py` / `test_stage_a.py` 覆盖独立模式导入与插件校验。

### 缺口（初判）
- `PluginContext` 扩展（如配置/预算/元数据/生命周期回调）与能力缺失错误统一契约未实现；
- 宿主能力守卫/插件能力声明一致性（Stage A capabilities）与调用侧错误映射需补全；
- 子进程插件需要同构 PluginContext RPC 门面。

## 4. TK-07 MCP 与 python_tool_server 协议加固

### 现有锚点
- `python_tool_server/server.py`：`MCP_PROTOCOL_VERSION = "2025-03-26"`；`initialize` 返回 protocolVersion/tools 能力/serverInfo（L319-332）；`tools/call` 已支持 `_meta.intellect` → `ToolCallContext`、requires_scope fail-closed、meta 工具（Stage A），返回 `{content:[{type:text,...}],isError}`；`serve_forever` 仅处理 initialize/ping/tools/list/tools/call 与 notifications/initialized/cancelled（无 progress/取消请求/失败关闭开关/配置校验）。
- `tools/mcp_tool.py`：客户端协议版本 `LATEST_PROTOCOL_VERSION="2025-03-26"`；重连/超时；`tools/mcp_oauth.py:751` 提示 `mcp>=1.26.0`，但未在依赖/可选依赖锁定；无 fail-closed 配置/能力发现降级/成本/issuer/reload diff。
- `tools/schema_sanitizer.py`、`tools/lazy_deps.py` 可作为协议字段/可选 SDK 校验基础。

### 缺口（初判）
- server 缺少协议版本协商/字段校验、`--fail-closed`、progress/cancelled 请求处理、请求级超时/错误码规范化、未初始化状态校验；
- MCP 客户端缺少 SDK 版本锁定与兼容性校验、discover-first/fail-closed 降级、配置/OAuth/manifest 校验、成本/issuer/reload diff 治理；
- 需与 team MCPClient 契约/`describe_tools`/`resolve_auto_load_skills` 回归保持兼容。

## 5. 既有测试与建议任务拆分

- 既有基线：`uv run --extra dev pytest -q` 30 passed/1 skipped；Stage A 夹具 17 CHECK；发布冒烟 7/7；`python_tool_server` 双仓 MCP 联调 6/6 + Rust MCPClient 1 passed。
- 建议阶段 B 工作包顺序：TK-05（PluginContext/能力守卫基础）→ TK-04（子进程插件/生命周期）→ TK-02（结果/成本预算）→ TK-07（MCP 协议/SDK/客户端治理）；但计划允许按 PR 顺序拆分，步骤 2–5 需确定大纲/用例矩阵与 Spec 决策项（预算口径、锁定 SDK 版本、fail-closed 默认、回滚语义）。

## 6. 后续步骤（待继续）

1. 步骤 2：`docs/hermes-toolkit-stage-b-manual.md`；
2. 步骤 3：差异清单/缺陷编号（D-TK-TK02/TK04/TK05/TK07-*）；
3. 步骤 4：大纲/用例/夹具（`cases/hermes-toolkit-stage-b/`、`fixtures/hermes-toolkit-stage-b/`）；
4. 步骤 5：基线执行 + `spec/hermes-toolkit-stage-b-spec.md` 批准门。
