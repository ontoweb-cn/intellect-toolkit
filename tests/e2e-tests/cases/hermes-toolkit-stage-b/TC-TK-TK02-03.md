# TC-TK-TK02-03 budget_exceeded 提前拒绝、非法配置/跨租户隔离、无敏感 metadata

| 项 | 内容 |
|---|---|
| 目的 | 验证budget_exceeded 提前拒绝、非法配置/跨租户隔离、无敏感 metadata |
| 前置条件 | toolkit `6b1537b`（Stage A 基线）；Python 3.15.2 + `uv`；隔离临时目录/`INTELLECT_HOME` |
| 测试数据 | `e2e-hermes-toolkit-stage-b-20261221-*`；夹具 `run_stage_b_checks.sh` |
| 优先级 | P1 |
| 关联手册 | §2 |

| # | 操作（Python/CLI/MCP stdio，用户等价） | 预期结果（目标口径） | 证据 |
|---|---|---|---|
| 1 | 执行对应夹具/真实插件/技能/MCP 场景 | 目标能力满足且旧行为兼容 | `results/hermes-toolkit-stage-b/step5-*.log` |
| 2 | 执行边界/并发/失败/跨租户/模型参数注入负向场景 | fail-closed 拒绝或安全降级，无泄漏/无残留 | 同上 |
| 3 | 回归 `uv run --extra dev pytest -q` 与 Stage A 双仓 MCP 兼容测试 | 基线不回归 | 同上 |

> 步骤 5 结果：FAIL（无 budget_exceeded/跨租户预算/预算令牌实现；见 `results/hermes-toolkit-stage-b/` 与 `spec/hermes-toolkit-stage-b-spec.md`）
> 步骤 8 回归修订：**PASS**（`test_budget_ledger_session_unknown_cost_and_early_rejection`、`test_budget_ledger_chat_mcp_cap_and_tenant_isolation`、`test_result_storage_budget_exceeded_helper` 通过；超限提前拒绝 `budget_exceeded`、跨租户拒绝、无敏感 metadata；见 `results/hermes-toolkit-stage-b/regression-2026-12-21.md`）
