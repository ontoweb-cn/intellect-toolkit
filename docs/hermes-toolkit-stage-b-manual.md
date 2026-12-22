# Hermes Toolkit Stage B 使用手册：结果/成本预算、插件生命周期、能力守卫与 MCP 协议加固

> **日期**：2026-12-21 ｜ **版本**：v1（步骤 2 目标口径；现状差异见 [Stage B 调研](../tests/e2e-tests/outline/hermes-toolkit-stage-b-research.md)）
> **读者**：工具/插件维护者、宿主集成方、安全与运维
> **前提**：Stage A 已交付（`6b1537b`，pytest 30 passed/1 skipped；发布冒烟 7/7）；Stage B 覆盖 TK-02/TK-04/TK-05/TK-07。

## 1. 术语

| 术语 | 含义 |
|---|---|
| 结果预算 | 单工具结果阈值（已有 `mcp_` 默认 50K）+ turn 预算；超限持久化到 sandbox 并返回 `<persisted-output>` 预览 |
| 会话/聊天预算 | 按 `(tenant, profile, session)` 隔离的 `session_budget/chat_budget/mcp_cost_cap`；超限提前拒绝并返回 `budget_exceeded` |
| 预算令牌 | 宿主/结果 metadata 中受控的预算/成本令牌（不可伪造/不泄漏凭据） |
| 未知成本策略 | 无法确定成本的 MCP/工具调用按保守上限计入（避免绕过预算） |
| 子进程插件协议 | Python 子进程插件宿主与 JSON-RPC 协议（预检/加载/调用/卸载/热重载/回滚/配置） |
| 插件 generation | 插件每次加载/重载递增的版本标识；工具/钩子/命令缓存需按 generation 失效 |
| PluginContext 能力守卫 | 插件可注册/调用的宿主能力集合；能力缺失返回明确错误并 fail-closed |
| MCP 协议加固 | server 握手版本协商/字段校验/进度/取消/fail-closed；客户端 SDK 版本锁定、discover-first/降级告警、配置/OAuth/manifest 校验、成本/issuer/reload diff |

## 2. TK-02 工具结果治理与 MCP 成本/预算

### 操作与预期
| 场景 | 预期结果 |
|---|---|
| 单工具大结果 | 超过阈值仍走 `<persisted-output>` 预览/路径；metadata 标记 `truncated/persisted/budget_token` 等结构化字段 |
| turn 预算 | 多工具结果超预算时按大小优先持久化，控制上下文膨胀；不丢关键状态 |
| 会话/聊天/MCP 成本预算 | 预算按 `(tenant, profile, session)` 隔离读取；超限前提前拒绝返回 `budget_exceeded`；不跨会话/租户占用 |
| MCP 成本归属 | MCP 工具调用成本归入对应会话/租户；未知成本按保守上限计入；不写入敏感内容 |
| 结果 metadata 透传 | 结果/持久化预览 metadata 可透传到宿主，不含 prompt/凭据原文 |

### 错误路径
| 情形 | 结果 |
|---|---|
| 超单工具/会话/聊天预算 | 持久化或 `budget_exceeded` 明确拒绝；不静默截断关键结果 |
| 未知/非法成本字段 | 保守计入；非法配置拒绝/回退安全默认 |
| 跨租户/跨会话预算查询 | 拒绝/不可见 |
| 成本 metadata 含敏感值 | 仅数值/枚举/ID；脱敏/拒绝 |

## 3. TK-04 插件生命周期

### 操作与预期
| 场景 | 预期结果 |
|---|---|
| 预检 | 加载前校验 manifest v2/路径/树哈希/版本/能力/配置（复用 Stage A validator）；失败不加载不注册 |
| 加载与配置 | 按 plugin 配置项校验/保存；缺配置使用默认或拒绝（fail-closed） |
| 热重载 | 重载成功注册新 generation 工具/钩子，旧 generation 失效；失败保留旧版本（回滚/无残留） |
| 更新/回滚 | 支持更新到新版本并回滚上一版本；校验失败/运行失败可回滚；事件记录 generation |
| 子进程插件 | Python 子进程宿主 JSON-RPC 协议：握手/能力/调用/卸载/超时/取消；崩溃重启或 fail-closed |
| reload 失效事件 | 产出与 team 契约 `plugin_reload_events.v1.json` 一致的 `plugin.reloaded/unloaded` 事件，generation 递增 |

### 错误路径
| 情形 | 结果 |
|---|---|
| manifest/路径/哈希/能力校验失败 | 拒绝加载，无部分注册，错误脱敏 |
| 重载/更新失败 | 保留旧 generation/回滚，不破坏现有工具 |
| 子进程崩溃/超时/协议错误 | 明确错误/fail-closed，清理子进程；不泄漏凭据 |
| 配置非法 | 拒绝并返回明确错误；敏感配置不回显 |

## 4. TK-05 PluginContext 扩展与宿主能力守卫

### 操作与预期
| 场景 | 预期结果 |
|---|---|
| 扩展 PluginContext | 提供配置/预算/元数据/生命周期/重新加载等受控扩展方法；与 Stage A manifest capabilities 对齐 |
| 能力缺失守卫 | 插件调用未声明/不可用宿主能力 → 明确 `HostCapabilityUnavailable`/能力错误，不静默降级 |
| 旧插件兼容 | 既有插件注册 API 保持兼容；新增扩展可选、默认安全 |
| 子进程门面 | 子进程插件通过 RPC 门面获得等价受控能力；越权方法拒绝 |

### 错误路径
| 情形 | 结果 |
|---|---|
| 未声明能力/宿主不可用 | fail-closed 明确错误；不执行越权操作 |
| 参数/配置非法 | 校验错误；不污染宿主状态 |
| 旧插件无新字段 | 默认兼容并沿用 Stage A 校验 |

## 5. TK-07 MCP 与 python_tool_server 协议加固

### 操作与预期
| 场景 | 预期结果 |
|---|---|
| 握手/版本协商 | initialize 校验 protocolVersion/字段；不兼容/非法请求明确 JSON-RPC 错误；已初始化状态校验 |
| 上下文/进度/取消 | `_meta.intellect` → ToolCallContext；工具调用支持 progress 通知与 `notifications/cancelled` 取消/超时清理；不把模型参数当身份 |
| fail-closed | `--fail-closed` 模式下配置/协议/SDK 不满足时拒绝启动/连接，不静默降级 |
| MCP 客户端治理 | SDK 版本调研/锁定（`mcp>=1.26.0` 现状）、配置/OAuth/manifest 校验、discover-first/降级告警 |
| 成本/issuer/reload diff | 客户端调用记成本/issuer/reload diff；未知成本保守计入；敏感信息不入日志 |
| 兼容回归 | `describe_tools`/`resolve_auto_load_skills` 元工具、旧 tools/list/call 与双仓 Rust MCPClient 联调保持兼容 |

### 错误路径
| 情形 | 结果 |
|---|---|
| 未初始化/非法参数/未知工具/能力缺失 | 结构化 JSON-RPC 错误，不崩溃；不泄漏内部栈/路径 |
| 取消/超时/子进程死亡 | 返回取消/超时错误，清理资源；后续请求可恢复或 fail-closed |
| SDK/配置/OAuth/manifest 不合规 | fail-closed 拒绝连接/启动；告警可诊断 |
| 模型参数试图注入身份/配置 | 忽略/拒绝；身份仅来自宿主 `_meta` 与受控配置 |

## 6. 权限与隔离矩阵

| 资源 \ 操作 | 同租户/profile/session | 跨 session/tenant | 未声明能力/未知来源 | 模型参数 |
|---|---|---|---|---|
| 预算/成本 | 读取/扣减本域 | 拒绝/不可见 | 保守计入/拒绝 | 不可改预算/令牌 |
| 插件配置/重载 | 按授权 | 隔离 | fail-closed | 不参与 |
| PluginContext 能力 | 按声明 | 拒绝 | 明确错误 | 不参与 |
| MCP 上下文/票据/配置 | 宿主 `_meta` | 拒绝 | fail-closed | 不参与身份/配置 |

## 7. 诊断与复跑（步骤 5 后补充）

| 目的 | 命令/路径 |
|---|---|
| Stage B 基线/功能检查 | `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-b/run_stage_b_checks.sh all` |
| 全量测试 | `uv run --extra dev pytest -q` |
| 证据目录 | `tests/e2e-tests/results/hermes-toolkit-stage-b/` |
| Spec/报告 | `tests/e2e-tests/spec/hermes-toolkit-stage-b-spec.md`、`tests/e2e-tests/reports/REPORT-hermes-toolkit-stage-b-2026-12-21.md`（步骤 9） |
| 回归记录 | `tests/e2e-tests/results/hermes-toolkit-stage-b/regression-2026-12-21.md` |
| 基线日志备份 | `tests/e2e-tests/results/hermes-toolkit-stage-b/step5-baseline-tk{02,04,05,07}.log` |

## 8. 实施后行为说明（步骤 8，2026-12-21）

> 本节记录实际落地 API/开关与运行口径；§1–§6 为目标口径，二者一致。

### 8.1 TK-02 预算/结果 metadata
- `tools/budget_config.py`：
  - `BudgetConfig` 新增 `session_budget`（默认 1000）、`chat_budget`（500）、`mcp_cost_cap`（100）、`unknown_cost`（1.0）；原 `resolve_threshold`/`turn_budget` 行为不变。
  - `resolve_budget_limits(config, tenant_id=..., profile=..., session_id=...)` 支持顶层键与 `tenants -> profiles -> sessions` 覆盖；非法值（负值/非数值/NaN/Inf/bool）抛 `BudgetConfigError`（fail-closed，不回显值）。
  - `BudgetLedger`：`charge(scope, cost=None, mcp=...)` 先检查 session/chat/mcp 上限，超限抛 `BudgetExceededError`（`code="budget_exceeded"`）且不改变用量；未知/非法成本按 `unknown_cost` 计入并标记 `cost_attribution="unknown_cost"`；`get_usage` 按 scope 隔离，绑定 tenant 的账本跨租户访问抛 `BudgetAccessError`（`code="budget_scope_denied"`）。
  - 预算令牌：`make_budget_token()` 返回 `bt_v1_<sha256 前 24 位>`，不含原始 tenant/profile/session；`is_valid_budget_token()` 校验。
- `tools/tool_result_storage.py`：
  - `maybe_persist_tool_result_with_metadata(...) -> (output, metadata)` 返回结构化 metadata（`schema_version/tool/tool_call_id/truncated/persisted/persisted_id/original_chars/returned_chars/budget_token/cost/cost_attribution/unknown_cost/mcp_cost`）。
  - `sanitize_result_metadata()` 仅保留 allowlist 数值/枚举/受控 ID/令牌；prompt/content/凭据/未知键/非法令牌/超长字符串被丢弃。
  - 超限拒绝统一用 `budget_exceeded(...)` / `budget_exceeded_payload(...)` / `budget_exceeded_from_error(...)` 返回 `{"error":"budget_exceeded","code":"budget_exceeded",...}`。
- `tools/mcp_tool.py`：`check_mcp_cost_budget`（调用前预检/预扣）、`attribute_mcp_cost`（超限转 payload）、`configure_mcp_budget/reset_mcp_budget`；scope 仅取宿主 `context`/`ToolCallContext`/session 环境变量，模型 `arguments` 中的 `budget_token`/`tenant_id` 不生效；成功结果附带脱敏 `result_metadata`。

### 8.2 TK-04/TK-05 插件与子进程
- `intellect_toolkit/plugin_host.py`：
  - `preflight_plugin(plugin_dir, root=..., config=...) -> {ok, errors, config_errors, manifest, config}`：复用 Stage A `plugin_validate` + manifest `config_schema` 校验，不导入/不注册。
  - `validate_plugin_config / load_plugin_config / save_plugin_config`：支持 `type/required/properties/enum/pattern/minLength/maxLength/minimum/maximum/additionalProperties/default`；配置写入 `$INTELLECT_HOME/plugin-config.json`（0600，原子替换）；错误仅返回字段级信息，不回显值。
  - `MinimalPluginHost` / 模块级 `reload_plugin/update_plugin/rollback_plugin/unload_plugin/plugin_generation/plugin_reload_events`：每次成功加载/重载/更新/回滚递增 generation；重载/更新失败保留旧 generation 且完整恢复旧工具/钩子/命令（无部分注册）；成功/回滚/卸载产出 `plugin.reloaded`/`plugin.unloaded` 事件；`export_reload_events()` 返回 `{"schema_version":"t10.v1","events":[...]}` 对齐 team `plugin_reload_events.v1.json`；`reload_diff(before, after)` 返回 added/removed/unchanged/generation_before/after（工具/钩子/命令缓存按 generation 失效）。
  - `PluginContext` 扩展：`require_capability(cap)`、`capability_guard(cap)`、`plugin_config`、`host_config`（脱敏）、`register_config(defaults, schema)`、`register_budget(session_budget=..., chat_budget=..., mcp_cost_cap=..., unknown_cost=...)`、`register_lifecycle(event, callback)`；需 manifest `capabilities` 声明，缺失/未知抛 `HostCapabilityUnavailable`（`code="HOST_CAPABILITY_UNAVAILABLE"`）；旧 `register_tool/hook/command/...` 兼容。
- `intellect_toolkit/subprocess_host.py`：
  - 宿主：`SubprocessPluginHost(plugin_dir=... | command/args, timeout=..., init_timeout=..., allowed_methods=..., method_whitelist=..., host_capabilities=...)`，方法 `start/initialize/register/invoke_tool(name,args,context,progress_token=...,timeout=...)/invoke_hook/invoke_command/ping/cancel(request_id, reason)/shutdown/stop(force=True)`；上下文仅取宿主允许字段并序列化为 subprocess context；发送方法须在 `allowed_methods`；子进程反向 RPC 仅允许 `method_whitelist`/`CAPABILITY_RPC_WHITELIST`（默认 `host.ping/host.metadata/host.log`），越权返回 `-32601` 并记录 `_capability_denials`。
  - 协议：`SUBPROCESS_PROTOCOL_VERSION="1.0"`，initialize 返回不兼容版本 -> 终止子进程并抛 `SubprocessProtocolError`；超时 -> 发取消通知、清理子进程并抛 `SubprocessTimeoutError`；子进程退出/崩溃 -> `SubprocessCrashedError` 并清空 pending；取消 -> `SubprocessCancelledError`。
  - 子进程运行器：`python -m intellect_toolkit.subprocess_host --serve <plugin_dir>`；插件模块可选实现 `initialize(params)`、`register()`、`invoke_tool(name,args,context,cancel_event=None,progress_callback=None)`、`invoke_hook`、`invoke_command`、`shutdown`；支持 `notifications/progress` 与 `notifications/cancelled`（回 -32800）。

### 8.3 TK-07 MCP server / 客户端治理
- `python_tool_server/server.py`：
  - 启动开关：`--fail-closed`（默认开启，生产 fail-closed；插件发现失败/无可用工具拒绝启动）、`--no-fail-closed`（开发/测试显式关闭）、`--call-timeout`（默认 120s）；环境变量 `INTELLECT_TOOL_SERVER_FAIL_CLOSED=0` 可关闭。
  - 握手：initialize 必须为对象、`protocolVersion` 在 `2024-11-05`/`2025-03-26` 内、`capabilities` 为对象、`clientInfo.name` 必填；重复 initialize 返回 `-32600`；未初始化时 `tools/list`/`tools/call` 返回 `-32600`；非法 JSON 返回 `-32700` 并继续服务。
  - 工具调用：`_meta.intellect`→`ToolCallContext`、`requires_scope` fail-closed、`describe_tools`/`resolve_auto_load_skills` 元工具与 Stage A 兼容；模型 `arguments` 中的身份/预算字段被忽略。
  - 进度/取消/超时：`_meta.progressToken` 触发 `notifications/progress`（0/.../1 与 handler `progress_callback` 增量）；tools/call 在 worker 线程执行，`notifications/cancelled` 立即使原请求返回 `-32800` 并清理 in-flight；`_meta.intellect.timeout`（0<timeout<=3600）超时返回 `-32001` 并清理；取消/超时后服务仍可响应 ping/后续请求。
  - 错误脱敏：错误文本去除绝对路径（`<path>`）与凭据（`[REDACTED]`），不返回 traceback/栈；完整日志仅写 stderr。
- `tools/lazy_deps.py` / `pyproject.toml`：`MCP_SDK_SPEC="mcp>=1.26.0,<2"`、`MCP_SDK_VERSION_LOCK`、`LAZY_DEPS["tool.mcp"]`、`check_mcp_sdk_version()`/`mcp_sdk_compatible()`；可选依赖 `mcp = ["mcp>=1.26.0,<2"]`。
- `tools/mcp_tool.py`：`validate_mcp_client_config`/`client_config_valid`（transport/url/command/args/env/headers/timeout/transport/auth/oauth/sampling/manifest/issuer/discover_first，错误不回显值）、`validate_mcp_client_manifest`、`resolve_oauth_issuer`（https + config/oauth/manifest 一致性）、`resolve_discover_policy`（`discover_first=false` 时输出降级告警）、`reload_diff(old, new)`（仅 server 名与变更字段名，不泄漏值/凭据）、`validate_mcp_server_configs`（fail-closed 过滤非法配置，接入 `register_mcp_servers`）
- `tools/mcp_oauth.py`：`validate_oauth_manifest(server_name, config)` 校验 oauth 字段/issuer/manifest 一致性，不回显 client_secret/header。

### 8.4 复跑与验收口径
- 全量 pytest：`uv run --extra dev pytest -q`（结果为 49 passed, 1 skipped）。
- Stage B 夹具：`bash tests/e2e-tests/fixtures/hermes-toolkit-stage-b/run_stage_b_checks.sh all`（静态存在性辅助，已修正 `grep_code` 递归问题；全部 PASS）。
- Stage A 回归：`bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/run_stage_a_checks.sh all`（17/17 PASS）与 `release_smoke.sh`（10/10 PASS）。
- 运行 `uv` 后会生成工作区 `uv.lock`，提交前执行 `rm -f uv.lock`。

## 9. 评审修复后的行为细化（2026-12-22）

- **预算账本**：`BudgetLedger.charge()` 在同一把锁内完成检查与扣费（并发不可突破限额）；空 scope（tenant/profile/session 全空）抛出 `BudgetAccessError` fail-closed；错误信息仅含 `bt_v1_...` 令牌不含原始 ID；MCP 无宿主 scope 时返回 `budget_scope_denied` 拒绝调用。
- **MCP 调用与 metadata**：预算检查移到熔断器/连接检查之后（服务器不可达/熔断不消耗预算）；上游 MCP 返回的 `result_metadata` 一律被宿主覆盖；嵌套 `result_metadata` 逐字段校验；SDK 导入时调用 `check_mcp_sdk_version()`，不满足 `>=1.26.0,<2` 或 `packaging` 不可用则禁用 MCP（fail-closed）；`validate_mcp_server_configs(fail_closed=True)` 若存在任一非法配置则整批拒绝（返回空集合），`fail_closed=False` 仅跳过非法并告警；`auth=oauth/bearer` 要求 https URL；issuer 拒绝 userinfo。
- **插件宿主**：`preflight_plugin` 返回的 `config` 对敏感键/敏感值脱敏并附 `config_keys`；`reload_plugin` 返回 `config_keys` 不再回显配置值；加载失败（导入/register）按运行时快照完整恢复工具（含被覆盖旧 entry）、hooks/commands/CLI 命令、config/budget/lifecycle 与 tool_names，无部分残留；`discover_and_load(force=True)` 先 detach 已加载插件再清空；`save_plugin_config` 校验 plugin_key，使用随机临时文件 + `O_EXCL` 0600 原子替换；`sanitize_host_config` 对敏感值模式脱敏。
- **子进程插件宿主**：子进程环境仅传最小安全白名单（`PATH/HOME/LANG/...`、XDG、PYTHONPATH、显式 `INTELLECT_HOME`、插件显式 env），不再继承宿主 API Key/Token；POSIX 以新会话启动并对进程组 terminate/kill（清理孙进程）；自定义 `host_capabilities` 在工作线程执行避免阻塞 reader；反向/响应 id 必须为标量；`notifications/cancelled`/JSON-RPC id 非标量被安全忽略；子进程侧 `register/invoke_*/shutdown` 必须先 `initialize`；错误脱敏补充 `/var`、`/opt`、`/etc`、`/usr` 路径。
- **MCP stdio server**：initialize 回显协商后的客户端 `protocolVersion`（支持 `2024-11-05`/`2025-03-26`）；`INTELLECT_TOOL_SERVER_FAIL_CLOSED` 空值不再关闭 fail-closed；取消通知 requestId 非标量安全忽略，通知处理异常不崩主循环；非标量请求 id 直接 `-32600`；并发 tools/call 上限 16（超出返回 `-32000`）；取消/超时仍为协作式（线程可能继续执行，记 R6）。
- **技能与结果存储**：`install_from_quarantine` 的 `.provenance.json` 写入失败会删除安装目录并抛错（不再静默留下无来源技能）；`list_locked_skill_names` 修正重复调用/布尔表达式；`tool_result_storage` 的持久化文件名对 `tool_use_id` 做安全字符清洗（防路径穿越）。
- **残余项进一步修复**：`discover_first=false` 现在进入 legacy connect-first 模式（`MCPServerTask._configure_discovery_policy` 关闭动态 `message_handler`/`tools/list_changed` 刷新，仅一次性 `list_tools`，`discover_first=true` 保留动态刷新），仍记录降级告警；插件配置敏感键/敏感值落盘前用 `enc:v1:` 认证加密（HMAC-SHA256 流加密 + 认证 tag，密钥来自 `INTELLECT_PLUGIN_CONFIG_KEY`（hex/base64 32 字节）或 `$INTELLECT_HOME/.plugin-config.key` 0600，校验失败 fail-closed 返回空配置）；`tools/call` 超时/取消时除设置协作 `cancel_event` 外，还会在单活跃调用场景强杀该调用派生的子进程（`psutil` 递归子进程 terminate/kill），纯 Python 线程内工作仍无法强制终止（记 R6）。
- **残余口径**：纯 Python 线程取消/超时仍为协作式（无法安全强杀线程）；插件配置密钥与配置同目录存放（0600，运维应通过 `INTELLECT_PLUGIN_CONFIG_KEY` 外置更好）；无生产部署/真实模型推理验证。

## 10. 技术评审修复（2026-12-22）

- **MCP EOF 子进程清理**：`python_tool_server/server.py` 的 `serve_forever` EOF/断开路径在取消所有 in-flight 请求后调用 `_cleanup_call_processes(state, force=True)`；`_cleanup_call_processes` 增加 `force` 参数，EOF 时即使存在多个并发调用也会对该调用基线派生子进程 terminate/kill，避免宿主退出后遗留孤儿进程。
- 超时/取消路径保持 `force=False`（仅单活跃调用清理，避免误杀其他并发调用子进程）；纯 Python 线程内工作仍无法强制终止（R6 口径不变）。
