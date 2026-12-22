# hermes-toolkit-stage-c 夹具

> 关联用例：`tests/e2e-tests/cases/hermes-toolkit-stage-c/TC-TK-TK08-01..04.md`
> 关联大纲：[hermes-toolkit-stage-c.md](../../outline/hermes-toolkit-stage-c.md)

| 文件 | 用途 |
|---|---|
| `run_stage_c_checks.sh` | 基线/回归入口：`bash run_stage_c_checks.sh c01\|c02\|c03\|c04\|all`；输出/追加 `results/hermes-toolkit-stage-c/step5-tk08-c0*.log` |

## 隔离与环境（R3/R5）

- 临时 `INTELLECT_HOME`/profile 使用 `e2e-hermes-toolkit-stage-c-20261222-*`，位于系统临时目录；不写真实 `~/.intellect`。
- 前置基线：Stage A `6b1537b` + Stage B `6f0f41a`，version 0.8.20；`.venv/bin/python` 3.13.2；全量 pytest 53 passed/1 skipped；Stage A 17/17、Stage B 20/20、`release_smoke.sh` 10/10。
- R6：无浏览器 UI（用户等价面=真实 Python 库 API/工具调用 + 临时 profile + 本地 HTTP/真实 MCP stdio）；无真实第三方技能中心/生产部署；无 `intellect_cli`，verify 入口形式待 Spec 决策（R6-C-01）；不修改 `intellect-team`。
- 步骤 5 基线执行时预期缺失/部分能力输出 `FAIL`/`PARTIAL` 并保留日志，不伪造通过；步骤 6 修复后重跑同一脚本并补充 `tests/test_skills_supply_chain.py` 行为断言。

## 基线命令

```bash
cd /Users/simon/project/intellect-toolkit
bash tests/e2e-tests/fixtures/hermes-toolkit-stage-c/run_stage_c_checks.sh all
```
