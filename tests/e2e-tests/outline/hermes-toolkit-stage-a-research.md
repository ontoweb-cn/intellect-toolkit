# hermes-toolkit-stage-a 调研笔记（步骤 1，2026-12-21）

> 模块：hermes-toolkit-stage-a（TK-01 工具注册表元数据/上下文、TK-03 插件清单 2.0/准入、TK-06 技能治理）
> 依据：[toolkit 九步计划](../../../docs/plans/2026-12-21-hermes-toolkit-nine-step-dev-plan.md) 阶段 A / TK-01/TK-03/TK-06；[设计方案](../../../docs/plans/2026-12-21-hermes-tools-plugin-skills-design.md)
> 基线：`44de669`（`docs/hermes-toolkit-design-2026-12-21`），仓库仅文档计划；`pyproject.toml` version `0.8.20`

## 1. 运行环境与基线

- 工作目录：`/Users/simon/project/intellect-toolkit`，分支 `docs/hermes-toolkit-design-2026-12-21`，工作区干净。
- Python 3.15.2，`uv` 可用；`uv run --extra dev pytest -q -m "not e2e"` 基线 **15 passed, 1 skipped**（`step5-tk01.log`）。
- 工具注册基线：`discover_builtin_tools()` 后 `len(registry._tools) == 75`；`registry` 无 `describe_tools`。
- 跨仓依赖：team T-10 已实现 `describe_tools` 解析与 `auto_load` 解析/注入消费；toolkit 侧元数据/`auto_load` 输出仍是缺口（R6-TEAM-P2-01）。

## 2. TK-01 工具注册表元数据、调用上下文与能力注册

### 2.1 代码锚点

| 能力 | 现状 | 证据 |
|---|---|---|
| 工具注册 | `ToolEntry` `__slots__` 仅 `name/toolset/schema/handler/check_fn/requires_env/is_async/description/emoji/max_result_size_chars/dynamic_schema_overrides`；`registry.register(...)` 无元数据参数 | `tools/registry.py:178-207,335-390` |
| 元数据字段 | **无** `capabilities/side_effect/cost/risk_level/requires_scope/schema_version/default_enabled`；危险工具无显式标注（grep 0） | 同上；`grep risk_level tools/*.py` 0 |
| `describe_tools` | **不存在**（`hasattr(registry,'describe_tools') == False`） | `step5-tk01.log` |
| `ToolCallContext` | **不存在**；`dispatch(name,args,**kwargs)` 无 context 参数；无 `SCOPE_CONTEXT_REQUIRED` | `tools/registry.py:491` |
| 工具清单/解析 | `get_definitions(tool_names)` 返回 `{type:function,function:{name,description,parameters}}`（无元数据） | `tools/registry.py:438-489` |
| Toolsets | `intellect_toolkit/toolsets.py` 有 `resolve_toolset(name)`/`get_toolset` 等；无配置覆盖纯函数解析（`resolve_toolset` 签名无 override） | `toolsets.py:585-720` |
| MCP 工具服务 | `python_tool_server/server.py` `tools/list` 仅 `{name,description,inputSchema}`；`tools/call` 只读 `_meta.intellect.task_id` | `server.py:130-136,279-320` |

### 2.2 缺口

`D-TK-TK01-01`（ToolEntry 元数据字段缺失）、`D-TK-TK01-02`（`describe_tools`/握手元数据缺失）、`D-TK-TK01-03`（`ToolCallContext`/`dispatch(context)`/`requires_scope` fail-closed 缺失）、`D-TK-TK01-04`（危险工具显式元数据/default unknown 缺失）、`D-TK-TK01-05`（toolsets 配置覆盖纯函数解析与跨 profile/tenant context 隔离缺失）。

## 3. TK-03 插件清单 2.0、准入校验与目录策略

### 3.1 代码锚点

| 能力 | 现状 | 证据 |
|---|---|---|
| Manifest | `PluginManifest` dataclass 仅 `name/version/description/author/requires_env/provides_tools/provides_hooks/provides_commands/legacy_names/source/path/kind/key`；`_parse_manifest` 读取旧字段，source 固定 `"bundled"` | `intellect_toolkit/plugin_host.py:63-136` |
| Manifest v2 字段 | **无** `schema_version/tier/sha256/capabilities/config_schema/requires_dependencies/min_host_version/data_flow/default` | grep 0；`step5-tk03.log` |
| Validator | **无** `intellect_toolkit/plugin_validate.py`；无路径/版本/能力/树哈希校验 | `ls`；`step5-tk03.log` |
| 随包插件 yaml | 所有 `plugins/**/plugin.yaml` 仅 v1 字段（name/version/description/author/kind/provides_*），无 `schema_version/tier` | `plugins/web/*/plugin.yaml` |
| 加载流程 | `MinimalPluginHost._load` 导入/调用 `register()`；异常记录 failed/skipped 但不做准入校验/回滚 | `plugin_host.py:437-480` |
| 来源/目录策略 | 无 official/verified/community/external tier 策略与 SHA 树哈希 | grep 0 |

### 3.2 缺口

`D-TK-TK03-01`（PluginManifest v2 字段缺失）、`D-TK-TK03-02`（validator 字段/路径/版本/能力一致性缺失）、`D-TK-TK03-03`（规范化树哈希/SHA 校验缺失）、`D-TK-TK03-04`（目录/来源/tier 策略与 v1→v2 归一化、随包 yaml v2 字段缺失）、`D-TK-TK03-05`（准入失败无部分注册/错误脱敏未实现）。

## 4. TK-06 技能治理

### 4.1 代码锚点

| 能力 | 现状 | 证据 |
|---|---|---|
| 技能目录/加载 | `skills_tool.py`：`_skills_dir()` 按 `INTELLECT_HOME`/profile 动态解析；`_find_all_skills` 扫描 skills/team/project/member/external；`_sort_skills` 按 category/name；`skills_list`/`skill_view` | `tools/skills_tool.py:104-120,574-677,887` |
| 创建/编辑/删除 | `skill_manager_tool.py` 有 `_validate_frontmatter`、`_validate_name/category/content_size`、`_resolve_skill_target` 路径安全、`_create_skill/_edit_skill/_delete_skill`；无 `create_dir` 路由 | `skill_manager_tool.py:204-560,1047` |
| 安全扫描/来源 | `skills_guard.py` 有 `ScanResult`/`scan_skill`/`_resolve_trust_level`（builtin/trusted/community）与安装策略；`skill_provenance.py` 记录写来源 ContextVar | `skills_guard.py:68-102,606-940`；`skill_provenance.py` |
| `auto_load` | **不存在** `resolve_auto_load_skills`；无 profile 配置解析/稳定排序/去重/隔离/上限截断 | grep 0；`step5-tk06.log` |
| 内容锁 | **无** `.lock.json` 单一真源（`schema_version/content_hash/locked_by/locked_at`）；无锁写拒绝/解锁审计/curator 不归档 | grep 0 |
| create_dir | **无** `skills.create_dir` 路由/目录创建安全校验 | grep 0 |
| external tier | 无 `external` provenance tier 策略矩阵/self-report trust 校验 | grep 0 |

### 4.2 缺口

`D-TK-TK06-01`（`resolve_auto_load_skills` 顺序/上限/去重/隔离缺失）、`D-TK-TK06-02`（`.lock.json` 锁语义/审计/curator 保护缺失）、`D-TK-TK06-03`（`skills.create_dir` 路由与路径安全缺失）、`D-TK-TK06-04`（frontmatter/正文 lint 与 `index_desc_limit` 不完整；现有仅 `_validate_frontmatter` 部分）、`D-TK-TK06-05`（external tier 策略矩阵/不自报 trust 缺失）。

## 5. 目标与验收摘要

| WP | 验收目标 | 安全负向 |
|---|---|---|
| TK-01 | 75 工具基线兼容；元数据默认 unknown；`describe_tools` 稳定；ToolCallContext 传递；requires_scope 缺失 fail-closed；toolsets 配置覆盖 | 跨 profile/tenant context 不串用；危险工具必须显式标注 |
| TK-03 | v1/v2 插件合法加载；validator 完整；树哈希；tier/能力一致性；随包 yaml v2 | 非法/路径穿越/超权/扩权拒绝且无残留、错误不泄漏路径 |
| TK-06 | auto_load resolver 稳定/上限/截断/隔离；`.lock.json` 锁写拒绝/审计；create_dir 路径安全；lint；external tier | 路径穿越/符号链接/跨 profile/锁越权拒绝；存量技能回归 |
