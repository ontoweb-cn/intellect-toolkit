# REPORT-hermes-toolkit-stage-a-2026-12-21

> **阶段**：toolkit Stage A（TK-01 工具元数据/上下文、TK-03 插件清单 2.0/准入、TK-06 技能治理）
> **日期**：2026-12-21 ｜ **分支**：`docs/hermes-toolkit-design-2026-12-21`（基线 `44de669`，Stage A 改动待提交）
> **依据**：[toolkit 九步计划](../../../docs/plans/2026-12-21-hermes-toolkit-nine-step-dev-plan.md) 阶段 A；[Spec](../spec/hermes-toolkit-stage-a-spec.md)

## 1. 结论摘要

Stage A 15 项缺陷按批准方案全部落地；步骤 5 基线 15 例（1 PASS / 3 PARTIAL / 11 FAIL）在步骤 8 回归为 **15/15 PASS**；pytest **23 passed, 1 skipped**；夹具 **17/17 CHECK PASS**；旧工具数 75、旧插件 v1/旧技能存量兼容。

| 缺陷 | 修复 | 验收证据 |
|---|---|---|
| D-TK-TK01-01/02 元数据缺失/危险工具标注 | ToolEntry/register 元数据字段默认 unknown；terminal/execute_code/computer_use/send_message/process 显式标注 | `test_registry_metadata_defaults_and_dangerous_tools_explicit`；`step5-tk01.log` |
| D-TK-TK01-03 describe_tools | `registry.describe_tools` + MCP `tools/list` `_meta.intellect` | 同上 + `step5-tk01.log` |
| D-TK-TK01-04/05 Context/toolsets | `ToolCallContext`/ContextVar、dispatch context、requires_scope fail-closed、toolsets override 纯函数 | `test_registry_describe_tools_sorted_and_context_fail_closed` |
| D-TK-TK03-01/02 manifest/validator | PluginManifest v2 + `plugin_validate.py`（字段/路径/版本/能力/tier） | `test_plugin_validator_v2_and_tree_hash`；`step5-tk03.log` |
| D-TK-TK03-03/04/05 哈希/策略/失败回滚 | `compute_tree_sha256`、tier/external 策略、v1 归一化、11 个随包 yaml v2、`_load` 回滚/脱敏 | `test_bundled_plugins_are_valid_v2`、`test_plugin_host_parse_and_error_sanitize` |
| D-TK-TK06-01 auto_load | `resolve_auto_load_skills` 顺序/去重/隔离/上限/截断/空默认 | `test_auto_load_resolver_order_scope_limit`；`step5-tk06.log` |
| D-TK-TK06-02/03/04 锁/目录/lint | `.lock.json` 锁写拒绝+审计、`create_dir` 路径/符号链接安全、`validate_skill_lint`/`index_desc_limit` | `test_skill_lock_create_dir_and_lint` |
| D-TK-TK06-05 external tier | `EXTERNAL_TIER_POLICY`/`resolve_source_tier`/`external_tier_decision`（忽略自报 trust） | `test_external_tier_policy_ignores_declared_trust` |

## 2. 用例执行结果

| 阶段 | 结果 |
|---|---|
| 步骤 5 基线 | 1 PASS / 3 PARTIAL / 11 FAIL（未伪造通过） |
| 步骤 8 回归 | **15/15 PASS**（`regression-2026-12-21.md`、`step5-tk01/03/06.log`） |
| 门禁 | pytest 23 passed/1 skipped；夹具 17/17 CHECK PASS；旧工具 75 兼容 |

## 3. 交付物清单

- 源码（`intellect-toolkit`）：`tools/registry.py`、`tools/terminal_tool.py`、`tools/code_execution_tool.py`、`tools/computer_use_tool.py`、`tools/send_message_tool.py`、`tools/process_registry.py`、`tools/skills_tool.py`、`tools/skill_manager_tool.py`、`tools/skills_guard.py`、`intellect_toolkit/plugin_host.py`、新增 `intellect_toolkit/plugin_validate.py`、`python_tool_server/server.py`、`plugins/**/plugin.yaml`（v2 字段）。
- 测试：`tests/test_stage_a.py`（8 个测试）。
- 九步工件：`tests/e2e-tests/outline/hermes-toolkit-stage-a-research.md`、`docs/hermes-toolkit-stage-a-manual.md`、`tests/e2e-tests/outline/hermes-toolkit-stage-a.md`、`tests/e2e-tests/cases/hermes-toolkit-stage-a/TC-TK-*.md`（15）、`tests/e2e-tests/fixtures/hermes-toolkit-stage-a/`、`tests/e2e-tests/results/hermes-toolkit-stage-a/{execution-2026-12-21.md,regression-2026-12-21.md,step5-tk01.log,step5-tk03.log,step5-tk06.log,stage-a-fixture-regression.log}`、`tests/e2e-tests/spec/hermes-toolkit-stage-a-spec.md`、本报告。

## 4. 受限注记专节（R6）

| 编号 | 内容 | 处置 |
|---|---|---|
| R6-1 | 无浏览器 UI | 真实 Python registry/MCP 元数据/临时 profile 测试 |
| R6-2 | 旧工具/插件/技能兼容 | 75 工具与既有 pytest 回归通过 |
| R6-3 | team T-10 真实双仓 stdio 端到端联调未执行 | 字段契约已对齐（describe_tools 直接字段/auto_load 形状）；待 gateway+toolkit 进程级联调回归，不伪造通过 |
| R6-4 | 无生产/集群部署权限 | 本地验证 |
| R6-5 | 宿主 curator 归档路径不在本仓；`locked_skill_names` 已提供查询接口 | 宿主 curator 接线后回归 |
| R6-6 | MCP `tools/call` 尚未把 `_meta.intellect` 转为 `ToolCallContext` 传入 dispatch（当前 stdio 仅传 task_id） | requires_scope 工具在 stdio 下 fail-closed；后续宿主桥接上下文后开启 |

## 5. 遗留建议（不阻塞）

1. 执行 team T-10 × toolkit Stage A 的真实双仓联调（gateway 加载 toolkit `describe_tools`/`resolve_auto_load_skills` 输出）。
2. 将 MCP `_meta.intellect` 映射为 `ToolCallContext` 并回归 requires_scope 工具（R6-6）。
3. 在宿主 curator 归档流程接入 `locked_skill_names`（R6-5）。
4. toolkit 工作区改动未 commit/push；如需提交/推送请明确指示。

## 6. 九步闭环声明

1. 调研 ✓ 2. 手册 ✓ 3. 双向检视（15 缺陷编号）✓ 4. 大纲/15 用例/夹具 ✓ 5. 执行（1 PASS/3 PARTIAL/11 FAIL 基线）✓ → 批准门（批准全部与推荐决策）✓ 6. 修复 ✓ 7. 审查/构建/测试/隔离验证 ✓ 8. 回归（15/15 PASS；pytest 23 passed/1 skipped；夹具 17/17）✓ 9. 三方一致+Spec §9+回归记录+报告+案例脚注+记忆 ✓

## 7. 质量与安全评审修复（第二轮，2026-12-21）

- **插件树哈希**：`compute_tree_sha256` 排除顶层 `plugin.yaml`，解决 sha256 自引用无解问题；测试补“正确 sha 通过 + 内容篡改失败”。
- **插件来源 tier**：`_parse_manifest` 由宿主扫描入口传入 `root/source_default`；仅内置 `plugins/` 根按 bundled/official，自定义根缺省 community 且禁止自报 official/verified（降级 community）。
- **external tier/auto_load**：`scan_skill(..., explicit_external=False)` 默认阻断 external 来源（新增 `external_tier_not_enabled` critical finding）；auto_load 跳过 external 目录技能除非配置 `allow_external`；external tier 策略真正接入扫描/auto_load。
- **auto_load 输出**：resolver 输出 `tenant_id/profile/global` 归属字段（按上下文补齐，保留显式 global），避免宿主侧被误判为全局技能。
- **MCP 上下文与元数据工具**：`python_tool_server` 从 `_meta.intellect` 构造 `ToolCallContext` 传入 dispatch/ContextVar，requires_scope 工具缺失返回 `SCOPE_CONTEXT_REQUIRED`；`tools/list`/`_tools` 增加 `describe_tools` 与 `resolve_auto_load_skills` 元工具（不增加 registry 工具数，仍 75）。
- **技能锁加固**：`verify_skill_lock` 校验 content_hash（篡改后写拒绝）；`resolve_skill_actor` 优先使用宿主 `ToolCallContext` 身份而非调用方自报 actor；审计写入解析后 actor。
- **验证**：`uv run --extra dev pytest -q` **27 passed, 1 skipped**；夹具 **17/17 CHECK PASS**（`stage-a-fixture-regression.log`）；`compileall` PASS。
- **残余**：真实 team × toolkit stdio 端到端联调未执行（R6-3）；宿主 curator 归档接入 `locked_skill_names` 待接线（R6-5）。

## 8. 双仓联调（2026-12-21）

- `python_tool_server/__init__.py` 默认 CLI 入口委托 `server.main()`，team gateway 默认 `python -m python_tool_server --expose-all` 使用 Stage A 加固 stdio server（`_meta.intellect`、ToolCallContext、`describe_tools`/`resolve_auto_load_skills` 元工具、`--deny-dangerous-tools`）。
- team 侧 `cross_repo_mcp_smoke.py` 与 Rust `intellect-mcp` `cross_repo_toolkit_mcp` 均真实拉起本仓库子进程完成 initialize / tools/list / tools/call（元数据与 auto_load）并联调通过；team gateway 使用本仓库产出的契约 JSON 启动健康验证通过。
- 回归：`uv run --extra dev pytest -q` 27 passed / 1 skipped；`compileall` PASS。
- R6 更新：R6-3 双仓协议/契约联调已执行通过（真实模型推理回合未执行，无模型凭证）；R6-6 MCP `_meta.intellect`→ToolCallContext 已实现并测试；R6-5 宿主 curator 接线仍待完成。

## 9. 第三轮质量安全评审修复（2026-12-21）

- 树哈希改为 `plugin.yaml` 去 `sha256` 后 canonical JSON 参与哈希（覆盖 manifest 安全字段）；新增清单字段篡改负向测试。
- MCP `resolve_auto_load_skills` 忽略模型 `arguments.config`，配置仅来自宿主 `INTELLECT_AUTO_LOAD_CONFIG`；auto_load 对声明 external 来源的本地技能要求 `allow_external`。
- `INSTALL_POLICY` 增加 `external` 策略；`should_allow_install(..., explicit_external=False)` 默认阻断 external 安装，显式启用后才按扫描策略处理。
- `create_mcp_server` 统一为加固 stdio server shim；无宿主上下文时技能锁审计 actor 标记 `unverified:`。
- 回归：pytest 29 passed / 1 skipped；夹具 17/17 PASS；双仓联调 6/6 + Rust MCPClient 1 passed。

## 10. 发布冒烟与 R6-5 锁/curator 收口（2026-12-21）

- **Stage A 发布冒烟**（`tests/e2e-tests/fixtures/hermes-toolkit-stage-a/release_smoke.sh`）：`uv build --wheel` 构建成功且 wheel 含核心包与 11+ `plugin.yaml`；`uv venv --python 3.13` 隔离安装；干净 cwd 无 PYTHONPATH 导入 `tools/intellect_toolkit/python_tool_server` 成功；从 wheel 启动 `python -m python_tool_server --expose-all` 完成 MCP stdio 握手/tools list（含 terminal `_meta.intellect` 与 meta 工具）；版本配对检查 toolkit `0.8.20` + team `0.8.23` 满足 `>=0.8.20,<0.9`；**7/7 CHECK PASS**（`results/hermes-toolkit-stage-a/release-smoke.log`）。
- **R6-5 锁/curator 接口**：`tools/skill_usage.py` 新增 `_skill_dir_locked`；`list_agent_created_skill_names()` 排除锁定技能；`archive_skill()` 对 `.lock.json` 技能返回拒绝且不移动；新增测试 `test_curator_skips_locked_skill_and_refuses_archive`；pytest **30 passed, 1 skipped**；R6-5 关闭。

## 11. 第四轮评审修复（2026-12-21）

- **auto_load 信任来源**：新增安装 provenance sidecar `.provenance.json`（skills_hub 安装时写入 source/tier）；auto_load 以侧车/外部目录为准，frontmatter 自报只能保守触发阻断、不能降级信任；侧车非法 fail-closed。
- **锁/curator 覆盖**：`skill_usage` 增加 `list_locked_skill_names()`、`list_agent_created_skill_names(exclude_locked=True)` 可观测参数；`restore_skill` 拒绝恢复锁定技能；`set_state`/`forget` 对锁定技能拒绝；`agent_created_report` 显示 `locked` 状态。
- **发布冒烟隔离与完整性**：`release_smoke.sh` 在临时副本中构建 wheel（不污染仓库 `uv.lock`），新增 `release_temp_copy`、`release_wheel_bundled_plugins_valid`（隔离 venv 中对 wheel 内 11 个插件执行 validator v2）与 `release_no_repo_mutation` 检查；**10/10 CHECK PASS**（`results/hermes-toolkit-stage-a/release-smoke.log`）。
- **回归**：`uv run --extra dev pytest -q` **32 passed, 1 skipped**（新增 provenance 侧车覆盖/锁状态与报告可见性测试）；Stage B 夹具 grep 检查增加注释行过滤。
