# hermes-toolkit-stage-b 执行记录（步骤 5，2026-12-21）

> 状态：**步骤 1–5 完成，停在 Stage B Spec 批准门**（未修改业务源码）
> 环境：toolkit 分支 `docs/hermes-toolkit-design-2026-12-21`@`6b1537b`，version `0.8.20`；Python 3.15.2 + `uv`（项目 Python 3.13）；pytest 基线 30 passed/1 skipped；发布冒烟 7/7
> 执行：`bash tests/e2e-tests/fixtures/hermes-toolkit-stage-b/run_stage_b_checks.sh all`

## 结果汇总

| 组 | 用例数 | 结果 | 证据 |
|---|---|---|---|
| TK-02 结果治理/成本预算 | 3 | FAIL 2 / PARTIAL 1 | `step5-tk02.log` |
| TK-04 插件生命周期 | 3 | FAIL 2 / PARTIAL 1 | `step5-tk04.log` |
| TK-05 PluginContext/能力守卫 | 2 | FAIL 1 / PARTIAL 1 | `step5-tk05.log` |
| TK-07 MCP 协议加固 | 4 | FAIL 2 / PARTIAL 2 | `step5-tk07.log` |
| 合计 | 12 | **FAIL 7 / PARTIAL 5 / PASS 0** | 日志见同目录 |

## 基线证据

- 既有能力 PASS：`budget_config.BudgetConfig`/`mcp_` 阈值、`tool_result_storage` 持久化/turn 预算、Stage A `plugin_validate.py`/`plugin_host.py`、`PluginContext`/`HostCapabilityUnavailable`、MCP `MCP_PROTOCOL_VERSION`/`ToolCallContext`。
- 缺口：无 session/chat/MCP 成本预算与 `budget_exceeded`/预算令牌；无子进程插件宿主/生命周期 reload/rollback/generation/reload 事件/插件配置；无 PluginContext 扩展/子进程能力白名单；无 server fail-closed/进度/取消；无 MCP 客户端 SDK 版本锁定与配置/OAuth/manifest/成本/issuer/reload diff 治理。
- 缺陷编号：`D-TK-TK02-01..03`、`D-TK-TK04-01..03`、`D-TK-TK05-01..02`、`D-TK-TK07-01..04`（12 项）；详见 [spec](../spec/hermes-toolkit-stage-b-spec.md) 与 [outline](../outline/hermes-toolkit-stage-b.md)。
