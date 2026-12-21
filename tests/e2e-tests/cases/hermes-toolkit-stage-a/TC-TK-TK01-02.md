# TC-TK-TK01-02 ToolEntry 元数据字段、默认 unknown 与危险工具显式标注

| 项 | 内容 |
|---|---|
| 目的 | 验证ToolEntry 元数据字段、默认 unknown 与危险工具显式标注 |
| 前置条件 | toolkit `44de669` / version `0.8.20`；Python 3.15.2 + `uv`；隔离 `INTELLECT_HOME`/profile |
| 测试数据 | `e2e-hermes-toolkit-stage-a-20261221-*`；夹具 `run_stage_a_checks.sh` |
| 优先级 | P0 |
| 关联手册 | §2.1/2.2 |

| # | 操作（Python/CLI 用户等价） | 预期结果（目标口径） | 证据 |
|---|---|---|---|
| 1 | 运行对应夹具检查与真实 registry/MCP/临时 profile 操作 | 目标能力满足且与旧行为兼容 | `results/hermes-toolkit-stage-a/step5-*.log` |
| 2 | 运行负向/边界场景（缺失、非法、越权、跨作用域） | fail-closed 拒绝或安全降级，无泄漏/无残留 | 同上 |
| 3 | 运行 `uv run --extra dev pytest -q -m "not e2e"` | 既有 15 passed/1 skipped 基线不回归 | 同上 |

> 步骤 5 结果：FAIL（metadata_fields_in_registry=FAIL、dangerous_tools_explicit_metadata=FAIL）（见 `results/hermes-toolkit-stage-a/` 与 `spec/hermes-toolkit-stage-a-spec.md`）

> 回归修订日期：2026-12-21（Stage A 修复后：PASS（元数据默认 unknown + 危险工具显式标注）；见 results/hermes-toolkit-stage-a/regression-2026-12-21.md）
