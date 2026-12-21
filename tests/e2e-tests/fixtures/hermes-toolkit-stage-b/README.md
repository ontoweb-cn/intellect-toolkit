# hermes-toolkit-stage-b 夹具

> 关联用例：`tests/e2e-tests/cases/hermes-toolkit-stage-b/TC-TK-*.md`

| 文件 | 用途 |
|---|---|
| `run_stage_b_checks.sh` | 基线/回归入口：`bash run_stage_b_checks.sh tk02\|tk04\|tk05\|tk07\|all`；输出 `results/hermes-toolkit-stage-b/step5-*.log` |

## 隔离与环境

- 临时目录/插件/技能/profile 使用 `e2e-hermes-toolkit-stage-b-20261221-*`；不写真实 `~/.intellect`。
- 基线：Stage A `6b1537b`，version 0.8.20；`uv run --extra dev pytest -q` 30 passed/1 skipped；发布冒烟 7/7；双仓 MCP 联调 6/6 + Rust 1 passed。
- R6：无浏览器（真实 Python/MCP stdio 子进程等价面）；真实双仓/模型端到端按需补充；阶段 6 修复后复用本脚本回归。
