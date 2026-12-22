# hermes-toolkit-stage-c 步骤 5 基线执行记录（2026-12-22）

> 模块：Stage C / TK-08 技能中心供应链与隔离加固
> 基线代码：`docs/hermes-toolkit-design-2026-12-21`@`6f0f41a`（Stage A/B 已推送，version 0.8.20）；Python 3.13.2 + `.venv/bin/python`
> 执行命令：`bash tests/e2e-tests/fixtures/hermes-toolkit-stage-c/run_stage_c_checks.sh all`
> 执行时间：UTC `2026-12-21T18:10:03Z`（Asia/Shanghai 2026-12-22，重跑收紧误匹配后记录）
> 隔离：临时 `INTELLECT_HOME` 均为 `mktemp -d ${TMPDIR}/e2e-hermes-toolkit-stage-c-20261222-c0*-*`，执行后已清理；不写真实 `~/.intellect`，未修改业务源码。
> 日志：`step5-tk08-c01.log`、`step5-tk08-c02.log`、`step5-tk08-c03.log`、`step5-tk08-c04.log`（同目录）
> 说明：基线检查包含「既有能力基线」与「目标能力检查」；目标能力缺失按 FAIL 记录，不伪造通过。grep 仅作存在性辅助，缺陷根因以代码锚点与差异清单为准。

## 1. 汇总

| 用例 | 基线结果 | 检查统计（PASS/FAIL） | 关键根因（缺陷编号） | 证据 |
|---|---|---|---|---|
| TC-TK-TK08-01 | PARTIAL | 1 / 5 | Lock 仍 v1、无安装前源/hash/tier 校验、无只读 verify、无篡改检测分类、索引/网络存在原始 `httpx.get` 绕过（D-TK-TK08-01/02/04/08） | `step5-tk08-c01.log` |
| TC-TK-TK08-02 | PARTIAL | 1 / 5 | 无 staging/备份；无 rollback/恢复；无 apply update；hub 安装/更新不检查内容锁 `.lock.json`；安装直接 `rmtree(install_dir)` 覆盖（D-TK-TK08-02/03/10） | `step5-tk08-c02.log` |
| TC-TK-TK08-03 | PARTIAL | 2 / 4 | `skills_hub`/`skills_sync` 为 import 静态路径、无动态 profile resolver；无 per-profile 文件锁；`_load_intellect_index` 绕过 SSRF 防护（D-TK-TK08-05/08/09） | `step5-tk08-c03.log` |
| TC-TK-TK08-04 | PARTIAL | 1 / 5 | 安装链未接 `scan_skill` fail-closed；无 JSONL 结构化审计/脱敏；无列表 provenance/tier/verified/locked 视图；审计写失败仅 debug 吞掉（D-TK-TK08-06/07/11/12） | `step5-tk08-c04.log` |

**汇总**：4 例中 **PARTIAL 4 / FAIL 0 / PASS 0**；共 24 项检查：既有能力基线 PASS 5、目标能力检查 FAIL 19。既有 Stage A/B 技能治理/内容锁/扫描器基线可运行，但阶段 C 全部目标能力尚未落地。

## 2. 各用例检查明细

### TC-TK-TK08-01（根因证据）
- `c01_v1_lock_baseline=PASS`：`HubLockFile` 可读 v1 lock（`tools/skills_hub.py:3027-3055`）。
- `c01_lock_v2_schema=FAIL`：空 lock 默认 `version=1`，无 `url/tier/verified_at` 等 v2 字段。
- `c01_source_hash_tier_validation=FAIL`：`install_from_quarantine` 不校验期望 hash/源/tier；`external_tier_decision` 未接入。
- `c01_readonly_verify_api=FAIL`：无 `verify_skills`/`verify_synced_skills` 入口；`check_for_skill_updates` 会联网。
- `c01_tamper_detection=FAIL`：无 `lock_tampered/hash_mismatch/source_mismatch/tier_mismatch` 分类。
- `c01_verify_no_raw_network=FAIL`：无 verify 入口，且 `_load_intellect_index` 使用原始 `httpx.get(..., follow_redirects=True)`。

### TC-TK-TK08-02
- `c02_content_lock_baseline=PASS`：Stage A 内容锁 `is_skill_locked`/`verify_skill_lock` 存在。
- `c02_staging_backup_exists=FAIL`、`c02_rollback_restore_exists=FAIL`：安装/更新无统一 staging/备份/回滚。
- `c02_update_apply_exists=FAIL`：仅有 `check_for_skill_updates` 探测，无 apply update。
- `c02_locked_skill_protection=FAIL`：hub 安装/更新链不检查 `.lock.json`。
- `c02_no_direct_rmtree_overwrite=FAIL`：`install_from_quarantine` 仍直接 `shutil.rmtree(install_dir)` 覆盖旧目录。

### TC-TK-TK08-03
- `c03_dynamic_skills_dir_baseline=PASS`：`skills_tool.py:104`/`skill_usage.py:59` 已有动态 `_skills_dir`。
- `c03_dynamic_profile_paths=FAIL`、`c03_profile_resolver_exists=FAIL`：`skills_hub.py:49-56`/`skills_sync.py:39-41` 仍为 import 静态常量。
- `c03_profile_file_lock_exists=FAIL`：hub lock/manifest/audit 无 per-profile 文件锁。
- `c03_ssrf_unified_guard=FAIL`：`_load_intellect_index` 绕过 `_guarded_http_get`。
- `c03_path_escape_guard_baseline=PASS`：既有 `_resolve_lock_install_path`/quarantine 根路径校验可复用（Stage C 仍需动态化与全面覆盖）。

### TC-TK-TK08-04
- `c04_scanner_baseline=PASS`：Stage A `skills_guard.scan_skill/scan_file/should_allow_install` 存在。
- `c04_scanner_crash_fail_closed=FAIL`：`skills_hub` 安装链未调用 `scan_skill` 并做异常/非法 verdict fail-closed。
- `c04_structured_audit_jsonl=FAIL`：无 `audit.jsonl`/`append_audit_event`，当前 `append_audit_log` 为文本行。
- `c04_audit_redaction_exists=FAIL`：无审计脱敏实现（原 grep 的 `sanitized` 为 URL slug 代码，已收紧检查避免误 PASS）。
- `c04_list_provenance_status=FAIL`：无统一列表 provenance/tier/verified/locked 输出（原 grep 命中 `_list_skills_in_repo`，已收紧检查）。
- `c04_audit_failure_behavior=FAIL`：`append_audit_log` 写失败仅 `logger.debug` 吞掉。

## 3. 缺陷与基线对应

| 缺陷 | 级别 | 基线证据 | 状态 |
|---|---|---|---|
| D-TK-TK08-01 | P1 | c01_lock_v2_schema=FAIL | 未修复 |
| D-TK-TK08-02 | P1 | c01_source_hash_tier_validation/c02_update_apply_exists=FAIL | 未修复 |
| D-TK-TK08-03 | P1 | c02_staging_backup/rollback/locked/no_direct_rmtree=FAIL | 未修复 |
| D-TK-TK08-04 | P1 | c01_readonly_verify_api/c01_verify_no_raw_network=FAIL | 未修复 |
| D-TK-TK08-05 | P1 | c03_dynamic_profile_paths/profile_resolver=FAIL | 未修复 |
| D-TK-TK08-06 | P1 | c04_structured_audit_jsonl/audit_failure_behavior=FAIL | 未修复 |
| D-TK-TK08-07 | P1 | c04_list_provenance_status=FAIL | 未修复 |
| D-TK-TK08-08 | P1 | c03_ssrf_unified_guard/c01_verify_no_raw_network=FAIL | 未修复 |
| D-TK-TK08-09 | P2 | c03_profile_file_lock_exists=FAIL | 未修复 |
| D-TK-TK08-10 | P2 | c02_rollback/backup/c01_lock_v2=FAIL | 未修复 |
| D-TK-TK08-11 | P2 | 现有行为已补录手册 §8；回归项待验证 | 手册已补录 |
| D-TK-TK08-12 | P2 | 无 `tests/test_skills_supply_chain.py`、无行为级 Stage C 测试 | 步骤 4 已建用例/夹具，业务测试待步骤 6 |

## 4. 基线执行结论与 R6

- 结论：阶段 C 修复前基线完成，4 例均为 PARTIAL（既有基础 PASS、目标能力 FAIL 19 项），缺陷清单 12 项均有可复核证据；未伪造通过。
- 夹具误报修正：初跑 `c01_source_hash_tier_validation`、`c04_audit_redaction_exists`、`c04_list_provenance_status` 因宽泛 grep 命中既有函数/URL slug 代码出现假 PASS，已收紧检查后重跑并保留最新日志（原初跑结果不采纳）。
- R6-C-01：无浏览器 UI/无 `intellect_cli`，用户等价面为库 API + 临时 profile；verify 对外入口形态待 Spec 决策。
- R6-C-02：无真实第三方技能中心网络/生产部署；下载/SSRF 仅本地可复现检查。
- R6-C-03：未修改 `intellect-team`。
- R6-C-04：跨平台文件锁验证范围待 Spec 明确（当前 macOS）。
- R6-C-05：hash 由 `sha256:<16hex>` 截断向完整 sha256/v2 升级的兼容与迁移策略待 Spec 决策。
- 下一步：编写 Stage C Spec（缺陷清单、修复方案、验收与报告/归档路径），停在 Spec 批准门；批准后按步骤 6–9 修复与回归。
