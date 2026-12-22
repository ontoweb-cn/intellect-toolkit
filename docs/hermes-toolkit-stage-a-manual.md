# Hermes Toolkit Stage A 使用手册：工具元数据、插件准入与技能治理（TK-01 / TK-03 / TK-06）

> **日期**：2026-12-21 ｜ **版本**：v1（步骤 2 目标口径；差异见 [research](../tests/e2e-tests/outline/hermes-toolkit-stage-a-research.md) 与 [outline](../tests/e2e-tests/outline/hermes-toolkit-stage-a.md)）
> **面向读者**：工具/插件/技能维护者、宿主集成方、安全与运维人员
> **前置**：toolkit 基线 `44de669`，version `0.8.20`；team T-10 已消费 `describe_tools` 元数据契约与 `auto_load` 注入契约；真实双仓联调待阶段 A 完成（R6-TEAM-P2-01）

## 1. 术语与共同前提

| 术语 | 含义 |
|---|---|
| 工具元数据 | 工具 `risk_level/capabilities/cost/side_effect/schema_version/default_enabled/requires_scope` 等声明；缺失/unknown 由宿主 fail-closed 为 Ask |
| `describe_tools` | registry 稳定输出的工具元数据清单（按 toolset/context 过滤），供宿主审批/能力发现消费 |
| `ToolCallContext` | 调用上下文（tenant/profile/member/team/project/session/run/client），经 dispatch/工具调用传递，不得从模型 arguments 提取 |
| 作用域必需（requires_scope） | 工具声明必须提供有效上下文；缺失返回结构化 `SCOPE_CONTEXT_REQUIRED`，fail-closed |
| 插件清单 2.0（manifest v2） | `schema_version/name/version/kind/tier/sha256/capabilities/config_schema/requires_dependencies/min_host_version/data_flow/default` 等声明 |
| 目录策略/tier | 内置（bundled）仅覆盖随包 provider；official/verified 可自动更新；community 需确认；external 显式启用 |
| 树哈希 | 规范化（排序/排除规则）后的插件文件内容 SHA-256 校验 |
| `auto_load` | 按 profile 配置与上下文解析的自动加载技能列表（正文/摘要/截断标记），toolkit 不构造 prompt，由宿主注入 |
| 内容锁（`.lock.json`） | 技能目录单一真源：`schema_version/content_hash/locked_by/locked_at`；锁定技能写拒绝、显式解锁可写并审计 |
| external 信任级 | 来源 tier 策略矩阵；`trust_level` 不凭技能自报字段，由来源证明判定 |

## 2. TK-01 工具注册表元数据与调用上下文

### 2.1 入口与操作

| 场景 | 操作 | 预期结果 |
|---|---|---|
| 旧签名/工具数兼容 | 旧 `registry.register(...)` 与 `get_definitions`/dispatch 调用 | `--expose-all` 工具数保持基线 75（除新增工具）；旧调用不报错 |
| 元数据声明 | 新工具注册传 `capabilities/side_effect/cost/risk_level/requires_scope/schema_version/default_enabled` | `ToolEntry` 保存全部字段；旧调用默认 `side_effect="unknown"`、`risk_level="unknown"`（禁止默认 read-only） |
| 危险工具标注 | 内置危险工具（terminal/execute_code/发送消息/computer_use 等） | 测试强制要求显式风险/副作用元数据；缺失即测试失败 |
| `describe_tools` | `registry.describe_tools(toolset?, context?)` / MCP 握手元数据 | 稳定排序输出工具元数据（含 schema_version/risk/capabilities/cost/side_effect），旧客户端不受影响 |
| 上下文传递 | `dispatch(name,args,context=ToolCallContext(...))`；工具调用带 context | context 原样传递到 handler/元数据；未从模型 arguments 读取身份 |
| 缺失作用域 fail-closed | 声明 `requires_scope` 的工具无有效 context（缺 tenant/成员等） | 返回结构化 `SCOPE_CONTEXT_REQUIRED`（不执行工具、不泄漏数据） |
| 跨 profile/tenant 隔离 | 两个 profile/tenant 并发传入不同 context | context 不串用；元数据/工具结果不互相泄漏 |
| toolsets 配置覆盖 | 使用纯函数解析工具集并支持配置覆盖/默认关闭 | 解析稳定可测；配置覆盖默认不破坏现有工具集 |

### 2.2 错误路径

| 情形 | 结果 |
|---|---|
| context 缺失/非法 | `SCOPE_CONTEXT_REQUIRED` 或结构化上下文错误；不执行 |
| 旧工具无元数据 | 默认 unknown（宿主按 Ask）；不默认 read-only |
| 危险工具未标注 | CI/测试门禁失败（阶段验收不通过） |
| `describe_tools` 旧客户端兼容 | 新增字段/方法向后兼容；旧 `get_definitions` 输出不变 |

## 3. TK-03 插件清单 2.0 与准入校验

### 3.1 操作与预期

| 场景 | 操作 | 预期结果 |
|---|---|---|
| 合法 v1/v2 加载 | 既有随包 v1 `plugin.yaml` 与新增 v2 清单加载 | v1 归一化为 v2（内置默认 official/本地 unknown 默认 community）；旧 API/加载结果不变 |
| manifest 校验 | 缺字段/错类型/非法名/版本不满足/路径不安全 | validator 拒绝，fail-closed 不加载不注册；错误消息不泄漏敏感绝对路径 |
| SHA 树哈希 | 规范化排序/排除规则计算树哈希并与清单 `sha256` 比较 | 匹配通过；不匹配/篡改拒绝；排除规则一致 |
| tier/能力策略 | 内置/ official/ verified/ community/ external 与 capabilities/requires_dependencies | 随包内置仅覆盖随包 provider；超权/扩权需确认；external 仅显式启用；目录策略生效 |
| 失败无残留 | 校验/导入/注册失败 | 无部分工具/插件注册，保留旧状态；错误可定位 |
| 随包插件兼容 | 全部 `plugins/web/*`、`plugins/browser/*` | 补齐 v2 字段后全部通过 validator 且可加载 |

### 3.2 错误路径

| 情形 | 结果 |
|---|---|
| 非法 manifest/SHA 不匹配/路径穿越 | 拒绝加载并记录原因（脱敏） |
| 未知来源 | 默认 community（需确认），不自动更新 |
| 依赖/能力不一致 | 拒绝或要求显式确认（fail-closed） |
| validator 失败 | 不产生部分注册；旧插件/旧版本仍可用 |

## 4. TK-06 技能治理

### 4.1 操作与预期

| 场景 | 操作 | 预期结果 |
|---|---|---|
| auto_load 解析 | `resolve_auto_load_skills(context)`（profile/tenant/member 等） | 按配置稳定排序、去重、过滤隔离/被阻断技能；返回 `{name, content/summary, truncated}`；默认 `auto_load=[]`；缺配置降级为空；超总字节/token 上限截断并带截断标记 |
| 内容锁 | 写入锁定的技能（agent/后台 review/编辑/删除） | 默认拒绝并审计；显式解锁后可写并记录审计；frontmatter 仅展示不覆盖锁；curator 不归档锁定技能 |
| create_dir | `skills.create_dir` 创建新技能目录 | 路径安全（拒绝符号链接/穿越/目录外写入）；成功返回标准结果 |
| frontmatter/正文 lint | 新建/编辑技能 | 校验 description（≤60? 见实现口径）/正文合法 frontmatter/大小；非法拒绝；`skills.index_desc_limit` 生效（仅新写入路径，存量不回归） |
| external 信任级 | external 来源技能安装/加载 | 按来源策略矩阵拦截/需确认；`trust_level` 不采信自报字段 |
| 存量技能回归 | 既有 skills 列表/加载/管理操作 | 列表/查看/编辑/删除不回归；默认配置行为不变 |

### 4.2 错误路径

| 情形 | 结果 |
|---|---|
| 锁定技能被写 | 拒绝并审计；显式解锁才可写 |
| 路径穿越/符号链接逃逸 | 拒绝，不创建/不写入 |
| 非法 frontmatter/描述超限 | 拒绝并返回明确错误；不落盘 |
| auto_load 超上限 | 按上限截断并透传截断标记；不阻断会话 |
| external/未知来源 | 按策略拦截/要求确认；不静默信任 |

## 5. 权限与隔离矩阵

| 资源 \ 操作 | 同 profile 当前 tenant | 同 profile 跨 tenant | 跨 profile | 未知/external 来源 |
|---|---|---|---|---|
| 工具元数据/dispatch context | 允许（requires_scope 校验） | 拒绝/不可见 | 拒绝/不串用 | 默认 unknown → Ask |
| 插件加载/更新 | 按 tier 允许/确认 | 不适用（随包插件） | 按 profile 隔离 | external 仅显式启用 |
| 技能 auto_load/锁/写 | 允许（锁规则） | 按过滤隔离 | 隔离不串用 | 按 tier 策略拦截/确认 |

## 6. 诊断与复跑（步骤 5 后补充）

| 目的 | 命令/路径 |
|---|---|
| Stage A 基线/功能检查 | `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/run_stage_a_checks.sh all` |
| 既有单测门禁 | `uv run --extra dev pytest -q -m "not e2e"` |
| 证据目录 | `tests/e2e-tests/results/hermes-toolkit-stage-a/` |
| Spec/报告 | `tests/e2e-tests/spec/hermes-toolkit-stage-a-spec.md`、`tests/e2e-tests/reports/REPORT-hermes-toolkit-stage-a-2026-12-21.md` |

---

## 7. 实施后行为说明（v1.1，2026-12-21）

- **TK-01**：`ToolEntry`/`register()` 支持 `capabilities/side_effect/cost/risk_level/requires_scope/schema_version/default_enabled`（旧调用默认 `unknown`）；terminal/execute_code/computer_use/send_message/process 已显式标注；`registry.describe_tools(toolset, context)` 稳定排序/上下文过滤；MCP `tools/list` 返回 `_meta.intellect`；`ToolCallContext` 通过 `dispatch(..., context=ctx)` 传递（ContextVar 可读取），`requires_scope` 缺失返回 `SCOPE_CONTEXT_REQUIRED`；`resolve_toolset_with_override` 提供配置覆盖解析。
- **TK-03**：`intellect_toolkit/plugin_validate.py` 提供 v1/v2 归一化、字段/路径/版本/能力一致性/最小宿主版本/树哈希/tier 校验；`PluginManifest` 扩展 v2 字段；`_parse_manifest` 校验失败返回 None；`_load` 失败回滚已注册工具且错误脱敏；11 个随包插件 yaml 已升级 `schema_version: 2 / tier: official / capabilities / default: true`。
- **TK-06**：`resolve_auto_load_skills(context, config, max_chars)` 默认空列表、稳定排序 `(-priority,name)`、去重、enabled/blocked、tenant/profile 过滤、上限/截断标记；`skill_manage` 新增 `lock/unlock/create_dir`，写操作受 `.lock.json` 保护（解锁/加锁写 `skill_audit.jsonl`），`create_dir` 拒绝路径穿越/符号链接逃逸；`validate_skill_lint` 与 `INTELLECT_SKILL_INDEX_DESC_LIMIT` 控制描述长度；`skills_guard` 新增 external tier 策略矩阵（忽略自报 trust）。
- **限制（R6）**：真实双仓 stdio 联调待执行；MCP `tools/call` 尚未把 `_meta.intellect` 转为 `ToolCallContext`；宿主 curator 归档需调用 `locked_skill_names`；`tools/list` 元数据字段已对齐 team T-10 解析契约。

## 8. 技术评审修复（2026-12-22）

- **插件树符号链接 fail-closed**：`plugin_validate.validate_plugin_dir` 递归拒绝插件树内任意符号链接（不再仅检查根目录/`plugin.yaml`），`compute_tree_sha256` 改用 `os.walk(followlinks=False)` 并跳过符号链接，避免校验通过后加载器跟随链接执行根目录外代码。
- **嵌套敏感配置加密**：`plugin_host._encrypt_config_tree` 递归传递 `_sensitive_ancestor`，父级敏感键（如 `credentials`/`token`）下嵌套 dict/list 中所有字符串统一加密，修复 `{"credentials":{"value":"..."}}` 落盘明文问题。
- **配置密钥创建竞态**：`_load_config_key(create=True)` 将 `O_EXCL` 的 `os.open` 纳入 `try` 并正确捕获 `FileExistsError` 重载已创建密钥，避免多进程/线程首次创建密钥时后到者崩溃。
