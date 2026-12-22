# hermes-toolkit-stage-c 测试大纲与执行计划（TK-08 技能中心供应链与隔离加固）

> **日期**：2026-12-22 ｜ 模块：hermes-toolkit-stage-c ｜ 关联：[调研](./hermes-toolkit-stage-c-research.md) ｜ [手册](../../docs/hermes-toolkit-stage-c-manual.md)
> 当前进度：**步骤 1–9 已完成**（Spec 已批准并实施修复、回归、报告/归档与记忆更新；见 [spec](../spec/hermes-toolkit-stage-c-spec.md)、[回归](../results/hermes-toolkit-stage-c/regression-2026-12-22.md)、[报告](../reports/REPORT-hermes-toolkit-stage-c-2026-12-22.md)）。
> 用例/夹具/证据/报告路径（按阶段约定）：`tests/e2e-tests/cases/hermes-toolkit-stage-c/`、`tests/e2e-tests/fixtures/hermes-toolkit-stage-c/`、`tests/e2e-tests/results/hermes-toolkit-stage-c/`、`tests/e2e-tests/reports/REPORT-hermes-toolkit-stage-c-<date>.md`

## 0. 组头（硬约束）

| 项 | 声明 |
|---|---|
| 模块/编号 | Stage C / TK-08 技能中心供应链与隔离加固；用例 `TC-TK-TK08-01..04` |
| 证据目录 | `tests/e2e-tests/results/hermes-toolkit-stage-c/`（夹具/ pytest/临时 profile 日志；无浏览器，R6-C-01） |
| 前置依赖 | toolkit `6f0f41a`（Stage A/B 已交付，version 0.8.20）；Python 3.13.2 + `.venv`；全量 pytest 53 passed/1 skipped；Stage A 17/17、Stage B 20/20、release_smoke 10/10 |
| 隔离（R3/R5） | 临时 `INTELLECT_HOME`/profile 一律 `e2e-hermes-toolkit-stage-c-20261222-*`；不写真实 `~/.intellect`；用例结束清理临时目录 |
| 原生弹窗 | N/A（无浏览器 UI；用户等价面=真实技能库 API/工具调用、临时 profile、真实 MCP stdio/本地 HTTP fixture） |
| R6 | 步骤 5 为修复前基线：缺失/部分能力 FAIL/PARTIAL 并编号，不伪造通过；无真实第三方技能中心网络/生产部署（R6-C-02）；无 `intellect_cli`，verify 等价入口以 Spec 决策为准（R6-C-01）；跨平台文件锁验证记 R6-C-04；hash 格式取舍记 R6-C-05 |
| 破坏性操作 | 仅作用于临时 profile；不修改仓库业务代码/真实用户目录；安装/更新/回滚/删除均在隔离目录进行 |

## 1. 五轴矩阵

| 用例组 | 正常 | 边界/并发 | 错误 | 跨模块联动 | 安全负向（直达入口） |
|---|---|---|---|---|---|
| TC-TK-TK08-01 Lock v2/哈希/源校验/只读 verify | 合法 bundle 安装、v1 lock 兼容读取、v2 记录完整、verify 一致 | 重复安装幂等、v1↔v2 边界字段、冷启动/离线 verify、空技能/缺字段 lock | hash 不符、source/tier 不符、lock 损坏/篡改、manifest 漂移、provenance 不符 | `skills_hub` + `skills_guard` + `skills_sync` + `skill_usage` 锁定状态 + `skills_tool` auto_load 侧车 | 篡改 lock/hash/源/自报 frontmatter trust、符号链接 bundle、只读 verify 不得联网/写盘 |
| TC-TK-TK08-02 更新/备份回滚/锁定保护 | 正常 update 到新版本并记录审计；显式回滚恢复 | 同版本更新、跨分类路径、多版本备份清理、staging 残留恢复 | 扫描失败/hash 不符/lock 写失败/磁盘/权限模拟 → 完整回滚 | `skills_hub` + `skills_guard`（重扫）+ `skill_manager_tool` 内容锁 + audit | 锁定技能更新被拒、旧版本字节不变、无半成品/越界写 |
| TC-TK-TK08-03 多 profile 并发与路径/SSRF 隔离 | 同进程切换 profile 后动态读写对应目录；不同 profile 独立 sync | 并发 sync/install/verify、并发审计追加、锁超时/恢复、manifest 并发写 | 跨 profile/绝对路径/`..`/symlink/junction/隔离区逃逸；SSRF 内网/重定向 | `skills_hub`/`skills_sync`/`skill_usage`/`skills_tool` 动态路径；`_guarded_http_get`/网站策略 | 跨 profile 读写拒绝、目录外删除/写拒绝、内网/metadata URL 阻断、原始 `httpx.get` 不得绕过 |
| TC-TK-TK08-04 扫描 fail-closed/结构化审计/列表状态 | 正常扫描通过、install/update/rollback/uninstall/verify/deny 写 JSONL、列表显示 provenance/tier/verified/locked | v1/v2 混合列表、损坏条目局部呈现、审计并发追加、空审计、锁定/未锁定对比 | 扫描器抛异常/返回非法 verdict/崩溃 → 拒绝安装；审计写失败显式告警/fail-closed | `skills_guard` + `skills_hub` + `skill_usage.agent_created_report` + `skills_tool.skills_list` + `skill_manager_tool` `.lock.json` | 审计无 token/密钥/正文；列表不泄漏敏感；损坏 lock 不误判可信；自报 external tier fail-closed |

## 2. 用例清单

| 编号 | 文件 | 目标 | 覆盖缺陷 |
|---|---|---|---|
| TC-TK-TK08-01 | [case](../cases/hermes-toolkit-stage-c/TC-TK-TK08-01.md) | Lock v2/v1 兼容、安装前源/hash/tier 校验阻断、只读 verify 不联网不写盘 | D-TK-TK08-01/02/04/08/11 |
| TC-TK-TK08-02 | [case](../cases/hermes-toolkit-stage-c/TC-TK-TK08-02.md) | 更新失败完整备份回滚/恢复、staging 清理、锁定技能保护、更新审计 | D-TK-TK08-02/03/10 |
| TC-TK-TK08-03 | [case](../cases/hermes-toolkit-stage-c/TC-TK-TK08-03.md) | 多 profile 动态隔离/并发同步互不影响、越权路径拒绝、SSRF 入口统一防护 | D-TK-TK08-05/08/09 |
| TC-TK-TK08-04 | [case](../cases/hermes-toolkit-stage-c/TC-TK-TK08-04.md) | 扫描器崩溃 fail-closed、结构化审计无敏感内容、列表 provenance/tier/locked 状态 | D-TK-TK08-06/07/11/12 |

> 全量回归口径：4 例 + 现有 `pytest`、Stage A/B 夹具与 Stage A `release_smoke.sh`；每例通过证据为真实临时 profile 上的库 API/工具行为断言与脚本日志，grep 仅作存在性辅助。

## 3. 步骤 3：手册↔代码双向检视差异清单与缺陷清单

### 3.1 手册→代码（手册每条口径找实现依据）

| 缺陷编号 | 级别 | 手册口径 | 代码现状与证据 | 结论 |
|---|---|---|---|---|
| D-TK-TK08-01 | P1 | §2 Lock v2 字段（`source/url/tier/sha256/content_hash/files/installed_at/verified_at`）与 v1 兼容 | `tools/skills_hub.py:3027-3092` `HubLockFile` 固定 `version:1`，仅 `source/identifier/trust_level/scan_verdict/content_hash/install_path/files/metadata/installed_at/updated_at`；无 `url`、显式 `tier`、`verified_at`，`files` 仅为文件名列表；`load()` 对损坏 JSON 静默回退空 lock；`save()` 直接 `write_text` 非原子；`content_hash`（`tools/skills_guard.py:748`）为截断 `sha256:<16hex>` | **部分满足/缺失**（需 Lock v2 + 兼容迁移 + 失败不误判可信） |
| D-TK-TK08-02 | P1 | §2 安装/更新前源与 hash/tier 校验、外部 tier fail-closed | `install_from_quarantine`（`tools/skills_hub.py:3202-3302`）不校验期望 hash/来源/tier 与 bundle 一致性，直接使用调用方传入 `scan_result`；`bundle_content_hash`/`check_for_skill_updates`（`3359-3412`）仅探测，无 apply update 入口；source 不匹配时 `3335-3385` 回退遍历所有 sources；Stage A `external_tier_decision`（`tools/skills_guard.py:993-1017`）未接入安装/更新主链 | **缺失**（需 staging 前强制校验 + 更新入口 + tier 策略接入） |
| D-TK-TK08-03 | P1 | §2 staging/备份/失败回滚、锁定技能保护 | `install_from_quarantine` 在 `3202-3227` 先 `if install_dir.exists(): shutil.rmtree(install_dir)` 再 `shutil.move`；provenance 写失败有清理（`3258-3270`），但 lock 写入（`3272-3286`）失败/移动后异常不恢复旧目录；不检查内容锁 `.lock.json`，直接覆盖可能破坏锁定技能；无 staging 目录/备份/回滚审计 | **缺失**（需备份+原子切换+回滚+锁定保护） |
| D-TK-TK08-04 | P1 | §3 `sync` 与只读 `verify`（不联网、不写盘、结构化差异） | `tools/skills_sync.py:419-566` `sync_skills` 只有写同步；无 `verify` 函数/入口；`tools/skills_hub.py:3359` `check_for_skill_updates` 会发起网络拉取而非只读本地校验；`tools/skill_manager_tool.py:884-939` 无 hub/sync/verify action；本仓无 `intellect_cli/` | **缺失**（需只读 verify API/工具入口，Spec 明确等价入口） |
| D-TK-TK08-05 | P1 | §4 profile 动态解析与隔离；跨 profile 拒绝 | `tools/skills_hub.py:49-56` 在 import 时固化 `INTELLECT_HOME/SKILLS_DIR/HUB_DIR/LOCK_FILE/QUARANTINE_DIR/AUDIT_LOG`；`tools/skills_sync.py:39-41` 固化 `INTELLECT_HOME/SKILLS_DIR/MANIFEST_FILE`；而 `tools/skills_tool.py:104-117`、`tools/skill_usage.py:59-60` 支持动态 profile/override，路径解析不一致；`_resolve_lock_install_path`（`skills_hub.py:164`）基于静态 `SKILLS_DIR` | **部分满足/高风险**（需统一动态路径解析与跨 profile 测试） |
| D-TK-TK08-06 | P1 | §5 结构化 JSONL 审计、无敏感内容、并发安全、失败不静默 | `tools/skills_hub.py:3144-3157` `append_audit_log` 为空格分隔文本，仅 `INSTALL` 等少量调用；无 `UPDATE/ROLLBACK/VERIFY/DENY` 结构化事件；无文件锁/轮转；`except OSError` 仅 `logger.debug` 吞掉；无 actor/backup/from_hash/to_hash 字段 | **缺失**（需 JSONL schema + 锁/原子追加 + 拒绝/回滚事件 + 脱敏） |
| D-TK-TK08-07 | P1 | §5 列表输出 provenance/tier/锁定/verified 状态 | `HubLockFile.list_installed`（`skills_hub.py:3087-3091`）仅原样返回 lock 条目；`tools/skill_usage.py` 的 `agent_created_report` 仅覆盖 usage/locked（Stage A）；无统一列表 API 输出 `tier/url/verified/locked/provenance`，v1 缺字段无规范化视图；`tools/skills_tool.py:677` `skills_list` 未接入 hub lock/provenance/verified | **缺失**（需统一只读列表/报告输出） |
| D-TK-TK08-08 | P1 | §4 下载/索引网络入口统一 SSRF/网站策略防护 | `_guarded_http_get`（`skills_hub.py:192-232`）已实现 `is_safe_url` + `check_website_access` + `safe_httpx_client` 实际 peer 校验与手动重定向；但 `_load_intellect_index`（`3424-3460`）直接 `httpx.get(intellect_INDEX_URL, timeout=15, follow_redirects=True)`，绕过安全客户端/网站策略；`intellect_INDEX_CACHE_FILE` 亦基于静态 `INDEX_CACHE_DIR` | **部分满足/绕过**（需统一走 guarded client 并纳入隔离） |
| D-TK-TK08-09 | P2 | §2/§3/§4 并发同步、原子写、锁文件不丢更新 | `HubLockFile.save`（`skills_hub.py:3041-3043`）非原子写、无锁；`skills_sync._write_manifest` 仅临时文件原子 replace、无 per-profile 文件锁；`append_audit_log` 直接 `open("a")` 无锁；`install_from_quarantine` 与 `sync_skills` 可并发覆盖同一目录/lock；Stage A `skill_usage` 的 `.usage.json.lock` 未复用到 hub/sync | **缺失**（需 per-profile 文件锁/原子写/并发用例） |
| D-TK-TK08-10 | P2 | §2 更新失败恢复与 v1 兼容迁移、崩溃残留清理 | `sync_skills` 仅有 `dest.with_suffix(".bak")` 的简单备份/恢复（`skills_sync.py:505-530`），安装链路无统一备份；`_backfill_optional_provenance`（`326-416`）直接写固定 v1 字段 raw JSON（绕过 `HubLockFile` 规范化）；`_write_manifest` 迁移 v1 已有但无 verify/崩溃恢复检查；`uninstall_skill`（`3305-3332`）删除前路径校验存在但无备份/审计结构化 | **部分满足**（需 v2 规范化、备份/回滚与残留检测） |
| D-TK-TK08-11 | P2 | §1/§3 入口与行为补充：quarantine 扫描、内容锁、sync 用户修改保护、索引缓存/taps | 现有代码有：`quarantine_bundle` 路径校验（`3177-3200`）、`install_from_quarantine` 拒绝 symlink（`3236-3250`）、`skills_sync` 对用户修改跳过/删除不重建（`493-533`）、`restore_official_optional_skill` 备份到 `.restore-backups`（`255-323`）、`_load_intellect_index` 6h 缓存与 stale fallback（`3424-3460`）、`TapsManager` 自定义源（`3100-3140`）；手册初稿未逐项列出现有行为/状态码 | **手册已补录**（见手册 §8；无需修复代码，但需在用例中覆盖回归） |
| D-TK-TK08-12 | P2 | §7 测试/回归资产与用户等价入口 | 无 `tests/test_skills_supply_chain.py`；无 Stage C 用例/夹具/outline 执行/基线日志；`skill_manager_tool.py` 无 hub install/update/sync/verify action；本仓无 CLI，`verify` 对外形态未定 | **缺失**（步骤 4/5 建立资产；入口形式提交 Spec 批准门决策） |

### 3.2 代码→手册（代码现有行为/错误路径补充，已回填手册 §8）

| 现有代码行为/路径 | 证据 | 手册处理 |
|---|---|---|
| 技能中心目录、quarantine、audit、taps 文件路径 | `tools/skills_hub.py:49-56`、`3099-3140` | §8 补录路径与 taps 自定义源行为 |
| v1 lock 字段与损坏回退空表 | `tools/skills_hub.py:3027-3055` | §8 明确“现有 v1 现状”与 v2 目标差异 |
| 隔离区路径/符号链接检查、安装前扫描结果使用 | `tools/skills_hub.py:3177-3250` | §8 补录现有校验与缺口 |
| sync 用户修改跳过/删除尊重/manifest v1→v2 迁移/备份 | `tools/skills_sync.py:59-117`、`493-533` | §8 补录同步跳过/备份行为 |
| `check_for_skill_updates` 状态 `up_to_date/update_available/unavailable` 与 source 回退 | `tools/skills_hub.py:3359-3412` | §8 补录探测现状（非 verify） |
| 索引 6h 缓存、stale cache fallback、raw `httpx.get` 例外 | `tools/skills_hub.py:3424-3460` | §8 记录 SSRF 绕过为缺陷 D-TK-TK08-08 |
| 内容锁 `.lock.json`/`skill_audit.jsonl` 与 hub lock 区别 | `tools/skill_manager_tool.py:863-897`、`1116-1260` | §1/§8 明确两类锁口径 |
| `restore_official_optional_skill` `.restore-backups` | `tools/skills_sync.py:255-323` | §8 补录恢复目录行为 |

### 3.3 差异汇总

- 手册目标口径中 **P1 缺陷 8 项（D-TK-TK08-01..08）**、**P2 缺陷 4 项（D-TK-TK08-09..12）**；
- 必修范围（待步骤 5 Spec 批准）：Lock v2 与 v1 兼容、安装/更新前源/hash/tier 校验、staging/备份/回滚与锁定保护、只读 verify、动态 profile 隔离、JSONL 结构化审计、列表 provenance 输出、统一网络 SSRF 防护；并发锁与 v1 迁移/备份规范视 Spec 范围纳入；
- 手册已补录现有行为（§8），确保手册↔代码双向可追溯；步骤 4 已据此建立 5 轴用例矩阵、用例与夹具，步骤 5 已执行基线（见 §4）。

## 4. 步骤 5 基线执行结果（修复前，2026-12-22）

> 执行记录：`results/hermes-toolkit-stage-c/execution-2026-12-22.md`
> 日志：`results/hermes-toolkit-stage-c/step5-tk08-c01.log` ~ `step5-tk08-c04.log`
> 命令：`bash tests/e2e-tests/fixtures/hermes-toolkit-stage-c/run_stage_c_checks.sh all`；隔离临时 `INTELLECT_HOME`（`e2e-hermes-toolkit-stage-c-20261222-*`）。

| 用例 | 基线结果 | 检查统计（PASS/FAIL） | 根因摘要 | 证据 |
|---|---|---|---|---|
| TC-TK-TK08-01 | PARTIAL | 1 / 5 | Lock v1、无源/hash/tier 安装前校验、无只读 verify、无篡改分类、原始 `httpx.get` 绕过 | `step5-tk08-c01.log` |
| TC-TK-TK08-02 | PARTIAL | 1 / 5 | 无 staging/备份/回滚/apply update；hub 链不检查内容锁；直接 `rmtree` 覆盖 | `step5-tk08-c02.log` |
| TC-TK-TK08-03 | PARTIAL | 2 / 4 | hub/sync 静态路径、无动态 profile resolver/文件锁；索引拉取绕过 SSRF 防护 | `step5-tk08-c03.log` |
| TC-TK-TK08-04 | PARTIAL | 1 / 5 | 安装链未接扫描 fail-closed、无 JSONL 审计/脱敏/列表状态、审计失败仅 debug 吞掉 | `step5-tk08-c04.log` |

**汇总**：4 例中 PARTIAL 4 / FAIL 0 / PASS 0；24 项检查中既有基线 PASS 5、目标能力 FAIL 19；缺陷 D-TK-TK08-01..12 均未修复（D-TK-TK08-11 手册已补录），不伪造通过。初跑 3 项宽泛 grep 假 PASS 已收紧检查并在执行记录中说明。

**基线结论**：缺陷 D-TK-TK08-01..12 均未修复（D-TK-TK08-11 手册已补录），不伪造通过；初跑 3 项宽泛 grep 假 PASS 已收紧检查并在执行记录中说明。

## 5. 步骤 8 回归结果（修复后，2026-12-22）

> 回归记录：`results/hermes-toolkit-stage-c/regression-2026-12-22.md`
> 基线日志保留：`results/hermes-toolkit-stage-c/baseline-step5-tk08-c0*.log`；回归后夹具日志：`step5-tk08-c0*.log`
> 行为测试：`tests/test_skills_supply_chain.py`（14 passed）；全量 pytest **67 passed, 1 skipped**；Stage C 夹具 **24/24**、Stage B **20/20**、Stage A **17/17**、`release_smoke.sh` PASS；无 `uv.lock` 残留。

| 用例 | 步骤 5 基线 | 步骤 8 回归 | 关键证据 |
|---|---|---|---|
| TC-TK-TK08-01 | PARTIAL（1/5） | PASS（6/6） | `test_lock_v2_v1_compat_and_corrupt_lock_fail_closed`、`test_install_validation_hash_source_tier_and_scan_fail_closed`、`test_verify_readonly_detects_tamper_without_network_or_writes`；`step5-tk08-c01.log` |
| TC-TK-TK08-02 | PARTIAL（1/5） | PASS（6/6） | `test_install_update_backup_rollback_and_audit`、`test_update_failure_rolls_back_old_version_and_cleans_staging`、`test_locked_skill_protected_from_hub_update_and_uninstall`；`step5-tk08-c02.log` |
| TC-TK-TK08-03 | PARTIAL（2/4） | PASS（6/6） | `test_profile_isolation_dynamic_and_cross_profile_denied`、`test_path_escape_symlink_and_poisoned_lock_rejected`、`test_ssrf_unified_guarded_and_index_uses_guard`、`test_concurrent_hub_lock_record_install_preserves_all_entries`；`step5-tk08-c03.log` |
| TC-TK-TK08-04 | PARTIAL（1/5） | PASS（6/6） | `test_install_validation_hash_source_tier_and_scan_fail_closed`、`test_structured_audit_redacts_secrets_and_is_concurrent_safe`、`test_audit_failure_rolls_back_install`、`test_list_status_provenance_locked_and_skill_manage_actions`；`step5-tk08-c04.log` |

**汇总**：4 例基线 PARTIAL 4 / FAIL 0 / PASS 0 → 回归 **PASS 4 / FAIL 0 / PARTIAL 0**；缺失/部分能力已闭环，未发现回归。残余 R6 见回归记录 §5。

## 6. 质量安全评审修复（2026-12-22 第二轮）

评审 P1/P2 问题已修复并全量回归：staging 快照安装（消除 TOCTOU/强制 bundle↔隔离区 hash 一致）、跨域重定向剥离敏感头、`None` 响应安全处理、回滚备份完整性+重扫校验、provenance/metadata/审计脱敏与限界、manifest 失败上抛与严格 verify、backfill 原子侧车、profile 锁栈/入口整体加锁、更新前 symlink 检查。回归：pytest **77 passed, 1 skipped**（Stage C 行为测试 24）、Stage C 24/24、Stage B 20/20、Stage A 17/17、发布冒烟 PASS；无 `uv.lock`。详细见回归记录 §7、报告 §7、Spec §11、手册 §10。

## 7. verify/list 并发重试加固（方案 1，2026-12-22）

R6-C-08 已按方案 1 收敛：verify/list 增加只读指纹复核与重试，瞬时漂移自动稳定；持续并发返回明确 `concurrent_modification`（保留 `attempts/items/summary`），不伪造篡改分类、不写盘、不联网。`tests/test_skills_supply_chain.py` 增至 28 行为用例；全量 pytest **81 passed, 1 skipped**；Stage C 夹具 **24/24 PASS**；无 `uv.lock`。详见回归记录 §8、Spec §12、报告 §8、手册 §11。
