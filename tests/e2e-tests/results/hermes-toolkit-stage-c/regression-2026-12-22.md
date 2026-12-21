# hermes-toolkit-stage-c 步骤 8 回归记录（2026-12-22）

> 模块：Stage C / TK-08 技能中心供应链与隔离加固
> 代码：`docs/hermes-toolkit-design-2026-12-21` 工作区（基线 `6f0f41a` 之上）；Python 3.13.2 + `.venv/bin/python`
> 隔离：临时 `INTELLECT_HOME` 一律 `e2e-hermes-toolkit-stage-c-20261222-*` / pytest `tmp_path`；不写真实 `~/.intellect`，未修改 `intellect-team`。
> 基线日志已备份：`baseline-step5-tk08-c01.log` ~ `baseline-step5-tk08-c04.log`；回归日志：`step5-tk08-c01.log` ~ `step5-tk08-c04.log`。

## 1. 全量回归汇总

| 验证项 | 命令 | 结果 |
|---|---|---|
| 全量 pytest | `.venv/bin/python -m pytest -q` | **67 passed, 1 skipped**（既有 53 passed/1 skipped 不回归 + `tests/test_skills_supply_chain.py` 14 passed） |
| Stage C 夹具 | `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-c/run_stage_c_checks.sh all` | **24/24 CHECK=PASS**（c01 6、c02 6、c03 6、c04 6） |
| Stage B 夹具 | `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-b/run_stage_b_checks.sh all` | **20/20 PASS** |
| Stage A 夹具 | `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/run_stage_a_checks.sh all` | **17/17 PASS** |
| 发布冒烟 | `bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/release_smoke.sh` | **PASS（9/9 汇总，含临时副本 wheel 构建/隔离安装/真实 MCP stdio 握手/版本配对）** |
| 语法/编译 | `.venv/bin/python -m py_compile tools/skills_hub.py tools/skills_sync.py tools/skill_manager_tool.py tests/test_skills_supply_chain.py` | PASS |
| 工作区 | `rm -f uv.lock` 后检查 | 无 `uv.lock` 残留 |

## 2. 用例回归结果（基线 PARTIAL → 回归 PASS）

| 用例 | 步骤 5 基线 | 步骤 8 回归 | 关键行为证据（`tests/test_skills_supply_chain.py` 等） |
|---|---|---|---|
| TC-TK-TK08-01 | PARTIAL（1/5） | PASS（6/6 夹具 + 行为） | `test_lock_v2_v1_compat_and_corrupt_lock_fail_closed`（v2 字段/v1 兼容/损坏 fail-closed）；`test_install_validation_hash_source_tier_and_scan_fail_closed`（hash/外部 tier/扫描异常 fail-closed）；`test_verify_readonly_detects_tamper_without_network_or_writes`（篡改/只读/零联网/零写盘、provenance mismatch）；`step5-tk08-c01.log` |
| TC-TK-TK08-02 | PARTIAL（1/5） | PASS（6/6 夹具 + 行为） | `test_install_update_backup_rollback_and_audit`（更新/备份/回滚/审计 from→to hash）；`test_update_failure_rolls_back_old_version_and_cleans_staging`（校验失败与 lock 写失败完整回滚旧版本、无 staging 残留）；`test_locked_skill_protected_from_hub_update_and_uninstall`（内容锁保护/解锁后可更新）；`step5-tk08-c02.log` |
| TC-TK-TK08-03 | PARTIAL（2/4） | PASS（6/6 夹具 + 行为） | `test_profile_isolation_dynamic_and_cross_profile_denied`（动态 profile 切换/跨 profile 隔离）；`test_path_escape_symlink_and_poisoned_lock_rejected`（路径穿越/symlink/恶意 lock 拒绝）；`test_ssrf_unified_guarded_and_index_uses_guard`（统一 guarded GET/索引不绕过）；`test_concurrent_hub_lock_record_install_preserves_all_entries`（并发锁不丢条目）；`step5-tk08-c03.log` |
| TC-TK-TK08-04 | PARTIAL（1/5） | PASS（6/6 夹具 + 行为） | `test_install_validation_hash_source_tier_and_scan_fail_closed`（扫描异常/非法结果 fail-closed）；`test_structured_audit_redacts_secrets_and_is_concurrent_safe`（JSONL/脱敏/并发/失败抛错）；`test_audit_failure_rolls_back_install`（审计失败回滚）；`test_list_status_provenance_locked_and_skill_manage_actions`（列表状态/锁定/`skill_manage` 只读 action/损坏 lock fail-closed）；`step5-tk08-c04.log` |

**汇总**：4 例基线 PARTIAL 4 → 回归 **PASS 4**；Stage C 夹具 24/24、行为测试 14 passed；无回归。

## 3. 缺陷 → 修复 → 证据

| 缺陷 | 修复落点 | 证据 |
|---|---|---|
| D-TK-TK08-01 | `HubLockFile` v2（`url/tier/sha256/content_hash/files/installed_at/verified_at`）、v1 兼容读取、损坏/非法版本 `LockFileError`、原子 save + 锁内写入 | `test_lock_v2_v1_compat_and_corrupt_lock_fail_closed`、`c01_lock_v2_schema` |
| D-TK-TK08-02 | 安装/更新前源/tier（`external_tier_decision`）、期望 hash（完整 sha256/legacy）、全新扫描 fail-closed；`update_skill_from_quarantine`/`update_skill`；source 不匹配不再回退全源 | `test_install_validation_hash_source_tier_and_scan_fail_closed`、`test_install_update_backup_rollback_and_audit`、`check_for_skill_updates` |
| D-TK-TK08-03 | `.hub/staging/` + `.hub/backups/<skill>/<ts>-<rand>/` 备份、原子切换、全失败回滚、显式 `rollback_skill`、备份保留最近 3 份、内容锁拒绝覆盖 | `test_update_failure_rolls_back_old_version_and_cleans_staging`、`test_locked_skill_protected_from_hub_update_and_uninstall` |
| D-TK-TK08-04 | `verify_hub_skills`（`skills_hub`）+ `verify_synced_skills`（`skills_sync`）：只读、不联网、结构化差异；`skill_manage(action='hub_verify'/'hub_status')` 只读入口 | `test_verify_readonly_detects_tamper_without_network_or_writes`、`test_verify_synced_skills_manifest_states_readonly`、`test_list_status_provenance_locked_and_skill_manage_actions` |
| D-TK-TK08-05 | 移除 `skills_hub`/`skills_sync` 模块级静态路径，动态 `_skills_dir()/...` + `__getattr__` 兼容；所有 hub 状态文件按当前 profile 解析 | `test_profile_isolation_dynamic_and_cross_profile_denied`、`c03_dynamic_profile_paths` |
| D-TK-TK08-06 | `append_audit_event` 写 `.hub/audit.jsonl`（schema/action/skill/source/url/tier/result/reason/from_hash/to_hash/backup/actor）、秘密脱敏、锁内 fsync、失败抛 `AuditError` 并回滚敏感变更 | `test_structured_audit_redacts_secrets_and_is_concurrent_safe`、`test_audit_failure_rolls_back_install` |
| D-TK-TK08-07 | `hub_status_report`/`list_hub_skills` 输出 provenance/tier/url/sha256/verified_at/installed_at/locked/lock_tampered/provenance_status/verify 状态；v1 缺字段兼容、损坏 lock `lock_invalid` fail-closed | `test_list_status_provenance_locked_and_skill_manage_actions`、`c04_list_provenance_status` |
| D-TK-TK08-08 | `skills_hub` 所有 `httpx.get` 统一替换为 `_guarded_http_get`（支持 headers/params/安全重定向/peer 校验）；`_load_intellect_index` 走 guarded client + profile 动态缓存 | `test_ssrf_unified_guarded_and_index_uses_guard`、`c03_ssrf_unified_guard` |
| D-TK-TK08-09 | per-profile `.hub/.skills.lock`（`fcntl.flock` + 超时，可配置 `INTELLECT_SKILLS_LOCK_TIMEOUT`，线程重入），覆盖 install/update/rollback/uninstall/sync/manifest/lock/audit 写 | `test_concurrent_hub_lock_record_install_preserves_all_entries`、`test_structured_audit_redacts_secrets_and_is_concurrent_safe`、`c03_profile_file_lock_exists` |
| D-TK-TK08-10 | v1→v2 规范化迁移、backfill 走 v2、`.provenance.json` 侧车、失败恢复旧 lock/旧目录、staging/backup 清理与备份保留 | `test_lock_v2_v1_compat_and_corrupt_lock_fail_closed`、`test_update_failure_rolls_back_old_version_and_cleans_staging` |
| D-TK-TK08-11 | 手册 §8 补录现有行为；同步/内容锁/索引缓存/taps/`.restore-backups` 回归保持 | Stage A/B 夹具 17/17、20/20；`test_verify_synced_skills_manifest_states_readonly` |
| D-TK-TK08-12 | 新增 `tests/test_skills_supply_chain.py`（14 行为用例）；`skill_manage` 增加只读 hub action；Stage C 夹具 24 检查 | `.venv/bin/python -m pytest -q` 67 passed/1 skipped |

## 4. 审查与安全加固记录（步骤 7）

- 代码审查检查项：动态路径无 import 冻结、原子写、锁重入与超时、安装事务回滚（目录 + lock + provenance）、扫描异常/非法 verdict fail-closed、外部 tier 显式启用、provenance 缺失/篡改检测、审计脱敏与并发安全、内容锁与 hub 锁分离、路径穿越/symlink/junction 拒绝。
- 修正的隐患：
  1. `.lock.json`/`skill_audit.jsonl` 控制文件不得改变内容 hash（避免加锁后误报 hash_mismatch）；
  2. v2 条目缺少 `.provenance.json` 侧车时 verify 标 `provenance_mismatch`，backfill 同步写侧车；
  3. 安装失败恢复旧版本后清理残留 backup 目录；
  4. 初版审计脱敏测试覆盖 `sk-`/Bearer/query token/敏感键；`_redact_audit_text` 对所有事件字段统一处理；
  5. `_load_intellect_index` 处理 guarded client 返回 `None` 并保留 stale cache 降级；所有 GET 不再 raw `httpx.get`；
  6. 备份/回滚/卸载/更新路径均在锁内并逐段路径校验，拒绝跨 profile/目录外。
- 无 lint 工具配置（仓库未提供 ruff/flake8）；使用 `py_compile` + 全量 pytest + 静态 grep/夹具验证。

## 5. R6 残余注记（如实记录）

- R6-C-01：无浏览器 UI、本仓无 `intellect_cli`；用户等价面为真实 Python 库 API / `skill_manage` 工具 action / 临时 profile；`verify` 已通过库 API 与 `skill_manage(action='hub_verify'/'hub_status')` 暴露。
- R6-C-02：无真实第三方技能中心网络/生产部署；SSRF/索引用本地 monkeypatch/fixture 验证，未做真实远端联调。
- R6-C-03：未修改 `intellect-team`；跨仓真实宿主集成回归未执行，仅保留 toolkit 侧接口兼容与发布冒烟。
- R6-C-04：Windows `msvcrt` 文件锁 fallback 未在本次 macOS 环境实测；`fcntl.flock` 路径已验证。
- R6-C-05：历史 v1 lock 数据迁移在临时 profile 行为测试覆盖，未在真实生产 profile 数据上演练。
- R6-C-06：未做生产规模技能库性能/并发压测；并发以 8 线程/12~20 次操作验证。
- R6-C-07：`scan_result` 参数为兼容旧调用保留但安装链始终重新执行 `scan_skill`（更严格 fail-closed）；旧调用方若依赖伪造/缓存的 scan_result 将不再生效（安全取舍）。

## 6. 遗留建议（不阻塞）

- 主仓接入 `skill_manage` action 后可按需补充 CLI 便捷命令；生产部署建议限制 `.hub/backups` 存储配额并定期清理。
- 如需把 `verified_at` 在只读 verify 时更新，需明确引入显式 `--record-verify` 写入模式（当前保持 verify 零写盘）。
- 后续可增加 Windows CI 验证 `msvcrt` fallback 与跨文件系统备份原子性。

## 7. 质量安全评审修复回归（2026-12-22 第二轮）

评审后针对 P1/P2 问题完成修复并复跑全量回归：

| 评审问题 | 修复 | 证据 |
|---|---|---|
| P1 安装 TOCTOU / 隔离区与 bundle 不一致 / expected hash 可选 | `install_from_quarantine` 先复制到 staging 快照，校验隔离区/staging 无 symlink，强制 `_bundle_sha256(bundle)` 与 staging 内容一致（`bundle_mismatch`），期望 hash 默认绑定 bundle 完整 sha256，hash/tier/真实 `scan_skill` 均在 staging 快照上一次性完成后再原子移动；失败仅回滚已触碰的旧目录/lock | `test_install_rejects_bundle_quarantine_mismatch`、`test_install_validation_hash_source_tier_and_scan_fail_closed`、`test_update_failure_rolls_back_old_version_and_cleans_staging` |
| P1 `_guarded_http_get` 跨域重定向转发敏感头 | 跨 origin 重定向剥离 `Authorization/Cookie/Proxy-Authorization/X-Api-Key/X-Auth-Token` 等敏感头 | `test_guarded_redirect_strips_sensitive_headers` |
| P1 `_guarded_http_get` 返回 None 被适配器解引用崩溃 | 全量调用点改为 `resp is None or ...` / `resp is not None and ...`，下载 None 日志安全处理 | `test_guarded_none_response_adapter_does_not_crash`、静态检查 |
| P1 回滚不校验备份完整性/未重扫 | `_verify_backup_payload` 校验 `backup.json` 的 skill/install_path/sha256/content_hash 与 payload；不一致抛 `backup_rejected` 并审计 deny；恢复前对 payload 重新 tier/`scan_skill` 校验并在 staging 复核哈希；回滚后 prune 备份 | `test_rollback_rejects_tampered_backup_and_keeps_current`、`test_install_update_backup_rollback_and_audit` |
| P2 列表输出原始 provenance / lock metadata 未限界 | provenance 输出仅保留 `schema_version/recorded_at/source/tier/identifier` 并截断脱敏；`record_install` metadata 递归脱敏、截断（深度 4/键 64/字符串 512）；provenance 侧车字段截断脱敏 | `test_provenance_output_sanitized_and_lock_metadata_bounded` |
| P2 审计脱敏模式不全 / extra 无界 / 拒绝审计失败静默 | 扩展 `ghp_/github_pat_/AKIA/sk-/Sig/query token/X-Api-Key/Cookie` 模式；`extra` 深度/键数/长度限制；`_reject_install` 审计失败显式附加 `; audit_write_failed` 并 error 日志 | `test_audit_redacts_github_keys_query_sigs_and_bounds_extra`、`test_structured_audit_redacts_secrets_and_is_concurrent_safe` |
| P2 manifest 写失败吞掉 / verify 损坏检测死代码 / 空过滤语义 | `_write_manifest_locked` 失败上抛；verify 用 `_read_manifest_strict` 严格校验 64-hex + 重复键并返回 `manifest_invalid/manifest_unreadable`；`skill_names=[]` 过滤为空集 | `test_manifest_write_failure_is_not_swallowed`、`test_verify_manifest_invalid_and_empty_filter` |
| P2 backfill 侧车非原子/失败仍记账 | 侧车改 `_atomic_write_text`；写入失败记录 warning 并跳过该条 backfill | 代码审查 + 既有 pytest/夹具回归 |
| P2 profile 锁重入按线程不按 profile；多步写入口未统一锁 | 锁栈按 lock 路径区分（支持同线程不同 profile 嵌套）；`restore_official_optional_skill`/`reset_bundled_skill` 整体包裹 profile_lock | `test_nested_profile_lock_different_profiles_no_deadlock` |
| P2 更新重构 bundle 前读取隔离区 symlink | `update_skill_from_quarantine` 在 bundle=None 时先 `_check_quarantine_links(qpath)` 再读取文件 | `test_update_rejects_symlink_quarantine_before_reading` |
| P2 verify/list 并发读无明显锁 | 保持只读零写盘（不创建锁文件）；依赖原子替换/锁写串行化，残余记 R6-C-08 | R6-C-08 |
| 测试覆盖缺口 | `tests/test_skills_supply_chain.py` 扩充至 **24** 行为用例 | 全量 pytest **77 passed, 1 skipped** |

**复跑回归（2026-12-22 评审修复后）**：

- `.venv/bin/python -m pytest -q` → **77 passed, 1 skipped**（既有 53 passed/1 skipped + Stage C 24 passed）。
- Stage C 夹具 **24/24 PASS**；Stage B **20/20 PASS**；Stage A **17/17 PASS**。
- Stage A `release_smoke.sh` → **PASS**（9/9 汇总）；`py_compile` PASS；无 `uv.lock` 残留。

新增残余：R6-C-08：`verify_hub_skills`/`verify_synced_skills`/列表为保持只读零写盘未 acquire profile 文件锁；并发 install/update 进行中的瞬时快照可能出现短暂的 missing/hash_mismatch，重跑即可回报稳定状态（锁内旧状态仍受原子写保护）。

## 8. verify/list 并发重试加固（方案 1，2026-12-22）

- `tools/skills_hub.py`：新增 `VERIFY_MAX_RETRIES=2`/`VERIFY_RETRY_DELAY=0.05`、只读 `_path_fingerprint`（size/mtime_ns/inode）、`_verify_hub_skills_once`/`_hub_status_report_once`；`verify_hub_skills`/`hub_status_report`（及 `list_hub_skills`）对瞬时漂移或 lock 指纹变化自动退避重试；稳定漂移按原状态返回，lock 损坏稳定立即返回；最终仍检测到指纹变化返回 `ok:false/status:concurrent_modification/concurrent_modification:true` 并保留 `attempts/items/summary`。
- `tools/skills_sync.py`：`verify_synced_skills` 同样基于 manifest 指纹重试；`manifest_invalid/manifest_unreadable` 稳定立即返回；hub 子校验返回 `concurrent_modification` 时显式合并并按并发处理；新增 `attempts`/`concurrent_modification` 输出；保持 `read_only:true`、`network:false`、零写盘、无 profile 锁创建。
- 测试（`tests/test_skills_supply_chain.py` 增至 **28**）：`test_verify_hub_retries_transient_drift_and_status_retries`、`test_verify_and_status_report_concurrent_modification`、`test_verify_synced_retries_and_concurrent_modification`、`test_concurrent_update_and_verify_stabilizes`（真实线程并发 5 次更新期间反复 verify，结束后稳定 `ok:true`）。
- 回归：全量 pytest **81 passed, 1 skipped**；Stage C 夹具 **24/24 PASS**；`py_compile` PASS；无 `uv.lock`。
- R6-C-08 更新：瞬时漂移已由重试/指纹复核缓解；持续并发（每次尝试指纹都变）返回明确 `concurrent_modification`，调用方需退避重试；仍不提供严格线性一致快照（不创建锁文件的零写盘约束）。
