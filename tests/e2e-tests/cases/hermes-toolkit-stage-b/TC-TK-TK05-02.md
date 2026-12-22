# TC-TK-TK05-02 子进程能力门面与越权方法拒绝

| 项 | 内容 |
|---|---|
| 目的 | 验证子进程能力门面与越权方法拒绝 |
| 前置条件 | toolkit `6b1537b`（Stage A 基线）；Python 3.15.2 + `uv`；隔离临时目录/`INTELLECT_HOME` |
| 测试数据 | `e2e-hermes-toolkit-stage-b-20261221-*`；夹具 `run_stage_b_checks.sh` |
| 优先级 | P1 |
| 关联手册 | §4 |

| # | 操作（Python/CLI/MCP stdio，用户等价） | 预期结果（目标口径） | 证据 |
|---|---|---|---|
| 1 | 执行对应夹具/真实插件/技能/MCP 场景 | 目标能力满足且旧行为兼容 | `results/hermes-toolkit-stage-b/step5-*.log` |
| 2 | 执行边界/并发/失败/跨租户/模型参数注入负向场景 | fail-closed 拒绝或安全降级，无泄漏/无残留 | 同上 |
| 3 | 回归 `uv run --extra dev pytest -q` 与 Stage A 双仓 MCP 兼容测试 | 基线不回归 | 同上 |

> 步骤 5 结果：FAIL（无子进程能力门面/RPC 方法白名单；见 `results/hermes-toolkit-stage-b/` 与 `spec/hermes-toolkit-stage-b-spec.md`）
> 步骤 8 回归修订：**PASS**（`test_subprocess_plugin_initialize_call_cancel_timeout_crash_and_whitelist` 通过；`allowed_methods` 越权发送拒绝、`method_whitelist` 反向 RPC `host.evil` 返回 -32601；见 `results/hermes-toolkit-stage-b/regression-2026-12-21.md`）
