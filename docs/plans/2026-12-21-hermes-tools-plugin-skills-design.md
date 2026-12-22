# intellect-toolkit 工具 / 插件 / 技能更新设计方案

> **日期**：2026-12-21
> **基线**：`intellect-toolkit` `origin/main` `a6ca48f`（v0.8.20）
> **依据**：
> - 兄弟仓 `intellect-team/docs/origin/update-summary-2026-08-30-to-2026-12-21.md`
> - 兄弟仓 `intellect-team/docs/origin/review-update-summary-2026-08-30-to-2026-12-21.md`
> - 本仓代码实测（`tools/`、`intellect_toolkit/`、`python_tool_server/`、`plugins/`）
> **范围**：本方案承接 Hermes 窗口内 **tools / plugin / skill / MCP 工具服务 / plugin-catalog 准入** 更新；
> 这些更新**不在 intellect-team 仓设计或实现**。intellect-team 的平台能力（会话权威、审批策略、持久化、
> 多租户作用域、房间、远程执行等）见
> `intellect-team/docs/origin/2026-12-21-intellect-improvement-plan-from-hermes.md`。
> **约束适用范围裁定（评审冻结）**：约束 2「只考虑 Rust 重构其功能、不采用 Python 实现」按**仅适用于 intellect-team**
> 解释；`intellect-toolkit` 自身是独立的 Python 3.12 工具层仓库（wheel + MCP stdio 服务），本方案在本仓按现有
> Python 栈落地，不向 intellect-team 引入 Python 实现。Rust 宿主只消费本仓产出的 wheel、MCP 协议与版本化契约，
> 不读取本仓源码树。若评审改判约束 2 也适用于 toolkit，则本方案需整体替换为独立 Rust 工具运行时立项（另行评审）。
> **不在范围**：connector / vault 不纳入本期方案（与 intellect-team 方案一致，另行评估）；主程序专属子系统
> （DB、OAuth 主机流程、平台适配器、memory provider）不迁入 toolkit。
> **行号/路径说明**：锚点基于上述基线；实施时以符号/函数为准。

---

## 一、结论摘要

Hermes 本窗口在工具生态上的核心投入不是「新增几个工具」，而是把工具层做成**可声明、可校验、可治理、
可热更新**的扩展平台：

1. **插件**：插件 API 大幅扩展（会话环境、子会话、side question、脱敏、idle task、hold_stream hook、
   JSON-RPC 方法、typed events 等）；生命周期具备预检、自动更新、热重载、安装配置、权限/依赖扩权确认；
   plugin-catalog 引入 tier / SHA / capabilities / 数据流披露 / 默认安装策略 / 准入校验。
2. **MCP**：discover-first 协议语义、fail-closed policy、按工具成本与每聊天预算上限、进度事件、
   OAuth refresh token 绑定 issuer、reload diff reconcile、统一安装/状态/禁用/移除。
3. **Skills**：`auto_load` 固定进会话 prompt、per-skill 内容锁、创建目录路由、正文 lint、索引描述长度限制、
   外部来源 `external` provenance tier、托管 gateway guides 发现；技能中心/同步/安全扫描持续加固。
4. **工具结果治理**：MCP 结果阈值、相同重调用引用桩、工具搜索、schema 消毒、spillover 预算已有基础，
   本窗口继续向「按工具成本 + 会话/租户预算」演进。

`intellect-toolkit` 当前已有较扎实的基础：`tools/registry.py`、静态 `toolsets.py`、`MinimalPluginHost`、
`python_tool_server` MCP stdio 服务、`tools/mcp_tool.py`、`skills_hub.py`/`skills_sync.py`/`skills_guard.py`/
`skill_manager_tool.py`/`skill_usage.py` 等。主要缺口是**统一元数据/能力声明、插件生命周期与清单治理、
技能治理开关、工具调用作用域上下文与协议版本化**。

建议按以下优先级落地：

| 优先级 | 编号 | 主题 | 目的 |
|---|---|---|---|
| **P0** | TK-01 | 工具注册表元数据 + `ToolCallContext` + 能力描述 | 让宿主的审批/限额/预算可基于声明执行，且作用域显式传递 |
| **P0** | TK-03 | 插件清单 2.0 + 准入校验 + 目录策略 | 解决插件权限/依赖/SHA/能力来源不可校验问题 |
| **P0** | TK-06 | 技能治理：`auto_load`、内容锁、创建目录、lint、external 信任级 | 对齐 Hermes skills 主线并封住自主写风险 |
| **P1** | TK-02 | 工具结果治理与 MCP 成本/预算 | 复用已有 spillover，补齐 MCP 成本声明、引用桩、会话预算 |
| **P1** | TK-04 | 插件生命周期：预检、热重载、更新/回滚、配置 | 让独立/宿主模式都可安全更新插件 |
| **P1** | TK-05 | `PluginContext` 扩展与宿主能力守卫 | 对齐核心扩展点，同时保持 standalone 不静默失败 |
| **P1** | TK-07 | MCP / `python_tool_server` 协议加固 | 进度通知、上下文元数据、策略边界、版本协商、fail-closed |
| **P2** | TK-08 | 技能中心/同步供应链与隔离加固 | 锁定 hash、回滚、跨 profile 隔离、审计 |

**不做**：不复制 Hermes 的 3,241 条 plugin-catalog 内容；不照搬 Desktop/i18n/Voice/模型目录；
不把主程序专属子系统（DB、OAuth 主机流程、平台适配器、memory provider）搬进 toolkit；
connector / vault 不在本期范围；不改变「工具层独立可安装」的定位。

---

## 二、现状盘点（本仓基线）

| 维度 | 已有实现（锚点） | 缺口 |
|---|---|---|
| 独立定位 | `README.md`：`tools/` + `python_tool_server/` + `intellect_toolkit/` + 随包 web/browser provider；版本与主程序配对 | — |
| 工具注册表 | `tools/registry.py`：`register(name, toolset, schema, handler, check_fn, requires_env, is_async, description, emoji, override, max_result_size_chars, dynamic_schema_overrides...)`；冲突/覆盖保护；toolset 别名；快照；`dispatch`；`check_fn` 30s 缓存；`get_max_result_size` | 无每工具能力/成本/副作用/tier/schema 版本元数据；无调用上下文参数；无统一策略钩子 |
| Toolsets | `intellect_toolkit/toolsets.py`：静态 `TOOLSETS`、`_INTELLECT_CORE_TOOLS`、`_intellect_WEBHOOK_SAFE_TOOLS` | 静态定义，无按 profile/租户/tool 的默认与覆盖策略（宿主侧可注入，但契约未固化） |
| 工具服务 | `python_tool_server/server.py`：MCP stdio；`--toolset`、`--expose-all`、`--deny-dangerous-tools`；暴露危险工具时打 warning | 无握手/版本协商、调用上下文传递、进度通知、取消、策略决策交互 |
| 插件宿主 | `intellect_toolkit/plugin_host.py`：`MinimalPluginHost` 只扫随包 `plugins/`、只自动加载 `kind: backend/platform`；`PluginContext` 提供 `register_tool/providers/hook/command/cli_command` 等；hooks 在独立模式只记录不派发；不支持的方法记 warning 并忽略 | 无预检/热重载/更新回滚/配置管理；manifest 字段少；无 capability 声明与校验 |
| 随包插件 | `plugins/web/*`、`plugins/browser/*` 的 `plugin.yaml`：`name/version/description/author/kind/provides_*` | 无 `tier`、`capabilities`、`sha256`、`config_schema`、`min_host_version`、数据流披露、默认安装策略 |
| MCP | `tools/mcp_tool.py`、`mcp_oauth.py`、`mcp_oauth_manager.py`、`safe_http.py`/`url_safety.py`：stdio/HTTP、OAuth、重连、SSRF/重定向防护、工具发现 | 无按工具成本声明/每会话预算；无 progress 事件桥接；无 reload diff reconcile；OAuth issuer 绑定需核对；`(profile_home, name)` 建键已在基线提交 `74cb479` 落地，需补回归 |
| 技能 | `tools/skills_tool.py`、`skill_manager_tool.py`、`skills_hub.py`、`skills_sync.py`、`skills_guard.py`、`skill_usage.py`、`skill_provenance.py`；已有安全扫描（trusted/community 策略）、锁定文件、curator 用量、pinned 删除保护、写来源 ContextVar | 无 `skills.auto_load`、无 per-skill 内容锁、无 `create_dir` 路由（需核对/补齐）、无正文/描述 lint 与 `index_desc_limit`、无 `external` provenance tier |
| 结果治理 | `tools/budget_config.py`、`tool_result_storage.py`、`tool_output_limits.py`：三层持久化/溢出预算、`MCP_RESULT_SIZE_CHARS = 50_000`、turn budget、persisted-output 标签 | 无 MCP 成本声明/会话级花费上限；无相同重调用引用桩；预算未按调用上下文/会话隔离 |
| 测试 | `tests/test_host_api.py`、`tests/test_standalone_import.py`；宿主边界守卫 | 覆盖面薄，新增能力需补单测与契约测试 |

---

## 三、平台/多租户约束如何落到 toolkit

toolkit 本身不持有租户数据库，但可能被 Rust 宿主以不同方式部署（每租户/每 profile 独立进程，或共享进程多会话）。
因此所有新能力遵守以下原则：

> **部署拓扑假设（评审固化）**：宿主可按租户/profile 独立拉起 tool server 进程，也可能在同一进程内承载多会话；
> 两种形态都必须通过显式 `ToolCallContext` 传递作用域。独立进程形态仍需校验 context；共享进程形态下所有缓存、
> 预算、插件与技能状态必须按 `(tenant_id, profile_id, session_id)` 隔离。TK-01/02/04/05/06/07 的验收均需包含
> 跨 tenant/member/team/project 负向用例（context 串用、预算串用、插件/技能目录越界）。

1. **作用域显式传递，不用进程全局**：MCP 调用参数/元数据携带 `ToolCallContext`：
   ```python
   @dataclass(frozen=True)
   class ToolCallContext:
       tenant_id: str
       profile_id: str
       member_id: str | None = None
       team_id: str | None = None
       project_id: str | None = None
       session_id: str | None = None
       run_id: str | None = None
       client_id: str | None = None
   ```
   缺 `tenant_id` / `profile_id` 时，依赖作用域的路径 fail-closed（返回结构化错误），不回落默认作用域。
2. **内存缓存/预算键必须带作用域**：registry 快照/插件加载按 `profile_id` 隔离；结果预算按
   `(tenant_id, profile_id, session_id)` 隔离；MCP 连接继续按 `(profile_home, name)` 建键（`74cb479`），
   禁止跨 profile/tenant 复用凭据/连接/工具结果桩。
3. **不信任客户端字段**：`ToolCallContext` 由宿主（Rust gateway）在鉴权后注入；toolkit 只做一致性校验，
   不从工具参数中读取调用者自报的 tenant/member 来扩大权限。
4. **宿主审批仍然归宿主**：toolkit 只声明工具风险/能力/成本并返回结构化执行结果；是否允许执行由 Rust 宿主
   的 T-03 审批策略决定。stdio 独立模式无审批层时，继续默认暴露危险工具 + warning，并强化
   `--deny-dangerous-tools` 与可选白名单；不得在 toolkit 内私设不可绕过的批准 UI。
5. **默认关闭/兼容优先**：所有新增配置项先给出默认值，默认行为与基线一致；既有 75 个工具、`tools/registry.py`
   调用签名、插件 `register(ctx)` 入口保持向后兼容（新增参数一律可选）。

---

## 四、详细设计

### TK-01（P0）工具注册表元数据、调用上下文与能力注册

**Hermes 参照**：插件/工具声明 per-model capability、per-tool cost（MCP 每工具申报成本）、
插件 toolset 默认开关、目录 `capabilities` 与数据流披露。

**现状**：`tools/registry.py` 的 `ToolEntry` 只记录基础 schema/handler/toolset/check/描述与 `max_result_size_chars`；
`PluginContext.register_tool` 也无能力/成本字段；宿主无法在调用前知道工具的副作用、网络访问、成本与作用域需求。

**设计**：

1. 扩展 `ToolEntry`（全部字段可选、向后兼容）：
   ```python
   class ToolEntry:
       ...
       capabilities: set[str]           # e.g. {"network", "fs.write", "process.exec", "mcp", "secrets.read"}
       side_effect: str = "unknown"     # "read-only" | "mutating" | "external" | "unknown"
       cost: dict | None                # {"unit": "tokens|requests|chars", "estimate": int, "provider": ...}
       risk_level: str = "unknown"      # low/medium/high/unknown；宿主遇到 unknown 按高风险 Ask
       requires_scope: tuple[str, ...]  # 例：("tenant_id", "session_id")
       schema_version: str = "1"
       default_enabled: bool | None = None
   ```
   `registry.register(..., **meta)` 新增可选关键字。**fail-closed 默认**：旧调用/未显式声明时
   `side_effect="unknown"`、`risk_level="unknown"`，宿主策略必须将 `unknown` 按 `mutating`/高风险 `Ask` 处理，
   **不得默认视为 `read-only`**；内置危险工具清单由测试强制显式声明 `side_effect="mutating"/"external"` 与
   `risk_level="high"`，并随 `describe_tools`/握手输出。
2. 新增 `registry.describe_tools(toolset=None, context=None) -> list[dict]`，输出工具元数据供 MCP 握手/宿主缓存；
   `get_tool_definitions` 仍只输出 provider 需要的 schema，避免污染 prompt。
3. **调用上下文贯通**：
   - `registry.dispatch(name, args, *, context: ToolCallContext | None = None, **kwargs)`；
   - `python_tool_server` 从 MCP 请求元数据解析并校验 `context`，作为关键字参数或 kwargs 传给 handler
     （handler 不接收 context 时忽略，保持兼容）；
   - 需要作用域的工具声明 `requires_scope`，缺失时 `dispatch` 返回结构化错误 `SCOPE_CONTEXT_REQUIRED`。
4. **策略钩子**：增加可选 `policy_check(name, args, context) -> PolicyHint`（不替代宿主决策），用于提前拒绝
   明显越界路径/无会话场景；返回 `allow/deny/ask` 仅作提示，宿主可更严格。
5. **工具集默认策略**：`toolsets.py` 支持从配置读取 `tools.<surface>.enabled/disabled` 的合并结果，保留
   `_INTELLECT_CORE_TOOLS` 为兼容默认；提供纯函数 `resolve_toolset(name, overrides=None)` 便于测试。

**验收**：
- 旧测试全部通过；新增 `tests/test_registry_metadata.py` 覆盖：元数据默认值、未知作用域 fail-closed、
  `describe_tools` 输出稳定、旧签名调用不回归；
- `python_tool_server --expose-all` 工具数量与基线一致（除新增工具外），握手可返回能力清单；
- 跨 profile/tenant 的 context 不会串用。

---

### TK-02（P1）工具结果治理与 MCP 成本/预算

**Hermes 参照**：MCP 每工具申报成本 + 每聊天 MCP 花费上限；工具结果超过阈值告警/引用桩；
进度通知转 live 事件；工具输出截断与溢出治理。

**现状**：`budget_config.py` 已有 `MCP_RESULT_SIZE_CHARS = 50_000`、`ToolResultBudgetConfig.resolve_threshold`
与 `turn_budget`；`tool_result_storage.py` 实现 per-result 持久化与 per-turn 聚合预算；
缺少会话/租户级花费上限、相同重调用引用桩、按调用上下文隔离预算与结构化用量回传。

**设计**：

1. **预算维度与权责**：`ToolResultBudgetConfig` 增加 `session_budget` / `chat_budget`（字符或成本单位）与
   `mcp_cost_cap`；toolkit 内按 `(tenant_id, profile_id, session_id)` 做**进程内软限制/提前拒绝**，超限时优先
   persist 大结果/拒绝高成本 MCP 调用并返回明确 `budget_exceeded` 元数据；**权威上限与持久账本归 Rust 宿主**
   （宿主调用前下发预算余量/令牌并按 T-09 汇总），避免 tool server 重启或按会话分进程后上限失效；
   toolkit 无宿主时明确降级为进程内软限制并告警。
2. **引用桩（stub）**：对同一 `(session_id, tool_name, canonical_args_hash, result_hash)` 的重复调用，
   第二次起可返回短引用指向首次结果（需启用配置）；桩格式固定、包含原始调用 ID/路径/长度，不包含敏感正文；
   与压缩期的工具结果归档指针复用同一格式（宿主/工具两侧契约化）。
3. **MCP 成本透传**：工具元数据 `cost`（TK-01）由 `mcp_tool.py` 从服务器声明/本地配置填充；
   每次调用记录 `{tool, server, cost_estimate, actual_chars/tokens, context_scope}`，通过结果 metadata 返回宿主；
   宿主 T-09 指标可聚合。未知成本默认按保守档计入，不允许服务器自报 0 绕过。
4. **结果元数据字段**：`{"content": ..., "metadata": {"truncated": bool, "persisted": bool, "cost": ...}}`
   （或保持现有 JSON 字符串格式的兼容附加键），不改变现有成功/失败结果解析约定。

**验收**：
- 同会话超预算触发明确错误并停止继续调用；不同租户/会话预算隔离；
- 宿主预算令牌在 tool server 重启/多进程下仍生效（跨进程契约测试）；无宿主时软限制降级有告警；
- 同参数重调用命中引用桩且正文不重复；结果变化不命中；
- MCP 结果超 50K 走现有 spillover 且 metadata 标记一致；
- 单测覆盖字符/成本两种单位与配置默认值。

---

### TK-03（P0）插件清单 2.0、准入校验与目录策略

**Hermes 参照**：plugin-catalog 条目包含 `name/repo/sha/maintainer/tier/category/version/capabilities/docs_url/platforms`
与数据流披露；`plugin-validate` 可复用准入 gate；tier 为 community/official/verified；`default: true` 与
`default: ">=X"` 版本策略；SHA 锁定与权限/依赖扩权确认。

**现状**：本仓 `plugins/web/*`、`plugins/browser/*` 的 `plugin.yaml` 只有基础字段；
`intellect_toolkit/plugin_host.py::_parse_manifest` 只解析子集；没有 admission validator、没有目录索引、
没有 tier/SHA/能力声明，也没有默认安装策略。

**设计**：

1. **Manifest schema v2**（`PluginManifest` 扩展，字段全部可选，缺省回落 v1 行为）：
   ```yaml
   schema_version: 2
   name: web-exa
   version: 1.2.3
   kind: backend                # backend/platform/tool/hook/...
   tier: official               # official | verified | community | external
   sha256: "<canonical artifact tree hash>"   # 安装/更新时校验，算法见下方说明
   maintainer: "ONTOWEB"
   category: web
   capabilities: ["network", "secrets.read:EXA_API_KEY"]
   config_schema: {...}         # JSON Schema，安装时列设置
   requires_env: ["EXA_API_KEY"]
   requires_dependencies: [...]
   min_host_version: ">=0.8.20"
   data_flow: "queries sent to exa.ai"
   provides_tools: [...]
   provides_web_providers: [...]
   default: false               # or ">=0.8.20"
   ```
2. **准入校验器** `intellect_toolkit/plugin_validate.py`（可被 CI/安装/更新/`plugin_host` 复用）：
   - schema 必填与类型校验、名称/路径安全（防路径穿越）、版本语义；
   - `sha256` 与安装源一致性校验（本地目录/归档/远端）：目录安装使用**规范化树哈希**——按相对路径字典序排列，
     每项为 `sha256(file_bytes)` + 路径/可执行位，排除 `.git/`、缓存目录、临时文件与 mtime；归档安装按产物字节哈希。
     算法版本与测试向量写入 validator，后续升级需兼容旧值；
   - `capabilities` 与 `requires_env/requires_dependencies` 一致性检查；
   - `tier` 与可信源映射；`min_host_version` 不满足拒绝加载；
   - 校验失败 fail-closed：不加载、不注册工具；状态与错误原因写入加载结果/审计日志（可查询）。
3. **目录与来源策略**：
   - 本仓提供**内置目录索引**（只覆盖随包 provider 与后续默认插件），不复制 Hermes 的海量社区目录；
   - 从远端/本地目录安装时按 tier 执行策略：`official/verified` 可自动更新；`community` 需显式确认，
     且权限/依赖扩权必须二次确认；`external` 来源仅显式启用；
   - `default` 策略只对宿主允许的 tier 生效，默认不全量自动安装。
4. **兼容**：v1 `plugin.yaml` 自动归一化为 v2 视图（`tier` 默认 `official` 仅用于随包内置插件；本地未知来源默认
   `community`）；`PluginManifest` 旧字段与 `PluginContext` API 不变。

**验收**：
- 合法/非法 manifest 矩阵单测（缺字段、错类型、非法名、SHA 不匹配、超权能力、版本不满足）；
- v1 随包插件全部通过校验并可加载；未知来源默认按 community 处理；
- 准入失败不会部分注册工具/provider；错误信息不泄漏本地绝对路径之外的敏感信息。

---

### TK-04（P1）插件生命周期：预检、热重载、更新/回滚与配置

**Hermes 参照**：默认插件预检（120s preflight）与 detached ensure；更新后热重载 platform adapter 与
dashboard API；安装时列设置并支持 `plugins config`；插件自动更新默认开启并报告；权限/依赖扩权确认。

**现状**：`MinimalPluginHost` 只在启动/显式 `discover_plugins(force=True)` 时全量重扫；
`_load` 直接 import 并调用 `register(ctx)`，没有 generation、原子切换、失败回滚、预检超时与配置管理；
且 Python 模块 `import` 后无法可靠卸载，模块级副作用也无法通过 registry 快照回滚。

**设计**：

1. **插件进程隔离（推荐主路径）**：可热更新/第三方/非随包插件默认运行在独立插件子进程。**注意：toolkit
   基线不存在 subprocess 插件协议**，需新增 Python 子进程插件宿主与 JSON-RPC 协议（字段契约参考 Rust 侧
   `intellect-core/src/plugin/subprocess_protocol.rs` 并做版本化兼容），由宿主或 `MinimalPluginHost` 拉起/健康检查/通信；
   加载、更新、卸载通过**停止旧子进程 + 启动新进程**完成，因此可可靠回滚上一 artifact，不依赖 `importlib.reload`
   或卸载模块。随包内置的声明式 provider 可在进程内加载，但**不承诺热卸载任意 Python 模块**。
2. **分代与原子切换**：每次加载/重载产生递增 `generation`；staging registry 收集工具/provider/hook 元数据与
   manifest 校验，全部通过后原子提交到生效 registry；失败保留上一代并记录错误；正在执行的调用在旧 generation/
   旧进程完成，新调用路由到新一代（引用计数/连接排空），避免半加载状态。
3. **预检（preflight）**：启动后可异步预检 manifest/依赖/导入可加载性；超时值固定为
   `plugins.preflight_timeout_secs` 配置项并在实施前按启动预算确认默认值；只做本地静态/导入检查，不执行工具/
   网络请求；超时/失败 fail-closed 标记插件不可用但不阻塞主服务。
4. **热重载与回滚**：控制入口 `plugins.reload(name|all)`（MCP/JSON-RPC/管理 API，由宿主调用）：校验新 manifest、
   SHA、工具名冲突与能力扩权后切换 generation/子进程；失败自动保留/回滚到上一 artifact；工具 schema 变化时向宿主
   发出版本/失效事件；进程内声明式插件仅支持配置/元数据重载，不支持代码热替换。
5. **更新策略与配置**：更新前保留上一版本 artifact/manifest；自动更新仅在 `tier` 与配置允许时开启，默认**关闭**
   （与 fail-closed/供应链谨慎一致），开启后报告结果；扩权（新增 capability/env/依赖）必须显式确认；
   `plugins.config` 按 `config_schema` 校验/读写，敏感值走既有脱敏与宿主注入；安装后输出需设置项清单；
   配置变更按插件类型选择重载/重启/进程内配置刷新。

**验收**：
- 子进程插件的加载/更新/回滚通过停止旧进程+启动新进程完成；加载失败/冲突/超时后旧版本仍可用；
- 进程内声明式插件明确不承诺代码热替换，仅支持配置/元数据重载；
- 热重载后新调用使用新工具 schema，旧调用完成；更新失败自动回滚；扩权未确认拒绝；
- 配置读写不把 secret 写入日志/返回给无权限调用者；跨租户/profile 配置隔离。

---

### TK-05（P1）`PluginContext` 扩展与宿主能力守卫

**Hermes 参照**：插件 API 扩充——`ctx.register_idle_task`、`ctx.fork_session`、`ctx.side_question`、
`ctx.register_session_env`、`ctx.redact_text`、`register_hook(hold_stream=True)`、plugin JSON-RPC 方法、
session 级事件、typed delegation events、pause check、slash confirm resolver、webhook delivery / cron scheduling
policy / platform reconcile 接缝、profile 级 speech/media/inventory、credentialed provider request、模型设置 helper、
profile-owned `memory history` 绑定等。

**现状**：`MinimalPluginHost` 的 `PluginContext` 有 `register_tool`、provider 注册、hook/command 记录与
`dispatch_tool`；`llm` 与主程序专属能力返回 `FeatureUnavailable` 或 warning 后忽略；hook 在独立模式不派发。
存在**静默忽略**风险（插件以为能力生效但实际没有）。

**设计**：

1. **能力声明 + 显式失败**：`PluginContext` 按能力分组，新增能力先检查 manifest `capabilities` 与宿主能力集；
   独立模式不支持时抛结构化 `HostCapabilityUnavailable`（或返回明确错误），不再仅 warning 后返回 `None`；
   保留现有 `HostCapabilityUnavailable` 机制（`intellect_toolkit.host_api`）并扩展 `HOST_MODULES` 守卫。
2. **优先实现与 standalone 相关的最小扩展面**：
   - `redact_text(text) -> str`：复用 toolkit 脱敏实现，插件日志/回显统一过此出口；
   - `register_session_env(name, value)`：仅记录并返回给宿主，按 `(profile, session)` 作用域，不写进程全局 env；
   - `register_idle_task(name, interval, callback)`：独立模式可运行有界后台任务，必须声明单次超时、最大并发、
     异常记录与 shutdown 取消令牌；宿主模式下是否允许由 capability 决定，失败不影响主服务；
   - `fork_session` / `side_question` / `register_hook(hold_stream=True)`：定义协议/能力位，standalone 默认
     `HostCapabilityUnavailable`，由宿主桥接实现；
   - 插件 JSON-RPC 方法：注册白名单方法名与 schema，宿主通过 MCP/内部 RPC 路由，方法调用带 `ToolCallContext`。
3. **Hook 派发契约**：在 `MinimalPluginHost` 中为 toolkit 内可处理的 hook（如 `pre_tool_call`/`post_tool_call` 的
   纯本地观察者）提供最小派发，其他生命周期 hook 仍由宿主派发；在 manifest 中声明 `provides_hooks`，
   独立模式不派发的 hook 必须显式记录并在加载结果标注 `degraded_hooks`。
4. **安全边界**：插件不能通过 `register_tool` 覆盖核心工具（已有冲突保护）；新增能力不得绕过
   `approval`/`ScopeContext`；`redact_text` 失败必须 fail-closed（宁可拒绝输出也不泄漏原文）。

**验收**：
- 能力缺失时返回结构化错误而非静默成功；
- 新增 hook/方法有 manifest 声明校验；未声明能力调用被拒；
- `register_session_env`/幂等任务不污染其他 profile/session；
- 契约测试覆盖 `PluginContext` 公开方法集合（与主程序同名方法保持签名兼容）。

---

### TK-06（P0）技能治理：`auto_load`、内容锁、创建目录、lint 与 external 信任级

**Hermes 参照**：`skills.auto_load` 将技能固定进每个新会话 prompt；per-skill 内容锁防自主写；
`create_dir` 路由 agent 创建技能到配置目录；超长正文 lint 规则；`skills.index_desc_limit`；
external mount 的 `external` provenance tier；运行中会话发现 managed gateway guides；bundled skills 维护。

**现状**：
- `tools/skill_manager_tool.py` 支持 create/edit/patch/delete/write_file/remove_file，已有安全扫描、
  curator 用量统计与 pinned 删除保护；`skill_provenance.py` 有写来源 ContextVar；
- `tools/skills_guard.py` 有 `trusted`/`community` 策略矩阵与 `should_allow_install`；
- `tools/skills_sync.py` 有 bundled/optional 同步与 `.hub/lock.json` 内容 hash；
- 缺少 `auto_load`、内容锁、`create_dir` 路由（需核对现有配置路径）、正文/描述 lint、`index_desc_limit`、
  `external` 信任级与托管 guide 发现。

**设计**：

1. **`skills.auto_load`（解析在 toolkit，注入在宿主）**：
   - 配置 `skills.auto_load: [skill_name, ...]`（按 profile 生效，可包含官方/用户技能；不存在/被禁用则 warning 不阻塞）；
   - toolkit 提供 `resolve_auto_load_skills(context) -> list[AutoLoadSkill]`：稳定顺序（名称排序）、去重、
     校验 quarantine/blocked、内容锁/lint 状态，并应用总字节/token 上限（超限截断并带明确标记）；
   - **toolkit 不构造会话 prompt**：由 Rust 宿主在会话构造时消费上述结果并注入 system/user 上下文，遵守宿主
     prompt cache 不变量（同一会话内不中途变更，变更默认下一会话生效）；跨仓契约见兄弟仓方案 §七。
2. **per-skill 内容锁（单一真源）**：
   - 以技能目录内 `.lock.json` 为唯一真源：`{schema_version, content_hash, locked_by, locked_at}`；
     `SKILL.md` frontmatter 的 `locked` 仅作展示提示，不作为授权依据（若同时存在以 `.lock.json` 为准并校验一致）；
   - 锁/解锁原子写 `.lock.json` 并记录审计；`content_hash` 覆盖技能目录内受控文件（与 skills_sync hash 口径一致）；
   - `skill_manage` 对锁定技能的 edit/patch/write_file/remove_file/delete 默认拒绝；
     用户显式覆盖（配置/终端命令）才允许，且操作写审计；锁定技能不得被 curator 自动归档（与 pinned 语义区分：
     pinned 仅防删除，lock 防内容修改）；
   - 锁校验覆盖 agent 写入与后台 review 写入（结合 `skill_provenance`），以文件锁/原子替换处理并发写冲突。
3. **`create_dir` 路由**：
   - 配置 `skills.create_dir`（默认 `$INTELLECT_HOME/skills`）；agent 创建/同步技能必须写入该目录下的
     受控根；校验解析后路径在允许目录内、拒绝符号链接逃逸/路径穿越；`skills_sync` 不覆盖用户创建目录中的
     非托管技能。
4. **lint 与索引描述**：
   - `skills_tool`/`skill_manager_tool` 创建/编辑时校验 frontmatter：`name` 合法唯一、`description` 长度上限、
     正文最大行数/字节；超限拒绝并返回可操作错误；
   - 技能列表/索引注入使用 `skills.index_desc_limit`（截断描述，避免索引膨胀）；截断不影响实际加载。
5. **provenance tier 扩展**：
   - `skills_guard.py` 策略矩阵增加 `external`（外部挂载/未知来源）：默认安装或运行需显式确认，
     比 community 更严格或至少同级；`trust_level` 解析不得仅凭文件名/来源字段自报，优先来源元数据；
   - 托管 gateway guides：仅发现宿主通过作用域上下文明确提供的目录/清单，不自行扫描其他 profile/租户路径。
6. **保持兼容**：`skills_hub` 安装流程、`skill_usage` 字段与 curator 自动归档逻辑不破坏；
   新配置默认 `auto_load=[]`、`create_dir` 为空时沿用现有行为、lint 仅对创建/编辑新内容生效（存量技能加载不拒绝）。

**验收**：
- `resolve_auto_load_skills` 顺序/上限/去重/缺失技能降级测试；与宿主的注入契约测试及会话中不变量测试；
- 锁定技能被 agent 写入被拒、显式解锁后可写、curator 不归档；`.lock.json` 与展示字段冲突时以 `.lock.json` 为准；
- `create_dir` 路径穿越/符号链接逃逸负向测试；
- 超长正文/描述、非法 frontmatter 被拒；external 来源按策略拦截；
- 存量技能列表/加载回归通过。

---

### TK-07（P1）MCP 与 `python_tool_server` 协议加固

**Hermes 参照**：MCP SDK v2 `server/discover-first`、fail-closed `policy.py`、简化 CLI 为少数动词、
`notifications/progress` 转 live `tool.progress`、OAuth refresh token 绑定 issuer、reload.mcp 改 diff reconcile、
plain MCP 安装/统一状态/disable/remove、跨 Desktop/TUI/CLI 的 launch diff 与 tool_count、按 profile 缓存连接健康。

**现状**：`tools/mcp_tool.py` 有 stdio/HTTP 传输、OAuth 2.1 PKCE（经 `MCPOAuthManager`）、401 恢复、
连接重试、SSRF/重定向防护、工具发现；`(profile_home, name)` 隔离已由 `74cb479` 落地；
`python_tool_server/server.py` 只有基础 MCP stdio 与 toolset/deny-dangerous 参数。

**设计**：

1. **工具服务协议（stdio）**：
   - 启动握手返回协议版本、能力列表（`tools/describe` 元数据）、当前 profile/toolset 摘要；
   - 工具调用支持可选的 `context`（`ToolCallContext`）与 `trace_id` 元数据；缺必填作用域时返回结构化错误；
   - 转发 MCP 服务器的 `notifications/progress` 为工具进度事件（若宿主消费通道支持），无消费者时忽略；
   - 支持取消（请求取消标记/关闭进程清理），关闭时按现有约束显式 shutdown，防孤儿进程；
   - 保留 `--deny-dangerous-tools` 默认行为；新增 `--fail-closed`（未知/校验失败插件与工具直接不注册）供宿主选用。
2. **MCP 客户端治理**（`tools/mcp_tool.py` 及管理模块）：
   - **SDK 版本与依赖**：在可选依赖/lazy_deps 中显式声明并锁定支持 discover-first 的 `mcp` SDK 版本区间
     （实施前按当前可用 SDK 实测锁定）；SDK 缺失或服务端不支持 discover-first 时降级到旧初始化流程并告警，
     不阻断其他工具；`mcp` 仍为可选依赖，不进入基础依赖；
   - **fail-closed policy**：配置缺失/非法、OAuth 状态不可判定、服务器声明 manifest 校验失败时不连接、
     不暴露工具；明确错误返回宿主；**策略归属**：这些客户端侧校验 fail-closed 在 toolkit 执行，
     是否允许执行危险工具仍由宿主 T-03 审批策略裁决，toolkit 不替代宿主审批；
   - **成本/预算**：结合 TK-01/02 为 MCP 工具填成本元数据，执行前检查宿主下发的预算余量
     （权威上限在宿主；无宿主时为 toolkit 进程内软限制）；
   - **OAuth issuer 绑定**：保存/刷新 token 时校验 issuer 与初始发现一致，不匹配拒绝刷新并提示重新登录；
     令牌不写入日志；
   - **reload diff reconcile**：重载 MCP 配置时做 diff（新增/移除/变更 server），只重连受影响 server，
     原子更新工具注册（避免先删后建窗口）；移除的工具同步注销；
   - **统一状态/禁用/移除**：为工具服务/管理侧提供统一的 MCP server 状态（connected/disabled/error/
     tool_count/auth 状态），严禁把 token 或敏感头放进状态。
3. **连接健康与 profile 隔离**：
   - 保留 `(profile_home, name)` 连接/凭据/环境隔离，并补回归测试（已有提交 `74cb479`）；
   - 健康状态按 profile 缓存，切换 profile 不串用；崩溃/退出时清理子进程与临时文件。
4. **工具 schema 消毒**：复用/整合 `schema_sanitizer.py` 与 `mcp_tool.py::_normalize_mcp_input_schema`，
   确保畸形 JSON Schema 不破坏宿主 provider 请求；失败时降级为最小可用 schema 并告警，不静默丢弃工具。

**验收**：
- 协议握手/上下文/错误码单测；无上下文调用需作用域的 MCP 工具被拒；
- 401/issuer 不匹配/非法配置 fail-closed；reload 仅重连变更 server；
- 两个 profile 并发使用同名 MCP server 不串凭据/连接/结果；
- 危险工具在 stdio 无审批模式下的 warning/deny 行为回归；progress/取消不泄漏敏感数据。

---

### TK-08（P2）技能中心/同步供应链与隔离加固

**Hermes 参照**：skill hub 锁文件 provenance、content hash、per-skill 审计、技能同步/恢复/回滚持续加固。

**现状**：`skills_hub.py`（3,754 行）与 `skills_sync.py` 已有 `.hub/lock.json`、hash、原子替换/备份恢复、
`skills_guard.py` 安全扫描与 `skill_usage.py` curator 状态；但缺少统一版本化契约、跨 profile 隔离测试、
锁定文件完整性校验与失败回滚演练。

**设计**：

1. **Lock v2**：记录 `source/url/tier/sha256/content_hash/files/installed_at/verified_at`；安装/更新前校验源与 hash，
   更新失败恢复备份；支持 `skills sync --verify` 只读校验，不自动联网覆盖用户改动。
2. **隔离**：所有技能路径解析经 `get_intellect_home()`/profile 目录，校验不允许跨 profile/目录外写入；
   同步与 curator 不触碰其他 profile 的技能目录；`skills_hub` 下载继续走 SSRF 防护。
3. **审计与观测**：安装/更新/回滚/拒绝记录结构化审计（不含敏感内容）；列表输出 provenance/tier/锁定状态，
   便于宿主展示与排序。

**验收**：
- 篡改 lock/hash/源后校验失败并阻断；更新失败完整回滚；
- 多 profile 并发同步互不影响；外部技能越权路径被拒；
- 扫描器崩溃 fail-closed；单测/集成测试覆盖。

---

## 五、与 intellect-team 的边界与接口契约

| 归属 | 内容 | 说明 |
|---|---|---|
| **intellect-toolkit（本方案）** | tools registry 元数据/上下文、结果治理、插件清单/生命周期/API、技能治理、MCP 工具服务与客户端工具层 | 本仓 Python 落地；版本仍与主程序配对 |
| **intellect-team（兄弟方案）** | 鉴权/作用域、会话权威、审批策略引擎、持久化消息 uid/seq、委派治理、房间、远程执行同意、租户指标 | Rust 落地；不实现工具/插件/技能生态 |
| 跨仓契约 | `ToolCallContext` 注入方（宿主）、`describe_tools`/能力 manifest（`risk_level/capabilities/cost/side_effect`）、`resolve_auto_load_skills` 结果由宿主注入 prompt、工具结果 metadata、宿主预算令牌、MCP 进度/取消、插件 generation/reload 控制 | 变更需双方契约测试与版本配对；宿主不读取 toolkit 源码；宿主对 `unknown` 元数据 fail-closed |

---

## 六、路线图与门禁

1. **阶段 A（P0）**：TK-01（元数据/上下文）+ TK-03（manifest 2.0/准入）+ TK-06（技能治理）。
   - 门禁：`uv run pytest -q`、standalone import 测试、宿主边界守卫通过；旧工具/插件兼容；
     作用域缺失 fail-closed；安全负向用例齐全；跨 tenant/member/team/project 负向用例（context 串用、技能目录越界）。
2. **阶段 B（P1）**：TK-02（结果/MCP 预算）+ TK-04（生命周期）+ TK-05（PluginContext）+ TK-07（协议/MCP）。
   - 门禁：预算隔离与宿主权威预算/子进程热重载回滚/能力缺失错误/协议握手与 fail-closed 测试；
     所有新配置项记录默认值与回滚方式；不引入未声明网络请求或默认自动更新；跨租户/profile 配置隔离。
3. **阶段 C（P2）**：TK-08（技能同步供应链）+ 与宿主联调的端到端回归。
   - 门禁：跨 profile/租户隔离测试、lock 完整性、性能/超时回归；版本配对检查通过。

**通用约束**：
- 每个条目附验证用例与开关/回滚方式；新增配置默认关闭或行为不变；
- 不把宿主审批/租户鉴权下沉进 toolkit；toolkit 只提供能力声明、上下文校验与结构化错误；
- 不在本仓复制 Hermes 的海量目录条目，不新增 Python 以外的运行时到 toolkit；
- 所有敏感路径（secret/env/token）继续脱敏，日志不输出正文/凭据。

---

## 七、风险与待决事项

| # | 风险/待决 | 应对 |
|---|---|---|
| R1 | 插件 API 扩展面很大，独立模式无法全部支持 | 分能力声明 + 结构化 `HostCapabilityUnavailable`；优先实现 standalone 最小面，其余由宿主桥接 |
| R2 | 热重载与正在运行的调用/工具 schema 冲突 | 第三方/可更新插件默认子进程隔离，更新/回滚通过重启子进程；进程内仅声明式插件支持配置/元数据重载；staging + generation + 引用计数；宿主侧缓存版本化 |
| R3 | 技能 `auto_load` 破坏 prompt cache | 解析在 toolkit、注入在宿主；同会话不中途变更；稳定排序与总量上限；变更默认下一会话生效 |
| R4 | 内容锁与 agent 自主沉淀技能冲突 | 锁只防内容修改，不防查看/加载；`.lock.json` 单一真源；显式解锁与审计；curator 不动锁定技能 |
| R5 | 预算/成本在独立进程内无法跨重启持久化 | 权威预算账本在宿主，宿主下发预算余量/令牌；toolkit 仅进程内软限制，无宿主时明确降级并告警 |
| R6 | 插件 SHA/供应链校验与现有随包插件不兼容 | v1→v2 归一化；规范化树哈希并附测试向量；随包插件默认 official；本地未知来源默认 community + 显式确认 |
| R7 | 约束 2 的适用范围改判（若 toolkit 也必须 Rust） | 本方案按「约束 2 仅适用于 intellect-team」冻结并在头部声明；若改判需重写为独立 Rust 工具运行时立项 |

---

## 八、修订记录

| 版本 | 日期 | 修订内容 |
|---|---|---|
| v1.0 | 2026-12-21 | 初稿：基于 Hermes 2026-08-30→2026-12-21 更新总结、技术评审与本仓代码基线形成方案 |
| v1.1 | 2026-12-21 | 按评审清单修订：头部冻结约束 2 适用范围裁定（仅 intellect-team）并明确 connector/vault 不在范围；§三固化部署拓扑假设与跨 tenant/member/team/project 验收要求；TK-01 `side_effect`/`risk_level` 改为 `unknown` fail-closed 默认消除矛盾；TK-02 明确权威预算归宿主、toolkit 仅进程内软限制并补重启/多进程验收；TK-03 定义规范化树哈希算法；TK-04 热重载改为子进程隔离主路径并限定进程内声明式插件能力；TK-05 补 idle task 生命周期约束；TK-06 `auto_load` 拆分为 toolkit 解析 + 宿主注入，内容锁改为 `.lock.json` 单一真源；TK-07 补 MCP SDK 可选依赖版本策略与策略归属、成本预算口径；跨仓契约补充元数据/auto_load/宿主预算令牌；路线图门禁与风险 R2/R5/R6 更新并新增 R7 |
| v1.2 | 2026-12-21 | 开发计划评审同步修订：TK-04 明确 toolkit 基线无 subprocess 插件协议，需新增 Python 子进程插件宿主与 JSON-RPC 协议（字段契约参考 Rust 侧版本化兼容），同步更新开发计划的实现范围/PR-05/验收 |
