# hermes-toolkit-stage-a 测试大纲与执行计划

> **日期**：2026-12-21 ｜ **模块**：hermes-toolkit-stage-a ｜ **关联**：[调研笔记](./hermes-toolkit-stage-a-research.md) ｜ [使用手册](../../docs/hermes-toolkit-stage-a-manual.md)
> **用例目录**：`tests/e2e-tests/cases/hermes-toolkit-stage-a/` ｜ **夹具目录**：`tests/e2e-tests/fixtures/hermes-toolkit-stage-a/`
> **证据目录**：`tests/e2e-tests/results/hermes-toolkit-stage-a/`

## 0. 组头（硬约束声明）

| 项 | 声明 |
|---|---|
| 证据目录 | `tests/e2e-tests/results/hermes-toolkit-stage-a/`（pytest/脚本日志、临时 profile、工具/插件/技能探针输出；无浏览器，R6-1） |
| 前置依赖 | toolkit `44de669` / version `0.8.20`；Python 3.15.2 + `uv`；临时 `INTELLECT_HOME`/profile；team T-10 契约已落地，真实双仓联调待阶段 A 完成（R6-3） |
| 隔离声明（R3/R5） | 测试数据统一 `e2e-hermes-toolkit-stage-a-20261221-*`；临时 profile/插件/技能目录创建后清理；不写真实 `~/.intellect` |
| 原生弹窗约定 | N/A（无浏览器；用户等价面=真实 Python 工具/registry/MCP stdio 进程 + 临时 profile） |
| R6 现状口径 | 步骤 1–5 为修复前基线：目标能力缺失判 FAIL/PARTIAL 并编号缺陷，不伪造通过 |
| 破坏性操作 | 无（仅临时目录/隔离 profile；不改共享/演示数据） |

## 1. 五轴覆盖矩阵

| 用例组 | 正常 | 边界/并发 | 错误 | 跨模块联动 | 跨作用域/安全负向 |
|---|---|---|---|---|---|
| TK-01 | 旧签名/工具数兼容（TK01-01）、元数据声明（TK01-02） | 可选字段缺省/大 schema（TK01-02） | 缺作用域 context（TK01-03）、`describe_tools` 非法输入（TK01-04） | MCP 握手/宿主消费（TK01-04）、toolsets 解析（TK01-01/03） | 跨 profile/tenant context 不串（TK01-05）、未知默认 Ask（TK01-02） |
| TK-03 | 合法 v1/v2 加载（TK03-01） | 可选字段/版本边界（TK03-01/02） | 缺字段/错类型/非法名/版本不满足（TK03-02） | 随包插件 yaml 兼容（TK03-01/04） | SHA 树哈希篡改/路径穿越/超权/未知来源（TK03-03/04/05） |
| TK-06 | auto_load/锁/lint 正常（TK06-01/02/04） | 上限临界/空配置/长正文（TK06-01/04） | 非法 frontmatter/写锁定技能（TK06-02/04） | 宿主注入契约（跨仓 T-10；TK06-01） | 路径穿越/符号链接/跨 profile/external（TK06-03/05） |

## 2. 用例清单

| 编号 | 文件 | 优先级 | 关联手册 | 判定目标 |
|---|---|---|---|---|
| TC-TK-TK01-01 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK01-01.md) | P0 | §2.1 | 旧签名/工具数 75 兼容、toolsets 解析不回归 |
| TC-TK-TK01-02 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK01-02.md) | P0 | §2.1/2.2 | 元数据字段默认 unknown 与危险工具强制显式标注 |
| TC-TK-TK01-03 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK01-03.md) | P0 | §2.1/2.2 | `ToolCallContext` 传递/缺失作用域 fail-closed |
| TC-TK-TK01-04 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK01-04.md) | P0 | §2.1 | `describe_tools` 稳定输出/握手元数据 |
| TC-TK-TK01-05 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK01-05.md) | P0 | §2.1/§5 | 跨 profile/tenant context 不串用、未知默认 Ask |
| TC-TK-TK03-01 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK03-01.md) | P0 | §3.1 | 合法 v1/v2 插件加载与 v1 兼容 |
| TC-TK-TK03-02 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK03-02.md) | P0 | §3.1/3.2 | 缺字段/错类型/非法名/版本不满足拒绝 |
| TC-TK-TK03-03 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK03-03.md) | P0 | §3.1/3.2 | SHA 规范化树哈希匹配/不匹配/排除规则 |
| TC-TK-TK03-04 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK03-04.md) | P0 | §3.1/§5 | tier/能力依赖/超权策略、随包 yaml v2 |
| TC-TK-TK03-05 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK03-05.md) | P0 | §3.2 | 准入失败无部分注册、错误不泄漏敏感路径 |
| TC-TK-TK06-01 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK06-01.md) | P0 | §4.1 | auto_load 顺序/上限/去重/隔离/缺失降级 |
| TC-TK-TK06-02 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK06-02.md) | P0 | §4.1/4.2 | `.lock.json` 锁写拒绝/解锁审计/curator 保护 |
| TC-TK-TK06-03 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK06-03.md) | P0 | §4.1/4.2 | create_dir 路径穿越/符号链接逃逸拒绝 |
| TC-TK-TK06-04 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK06-04.md) | P0 | §4.1 | frontmatter/正文 lint、描述/大小上限、存量回归 |
| TC-TK-TK06-05 | [case](../cases/hermes-toolkit-stage-a/TC-TK-TK06-05.md) | P0 | §4.1/§5 | external tier 拦截/不自报 trust/存量技能回归 |

## 3. 步骤 3：手册 ↔ 代码双向检视差异清单

### 3.1 手册 → 代码（差异即缺陷）

| 缺陷编号 | 级别 | 手册口径 | 代码现状/证据 | 结论 |
|---|---|---|---|---|
| D-TK-TK01-01 | P0 | §2.1 ToolEntry 元数据字段与默认 unknown | `ToolEntry.__slots__`/`register()` 无 capabilities/side_effect/cost/risk_level/requires_scope/schema_version/default_enabled（grep 0） | 缺失 |
| D-TK-TK01-02 | P0 | §2.1/2.2 元数据默认 unknown、危险工具显式标注、禁止默认 read-only | 无元数据字段/标注；`step5-tk01.log` `tk01_metadata_fields_in_registry=FAIL`、`tk01_dangerous_tools_explicit_metadata=FAIL` | 缺失 |
| D-TK-TK01-03 | P0 | §2.1 `describe_tools` 稳定输出/握手元数据 | registry 无 `describe_tools`；MCP `tools/list` 仅 name/description/inputSchema | 缺失 |
| D-TK-TK01-04 | P0 | §2.1/2.2 ToolCallContext/dispatch(context)/缺失作用域 fail-closed | 无 `ToolCallContext`/`SCOPE_CONTEXT_REQUIRED`；`dispatch(name,args,**kwargs)` 无 context | 缺失 |
| D-TK-TK01-05 | P0 | §2.1/§5 toolsets 配置覆盖纯函数解析、跨 profile/tenant context 不串用 | `resolve_toolset` 无配置覆盖；无 context 隔离实现 | 缺失 |
| D-TK-TK03-01 | P0 | §3.1 manifest v2 schema 字段 | `PluginManifest` 仅 v1 子集字段；`_parse_manifest` 无 schema_version/tier/sha256/capabilities/config_schema/requires_dependencies/min_host_version/data_flow/default | 缺失 |
| D-TK-TK03-02 | P0 | §3.1/3.2 validator 字段/路径安全/版本/能力一致性 fail-closed | 无 `intellect_toolkit/plugin_validate.py`；无校验失败拒绝路径 | 缺失 |
| D-TK-TK03-03 | P0 | §3.1 SHA 规范化树哈希匹配/不匹配/排除规则 | 无规范化树哈希实现；grep `sha256` 0 | 缺失 |
| D-TK-TK03-04 | P0 | §3.1/§5 目录/来源/tier 策略、v1→v2 归一化、随包 yaml v2 | 随包 `plugin.yaml` 仅 v1；source 固定 bundled；无 tier/external 策略 | 缺失 |
| D-TK-TK03-05 | P0 | §3.2 准入失败无部分注册/错误不泄漏路径 | `MinimalPluginHost._load` 仅导入失败记录，无准入校验/部分注册回滚保证 | 缺失 |
| D-TK-TK06-01 | P0 | §4.1 `resolve_auto_load_skills` 顺序/上限/去重/隔离/缺失降级 | 全仓无 `resolve_auto_load_skills`/auto_load 配置解析；`step5-tk06.log` FAIL | 缺失 |
| D-TK-TK06-02 | P0 | §4.1/4.2 `.lock.json` 单一真源/锁写拒绝/解锁审计/curator 不归档 | 无 `.lock.json` 锁语义/写拦截/解锁审计 | 缺失 |
| D-TK-TK06-03 | P0 | §4.1/4.2 `skills.create_dir` 路由与路径安全 | `skill_manager_tool.py` 无 `create_dir` 路由/目录创建安全流程 | 缺失 |
| D-TK-TK06-04 | P0 | §4.1 frontmatter/正文 lint 与 `index_desc_limit` | 已有 `_validate_frontmatter`/`_validate_content_size`（部分满足）；正文 lint/index_desc_limit 未实现 | 部分满足 |
| D-TK-TK06-05 | P0 | §4.1/§5 external tier 策略/不自报 trust | `skills_guard.py` 有 builtin/trusted/community trust 与安装策略（部分基础）；无 external tier 拦截矩阵 | 部分满足 |

### 3.2 代码 → 手册（代码可见行为回填）

| 代码行为 | 位置 | 手册回填 |
|---|---|---|
| `registry._tools` 基线 75 工具、旧 tests 15 passed/1 skipped | `step5-tk01.log` | §2.1/6 基线兼容 |
| `get_definitions` 仅 name/description/parameters | `tools/registry.py:438-489` | §2.1 现状与 MCP 兼容 |
| `MinimalPluginHost._parse_manifest` 旧字段与跳过/失败状态 | `intellect_toolkit/plugin_host.py:104-136,437-480` | §3.1 旧插件兼容 |
| `skills_tool._skills_dir` profile 隔离/`_find_all_skills` 层级扫描/`_sort_skills` | `tools/skills_tool.py:104-120,574-677` | §4.1 技能发现/排序基础 |
| `skills_guard` trust_level builtin/trusted/community | `tools/skills_guard.py:82,909-940` | §4.1 现有信任级基础 |

## 4. 步骤 5 执行结果（修复前基线）

> 日志：`results/hermes-toolkit-stage-a/step5-tk01.log`、`step5-tk03.log`、`step5-tk06.log`。

| 用例 | 结果 | 证据 | 说明 |
|---|---|---|---|
| TC-TK-TK01-01 | PASS | `step5-tk01.log` | 工具数 75 基线 PASS；pytest 15 passed/1 skipped PASS（既有兼容基线） |
| TC-TK-TK01-02 | FAIL | `step5-tk01.log` | `tk01_metadata_fields_in_registry=FAIL`、`tk01_dangerous_tools_explicit_metadata=FAIL` |
| TC-TK-TK01-03 | FAIL | `step5-tk01.log` | `tk01_tool_call_context_exists=FAIL` |
| TC-TK-TK01-04 | FAIL | `step5-tk01.log` | `tk01_describe_tools_exists=FAIL` |
| TC-TK-TK01-05 | FAIL | `step5-tk01.log` | 无 context/隔离实现（ToolCallContext 缺失） |
| TC-TK-TK03-01 | PARTIAL | `step5-tk03.log` | `tk03_legacy_plugin_parse_present=PASS`；v2 字段/随包 yaml FAIL |
| TC-TK-TK03-02 | FAIL | `step5-tk03.log` | `tk03_manifest_v2_fields_present=FAIL`；无 validator 模块 |
| TC-TK-TK03-03 | FAIL | `step5-tk03.log` | 无树哈希实现 |
| TC-TK-TK03-04 | FAIL | `step5-tk03.log` | `tk03_bundled_plugin_yaml_v2=FAIL`、`tk03_validator_wired=FAIL` |
| TC-TK-TK03-05 | FAIL | `step5-tk03.log` | 无准入校验/失败回滚保证 |
| TC-TK-TK06-01 | FAIL | `step5-tk06.log` | `tk06_resolve_auto_load_skills_exists=FAIL` |
| TC-TK-TK06-02 | FAIL | `step5-tk06.log` | `tk06_lock_file_exists=FAIL` |
| TC-TK-TK06-03 | FAIL | `step5-tk06.log` | `tk06_create_dir_route_exists=FAIL` |
| TC-TK-TK06-04 | PARTIAL | `step5-tk06.log` | `tk06_frontmatter_validation_present=PASS`；正文 lint/desc limit 未实现 |
| TC-TK-TK06-05 | PARTIAL | `step5-tk06.log` | `tk06_existing_skills_guard_present=PASS`；`tk06_external_tier_policy_exists=FAIL` |

**汇总**：15 例中 FAIL 11 / PARTIAL 3 / PASS 1；未伪造通过。

## 5. 步骤 8 回归结果（修复后）

> 日志：`results/hermes-toolkit-stage-a/step5-tk01.log`、`step5-tk03.log`、`step5-tk06.log`、`stage-a-fixture-regression.log`；用户已批准全部缺陷与推荐决策。

| 用例 | 回归结果 | 证据/说明 |
|---|---|---|
| TC-TK-TK01-01..05 | PASS | 工具数 75 兼容；元数据默认 unknown/危险工具显式标注；ToolCallContext/dispatch 上下文；describe_tools + MCP `_meta`；toolsets override |
| TC-TK-TK03-01..05 | PASS | v1/v2 加载；validator 字段/版本/路径/能力校验；树哈希 sha 校验；tier/external 显式启用；随包 11 插件 yaml v2；失败回滚/错误脱敏 |
| TC-TK-TK06-01..05 | PASS | auto_load resolver 顺序/去重/隔离/上限/截断；`.lock.json` 锁写拒绝/解锁审计；create_dir 路径安全；lint/index_desc_limit；external tier 忽略自报 trust |

**汇总**：**15/15 PASS**；pytest **23 passed, 1 skipped**；夹具 **17/17 CHECK PASS**；R6-3 双仓端到端联调待后续，未伪造通过。
