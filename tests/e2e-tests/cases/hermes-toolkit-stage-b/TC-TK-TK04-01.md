# TC-TK-TK04-01 插件预检/配置校验/无部分注册

| 项 | 内容 |
|---|---|
| 目的 | 验证插件预检/配置校验/无部分注册 |
| 前置条件 | toolkit `6b1537b`（Stage A 基线）；Python 3.15.2 + `uv`；隔离临时目录/`INTELLECT_HOME` |
| 测试数据 | `e2e-hermes-toolkit-stage-b-20261221-*`；夹具 `run_stage_b_checks.sh` |
| 优先级 | P1 |
| 关联手册 | §3 |

| # | 操作（Python/CLI/MCP stdio，用户等价） | 预期结果（目标口径） | 证据 |
|---|---|---|---|
| 1 | 执行对应夹具/真实插件/技能/MCP 场景 | 目标能力满足且旧行为兼容 | `results/hermes-toolkit-stage-b/step5-*.log` |
| 2 | 执行边界/并发/失败/跨租户/模型参数注入负向场景 | fail-closed 拒绝或安全降级，无泄漏/无残留 | 同上 |
| 3 | 回归 `uv run --extra dev pytest -q` 与 Stage A 双仓 MCP 兼容测试 | 基线不回归 | 同上 |

> 步骤 5 结果：PARTIAL（Stage A validator 基线 PASS；配置生命周期/preflight 缺失；见 `results/hermes-toolkit-stage-b/` 与 `spec/hermes-toolkit-stage-b-spec.md`）
> 步骤 8 回归修订：**PASS**（`test_plugin_preflight_valid_invalid_config_and_no_partial_registration`、`test_plugin_config_validation_and_save_no_secret_echo` 通过；预检/配置校验/无部分注册/错误脱敏；见 `results/hermes-toolkit-stage-b/regression-2026-12-21.md`）
