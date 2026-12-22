# TC-TK-TK04-02 热重载/更新回滚/generation 失效与 reload 事件

| 项 | 内容 |
|---|---|
| 目的 | 验证热重载/更新回滚/generation 失效与 reload 事件 |
| 前置条件 | toolkit `6b1537b`（Stage A 基线）；Python 3.15.2 + `uv`；隔离临时目录/`INTELLECT_HOME` |
| 测试数据 | `e2e-hermes-toolkit-stage-b-20261221-*`；夹具 `run_stage_b_checks.sh` |
| 优先级 | P1 |
| 关联手册 | §3 |

| # | 操作（Python/CLI/MCP stdio，用户等价） | 预期结果（目标口径） | 证据 |
|---|---|---|---|
| 1 | 执行对应夹具/真实插件/技能/MCP 场景 | 目标能力满足且旧行为兼容 | `results/hermes-toolkit-stage-b/step5-*.log` |
| 2 | 执行边界/并发/失败/跨租户/模型参数注入负向场景 | fail-closed 拒绝或安全降级，无泄漏/无残留 | 同上 |
| 3 | 回归 `uv run --extra dev pytest -q` 与 Stage A 双仓 MCP 兼容测试 | 基线不回归 | 同上 |

> 步骤 5 结果：FAIL（plugin_host 无 reload/rollback/generation/reload 事件；见 `results/hermes-toolkit-stage-b/` 与 `spec/hermes-toolkit-stage-b-spec.md`）
> 步骤 8 回归修订：**PASS**（`test_plugin_reload_success_failure_rollback_update_and_events` 通过；重载失败保留旧 generation/无残留、update/rollback/generation 失效与 `plugin.reloaded/unloaded` 事件契约对齐；见 `results/hermes-toolkit-stage-b/regression-2026-12-21.md`）
