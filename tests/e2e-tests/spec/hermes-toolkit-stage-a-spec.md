# hermes-toolkit-stage-a 交付 Spec（批准门）

> **日期**：2026-12-21 ｜ **阶段**：toolkit Stage A（TK-01/TK-03/TK-06）
> **状态**：**步骤 1–9 已完成**（用户批准：批准全部缺陷与推荐决策并按推荐执行；15 项缺陷关闭；最终报告见 `tests/e2e-tests/reports/REPORT-hermes-toolkit-stage-a-2026-12-21.md`）
> **依据**：[toolkit 九步计划](../../../docs/plans/2026-12-21-hermes-toolkit-nine-step-dev-plan.md) 阶段 A；[设计方案](../../../docs/plans/2026-12-21-hermes-tools-plugin-skills-design.md)；[team T-10 契约报告](../../../intellect-team/tests/e2e-tests/reports/REPORT-hermes-team-phase2-2026-12-21.md)
> **基线**：`44de669`（`docs/hermes-toolkit-design-2026-12-21`），version `0.8.20`；既有 pytest 15 passed/1 skipped；注册工具 75

## 1. 结论摘要

Stage A 基线 15 用例 **1 PASS / 3 PARTIAL / 11 FAIL**；既有单测与工具数基线全通过；共编号 **15 项缺陷**（TK-01 5、TK-03 5、TK-06 5），未伪造通过。真实双仓联调依赖阶段 A 实现（当前 team T-10 契约样例已就绪，toolkit 侧缺口即本阶段修复目标）。

| 缺陷 | 级别 | 切片 | 验收用例 |
|---|---|---|---|
| D-TK-TK01-01 ToolEntry 元数据字段缺失 | P0 | TK-01-a | TK01-02 |
| D-TK-TK01-02 元数据默认 unknown/危险工具显式标注缺失 | P0 | TK-01-a | TK01-02 |
| D-TK-TK01-03 `describe_tools`/握手元数据缺失 | P0 | TK-01-b | TK01-04 |
| D-TK-TK01-04 `ToolCallContext`/dispatch(context)/requires_scope fail-closed 缺失 | P0 | TK-01-c | TK01-03/05 |
| D-TK-TK01-05 toolsets 配置覆盖纯函数解析/跨 profile/tenant context 隔离缺失 | P0 | TK-01-c | TK01-01/05 |
| D-TK-TK03-01 PluginManifest v2 字段缺失 | P0 | TK-03-a | TK03-01/02 |
| D-TK-TK03-02 validator 字段/路径/版本/能力一致性缺失 | P0 | TK-03-a | TK03-02 |
| D-TK-TK03-03 SHA 规范化树哈希缺失 | P0 | TK-03-a | TK03-03 |
| D-TK-TK03-04 tier/目录策略与 v1→v2 归一化/随包 yaml v2 缺失 | P0 | TK-03-b | TK03-01/04 |
| D-TK-TK03-05 准入失败无部分注册/错误脱敏缺失 | P0 | TK-03-b | TK03-05 |
| D-TK-TK06-01 `resolve_auto_load_skills` 缺失 | P0 | TK-06-a | TK06-01 |
| D-TK-TK06-02 `.lock.json` 内容锁/审计/curator 保护缺失 | P0 | TK-06-b | TK06-02 |
| D-TK-TK06-03 `skills.create_dir` 路由与路径安全缺失 | P0 | TK-06-b | TK06-03 |
| D-TK-TK06-04 frontmatter/正文 lint 与 `index_desc_limit` 不完整 | P0 | TK-06-b | TK06-04 |
| D-TK-TK06-05 external tier 策略矩阵/不自报 trust 缺失 | P0 | TK-06-c | TK06-05 |

## 2. 证据摘要

- 基线日志：`results/hermes-toolkit-stage-a/step5-tk01.log`、`step5-tk03.log`、`step5-tk06.log`。
- TK-01：registry `ToolEntry` 无元数据字段；无 `describe_tools`；无 `ToolCallContext`/`SCOPE_CONTEXT_REQUIRED`；`tools/list` 仅 `{name,description,inputSchema}`。
- TK-03：`PluginManifest` 仅 v1 字段；无 `plugin_validate.py`；随包插件 yaml 无 `schema_version/tier`；无树哈希/tier 策略。
- TK-06：无 `resolve_auto_load_skills`/`.lock.json`/`create_dir`；已有 `_validate_frontmatter`、`skills_guard` builtin/trusted/community 基础但缺 external tier/正文 lint/desc limit。

## 3. 修复方案与取舍（步骤 6，仅批准范围）

### 3.1 TK-01-a 元数据与注册（D-TK-TK01-01/02）
- 扩展 `ToolEntry.__slots__` 与 `register()`：新增可选参数 `capabilities/side_effect/cost/risk_level/requires_scope/schema_version/default_enabled`；旧调用兼容默认 `side_effect="unknown"`、`risk_level="unknown"`、`default_enabled=True`、`schema_version="1"`；禁止默认 read-only。
- 为内置危险工具（terminal/execute_code/computer_use/发送消息等）补显式 risk/side_effect/capabilities；增加单测强制所有 `dangerous` 工具必须有显式元数据。
- 新增 `ToolCallContext` dataclass（tenant_id/profile/member_id/team_id/project_id/session_id/run_id/client_id）与 `requires_scope` 校验；缺失返回结构化错误 `SCOPE_CONTEXT_REQUIRED`。
- `dispatch(name,args,context=None,**kwargs)` 接收 context 并传 handler；旧调用不传 context 兼容（除非工具 requires_scope）。
- `toolsets` 增加纯函数配置覆盖解析（默认不改变现有工具集）与跨 profile/tenant context 测试。

### 3.2 TK-01-b `describe_tools`（D-TK-TK01-03）
- `registry.describe_tools(toolset=None, context=None)` 稳定排序返回 JSON 元数据（name/toolset/schema_version/risk_level/capabilities/cost/side_effect/requires_scope/default_enabled/description/parameters schema）；按 toolset/context 过滤，不泄漏不可见工具。
- 与 team T-10 契约样例对齐（`tool_metadata.v1.json` 字段）；MCP `tools/list`/握手增加元数据（`_meta.intellect` 或 `describe_tools` 工具），旧客户端兼容。

### 3.3 TK-03-a/b manifest 2.0/validator/目录策略（D-TK-TK03-01..05）
- `PluginManifest` 升级：`schema_version (1|2)`、`name/version/kind/tier`、`sha256`、`capabilities`、`config_schema`、`requires_dependencies`、`min_host_version`、`data_flow`、`default`；v1 归一化（source=source_default official 仅 bundled；缺 tier 的第三方默认 community，不自动更新）。
- 新增 `intellect_toolkit/plugin_validate.py`：字段校验、路径安全（仅 `<plugin_root>/<name>/plugin.yaml`，禁 symlink 逃逸）、名称/版本格式、host version 校验、能力/提供工具一致性、依赖/host version、目录/tier 策略矩阵、`capabilities` 超权/扩权需显式确认、external 仅显式启用。
- 树哈希：规范化（按路径排序、默认排除 `.git`/`__pycache__`/`*.pyc`/临时文件）后对文件相对路径+内容计算 SHA-256，支持清单 `sha256` 校验；提供重算 helper。
- 随包 `plugins/**/plugin.yaml` 补齐 v2 字段；加载/重载/发现路径接入 validator；失败不注册任何工具/钩子/命令，保留旧状态，错误脱敏（不泄漏绝对敏感路径）。

### 3.4 TK-06-a `resolve_auto_load_skills`（D-TK-TK06-01）
- 新增 resolver：读取 profile 配置（default `auto_load=[]`）、按稳定顺序（排序键明确：priority/name）、去重、按 tenant/profile/member/team/project 过滤隔离、排除被阻断/不可用技能；返回 `{name, content/summary, truncated}`，支持总字节/token 上限截断并透传截断标记；缺失/损坏配置降级为空并记录告警；不构造 prompt（由宿主注入）。
- 与 team T-10 `parse_auto_load_skills`/`filter_auto_load_for_scope`/`build_auto_load_block` 契约对齐（`auto_load.v1.json`）。

### 3.5 TK-06-b 内容锁/create_dir/lint（D-TK-TK06-02..04）
- `.lock.json` 单一真源（`schema_version/content_hash/locked_by/locked_at`）：写锁定技能（agent/后台 review/编辑/删除）默认拒绝并审计，显式解锁可写并记录审计；frontmatter 仅展示不覆盖锁；curator 不归档锁定技能。
- `skills.create_dir` 路由：创建/校验目录名、拒绝 `..`/绝对路径/符号链接逃逸/目录外写入，成功返回标准结果。
- 补全 frontmatter/正文 lint（`description ≤60?` 按现有口径、正文 frontmatter/大小/角色合法性）、`skills.index_desc_limit` 仅作用于新写入路径，存量技能加载/列表不回归。

### 3.6 TK-06-c external tier（D-TK-TK06-05）
- 来源 tier 策略矩阵：external 仅显式启用；`trust_level` 由来源证明判定，不采信技能 frontmatter 自报；跨 profile 隔离；补外部技能拦截/确认测试与存量技能回归。

## 4. 验收映射

| 用例 | 修复后通过标准 |
|---|---|
| TK01-01 | 75 工具（除新增）+ 旧测试通过；toolsets 解析不回归 |
| TK01-02 | 元数据字段默认 unknown；危险工具全部显式标注测试通过 |
| TK01-03 | ToolCallContext 传递；requires_scope 缺失返回 SCOPE_CONTEXT_REQUIRED |
| TK01-04 | describe_tools 稳定输出/过滤；握手/旧客户端兼容 |
| TK01-05 | 跨 profile/tenant context 不串用；未知默认 Ask |
| TK03-01 | v1/v2 合法加载；随包 yaml v2；旧插件兼容 |
| TK03-02 | 缺字段/错类型/非法名/版本不满足/路径穿越拒绝 |
| TK03-03 | 树哈希匹配/不匹配/排除规则/重算通过 |
| TK03-04 | tier/能力/依赖策略、超权/扩权要求确认；随包插件通过 validator |
| TK03-05 | 失败无部分注册/无残留；错误脱敏 |
| TK06-01 | auto_load 顺序/上限/去重/隔离/缺失降级/截断标记 |
| TK06-02 | 锁定技能写拒绝/解锁审计/curator 不归档 |
| TK06-03 | create_dir 路径穿越/符号链接逃逸拒绝 |
| TK06-04 | frontmatter/正文 lint/desc limit 生效；存量技能回归 |
| TK06-05 | external tier 拦截/不自报 trust/跨 profile 隔离；存量回归 |

## 5. 决策项（请批准）

1. **Stage A 范围**：批准 15 项缺陷与 TK-01/03/06 修复方案（单阶段交付，建议按子包 PR-012/013/014 顺序实现与测试）。
2. **工具数基线**：保留现有 75 工具（新增工具如 describe_tools 另计），旧 `get_definitions` 输出不变。
3. **默认元数据**：旧工具缺省 `risk_level/side_effect = unknown`（宿主按 Ask）；内置危险工具显式标注为门禁；是否接受？
4. **插件 tier 与哈希**：随包内置仅 official；第三方缺省 community（需确认/不自动更新）；external 显式启用；树哈希排除规则（`.git/__pycache__/*.pyc/临时文件`）是否确认？
5. **auto_load**：默认 `auto_load=[]`；resolver 仅返回数据不改写技能；稳定排序按 `priority DESC, name ASC`（或仅 name）；上限默认 4000 字符/32KB？请确认口径。
6. **locks**：`.lock.json` 粒度按技能目录（skill dir）单一真源；锁定默认拒绝全部写操作，显式解锁记录审计；curator 不归档；请确认。
7. **R6**：真实双仓联调在 Stage A 实现后与 team T-10 契约回归；本阶段先完成 toolkit 单仓验收，是否接受？

## 6. 报告与归档路径

| 产物 | 路径 |
|---|---|
| 调研 | `tests/e2e-tests/outline/hermes-toolkit-stage-a-research.md` |
| 手册 | `docs/hermes-toolkit-stage-a-manual.md` |
| 大纲 | `tests/e2e-tests/outline/hermes-toolkit-stage-a.md` |
| 用例（15） | `tests/e2e-tests/cases/hermes-toolkit-stage-a/TC-TK-*.md` |
| 夹具 | `tests/e2e-tests/fixtures/hermes-toolkit-stage-a/` |
| 执行记录/日志 | `tests/e2e-tests/results/hermes-toolkit-stage-a/{execution-2026-12-21.md,step5-tk01.log,step5-tk03.log,step5-tk06.log}` |
| 本 spec | `tests/e2e-tests/spec/hermes-toolkit-stage-a-spec.md` |
| 最终报告（步骤 9 后） | `tests/e2e-tests/reports/REPORT-hermes-toolkit-stage-a-2026-12-21.md` |

## 7. 风险与受限注记

- R6-1：无浏览器 UI；用户等价面=真实 Python registry/MCP/临时 profile + pytest/脚本。
- R6-2：基线 `44de669` 只有文档计划；Phase A 实现量大，需按子包保持旧工具/插件/技能兼容。
- R6-3：真实双仓联调（team T-10 消费 toolkit `describe_tools`/`resolve_auto_load_skills`）需 Stage A 完成后回归；不伪造通过。
- R6-4：无生产/集群部署权限；仅本地隔离 profile/临时目录验证。

## 8. 批准请求（批准门）

当前**停在 Stage A 批准门**，尚未修改 toolkit 业务源码。请确认是否批准上述 15 项缺陷与修复方案、§5 决策项，以及批准后按步骤 6→9 连续执行（toolkit 阶段 A 回归与报告；完成后再与 team T-10 双仓联调回归）。

## 9. 实施结果（步骤 6–9，2026-12-21）

用户批准：**批准全部缺陷与推荐决策并按推荐执行**。

### 9.1 缺陷 → 修复 → 验收映射

| 缺陷 | 修复落地 | 验收证据 |
|---|---|---|
| D-TK-TK01-01/02 | `ToolEntry`/`register()` 增加 `capabilities/side_effect/cost/risk_level/requires_scope/schema_version/default_enabled`（旧调用默认 unknown）；5 个危险工具（terminal/execute_code/computer_use/send_message/process）显式标注 | `tests/test_stage_a.py::test_registry_metadata_defaults_and_dangerous_tools_explicit`；`step5-tk01.log` |
| D-TK-TK01-03 `describe_tools` | `registry.describe_tools(toolset, context)` 稳定排序/上下文过滤输出元数据；`python_tool_server` `tools/list` 增加 `_meta.intellect` 元数据（旧客户端兼容） | `test_registry_describe_tools_sorted_and_context_fail_closed`；`step5-tk01.log` |
| D-TK-TK01-04/05 | `ToolCallContext` + ContextVar、`dispatch(name,args,context=...)`、缺失 `requires_scope` 返回 `SCOPE_CONTEXT_REQUIRED`；`resolve_toolset_with_override` 纯函数 | 同上 + `test_registry_describe_tools_sorted_and_context_fail_closed` |
| D-TK-TK03-01/02 | `PluginManifest` v2 字段；新增 `intellect_toolkit/plugin_validate.py`（字段/名称/版本/kind/tier/capabilities 一致性/路径安全/版本要求/树哈希校验） | `test_plugin_validator_v2_and_tree_hash`；`step5-tk03.log` |
| D-TK-TK03-03/04/05 | `compute_tree_sha256` 规范化排除规则；tier 策略（external 需显式启用）；v1 归一化；随包 11 个 `plugin.yaml` 补齐 v2（schema_version/tier/capabilities/default）；`_parse_manifest` 接入校验并 fail-closed；`_load` 失败回滚已注册工具、错误脱敏 | `test_bundled_plugins_are_valid_v2`、`test_plugin_host_parse_and_error_sanitize`；`step5-tk03.log` |
| D-TK-TK06-01 | `skills_tool.resolve_auto_load_skills(context, config, max_chars)`：默认空、稳定排序 `(-priority,name)`、去重、enabled/blocked、tenant/profile 过滤、技能缺失跳过、上限/截断标记 | `test_auto_load_resolver_order_scope_limit`；`step5-tk06.log` |
| D-TK-TK06-02/03/04 | `.lock.json` 读写/锁写拒绝/解锁审计（`skill_audit.jsonl`）/`locked_skill_names`；`skills.create_dir` 路由与路径穿越/符号链接拒绝；`validate_skill_lint` + `INTELLECT_SKILL_INDEX_DESC_LIMIT` | `test_skill_lock_create_dir_and_lint`；`step5-tk06.log` |
| D-TK-TK06-05 | `skills_guard` 新增 `EXTERNAL_TIER_POLICY`、`resolve_source_tier`、`external_tier_decision`（忽略自报 trust；external 未显式启用直接 block） | `test_external_tier_policy_ignores_declared_trust`；`step5-tk06.log` |

### 9.2 门禁结果

- 步骤 6：完成 TK-01/TK-03/TK-06 修复；新增 `tests/test_stage_a.py` 8 个测试；修改 `tools/{registry,terminal_tool,code_execution_tool,computer_use_tool,send_message_tool,process_registry,skills_tool,skill_manager_tool,skills_guard}.py`、`intellect_toolkit/{plugin_host.py,plugin_validate.py}`、`python_tool_server/server.py`、`plugins/**/plugin.yaml`。
- 步骤 7/8：`uv run --extra dev pytest -q` **23 passed, 1 skipped**（原 15+1 + 新增 8）；夹具 `run_stage_a_checks.sh all` **17/17 CHECK PASS**；无浏览器/生产部署（R6-1/4）。
- 步骤 9：本 spec、回归记录、最终报告、大纲 §5、案例回归脚注、手册 §7、项目记忆已更新。

### 9.3 残余 / R6

- R6-1 无浏览器 UI（真实 Python registry/MCP/临时 profile 验证）。
- R6-2 增量实现保持旧工具 75/插件 v1/技能存量兼容（已回归）。
- R6-3 与 team T-10 的真实双仓端到端联调（gateway 进程加载 toolkit stdio 元数据/auto_load）尚未执行；契约字段已对齐（team `parse_describe_tools_response` 接受 toolkit `describe_tools` 直接字段/`metadata` 两种形状；auto_load `{skills:[{name,content,truncated}]}` 对齐），待后续联调回归，不伪造通过。
- R6-4 无生产/集群部署权限；仅本地临时目录/profile 验证。
- R6-5 锁保护已覆盖 `skill_manage` 写动作；外部 curator 归档路径未在本仓提供（`locked_skill_names` 提供查询接口供宿主 curator 使用），需在宿主侧接线后回归。`skills.index_desc_limit` 通过 `INTELLECT_SKILL_INDEX_DESC_LIMIT` 启用，默认不收紧存量。
- R6-6 MCP `tools/call` 尚未把 `_meta.intellect` 构造为 `ToolCallContext` 传入 dispatch（stdio bridge 现有仅传 `task_id`）；requires_scope 工具在 stdio 下会 fail-closed，待宿主桥接上下文后开启。

