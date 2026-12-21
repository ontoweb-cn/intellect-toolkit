# hermes-toolkit-stage-a 回归记录（步骤 8，2026-12-21）

> 环境：`/Users/simon/project/intellect-toolkit`，分支 `docs/hermes-toolkit-design-2026-12-21`（基线 `44de669`），Python 3.15.2 + `uv`；临时 profile `e2e-hermes-toolkit-stage-a-20261221-*`
> 批准：批准全部 15 项缺陷与推荐决策并按推荐执行
> 日志：`step5-tk01.log`、`step5-tk03.log`、`step5-tk06.log`、`stage-a-fixture-regression.log`

## 1. 门禁

| 项 | 命令 | 结果 |
|---|---|---|
| 新旧全量测试 | `uv run --extra dev pytest -q` | PASS（**23 passed, 1 skipped**；原基线 15+1，新增 `tests/test_stage_a.py` 8 个测试） |
| 基线工具数 | `discover_builtin_tools()` | PASS（**75**，旧签名/输出兼容） |
| 夹具回归 | `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/run_stage_a_checks.sh all` | PASS（tk01 6/6、tk03 5/5、tk06 6/6，共 **17/17 CHECK PASS**） |
| 随包插件 v2 | `tests/test_stage_a.py::test_bundled_plugins_are_valid_v2` | PASS（11 个 `plugins/**/plugin.yaml` 全部通过 validator） |
| 跨仓契约字段 | team T-10 `parse_describe_tools_response`/`parse_auto_load_skills` 字段与 toolkit `describe_tools`/`resolve_auto_load_skills` 输出对齐 | 字段对齐已确认；真实 gateway+toolkit stdio 端到端联调未执行（R6-3） |

## 2. 用例回归结果（15 例）

| 用例 | 步骤 5 基线 | 回归结果 | 证据/说明 |
|---|---|---|---|
| TC-TK-TK01-01 | PASS | PASS | 工具数 75 + 既有测试兼容 |
| TC-TK-TK01-02 | FAIL | PASS | 元数据字段默认 unknown + 危险工具显式标注 |
| TC-TK-TK01-03 | FAIL | PASS | ToolCallContext/dispatch context/requires_scope fail-closed |
| TC-TK-TK01-04 | FAIL | PASS | describe_tools 稳定输出 + MCP `_meta.intellect` |
| TC-TK-TK01-05 | FAIL | PASS | 跨 profile/tenant context（ContextVar 隔离）+ toolsets override 纯函数 |
| TC-TK-TK03-01 | PARTIAL | PASS | v1/v2 归一化加载 + 随包 yaml v2 |
| TC-TK-TK03-02 | FAIL | PASS | validator 字段/版本/能力一致性/路径安全拒绝 |
| TC-TK-TK03-03 | FAIL | PASS | 树哈希确定性/排除规则/sha 不匹配拒绝 |
| TC-TK-TK03-04 | FAIL | PASS | tier 策略/external 显式启用/随包插件通过 |
| TC-TK-TK03-05 | FAIL | PASS | 校验失败返回 None + `_load` 失败回滚工具/错误脱敏 |
| TC-TK-TK06-01 | FAIL | PASS | auto_load 顺序/去重/作用域/上限/缺失空默认/截断标记 |
| TC-TK-TK06-02 | FAIL | PASS | `.lock.json` 锁写拒绝/解锁审计/locked names |
| TC-TK-TK06-03 | FAIL | PASS | create_dir 成功/穿越拒绝/符号链接拒绝 |
| TC-TK-TK06-04 | PARTIAL | PASS | frontmatter/正文/大小/index_desc_limit lint |
| TC-TK-TK06-05 | PARTIAL | PASS | external tier block/confirm、忽略自报 trust |

**汇总**：**15/15 PASS**（外加 R6-3/R6-5/R6-6 注记）。

## 3. 残余 / R6

- R6-1 无浏览器 UI；R6-2 旧行为兼容已回归；R6-3 真实双仓 stdio 端到端联调待后续；R6-4 无生产部署；R6-5 锁保护已覆盖 skill_manage，宿主 curator 归档路径需用 `locked_skill_names` 接线；R6-6 MCP `tools/call` 尚未把 `_meta.intellect` 转为 `ToolCallContext` 传给 dispatch（requires_scope 工具 stdio 下 fail-closed）。

## 4. 质量与安全评审修复回归（第二轮，2026-12-21）

- `uv run --extra dev pytest -q`：**27 passed, 1 skipped**（新增自洽 sha 正向/篡改、external scan/auto_load 阻断、ToolCallContext.from_meta、锁 content_hash 篡改与 context actor 测试）。
- 夹具 `run_stage_a_checks.sh all`：**17/17 CHECK PASS**（`stage-a-fixture-regression.log`）。
- 修复：树哈希排除 manifest 自引用；自定义插件根 tier 防提权；external tier 接入 scan/auto_load；MCP 上下文/元工具；锁 content_hash 与身份优先 context。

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
