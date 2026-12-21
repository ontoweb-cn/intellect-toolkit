# REPORT — hermes-toolkit-stage-c（TK-08 技能中心供应链与隔离加固） ｜ 2026-12-22

> 仓库：intellect-toolkit ｜ 分支：`docs/hermes-toolkit-design-2026-12-21`（基线 `6f0f41a`，本次改动尚未 commit/push）
> 模块：阶段 C / TK-08 ｜ 依据：[工具包九步开发计划](../../../docs/plans/2026-12-21-hermes-toolkit-nine-step-dev-plan.md)、[Spec](../spec/hermes-toolkit-stage-c-spec.md)、[手册](../../../docs/hermes-toolkit-stage-c-manual.md)
> 执行方式：九步交付法；步骤 1 调研 → 2 手册 → 3 双向检视 → 4 用例/夹具 → 5 基线与 Spec 批准门 → 6 修复 → 7 审查/构建 → 8 全量回归 → 9 终检/报告/归档/记忆

## 1. 结论摘要

| 缺陷（基线步骤 5） | 修复（步骤 6） | 验收证据（步骤 8） |
|---|---|---|
| D-TK-TK08-01 Lock 仅 v1、损坏 lock 静默回退、非原子写 | `HubLockFile` v2 字段 + v1 兼容 + `LockFileError` fail-closed + 原子写 | `test_lock_v2_v1_compat_and_corrupt_lock_fail_closed`、`c01_lock_v2_schema` PASS |
| D-TK-TK08-02 安装/更新无源/hash/tier 校验、无 apply update、source 回退 | `_validate_install_bundle` fail-closed（源/tier/完整 sha256/真实 scan）、`update_skill_from_quarantine`/`update_skill`、错误源不回退全源 | `test_install_validation_hash_source_tier_and_scan_fail_closed`、`test_install_update_backup_rollback_and_audit` PASS |
| D-TK-TK08-03 直接 `rmtree` 覆盖、无 staging/备份/回滚、不检查内容锁 | staging + `.hub/backups` + 事务回滚 + `rollback_skill` + 内容锁拒绝覆盖（保留最近 3 份备份） | `test_update_failure_rolls_back_old_version_and_cleans_staging`、`test_locked_skill_protected_from_hub_update_and_uninstall` PASS |
| D-TK-TK08-04 无 `sync --verify` 只读校验 | `verify_hub_skills`/`verify_synced_skills` 零写盘零联网结构化差异；`skill_manage(action='hub_verify'/'hub_status')` | `test_verify_readonly_detects_tamper_without_network_or_writes`、`test_verify_synced_skills_manifest_states_readonly` PASS |
| D-TK-TK08-05 `skills_hub`/`skills_sync` 静态路径、跨 profile 风险 | 动态 `_skills_dir()/_hub_dir()` 等 + `__getattr__` 兼容；跨 profile 拒绝 | `test_profile_isolation_dynamic_and_cross_profile_denied` PASS |
| D-TK-TK08-06 文本审计、无结构化事件、失败吞掉 | `append_audit_event` JSONL（`.hub/audit.jsonl`）、脱敏、锁内 fsync、失败 `AuditError` 并回滚 | `test_structured_audit_redacts_secrets_and_is_concurrent_safe`、`test_audit_failure_rolls_back_install` PASS |
| D-TK-TK08-07 无列表 provenance/tier/verified/locked 状态 | `hub_status_report`/`list_hub_skills` + 只读 action；v1/损坏条目正确处理 | `test_list_status_provenance_locked_and_skill_manage_actions` PASS |
| D-TK-TK08-08 `_load_intellect_index` raw `httpx.get` 绕过 SSRF | 全部 GET 统一 `_guarded_http_get`；索引用 guarded + profile 动态缓存 | `test_ssrf_unified_guarded_and_index_uses_guard` PASS |
| D-TK-TK08-09 无 per-profile 跨进程锁 | `.hub/.skills.lock`（`fcntl.flock` + 超时 + 线程重入，Windows fallback） | `test_concurrent_hub_lock_record_install_preserves_all_entries` PASS |
| D-TK-TK08-10 无统一备份/回滚、backfill 写 v1 raw JSON | v1→v2 迁移、backfill v2 + `.provenance.json` 侧车、失败清理、控制文件不参与内容 hash | `test_lock_v2_v1_compat_and_corrupt_lock_fail_closed`、`test_update_failure_...` PASS |
| D-TK-TK08-11 手册未覆盖现有行为 | 手册 §8 补录现有行为、§9 补录实施后入口/落点 | 手册↔代码↔用例三方一致 |
| D-TK-TK08-12 无行为测试/Stage C 资产/工具 action | `tests/test_skills_supply_chain.py` 14 案例、4 用例、夹具、大纲、Spec、只读 action | 全量 pytest 67 passed/1 skipped；夹具 24/24 |

**基线 → 回归**：4 例基线 PARTIAL 4 / FAIL 0 / PASS 0 → **回归 PASS 4**；缺陷 12 项全部闭环（D-TK-TK08-11 为手册补录/回归保持）；不伪造通过。

## 2. 用例执行结果

| 用例 | 步骤 5 基线 | 步骤 8 回归 | 说明/证据 |
|---|---|---|---|
| TC-TK-TK08-01 | PARTIAL（1/5） | PASS（6/6 夹具 + 行为） | Lock v2/v1、源/hash/tier/扫描 fail-closed、篡改检测、只读 verify；`step5-tk08-c01.log` |
| TC-TK-TK08-02 | PARTIAL（1/5） | PASS（6/6 夹具 + 行为） | 更新/备份/回滚/锁定保护/staging 清理；`step5-tk08-c02.log` |
| TC-TK-TK08-03 | PARTIAL（2/4） | PASS（6/6 夹具 + 行为） | 动态 profile/跨 profile 拒绝、并发锁、路径/symlink 逃逸、SSRF 统一；`step5-tk08-c03.log` |
| TC-TK-TK08-04 | PARTIAL（1/5） | PASS（6/6 夹具 + 行为） | 扫描异常 fail-closed、JSONL 审计无敏感内容/并发安全/失败回滚、列表状态、只读 action；`step5-tk08-c04.log` |

**回归命令**（可复跑）：

```bash
cd /Users/simon/project/intellect-toolkit
.venv/bin/python -m pytest -q
bash tests/e2e-tests/fixtures/hermes-toolkit-stage-c/run_stage_c_checks.sh all
bash tests/e2e-tests/fixtures/hermes-toolkit-stage-b/run_stage_b_checks.sh all
bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/run_stage_a_checks.sh all
bash tests/e2e-tests/fixtures/hermes-toolkit-stage-a/release_smoke.sh
rm -f uv.lock
```

**全量回归结果**：pytest **67 passed, 1 skipped**；Stage C 24/24、Stage B 20/20、Stage A 17/17；发布冒烟 PASS（9/9 汇总）；编译 `py_compile` PASS；无 `uv.lock` 残留。

## 3. 交付物清单

| 类别 | 路径 |
|---|---|
| 代码 | `tools/skills_hub.py`（Lock v2/安装/更新/回滚/verify/审计列表/动态路径/SSRF/锁）；`tools/skills_sync.py`（动态路径/锁/v2 backfill/只读 verify）；`tools/skill_manager_tool.py`（只读 `hub_verify`/`hub_status` action） |
| 测试 | `tests/test_skills_supply_chain.py`（14 行为用例） |
| 调研/手册/大纲 | `tests/e2e-tests/outline/hermes-toolkit-stage-c-research.md`、`docs/hermes-toolkit-stage-c-manual.md`、`tests/e2e-tests/outline/hermes-toolkit-stage-c.md` |
| 用例 | `tests/e2e-tests/cases/hermes-toolkit-stage-c/TC-TK-TK08-01..04.md` |
| 夹具 | `tests/e2e-tests/fixtures/hermes-toolkit-stage-c/{run_stage_c_checks.sh,README.md}` |
| 基线/回归记录 | `tests/e2e-tests/results/hermes-toolkit-stage-c/{execution-2026-12-22.md,regression-2026-12-22.md,baseline-step5-tk08-c0*.log,step5-tk08-c0*.log}` |
| Spec | `tests/e2e-tests/spec/hermes-toolkit-stage-c-spec.md`（步骤 1–9 完成） |
| 本报告 | `tests/e2e-tests/reports/REPORT-hermes-toolkit-stage-c-2026-12-22.md` |
| 跨仓 | 未修改 `intellect-team`；当前改动尚未 commit/push |

## 4. 受限注记专节（R6）

- R6-C-01：无浏览器 UI、本仓无 `intellect_cli`；用户等价面为真实 Python 库 API/工具调用、临时 `INTELLECT_HOME`/profile；verify 通过 `verify_synced_skills`/`verify_hub_skills` 与 `skill_manage(action='hub_verify'/'hub_status')` 暴露。
- R6-C-02：无真实第三方技能中心网络/生产部署；下载/SSRF/索引用本地 monkeypatch/fixture 验证，不伪造真实联网结论。
- R6-C-03：未修改 `intellect-team`；跨仓真实宿主集成回归未执行，保留 toolkit 接口兼容与发布冒烟验证。
- R6-C-04：Windows `msvcrt` 文件锁 fallback 已实现但本次 macOS 环境未实测；macOS `fcntl.flock` 路径已验证。
- R6-C-05：历史 v1 lock 迁移在临时 profile 行为测试覆盖，未在真实生产 profile 数据演练。
- R6-C-06：未做生产规模性能/并发压测；并发验证为 8 线程、12~20 次操作。
- R6-C-07：`scan_result` 参数保留旧签名兼容但安装/更新链始终重新执行 `scan_skill`（更严格 fail-closed），旧调用方传入缓存/伪造扫描结果将不再被信任（安全取舍）。

环境事件/初跑说明：步骤 5 初跑 3 项宽泛 grep 假 PASS（命中既有函数/URL slug 代码），已收紧夹具检查并重跑，最新基线日志与执行记录为准；基线日志另存 `baseline-step5-*`。

## 5. 遗留建议（不阻塞）

- 生产部署可限制 `.hub/backups` 配额并接入定期清理；当前默认保留最近 3 份备份。
- 若希望只读 verify 更新 `verified_at`，需显式 `record_verify` 模式（当前保持 verify 零写盘）。
- 后续在 Windows CI 验证 `msvcrt` fallback 与跨文件系统备份原子性。
- 主仓后续接入 CLI 时复用库 API/只读 action，不重复实现供应链逻辑。

## 6. 九步闭环声明

步骤 1 调研（research）→ 步骤 2 手册（manual）→ 步骤 3 双向检视与缺陷清单（大纲 §3）→ 步骤 4 大纲/用例/夹具 → 步骤 5 基线执行（execution + 4 例 PARTIAL，Spec 批准门）→ 步骤 6 修复（代码 + 14 行为测试）→ 步骤 7 审查/编译/回归验证 → 步骤 8 全量回归（4 例 PASS、pytest 67/1、Stage A/B/C 夹具、发布冒烟）→ 步骤 9 终检/报告/归档/记忆更新。手册↔用例↔实测三方一致，未伪造通过，当前工作区改动待用户指示提交/推送。

## 7. 质量安全评审修复（第二轮，2026-12-22）

针对评审查出的 P1/P2 问题完成修复并复跑全量回归，详细映射见 [regression-2026-12-22.md](../results/hermes-toolkit-stage-c/regression-2026-12-22.md) §7：

- **P1 已修**：staging 快照安装（消除扫描/复制 TOCTOU，强制 bundle↔隔离区 hash 一致）；跨域重定向剥离敏感请求头；`_guarded_http_get` `None` 响应全调用点安全处理；回滚备份 `backup.json` 哈希+路径+skill 校验并重新扫描（`backup_rejected`）。
- **P2 已修**：列表 provenance allowlist 输出与 metadata 脱敏限界；审计脱敏模式扩展（ghp_/AKIA/query sig/X-Api-Key/Cookie）与 extra 限界、拒绝审计失败显式标注；manifest 写失败上抛、verify 严格 manifest 校验与空过滤语义；backfill 侧车原子写失败跳过；profile 锁按 lock 路径可嵌套、restore/reset 整体加锁；更新前 symlink 检查。
- **回归结果**：pytest **77 passed, 1 skipped**（Stage C 行为测试 24 passed）；Stage C 夹具 **24/24**、Stage B **20/20**、Stage A **17/17**、`release_smoke.sh` PASS；`py_compile` PASS；无 `uv.lock` 残留。
- **新增残余 R6-C-08**：verify/list 为保持零写盘不 acquire profile 锁，并发变更瞬间可能出现短暂漂移，重跑稳定。

当前改动仍保留在工作区，未 commit/push。

## 8. verify/list 并发重试加固（方案 1，2026-12-22）

- 针对 R6-C-08 实现只读指纹复核 + 短暂退避重试：`verify_hub_skills`/`hub_status_report`/`list_hub_skills` 复核 `lock.json` 指纹，`verify_synced_skills` 复核 `.bundled_manifest` 指纹；稳定漂移保留真实分类，持续并发返回 `ok:false/status:"concurrent_modification"/concurrent_modification:true` 并保留 `attempts/items/summary`；保持零写盘、不创建锁文件、不联网、不阻塞写操作。
- 测试增至 **28** 个 Stage C 行为用例（含瞬时重试、持续并发状态、sync 重试、真实线程并发更新+verify 稳定验证）；全量 pytest **81 passed, 1 skipped**；Stage C 夹具 **24/24 PASS**；无 `uv.lock` 残留。
- R6-C-08 收敛为：持续并发时调用方需退避重试；零写盘约束下仍不提供严格线性一致快照。详细映射见回归记录 §8、Spec §12、手册 §11。
