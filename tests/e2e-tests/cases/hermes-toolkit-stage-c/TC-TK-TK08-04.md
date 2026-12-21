# TC-TK-TK08-04 扫描器崩溃 fail-closed、结构化审计无敏感内容、列表 provenance/tier/锁定状态正确

| 项 | 内容 |
|---|---|
| 目的 | 验证扫描器异常/非法结果 fail-closed、安装/更新/回滚/拒绝等结构化 JSONL 审计无敏感内容且并发安全、列表输出 source/url/tier/verified/provenance/locked 状态正确 |
| 前置条件 | toolkit `6f0f41a`；Python 3.13.2 + `.venv`；临时 profile/`INTELLECT_HOME`；可 monkeypatch 扫描器 / 模拟审计写失败 |
| 测试数据 | `e2e-hermes-toolkit-stage-c-20261222-c04-*`；夹具 `run_stage_c_checks.sh c04`；含 fake secret（`sk-e2e-secret`/`Authorization: Bearer e2e`）的审计脱敏 fixture |
| 优先级 | P1 |
| 关联手册 | §1、§5、§6、§7 |
| 关联缺陷 | D-TK-TK08-06/07/11/12 |

| # | 操作（库 API / 工具等价入口，临时 profile） | 预期结果（目标口径） | 证据 |
|---|---|---|---|
| 1 | 正常扫描通过安装；随后 monkeypatch 扫描器抛异常/返回非法 verdict/None/不完整 ScanResult 后再安装/更新 | 扫描异常与非法 verdict 均 fail-closed：拒绝安装/更新，不移动旧版本、不写 lock/provenance；记录 DENY 审计；工具/技能列表无变化 | `results/hermes-toolkit-stage-c/step5-tk08-c04.log` |
| 2 | 触发 install/update/rollback/uninstall/verify/deny 事件，检查 JSONL 字段与内容 | 每次事件追加合法 JSONL：`timestamp/action/skill/source/url/tier/result/reason/from_hash/to_hash/actor` 等；无 token/密钥/Authorization/正文；并发追加不丢行/不损坏；审计写失败显式告警或 fail-closed | 同上 |
| 3 | 列表/报告查看：v1/v2 混合 lock、hub/bundled/外部/锁定/未锁定技能，含 `.provenance.json` 与 `.lock.json` | 输出 source/url/tier/trust/scan_verdict/hash/verified_at/installed_at/install_path/locked/verify 状态；v1 缺字段可读；损坏 lock/provenance 标 `invalid` 不误判可信；无敏感正文 | 同上 |
| 4 | 验证外报 trust/frontmatter 与 `.provenance.json` 不一致、external 未显式启用 | 以可信 provenance/tier 策略为准 fail-closed/拒绝；不因自报值提升信任 | 同上 |
| 5 | 破坏/删除审计父目录/锁文件权限并执行敏感操作 | 明确错误/显式告警并保留可诊断结果；不静默吞掉产生无审计安装/回滚 | 同上 |
| 6 | 回归 `pytest -q` + Stage A/B 夹具 + `release_smoke.sh` | 既有测试与发布冒烟全部通过，无 `uv.lock` 残留 | `results/hermes-toolkit-stage-c/step5-tk08-c04.log` |

> 步骤 5 结果：PARTIAL（既有扫描器基线 PASS；扫描器崩溃 fail-closed/JSONL 结构化审计/审计脱敏/列表 provenance 状态/审计失败处理 5 项目标检查 FAIL；见 `results/hermes-toolkit-stage-c/step5-tk08-c04.log` 与 `execution-2026-12-22.md`）
> 步骤 8 回归修订：**PASS**（`test_install_validation_hash_source_tier_and_scan_fail_closed`、`test_structured_audit_redacts_secrets_and_is_concurrent_safe`、`test_audit_failure_rolls_back_install`、`test_list_status_provenance_locked_and_skill_manage_actions` 通过；夹具 `step5-tk08-c04.log` 6/6 PASS；见 `results/hermes-toolkit-stage-c/regression-2026-12-22.md`）
