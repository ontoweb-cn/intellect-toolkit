# hermes-toolkit-stage-a 执行记录（步骤 5，2026-12-21）

> 状态：**步骤 1–5 完成，停在 Stage A Spec 批准门**（未修改业务源码）
> 环境：`/Users/simon/project/intellect-toolkit`，分支 `docs/hermes-toolkit-design-2026-12-21`，基线 `44de669`；Python 3.15.2 + `uv`；临时 profile/隔离数据 `e2e-hermes-toolkit-stage-a-20261221-*`
> 执行入口：`bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/run_stage_a_checks.sh all`

## 1. 环境与基线

- 既有单测：`uv run --extra dev pytest -q -m "not e2e"` → **15 passed, 1 skipped**。
- 工具基线：`discover_builtin_tools()` 后 `registry._tools` = **75**；无 `describe_tools`；`ToolEntry` 无元数据字段；`PluginManifest` 仅 v1 字段且无 validator；无 `resolve_auto_load_skills`/`.lock.json`/`create_dir`；`skills_guard`/`skill_provenance`/`_validate_frontmatter` 基础存在。

## 2. 用例执行结果（修复前基线）

汇总：**15 例中 FAIL 11 / PARTIAL 3 / PASS 1**。
- PASS：TC-TK-TK01-01（旧工具数 75 + 旧 tests 兼容基线）。
- PARTIAL：TC-TK-TK03-01（v1 解析存在，v2/validator 缺失）、TC-TK-TK06-04（`_validate_frontmatter` 存在，正文 lint/desc limit 缺失）、TC-TK-TK06-05（skills_guard trust 基础存在，external tier 缺失）。
- FAIL：TK01-02..05、TK03-02..05、TK06-01..03。
- 详细结果见 [outline §4](../outline/hermes-toolkit-stage-a.md)、日志 `step5-tk01.log`、`step5-tk03.log`、`step5-tk06.log`。

## 3. 缺陷编号

- TK-01：**D-TK-TK01-01..05**
- TK-03：**D-TK-TK03-01..05**
- TK-06：**D-TK-TK06-01..05**

详细差距与修复方案见 [Stage A Spec](../spec/hermes-toolkit-stage-a-spec.md)；调研见 [research](../outline/hermes-toolkit-stage-a-research.md)。
