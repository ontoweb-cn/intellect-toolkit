# hermes-toolkit-stage-a 夹具

> 关联用例：`tests/e2e-tests/cases/hermes-toolkit-stage-a/TC-TK-*.md`

| 文件 | 用途 |
|---|---|
| `run_stage_a_checks.sh` | 基线/回归入口：`bash run_stage_a_checks.sh tk01\|tk03\|tk06\|all`；输出 `results/hermes-toolkit-stage-a/step5-tk*.log` |

## 隔离与环境

- 数据/临时 profile 使用 `e2e-hermes-toolkit-stage-a-20261221-*`；不写真实 `~/.intellect`。
- 运行依赖：Python 3.15.2 + `uv`；既有单测 `uv run --extra dev pytest -q -m "not e2e"`。
- R6：无浏览器 UI；真实双仓联调（team T-10 消费 toolkit 输出）待阶段 A 实现完成后执行（R6-3）。
- 步骤 5 基线：能力未实现项预期 FAIL/PARTIAL；阶段 6 修复后复用本脚本回归。
