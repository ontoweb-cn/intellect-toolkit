# Hermes 工具/插件/技能改进九步交付开发计划（intellect-toolkit）

> **日期**：2026-12-21
> **依据**：
> - [intellect-toolkit 设计方案](./2026-12-21-hermes-tools-plugin-skills-design.md)
> - 兄弟仓 [intellect-team 开发计划](../../../intellect-team/docs/plans/2026-12-21-hermes-improvements-nine-step-dev-plan.md)
> - 九步交付法：调研 → 手册 → 双向检视 → 用例/夹具 → 执行 → **Spec 批准门** → 修复 → 审查/构建/部署 → 回归全通 → 终检/报告/归档/记忆
> **状态**：开发规划（步骤 0）；尚未进入步骤 1 实测，各阶段执行到步骤 5 后必须在 Spec 批准门停下待批。
> **约束**：本仓按既有 Python 3.12 工具层栈落地（约束 2 仅适用于 intellect-team，已在设计方案头部冻结）；不改 `intellect-team` 的实现；跨仓契约按双方计划同步验收。

---

## 一、开工判断与九步适配

### 1.1 适用性

本计划覆盖 TK-01～TK-08 共 8 个工具层工作包，涉及 `tools/`、`intellect_toolkit/`、`python_tool_server/`、`plugins/` 与技能目录/配置/协议，属于模块级功能新增与治理改造，符合九步交付适用场景。

### 1.2 用户等价面（R1 适配）

本仓无浏览器 UI，用户等价面定义为：

| 能力 | 用户等价入口 | 说明 |
|---|---|---|
| 工具注册/调度/结果治理（TK-01/02） | 真实 `python_tool_server` MCP stdio 协议调用；宿主同等 MCP 请求（真实子进程） | 通过 MCP 客户端发起真实请求，不直接调用 `registry.dispatch` 冒充端到端；单测可直调作为补充 |
| 插件安装/加载/热重载/配置（TK-03/04/05） | 真实插件目录/子进程 + 管理入口（MCP/CLI/宿主调用） | 插件 manifest/文件通过 CLI/安装 API 或真实目录加载；禁止绕过 validator 手工注册 |
| 技能管理/同步（TK-06/08） | 真实 `skill_manager_tool`/技能工具调用、真实技能目录与 profile home | 以工具调用/CLI 操作为用户等价入口，文件 fixture 放在受控目录外后经操作引入 |
| MCP 治理（TK-07） | 真实 `tools/mcp_tool.py` 连接测试服务器（stdio/HTTP fixture）+ 工具调用 | 测试服务器作为 fixture，契约调用走真实客户端路径 |

**R1 现状注记**：无浏览器页面，不适用浏览器自动化；后端/MCP/CLI 作为用户等价面在手册中显式说明。目录/文件上传类若无 UI，使用受控 fixture 路径 + 真实工具/安装入口并在报告留痕。

### 1.3 其他硬约束落点

- **R2**：无浏览器文件上传弹窗；插件/技能 fixture 文件预先放测试临时目录，经真实安装/导入命令传入；不要求用户接管系统对话框。
- **R3/R5**：测试数据统一 `e2e-tk-<日期>-...` 命名空间（临时 `INTELLECT_HOME`/profile、插件名、技能名、MCP server 名、session/tenant id），用例结束清理临时目录/进程；共享 fixtures 只读。
- **R4**：跨模块联动在目标侧断言（工具返回结果、注册表快照、插件加载状态、MCP 握手响应、技能目录状态），不在发起侧自证。
- **R6**：SDK 不可用、平台差异（fcntl/文件锁/子进程）、真实宿主模式不可用、跨仓契约版本不匹配等，逐条编号记录，不伪造通过。

### 1.4 运行环境与基线确认（步骤 1 前置）

1. 确认 Python 3.12 virtualenv、`uv run pytest -q` 可运行；记录基线测试数（现有 `tests/test_host_api.py`、`tests/test_session_context.py`、`tests/test_standalone_import.py`）。
2. 确认 `python -m python_tool_server --expose-all` 真实子进程可启动、MCP stdio 可握手（记录工具数量基线，README 口径 75）；确认包版本与主仓配对区间 `>=0.8.20,<0.9`。
3. 运行环境使用临时 `INTELLECT_HOME`/profile 目录，避免污染本机 `~/.intellect`；确认 `INTELLECT_BUNDLED_PLUGINS` 等路径开关。
4. 建立 `tests/e2e-tests/`（步骤 1 时创建）并遵循 outline/cases/fixtures/results/spec/reports 子目录约定；在 `pyproject.toml` 注册 `e2e` marker（PR 单元门禁用 `-m "not e2e"`，步骤 5/8 回归用 `-m e2e`）；已有的 `tests/` 单测继续作为回归基线，避免默认收集环境依赖 e2e 用例。
5. 真实运行库/宿主确认：toolkit 独立运行库为真实 MCP stdio 子进程 + 临时 profile；宿主联调使用真实 `intellect-team` gateway 的 tool server 启动点（按兄弟计划环境确认）；不涉及生产部署。

---

## 二、九步交付统一流程与产物路径

| 步骤 | 执行内容 | 产物路径（相对本仓） | 退出条件 |
|---|---|---|---|
| 1 调研 | 读 `tools/`/`intellect_toolkit/`/`python_tool_server/`/`plugins/` 源码；确认基线、启动/插件/技能调用链、跨仓契约 | `tests/e2e-tests/outline/hermes-toolkit-<phase>-research.md` | 每个 WP 的代码锚点/入口/配置/依赖/风险定位完成；环境基线确认 |
| 2 手册 | 业务术语写用户手册（入口/操作/预期/错误路径/作用域与隔离） | `docs/hermes-toolkit-<phase>-manual.md` | 覆盖正常/边界/错误/权限拒绝；三标准达标（响应/日志可见、业务能懂、技术可印证） |
| 3 双向检视 | 手册每条口径找代码依据；代码每个用户可见行为回填手册；差异清单 | 并入 research/outline 的「差异清单」节 | 无未解释差异；修订回手册 |
| 4 大纲/用例/夹具 | 五轴用例矩阵 + 真实 stdio/profile/插件 fixture | `tests/e2e-tests/outline/hermes-toolkit-<phase>.md`、`cases/hermes-toolkit-<module>/TC-TK-*.md`、`fixtures/hermes-toolkit-<phase>/` | 用例覆盖全场景；夹具可直传/可重复、带 e2e 清理说明 |
| 5 执行 | 按大纲执行；FAIL 记根因；缺陷编号（F-/D-） | `tests/e2e-tests/spec/hermes-toolkit-<phase>-spec.md` | 用例跑完；缺陷清单/修复方案/取舍/报告归档路径明确；**停在批准门待批** |
| 6 修复 | 仅修批准范围；每项 diff + 自测 | 源码 + 单测/契约测试 | 全部必修项落地；每项自测证据 |
| 7 审查+构建+部署 | 代码审查（P0/P1 必清）→ 按 §五门禁执行单元/契约/独立安装与 wheel 构建（`uv build --wheel` + 隔离 venv 安装冒烟）→ 在真实 MCP 子进程/临时 profile 验证生效 | 审查记录、构建日志、验证记录 | 无错误；P0/P1 清零；真实子进程握手/工具数/加载状态确认新代码生效；无构建环境项记 R6 |
| 8 回归至全通 | 全量重跑步骤 4 用例（`-m e2e`）；每个修复项用户级验收证据；3 次失败降级 R6 | `tests/e2e-tests/results/hermes-toolkit-<phase>/` | 全量通过或受限项编号记录 |
| 9 终检+报告+归档+记忆 | 手册↔用例↔实测三方一致；归档 MCP 请求/响应、stdio 日志、profile 状态快照、wheel 安装/启动日志；报告含 R6 专节；更新项目记忆 | `tests/e2e-tests/reports/REPORT-hermes-toolkit-<phase>-<date>.md`、`results/`、项目记忆 | 三方一致；报告/归档完成；记忆更新 |

> 批准门规则：每阶段步骤 5 结束停下提交 Spec 待用户批准；批准后连续执行至步骤 9，不再中途确认（除用户预先授权）。

---

## 三、阶段与工作包（WBS）

### 3.1 阶段总览

| 阶段 | 工作包 | 依赖 | 阶段出口 |
|---|---|---|---|
| **阶段 A（P0）** | TK-01 工具注册表元数据/上下文、TK-03 插件清单 2.0/准入、TK-06 技能治理 | 无；TK-03/TK-06 可并行；跨仓契约需与 team 计划同步 | 旧工具/插件兼容；本仓门禁（单元 + standalone + wheel 冒烟 + e2e 回归）绿；作用域缺失 fail-closed；安全负向齐；跨仓元数据/`auto_load` 契约样例冻结并通过联调（依赖 team T-10；未完成时本仓可合入但阶段 A 不关闭） |
| **阶段 B（P1）** | TK-02 结果治理/MCP 成本预算、TK-04 插件生命周期、TK-05 PluginContext 扩展、TK-07 MCP/工具服务协议 | TK-02 依赖 TK-01；TK-04 依赖 TK-03；TK-05 依赖 TK-01/TK-04；TK-07 依赖 TK-01/TK-02 | 预算隔离/宿主权威预算；子进程热重载/回滚；能力缺失错误；协议握手/fail-closed 全绿；默认自动更新关闭 |
| **阶段 C（P2）** | TK-08 技能中心/同步供应链与隔离加固 | TK-06/TK-03 | lock 完整性与回滚；跨 profile/租户隔离；性能/超时回归；版本配对通过 |

### 3.2 工作包明细

#### 阶段 A · TK-01 工具注册表元数据、调用上下文与能力注册（P0）

- **落点**：`tools/registry.py`（`ToolEntry` 扩展、`register`、`dispatch`、`describe_tools`、context 传递）；`intellect_toolkit/toolsets.py`（`resolve_toolset` 纯函数/默认覆盖）；`python_tool_server/server.py`（MCP 参数解析/握手返回能力）；`intellect_toolkit/plugin_host.py`（`register_tool` 转发元数据）；测试 `tests/test_registry_metadata.py`。
- **交付**：
  1. `ToolEntry` 增加 `capabilities/side_effect/cost/risk_level/requires_scope/schema_version/default_enabled`，旧调用默认 `side_effect="unknown"`、`risk_level="unknown"`（宿主 fail-closed 视为高风险 Ask），禁止默认 `read-only`；
  2. 内置危险工具清单由测试强制显式标注；`describe_tools(toolset, context)` 输出稳定元数据；
  3. `ToolCallContext`（tenant/profile/member/team/project/session/run/client）+ `dispatch(..., context=...)`；`requires_scope` 缺失返回 `SCOPE_CONTEXT_REQUIRED`；
  4. `policy_check` 可选提示（仅提示，不替代宿主审批）；`toolsets` 支持配置覆盖的纯函数解析。
- **用例编号**：`TC-TK-TK01-01`（旧签名/工具数兼容）、`-02`（默认 unknown 与危险工具强制标注）、`-03`（context 传递/缺失作用域 fail-closed）、`-04`（describe_tools 稳定输出/握手元数据）、`-05`（跨 profile/tenant context 不串用）。
- **验收**：`--expose-all` 工具数量与基线一致（除新增工具）；独立导入/旧测试全过；元数据缺失 fail-closed 契约测试；契约样例由双方 T-10/TK-01 同步维护（阶段 A 前冻结字段）。
- **回滚**：字段全部可选默认保守；`describe_tools`/握手新增不破坏旧客户端；配置覆盖默认关闭。

#### 阶段 A · TK-03 插件清单 2.0、准入校验与目录策略（P0）

- **落点**：`intellect_toolkit/plugin_host.py`（`PluginManifest`/`_parse_manifest` 扩展与兼容归一化）；新增 `intellect_toolkit/plugin_validate.py`；`plugins/web/*`、`plugins/browser/*` 的 `plugin.yaml` 补字段；新测试 `tests/test_plugin_validate.py`/`tests/test_plugin_manifest_v2.py`。
- **交付**：
  1. manifest v2 schema（`schema_version/name/version/kind/tier/sha256/capabilities/config_schema/requires_dependencies/min_host_version/data_flow/default` 等）；
  2. 可复用 validator：字段/路径安全/版本/能力一致性/SHA 规范化树哈希/tier 策略/版本下限；失败 fail-closed 不加载不注册；
  3. 目录与来源策略：内置目录仅覆盖随包 provider；official/verified 可自动更新；community 需确认；external 仅显式启用；`default` 策略受 tier 限制；
  4. v1→v2 归一化：随包内置默认 official，本地未知来源默认 community；旧 API 不变。
- **用例编号**：`TC-TK-TK03-01`（合法 v1/v2 加载）、`-02`（缺字段/错类型/非法名/版本不满足拒绝）、`-03`（SHA 规范化树哈希匹配/不匹配/排除规则）、`-04`（能力与依赖一致性/超权/扩权确认）、`-05`（准入失败无部分注册、错误不泄漏敏感路径）。
- **验收**：随包插件全部通过校验可加载；非法矩阵全部拒绝且无残留注册；validator 可作为 CI gate 运行。
- **回滚**：schema v2 可选解析、v1 行为兼容；校验器可配置告警→阻断灰度（默认阻断未知来源）。

#### 阶段 A · TK-06 技能治理：`auto_load`、内容锁、创建目录、lint 与 external 信任级（P0）

- **落点**：`tools/skills_tool.py`、`tools/skill_manager_tool.py`、`tools/skills_guard.py`、`tools/skills_sync.py`、`tools/skill_provenance.py`、`intellect_toolkit/config.py`；新测试 `tests/test_skills_governance.py`。
- **交付**：
  1. `resolve_auto_load_skills(context) -> list[AutoLoadSkill]`：按 profile 配置、稳定排序、去重、隔离阻断技能、内容锁/lint 状态、总量字节/token 上限截断标记；**toolkit 不构造 prompt**，由宿主注入；
  2. `.lock.json` 单一真源（`schema_version/content_hash/locked_by/locked_at`），frontmatter 仅展示提示；锁定技能写操作默认拒绝、显式解锁可写并审计、curator 不归档；覆盖 agent 与后台 review 写入；
  3. `skills.create_dir` 路由与路径安全（符号链接/穿越拒绝）；`skills_sync` 不覆盖用户目录非托管技能；
  4. frontmatter/正文 lint 与 `skills.index_desc_limit`；`external` provenance tier 策略矩阵；`trust_level` 不凭自报字段；
  5. 默认 `auto_load=[]`、`create_dir` 空沿用旧行为、lint 仅对新建/编辑生效。
- **用例编号**：`TC-TK-TK06-01`（auto_load 顺序/上限/去重/缺失降级/隔离）、`-02`（锁写拒绝/显式解锁/审计/curator 不归档/展示字段冲突）、`-03`（create_dir 路径穿越/符号链接逃逸）、`-04`（lint 描述/正文/非法 frontmatter）、`-05`（external tier 拦截与存量技能回归）。
- **验收**：本仓 resolver/顺序/上限/隔离/安全负向全绿，存量技能列表/加载不回归；与宿主 `auto_load` 注入契约测试作为**跨仓联调门禁**（依赖 team T-10），不阻塞 toolkit 单独合入，但阶段 A 对外关闭前必须通过。
- **回滚**：新配置默认关闭/空；lint 仅新写路径；锁为 opt-in 目录标记。

#### 阶段 B · TK-02 工具结果治理与 MCP 成本/预算（P1）

- **落点**：`tools/budget_config.py`、`tools/tool_result_storage.py`、`tools/mcp_tool.py`、`python_tool_server/server.py`（结果 metadata 透传）；新测试 `tests/test_tool_budget.py`/`tests/test_result_stubs.py`。
- **交付**：
  1. 预算维度 `session_budget/chat_budget/mcp_cost_cap`，按 `(tenant, profile, session)` 隔离；toolkit 进程内软限制+提前拒绝并返回 `budget_exceeded`；
  2. **权威预算在 Rust 宿主**：消费宿主下发预算余量/令牌，记录成本 metadata 回传；无宿主时明确降级并告警；
  3. 相同 `(session, tool, canonical_args_hash, result_hash)` 重调用引用桩（含原始调用 ID/路径/长度，不泄漏正文）；
  4. MCP 工具成本元数据（未知成本按保守档，不允许自报 0 绕过）；结果 metadata（truncated/persisted/cost）兼容现有 JSON 字符串格式。
- **用例编号**：`TC-TK-TK02-01`（同会话超预算明确错误/停止）、`-02`（跨租户/profile/session 预算隔离）、`-03`（宿主预算令牌重启/多进程生效；无宿主降级告警）、`-04`（引用桩命中/结果变化不命中/无敏感正文）、`-05`（MCP 50K spillover 与 metadata 一致/成本边界）。
- **验收**：软/硬限制职责与 metadata 契约测试全过；旧结果解析不回归。
- **回滚**：预算/桩均配置默认关闭；新增 metadata 键向后兼容。

#### 阶段 B · TK-04 插件生命周期：预检、热重载、更新/回滚与配置（P1）

- **落点**：`intellect_toolkit/plugin_host.py`、新增 `intellect_toolkit/subprocess_host.py`（含 JSON-RPC 协议模块；toolkit 基线尚无子进程插件协议，需新建 Python 子进程宿主；字段参考 Rust 侧 `intellect-core/src/plugin/subprocess_protocol.rs` 做版本化兼容）、`python_tool_server/server.py`（reload/config 控制入口）；新测试 `tests/test_plugin_lifecycle.py`/`tests/test_plugin_reload.py`。
- **交付**：
  1. 可更新/第三方/非随包插件默认**子进程隔离**：新增子进程入口、健康检查、请求超时/重启策略与 JSON-RPC 通信（init/tools/hooks/health/shutdown 方法）；更新/回滚通过停止旧子进程+启动新进程；进程内仅随包声明式 provider，不承诺热卸载任意 Python 模块；
  2. staging registry + generation 原子切换；失败保留旧 generation/旧进程；
  3. `plugins.preflight_timeout_secs` 预检（只做 manifest/依赖/导入检查，超时/失败 fail-closed 标记不可用但不阻塞主服务）；
  4. `plugins.reload(name|all)` 校验 manifest/SHA/冲突/扩权后切换；schema 变化向宿主发版本/失效事件；运行中调用不中断；
  5. 更新前保留 artifact/manifest，自动更新默认**关闭**（tier/配置允许才开）；扩权显式确认；`plugins.config` 校验/脱敏/配置变更策略。
- **用例编号**：`TC-TK-TK04-01`（子进程插件加载/更新/回滚成功）、`-02`（加载失败/冲突/超时旧版本可用）、`-03`（运行中调用不被打断/新调用新 schema）、`-04`（进程内声明式插件仅配置/元数据重载）、`-05`（扩权未确认拒绝/配置脱敏/跨租户 profile 隔离）、`-06`（子进程协议版本兼容/错误码/超时与孤儿进程清理）。
- **验收**：子进程生命周期、协议与 generation 切换测试全绿；与 Rust 侧协议字段兼容检查通过；自动更新默认关闭；无孤儿进程/临时文件泄漏。
- **回滚**：子进程隔离开关可回退到进程内声明式加载（限制功能）；自动更新默认关；保留上一 artifact。

#### 阶段 B · TK-05 `PluginContext` 扩展与宿主能力守卫（P1）

- **落点**：`intellect_toolkit/plugin_host.py`（`PluginContext`/能力检查/最小 hook 派发）、`intellect_toolkit/host_api.py`（`HOST_MODULES` 扩展）、插件 manifest capability 校验；新测试 `tests/test_plugin_context.py`。
- **交付**：
  1. 能力声明 + 显式失败：不支持能力抛结构化 `HostCapabilityUnavailable`，不再仅 warning 后静默返回；
  2. standalone 最小扩展面：`redact_text`、`register_session_env`（按 profile/session，不写全局 env）、`register_idle_task`（超时/并发/异常/shutdown 取消令牌）、`fork_session`/`side_question`/`hold_stream` 协议位（standalone 默认不可用由宿主桥接）、插件 JSON-RPC 方法白名单 + `ToolCallContext`；
  3. 最小本地 hook 派发（pre/post tool 观察者等），独立模式降级 hook 记 `degraded_hooks`；
  4. 安全边界：不可覆盖核心工具；能力不可绕过宿主 approval/ScopeContext；`redact_text` 失败 fail-closed。
- **用例编号**：`TC-TK-TK05-01`（能力缺失结构化错误）、`-02`（manifest 未声明能力调用拒绝/hook 声明校验）、`-03`（session env/idle task 不污染其他 profile/任务超时与 shutdown）、`-04`（redact_text 失败 fail-closed/核心工具覆盖拒绝）、`-05`（公开方法契约与主程序同名兼容）。
- **验收**：契约测试覆盖公开方法集合；无静默忽略路径；后台任务可干净关停。
- **回滚**：新能力按 manifest/配置 opt-in；旧插件缺字段按旧路径运行；hook 派发开关可关。

#### 阶段 B · TK-07 MCP 与 `python_tool_server` 协议加固（P1）

- **落点**：`python_tool_server/server.py`（握手/context/进度/取消/`--fail-closed`）、`tools/mcp_tool.py`（客户端治理/成本/issuer/reload diff）、`tools/mcp_oauth.py`/`mcp_oauth_manager.py`、`tools/schema_sanitizer.py`、`tools/lazy_deps.py`（SDK 版本声明）；新测试 `tests/test_tool_server_protocol.py`/`tests/test_mcp_governance.py`。
- **交付**：
  1. stdio 握手返回协议版本/能力/`tools/describe` 元数据/profile+toolset 摘要；调用支持 `context`/`trace_id`；缺作用域结构化错误；进度事件转发/无消费者忽略；取消与显式 shutdown；保留 `--deny-dangerous-tools`，新增 `--fail-closed`；
  2. MCP 客户端：先完成 SDK 版本调研与锁定——现有代码提示 `mcp>=1.26.0`（`tools/mcp_oauth.py:751`），需确认支持 `discover-first` 的版本后将区间写入可选依赖/`tools/lazy_deps.py`；缺失/旧服务端降级并告警；配置/ OAuth 状态/ manifest 校验失败 fail-closed 不连接不注册；策略归属明确（客户端校验 fail-closed，危险工具审批归宿主）；版本调研结论写入步骤 5 spec；
  3. 成本/预算消费 TK-01/02 元数据与宿主预算令牌；OAuth refresh token issuer 绑定与拒绝刷新；reload diff reconcile 原子更新；统一状态/禁用/移除不含 token；
  4. `(profile_home,name)` 隔离回归；schema 消毒复用/整合（失败降级最小可用 schema 并告警）。
- **用例编号**：`TC-TK-TK07-01`（握手/元数据/context/错误码）、`-02`（无作用域 MCP 工具拒绝/取消/进度无泄漏）、`-03`（401/issuer 不匹配/非法配置/SDK 不支持 fail-closed 或降级）、`-04`（reload 仅重连变更 server/移除工具注销）、`-05`（两 profile 并发同名 server 不串凭据/连接/结果/状态）。
- **验收**：真实 stdio 两进程契约测试全绿；危险工具 stdio 无审批 warning/deny 回归；无 token/敏感头泄漏。
- **回滚**：新协议字段/握手向后兼容旧客户端；`--fail-closed`/新治理配置默认兼容旧行为（除明确校验失败）；reload 入口可关。

#### 阶段 C · TK-08 技能中心/同步供应链与隔离加固（P2）

- **落点**：`tools/skills_hub.py`、`tools/skills_sync.py`、`tools/skills_guard.py`、`tools/skill_usage.py`；新测试 `tests/test_skills_supply_chain.py`。
- **交付**：
  1. Lock v2（`source/url/tier/sha256/content_hash/files/installed_at/verified_at`）；安装/更新前源与 hash 校验；失败恢复备份；`skills sync --verify` 只读校验，不自动联网覆盖用户改动；
  2. 隔离：技能路径经 `get_intellect_home()`/profile 解析，拒绝跨 profile/目录外写入；同步与 curator 不触碰其他 profile；下载继续 SSRF 防护；
  3. 审计：安装/更新/回滚/拒绝结构化审计（无敏感内容）；列表输出 provenance/tier/锁定状态。
- **用例编号**：`TC-TK-TK08-01`（篡改 lock/hash/源校验失败并阻断）、`-02`（更新失败完整回滚/备份恢复）、`-03`（多 profile 并发同步不互相影响/越权路径拒绝）、`-04`（扫描器崩溃 fail-closed/审计无敏感内容/列表状态正确）。
- **验收**：hash/回滚/隔离/审计负向全绿；`skills sync --verify` 不联网写盘。
- **回滚**：Lock v2 兼容读取 v1 lock；`--verify` 只读；冲突时保留备份。

---

## 四、用例设计矩阵与夹具

### 4.1 用例编号约定

- 格式：`TC-TK-<TKxx>-<两位序号>-<主题>`；文件：`tests/e2e-tests/cases/hermes-toolkit-<module>/TC-*.md`。
- 组头写明：证据/日志目录、前置依赖（Python 版本、临时 profile、toolkit 版本）、隔离声明（R3/R5）、弹窗约定（N/A）、R6 现状口径。
- 每例表：目的 / 前置条件 / 测试数据（e2e 命名空间 + fixture 路径）/ 优先级 / 关联手册章节 + 步骤表（# / 操作 / 预期 / 证据文件名）。

### 4.2 五轴覆盖矩阵

| 工作包 | 正常 | 边界 | 错误 | 跨模块联动 | 跨作用域/安全负向 | 回归基线 |
|---|---|---|---|---|---|---|
| TK-01 | 元数据/context 正常 | 可选字段缺省/大 schema | 缺作用域/非法 context | 服务握手/宿主消费 | profile/tenant 串用、unknown fail-closed | 旧工具数/签名 |
| TK-03 | v1/v2 插件校验加载 | 可选字段/版本边界 | 非法 manifest/SHA 不匹配 | TK-04 生命周期 | 超权能力/未知来源/路径穿越 | 随包插件 |
| TK-06 | auto_load/锁/lint 正常 | 上限临界/空配置/长正文 | 非法 frontmatter/写锁定技能 | 宿主 prompt 注入契约 | 路径穿越/跨 profile/external | 存量技能 |
| TK-02 | 预算/桩/spillover | 阈值临界/成本边界 | 超预算/宿主令牌缺失 | TK-07 MCP 成本 | 跨会话/租户预算、宿主重启 | 结果解析 |
| TK-04 | 子进程加载/热重载 | 预检超时/重载临界 | 加载失败/扩权未确认 | TK-03/TK-05 | 跨 profile 配置/secret 脱敏 | 旧插件加载 |
| TK-05 | 新能力/hook 正常 | 能力缺失/任务关停 | 未声明能力/redact 失败 | TK-04 生命周期 | 覆盖核心工具拒绝/跨 session env | 方法契约 |
| TK-07 | 握手/调用/进度 | 取消/无消费者 | 401/issuer 错/非法配置 | TK-02 预算、宿主审批 | 跨 profile 凭据/连接、敏感头 | 危险工具警告/拒绝 |
| TK-08 | 安装/校验/同步 | lock v1/v2 兼容 | hash 篡改/更新失败 | TK-06/TK-03 | 多 profile 同步/路径越权 | 技能同步回归 |

### 4.3 夹具与 harness

- 临时 profile：每用例/组创建临时 `INTELLECT_HOME` 或 `INTELLECT_PROFILE` 目录，设置 `INTELLECT_BUNDLED_PLUGINS` 指向受控 fixture 副本；结束清理并在失败时保留证据（脱敏）。
- 真实 MCP stdio：启动 `python -m python_tool_server --expose-all` 子进程，通过测试 MCP 客户端完成握手/调用/取消；记录工具列表基线。
- 插件 fixture：`fixtures/hermes-toolkit-<phase>/plugins/` 含合法/非法 manifest、SHA 清单、声明式与子进程插件；安装/重载走真实 CLI/MCP 入口。
- 技能 fixture：`fixtures/.../skills/` 含合法/超长/锁定/外部来源/符号链接逃逸样本；通过真实工具/同步入口引入，不直接改生效目录。
- MCP server fixture：本地 stdio echo/server + 最小 HTTP fixture（含 OAuth/issuer 模拟，不联网真实第三方）。
- 清理：结束删除临时 profile/子进程/临时插件与技能目录；全局断言不污染真实 `~/.intellect`。

---

## 五、PR 拆分、提交顺序与门禁

| PR 顺序 | 工作包切片 | 主要内容 | 前置 |
|---|---|---|---|
| PR-01 | TK-01 | registry 元数据/`ToolCallContext`/`describe_tools`/toolsets 解析/服务参数 | 无 |
| PR-02 | TK-03 | manifest v2/validator/目录策略/v1 归一化/随包 yaml 补字段 | 无（与 PR-01 可并行；合入前对齐 capability 字段） |
| PR-03 | TK-06 | auto_load resolver/.lock.json/create_dir/lint/external tier | 无（与 PR-01/02 可并行） |
| PR-04 | TK-02 | 预算软限制/宿主令牌/引用桩/MCP 成本 metadata | PR-01 |
| PR-05 | TK-04 | 新增 Python 子进程插件宿主/JSON-RPC 协议、预检/热重载/回滚/配置 | PR-02 |
| PR-06 | TK-05 | PluginContext 能力/失败语义/idle task/最小 hook | PR-01/PR-05 |
| PR-07 | TK-07 | server 握手/context/进度/取消；MCP 客户端治理/issuer/reload diff/SDK 版本 | PR-01/PR-04 |
| PR-08 | TK-08 | Lock v2/校验/回滚/隔离/审计 | PR-03/PR-02 |

**每个 PR 门禁**：

1. PR 单元门禁：`uv run pytest -q -m "not e2e"` 全绿；standalone import 测试通过（`tests/test_standalone_import.py` 及新增）；
2. 不得破坏既有工具/插件/技能回归；新增工具/配置默认兼容；阶段门禁/发布前执行 `uv build --wheel` + 隔离 venv 安装冒烟（`import tools`、`python -m python_tool_server --expose-all` 握手）与版本配对检查；
3. 多租户/profile 负向用例 + 安全用例齐全（路径穿越/secret/越权/unknown 元数据）；
4. 涉及跨仓契约（ToolCallContext/describe_tools/结果 metadata/auto_load/budget token/插件 reload）必须同步更新双方契约样例目录（本仓 `tests/e2e-tests/fixtures/hermes-toolkit-contracts/` 与 team `tests/e2e-tests/fixtures/hermes-team-contracts/`）并跑校验，版本配对检查通过；
5. 不引入未声明的网络请求/默认自动更新；不把权限校验/审批下沉到 toolkit。

**5.1 测试分层命令**

- 单元/契约门禁：`uv run pytest -q -m "not e2e"`
- e2e 回归（步骤 5/8）：`uv run pytest -q -m e2e`
- 独立安装/构建冒烟：`uv build --wheel` + 隔离 venv 安装 + `import tools` + `python -m python_tool_server --expose-all` 握手
- `tests/e2e-tests/` 位于 `pyproject.toml` 的 `testpaths = ["tests"]` 下，必须用 `e2e` marker 显式区分，防止 PR 默认门禁收集环境依赖用例。

---

## 六、各阶段九步执行节奏

| 阶段 | 步骤 1–3（调研/手册/检视） | 步骤 4–5（用例/执行） | 批准门 | 步骤 6–9（修复/审查部署/回归/终检） |
|---|---|---|---|---|
| 阶段 A | 调研 registry/toolsets/plugin_host/skills 链与基线工具数；写手册（元数据/上下文/manifest/技能治理）；双向检视 | 真实 stdio 子进程 + 临时 profile 执行 TK-01/03/06 用例；缺陷入 spec | 提交阶段 A spec 待批 | 落地 PR-01/02/03；单元门禁 + standalone + wheel 独立安装冒烟 + e2e 回归；跨仓联调（依赖 team T-10）后关闭阶段 A；报告归档 |
| 阶段 B | 调研预算/插件生命周期/PluginContext/MCP 客户端；写手册（热重载/能力失败/预算/fail-closed）；双向检视 | 执行 TK-02/04/05/07 用例（含子进程重载、宿主令牌、两 profile 并发）；spec | 提交阶段 B spec 待批 | 落地 PR-04..07；审查/构建/验证；全量回归；报告 |
| 阶段 C | 调研 skills_hub/sync/guard；写手册（lock v2/回滚/隔离）；双向检视 | 执行 TK-08 用例（篡改/回滚/多 profile）；spec | 提交阶段 C spec 待批 | 落地 PR-08；全量回归/性能超时回归；版本配对检查；报告与记忆更新 |

**停止条件**：任一阶段若 SDK/环境/跨仓宿主不可用或范围需变更，记录 R6 并停在当前步骤向用户汇报；不得跳过批准门；同一问题 3 次修复回归失败降级 R6 注记。

---

## 七、跨仓协同计划（与 intellect-team）

| 契约 | toolkit 交付 | team 消费 | 同步节点 |
|---|---|---|---|
| `ToolCallContext` | TK-01/TK-07 定义字段与 MCP 传递 | team T-01/T-03/T-10 鉴权后注入并传递 | 阶段 A 前冻结字段；team T-10 联调 |
| 工具元数据 | TK-01 `describe_tools`（risk/capabilities/cost/side_effect/unknown） | team T-03/T-10 审批策略消费，unknown fail-closed | 阶段 A 契约冻结；T-10 联调 |
| 结果 metadata/预算令牌 | TK-02/TK-07 透传成本与 metadata，消费宿主预算 | team T-02/T-09 下发预算/汇总，T-10 维护样例 | 阶段 B 联调；无宿主降级测试 |
| `resolve_auto_load_skills` | TK-06 返回技能正文/摘要/截断标记 | team T-10 会话构造注入 prompt，遵守 cache 不变量 | 阶段 A 契约冻结；team T-10（Phase 2）联调 |
| 插件 reload/generation | TK-04 控制入口/失效事件 | team T-10 维护契约样例；宿主缓存按需版本化/失效 | 阶段 B 契约冻结；阶段 B 联调 |
| 版本配对 | toolkit 版本与主仓 `>=0.8.20,<0.9` 配对 | team 依赖区间校验 | 每次发布/跨仓 PR 门禁 |

**契约样例产物**：本仓 `tests/e2e-tests/fixtures/hermes-toolkit-contracts/` 与 team 侧 `tests/e2e-tests/fixtures/hermes-team-contracts/` 镜像存放，包含版本号、JSON schema/样例与校验脚本；契约清单：`ToolCallContext`、`describe_tools` 元数据、结果 metadata/预算令牌、`resolve_auto_load_skills` 输出、插件 reload 失效事件。变更 PR 必须同步双方并跑校验。

**协调规则**：跨仓接口变更以「契约样例 + 双方测试」为最小交付；一方未合入时使用冻结样例开发，联调阶段必须跑真实双仓进程；版本不匹配时阻塞并记 R6，不放行假通过。team 侧对应工作包为 T-10 / PR-14（见 team 开发计划 §七）。

---

## 八、R6 预登记限制与风险

| 编号 | 项 | 计划处置 |
|---|---|---|
| R6-1 | 无浏览器 UI，MCP/CLI/工具调用为用户等价面 | 手册/用例显式说明；真实 `python_tool_server` 子进程 + 临时 profile 验收 |
| R6-2 | 真实第三方 MCP/OAuth/网络不可用 | 本地 stdio/HTTP fixture 模拟 OAuth/issuer/进度；真实网络项记 R6 |
| R6-3 | 跨仓宿主联调依赖 team 实现进度 | 先冻结契约样例独立开发；联调按阶段门执行；未就绪记 R6 并阻塞相关契约验收 |
| R6-4 | 子进程/文件锁平台差异（macOS/Linux） | 用例注明平台；无 fcntl/子进程能力环境降级并记录 R6 |
| R6-5 | 约束 2 解释改判（若 toolkit 也必须 Rust） | 已按仅 team 适用冻结；若改判则停止本计划并重写为 Rust 工具运行时立项 |
| R6-6 | 无生产部署/真实宿主运行库 | toolkit 阶段 7 以真实 MCP 子进程/临时 profile/wheel 构建与隔离 venv 安装冒烟验证生效；不涉及集群部署 |

**风险与对策**：R1 插件热重载 Python 限制→子进程隔离；R2 预算进程内失效→权威预算宿主；R3 auto_load prompt 归属→解析/注入拆分；R4 插件 API 面大→能力声明+逐项实现；R5 MCP SDK 版本→可选依赖锁定+降级告警；R6 技能锁并发→文件锁/原子替换 + 审计。

---

## 九、本轮交付物与下一步

- 本文件：toolkit 九步交付开发计划（规划态，无实测产物）。
- 下一步（开工顺序）：
  1. 用户批准本计划与阶段 A；
  2. 自 **阶段 A / TK-01 步骤 1 调研** 开始，创建 `tests/e2e-tests/`，产出 research/手册/用例，推进至步骤 5 提交 Stage A Spec 批准门；
  3. 按阶段 A→B→C 执行，每阶段批准后连续到步骤 9；
  4. 与 team 计划在契约同步节点联调；最终报告/归档/项目记忆按 §二路径完成。

---

## 十、修订记录

| 版本 | 日期 | 修订内容 |
|---|---|---|
| v1.0 | 2026-12-21 | 初稿：基于 toolkit 设计方案与九步交付法形成开发计划 |
| v1.1 | 2026-12-21 | 按评审清单修订：TK-04 修正为新建 Python 子进程插件宿主与 JSON-RPC 协议（基线 toolkit 无该协议，字段参考 Rust 侧），并补协议测试/PR-05 内容；TK-06 本仓验收与跨仓联调门禁拆分，明确依赖 team T-10；TK-07 增加 MCP SDK 版本调研与 `mcp>=1.26.0` 现状/锁定任务；步骤 1 注册 `e2e` marker，§五增加分层测试命令、PR 单元门禁、wheel 独立安装冒烟；阶段 A 出口与 §六 节奏更新；§七跨仓协同改为 team T-10 消费、补充契约样例产物路径与镜像规则；步骤 7/9 证据与构建验证细化；更新 R6-6 |
