# hermes-toolkit-stage-c 交付 Spec（批准门）

> **日期**：2026-12-22 ｜ **阶段**：Stage C（TK-08 技能中心/同步供应链与隔离加固）
> **状态**：**步骤 1–9 已完成**（Spec 已批准；修复、审查/构建验证、全量回归、报告/归档/记忆已完成；未 commit/push）
> **依据**：[toolkit 九步计划](../../../docs/plans/2026-12-21-hermes-toolkit-nine-step-dev-plan.md) 阶段 C / TK-08；[调研](../outline/hermes-toolkit-stage-c-research.md)；[手册](../../../docs/hermes-toolkit-stage-c-manual.md)；[大纲](../outline/hermes-toolkit-stage-c.md)
> **基线**：`6f0f41a`（Stage A/B 已交付，version `0.8.20`）；Python 3.13.2 + `.venv`；全量 pytest `53 passed, 1 skipped`；Stage A 夹具 17/17、Stage B 夹具 20/20、`release_smoke.sh` 10/10
> **步骤 5 基线**：4 例 **PARTIAL 4 / FAIL 0 / PASS 0**；24 项检查中既有基线 PASS 5、目标能力 FAIL 19（不伪造通过；见 `results/hermes-toolkit-stage-c/execution-2026-12-22.md`）

## 1. 结论摘要与缺陷清单

阶段 C 目标：把技能中心安装/更新/同步补齐为可验证、可回滚、跨 profile 隔离且有结构化审计与状态视图的供应链；所有改动限定在 toolkit 侧技能库/工具层，不改 `intellect-team`。

| 缺陷 | 级别 | 问题摘要 | 基线证据 | 验收用例 |
|---|---|---|---|---|
| D-TK-TK08-01 | P1 | Lock 仅 v1（无 `url/tier/verified_at`/完整 sha256 字段）；损坏 lock 静默回退空表；保存非原子；`content_hash` 截断 `sha256:<16hex>` | `step5-tk08-c01.log` `c01_lock_v2_schema=FAIL` | TC-TK-TK08-01 |
| D-TK-TK08-02 | P1 | 安装/更新前无期望 hash/源/tier 校验；`external_tier_decision` 未接入主链；无 apply update；source 不匹配回退遍历全部源 | `c01_source_hash_tier_validation=FAIL`、`c02_update_apply_exists=FAIL` | TC-TK-TK08-01/02 |
| D-TK-TK08-03 | P1 | `install_from_quarantine` 先 `rmtree` 旧目录后 `move`；lock 写失败不回滚；无 staging/备份；不检查内容锁 `.lock.json` | `c02_staging_backup/rollback/locked/no_direct_rmtree=FAIL` | TC-TK-TK08-02 |
| D-TK-TK08-04 | P1 | 无 `skills sync --verify` 只读校验；`sync_skills` 只写；`check_for_skill_updates` 会联网；本仓无 CLI | `c01_readonly_verify_api=FAIL` | TC-TK-TK08-01/03 |
| D-TK-TK08-05 | P1 | `skills_hub.py`/`skills_sync.py` 路径为 import 静态常量，与 `skills_tool`/`skill_usage` 动态解析分裂，存在跨 profile 风险 | `c03_dynamic_profile_paths/profile_resolver=FAIL` | TC-TK-TK08-03 |
| D-TK-TK08-06 | P1 | 审计仅空格分隔文本，无 UPDATE/ROLLBACK/VERIFY/DENY 事件，无锁/轮转，写失败仅 debug 吞掉 | `c04_structured_audit_jsonl/audit_failure_behavior=FAIL` | TC-TK-TK08-04 |
| D-TK-TK08-07 | P1 | 无统一列表输出 provenance/tier/verified/locked 状态；`HubLockFile.list_installed` 仅原样返回 | `c04_list_provenance_status=FAIL` | TC-TK-TK08-04 |
| D-TK-TK08-08 | P1 | `_load_intellect_index` 直接 `httpx.get(follow_redirects=True)`，绕过 `_guarded_http_get` 的 SSRF/网站策略/peer 校验 | `c01_verify_no_raw_network/c03_ssrf_unified_guard=FAIL` | TC-TK-TK08-01/03 |
| D-TK-TK08-09 | P2 | hub lock/manifest/audit 无 per-profile 跨进程锁；并发可能覆盖/丢更新 | `c03_profile_file_lock_exists=FAIL` | TC-TK-TK08-03 |
| D-TK-TK08-10 | P2 | 安装链路无统一备份/回滚；`_backfill_optional_provenance` 固定写 v1 raw JSON；崩溃残留/staging 清理未定义 | `c02_rollback/c01_lock_v2=FAIL` | TC-TK-TK08-01/02 |
| D-TK-TK08-11 | P2 | 手册初稿未覆盖现有 quarantine/sync/taps/索引缓存等行为（已补录手册 §8） | 代码锚点 `skills_hub.py:1744/3087/3144`；手册 §8 | TC-TK-TK08-01..04 回归 |
| D-TK-TK08-12 | P2 | 无 `tests/test_skills_supply_chain.py`、无 Stage C 行为级测试资产；无 hub/sync/verify 工具 action；入口形式待定 | 现有 tests 无技能供应链测试；`skill_manager_tool.py:884-939` 无 hub action | TC-TK-TK08-01..04 |

> 步骤 5 基线日志：`tests/e2e-tests/results/hermes-toolkit-stage-c/step5-tk08-c01.log` ~ `step5-tk08-c04.log`；执行记录：`results/hermes-toolkit-stage-c/execution-2026-12-22.md`。

## 2. 修复方案与取舍（步骤 6，仅批准范围）

### 2.1 Lock v2 与兼容（D-TK-TK08-01/10）
- 保留 `HubLockFile` 类与既有 v1 文件格式读取兼容；新增 v2 结构：`version: 2`、条目字段 `source/url/tier/sha256/content_hash/files/installed_at/updated_at/verified_at`（保留 `identifier/trust_level/scan_verdict/install_path/metadata` 等既有字段）。
- `sha256` 使用完整 64 位十六进制内容哈希；`content_hash` 保留既有格式用于旧调用方/旧条目比较；`files` 记录规范相对路径列表（或兼容的映射，按实现统一并在测试固化）；空 `/缺失` lock 默认 v2 但读取 v1 正常。
- v1→v2 在下次成功写入/规范化（安装/更新/回填）时迁移；损坏/非法版本 lock 读取 fail-closed 返回错误/标记 `lock_invalid`，不静默当作空 lock 或可信。
- 写入使用同目录临时文件 + `os.replace` 原子替换，并在 per-profile 锁内进行；`verified_at` 在成功安装/更新/回填校验时更新，**只读 verify 不写该字段**（保持 verify 零写盘）。

### 2.2 安装/更新前校验、staging/备份/回滚与锁定保护（D-TK-TK08-02/03/10）
- `skills_hub.py`：
  - 新增/扩展校验入口：对 bundle/隔离区校验路径安全（绝对/穿越/symlink/junction）、期望 `sha256`/`content_hash`、来源标识与信任级；接入 Stage A `skills_guard.resolve_source_tier`/`external_tier_decision`（external 无显式启用 fail-closed；自报 frontmatter `trust_level` 不提升信任）。
  - 安装链调用 `scan_skill`/`should_allow_install` 并捕获异常/非法 verdict，异常或拒绝一律 fail-closed（不移动旧版本、不写 lock/provenance）。
  - staging + backup：先复制/移动到当前 profile 下 `.hub/staging/`，校验/扫描通过后备份旧版本到 `.hub/backups/<skill>/<timestamp>-<hash>/`，再原子切换到目标目录；任何阶段失败恢复旧版本并清理 staging，记录回滚/拒绝审计；备份保留策略（最近 N 份，默认保留最近 3 份并保留显式回滚可用性）在实现中固化测试。
  - 新增 apply update 入口（如 `update_skill`/`update_skill_from_quarantine`）与显式回滚入口（`rollback_skill(skill_name, backup_id=None)`，默认最近备份）；更新/回滚同步更新 lock/provenance 并写结构化审计。
  - 安装/更新前检查技能目录 `.lock.json` 内容锁（调用 `skill_manager_tool.is_skill_locked/verify_skill_lock`，避免循环依赖使用局部导入）；锁定技能拒绝覆盖并记录 DENY 审计；显式解锁后允许。

### 2.3 只读 verify（D-TK-TK08-04）
- `skills_sync.py` 新增只读校验 API（推荐命名 `verify_synced_skills(skill_names=None)`）：不联网、不创建/写任何文件/目录/lock/manifest，核对：
  - bundled `.bundled_manifest`（v1/v2）与磁盘技能、origin/bundled hash；
  - hub `lock.json`（v1/v2）与磁盘文件、source/url/tier/hash/provenance；
  - `.provenance.json` 侧车、`.lock.json` 内容锁状态（仅报告，不改锁）；
  - 输出结构化状态：`ok / missing / extra / hash_mismatch / manifest_mismatch / lock_invalid / lock_tampered / provenance_mismatch / lock_state / unsafe_path` 及期望/实际哈希/来源/tier/锁定状态/差异说明。
- `skills_hub.py` 提供等价 hub 校验/状态入口（如 `verify_hub_skills`），与 sync verify 共享只读校验实现；`check_for_skill_updates` 保留为显式联网探测，不作为 verify。
- 无 `intellect_cli`：提供库 API 为系统真源；推荐在 `skill_manager_tool.skill_manage` 增加只读 action（如 `verify`/`hub_status`）作为工具等价入口，不新建假 CLI。

### 2.4 profile 动态隔离、并发锁与 SSRF 统一（D-TK-TK08-05/08/09）
- 统一动态路径解析：在 `skills_hub.py`/`skills_sync.py` 提供 `_skills_dir()`/`_hub_paths()` 等，按 `get_intellect_home_override()` → `get_intellect_home()` 实时解析；移除/不再依赖 import 时模块常量进行运行时操作（保留测试 override 兼容）；确保 quarantine、backup、staging、lock、audit、manifest、index cache、usage 均在当前 profile 下。
- per-profile 文件锁：当前 profile `.hub/.skills.lock`（或等价）用 `fcntl.flock`（Windows 兼容 fallback），默认超时可配置（如 `INTELLECT_SKILLS_LOCK_TIMEOUT`，默认 10s），对 install/update/rollback/uninstall/sync/manifest/lock/audit 写操作串行化；verify/list 只读并避免读取半写状态；异常/超时返回明确错误、不残留锁。
- 审计/锁 JSON 原子写；并发追加 JSONL 需加锁并保证每行完整；保留旧 `audit.log` 只读兼容。
- SSRF 统一：`_load_intellect_index` 改为经 `_guarded_http_get`/安全检查获取 JSON（含缓存/TTL/stale fallback 仍保留但路径动态化），`skills_hub` 不得存在 raw `httpx.get` 绕过；所有下载/索引入口通过 `is_safe_url` + 网站策略 + 实际 peer 校验；verify 不触发网络。

### 2.5 结构化审计、列表状态与扫描 fail-closed（D-TK-TK08-04/06/07/11/12）
- 新增 `append_audit_event(action, ...)` 写当前 profile `.hub/audit.jsonl`：字段含 `schema_version/timestamp/action/skill/source/url/tier/result/reason/from_hash/to_hash/backup/actor` 等；敏感值（token/Authorization/密钥/正文）脱敏且不输出；覆盖 `install/update/rollback/uninstall/verify/deny` 事件；写失败对敏感变更 fail-closed 或显式 `AuditError` 回滚并告警，不再静默吞掉。
- 新增统一只读列表/报告 API（如 `list_hub_skills(include_provenance=True)` / `hub_status_report`）：输出 `name/source/url/tier/trust_level/scan_verdict/content_hash/sha256/files/installed_at/verified_at/install_path/locked/lock_tamper/verify_status` 等；兼容 v1 缺字段条目；损坏 lock/provenance 标 `invalid` 且不误判可信；不输出敏感正文/凭据。
- `skills_sync.py` 同步与校验接入动态路径/锁/审计/结构化结果；`_backfill_optional_provenance` 走 Lock v2 规范化写入；保留既有 manifest v1/v2 兼容、用户修改跳过、`.restore-backups` 行为。
- 新增 `tests/test_skills_supply_chain.py`：真实临时 profile 行为测试（v1/v2 兼容、篡改/源/tier/scan 崩溃 fail-closed、安装/更新备份回滚、锁定保护、verify 零写盘零联网、profile 切换/并发锁、SSRF 入口、JSONL 审计无敏感、列表状态）并回归既有 `pytest` 与 Stage A/B 夹具/发布冒烟。

## 3. 决策项（请批准）

1. **入口形态**：本仓无 `intellect_cli`；以 `skills_hub`/`skills_sync` 库 API 为系统真源，推荐在 `skill_manager_tool.skill_manage` 增加只读 `verify`/`hub_status`（或等价 action）并保留既有 API，不伪造独立 CLI —**推荐**。
2. **Lock v2 哈希**：新增完整 `sha256`（64 hex），保留 `content_hash` 旧格式兼容；v1 正常读取并在下一次成功写入/回填规范化迁移；`verified_at` 仅由成功安装/更新/回填校验更新，只读 verify 不写 —**推荐**。
3. **备份与回滚策略**：当前 profile `.hub/staging/` + `.hub/backups/<skill>/<timestamp>-<hash>/`；更新/安装失败自动回滚，显式 `rollback_skill` 默认最近备份；默认保留最近 3 份备份（可配置） —**推荐**。
4. **外部/未知来源策略**：external 必须显式启用（`explicit_external`/受控配置），自报 trust/frontmatter 不提升信任；扫描器异常/非法 verdict 一律 fail-closed —**推荐**。
5. **结构化审计与失败策略**：新事件写 `.hub/audit.jsonl`（JSONL），旧 `audit.log` 只读保留；安装/更新/回滚/卸载/拒绝等敏感写操作审计失败时 fail-closed（回滚并报错）；verify 不写审计、不联网 —**推荐**。
6. **并发锁范围**：per-profile 文件锁（默认 10s 超时，可配置），覆盖 install/update/rollback/uninstall/sync/lock/audit 写操作；verify 只读；Windows 使用兼容 fallback（当前环境仅验证 macOS） —**推荐**。
7. **测试验收口径**：grep 仅作存在性辅助；最终验收以 `tests/test_skills_supply_chain.py` 行为断言 + Stage C 夹具 + 全量回归（pytest、Stage A/B 夹具、`release_smoke.sh`）为准 —**推荐**。

## 4. 验收映射

| 用例 | 修复后通过标准 | 对应缺陷 |
|---|---|---|
| TC-TK-TK08-01 | Lock v2 字段/完整 sha256/v1 兼容；安装前源/hash/tier 校验；篡改 lock/hash/源/frontmatter 被阻断；只读 verify 不联网不写盘并输出结构化状态 | D-TK-TK08-01/02/04/08/10/11 |
| TC-TK-TK08-02 | 正常 update/备份/审计；失败（hash/扫描/lock 写/移动/权限）完整回滚旧版本；staging 清理；锁定技能拒绝覆盖、解锁后可更新；显式回滚恢复 | D-TK-TK08-02/03/10 |
| TC-TK-TK08-03 | 同进程 profile 切换动态解析；跨 profile 读写拒绝；并发 sync/install/verify 无丢失/混合；路径/symlink/穿越拒绝；所有下载/索引入口 SSRF 防护、verify 不联网 | D-TK-TK08-05/08/09 |
| TC-TK-TK08-04 | 扫描器异常/非法结果 fail-closed；JSONL 审计含动作/哈希/结果且无敏感内容、并发安全、失败不静默；列表输出 provenance/tier/verified/locked，v1/损坏条目正确处理 | D-TK-TK08-04/06/07/11/12 |

### 4.1 验收测试要求
- 步骤 5 的 grep/静态基线仅作存在性辅助，不能替代行为验收。
- 步骤 6 必须新增真实行为测试（`tests/test_skills_supply_chain.py`），每个缺陷至少一条正向/负向断言；夹具 `run_stage_c_checks.sh` 保留并更新/扩充行为检查。
- 全量回归要求：`.venv/bin/python -m pytest -q` 全通过；Stage C 夹具（c01..c04）；Stage A 17/17、Stage B 20/20、`release_smoke.sh` 10/10 不回归；清理 `uv.lock`。

## 5. 迁移与回滚

- 无 SQL 迁移；Lock v1→v2 兼容读取与成功写入时规范化迁移；旧 `.bundled_manifest` v1/v2、旧 `.lock.json` 内容锁、旧 `.provenance.json`、旧 `audit.log` 均兼容。
- 新逻辑默认安全：external 需显式启用；扫描/校验/审计失败 fail-closed；安装/更新失败自动回滚旧版本；备份可恢复。
- 配置兼容：保留既有函数签名/默认行为对 Stage A/B 调用方兼容；新增行为通过可选参数/新入口提供；不改变 `skill_manager_tool` 既有 action 语义。

## 6. 报告与归档路径

| 产物 | 路径 |
|---|---|
| 调研/手册/大纲 | `tests/e2e-tests/outline/hermes-toolkit-stage-c-research.md`、`docs/hermes-toolkit-stage-c-manual.md`、`tests/e2e-tests/outline/hermes-toolkit-stage-c.md` |
| 用例/夹具 | `tests/e2e-tests/cases/hermes-toolkit-stage-c/`（4）、`tests/e2e-tests/fixtures/hermes-toolkit-stage-c/` |
| 执行/基线日志 | `tests/e2e-tests/results/hermes-toolkit-stage-c/{execution-2026-12-22.md,step5-tk08-c01.log..step5-tk08-c04.log}` |
| 本 spec | `tests/e2e-tests/spec/hermes-toolkit-stage-c-spec.md` |
| 回归记录（步骤 8） | `tests/e2e-tests/results/hermes-toolkit-stage-c/regression-2026-12-22.md` |
| 最终报告（步骤 9） | `tests/e2e-tests/reports/REPORT-hermes-toolkit-stage-c-2026-12-22.md` |
| 新增行为测试 | `tests/test_skills_supply_chain.py` |

## 7. 风险与受限注记（R6 预登记）

- R6-C-01：无浏览器 UI、本仓无 `intellect_cli`；用户等价面为真实 Python 库 API/工具调用、临时 profile/`INTELLECT_HOME` 与真实 MCP stdio；`verify` 入口形态以 §3 决策为准。
- R6-C-02：无真实第三方技能中心网络/生产部署权限；下载/SSRF/远程索引仅本地 fixture 与静态检查验证，不伪造真实联网结论。
- R6-C-03：不修改 `intellect-team`；跨仓契约/团队宿主的集成回归仅通过现有 toolkit/发布冒烟与本地接口兼容验证。
- R6-C-04：Windows 无 `fcntl` 分支按兼容 fallback 实现，当前环境仅 macOS 验证；跨平台锁实测范围有限。
- R6-C-05：hash 从 `sha256:<16hex>` 到完整 `sha256` 的迁移兼容需保持旧条目/旧调用方行为；真实生产数据迁移未验证。
- R6-C-06：性能/超时回归以本地临时 profile 与合成并发为准，未做生产规模技能库压测。

## 8. 批准请求（批准门，已批准并完成）

用户已批准 §2 修复方案与 §3 决策项；随后按步骤 6→7→8→9 连续执行修复、验证、全量回归、报告/归档/记忆。实施结果见 §9–§10。

## 9. 步骤 6–9 实施结果（2026-12-22）

### 9.1 回归结果

| 验证 | 结果 | 证据 |
|---|---|---|
| `.venv/bin/python -m pytest -q` | **67 passed, 1 skipped**（既有 53 passed/1 skipped 不回归 + `tests/test_skills_supply_chain.py` 14 passed） | `tests/test_skills_supply_chain.py` |
| Stage C 夹具 `run_stage_c_checks.sh all` | **24/24 CHECK=PASS**（c01..c04 各 6） | `results/hermes-toolkit-stage-c/step5-tk08-c0*.log`（基线 `baseline-step5-tk08-c0*.log`） |
| Stage B 夹具 | **20/20 PASS** | `results/hermes-toolkit-stage-b/step5-tk*.log` |
| Stage A 夹具 | **17/17 PASS** | `results/hermes-toolkit-stage-a/step5-tk*.log` |
| 发布冒烟 `release_smoke.sh` | **PASS**（wheel 构建/隔离安装/真实 MCP stdio 握手/版本配对；无仓库污染） | `results/hermes-toolkit-stage-a/release-smoke.log` |
| 编译/静态检查 | `py_compile` PASS；`skills_hub` 无 raw `httpx.get`、无静态 `^SKILLS_DIR=` | 命令输出；`uv.lock` 已清理 |
| 用例回归 | 4 例 PARTIAL 基线 → **PASS 4** | `results/hermes-toolkit-stage-c/regression-2026-12-22.md` |

### 9.2 缺陷 → 修复 → 证据

| 缺陷 | 修复落点 | 行为证据（pytest） |
|---|---|---|
| D-TK-TK08-01 | `skills_hub.py`：`HubLockFile` v2 字段（`url/tier/sha256/content_hash/files/installed_at/verified_at`）、v1 兼容、损坏 `LockFileError`、原子 `_atomic_write_text` | `test_lock_v2_v1_compat_and_corrupt_lock_fail_closed` |
| D-TK-TK08-02 | `skills_hub.py`：`_validate_install_bundle` 源/tier（`external_tier_decision`）、期望 hash、真实 `scan_skill` fail-closed；`update_skill_from_quarantine`/`update_skill`；source 不匹配不回退全源 | `test_install_validation_hash_source_tier_and_scan_fail_closed`、`test_install_update_backup_rollback_and_audit` |
| D-TK-TK08-03 | `skills_hub.py`：`.hub/staging/` + `.hub/backups/<skill>/<ts>-<rand>/`、备份/回滚、`rollback_skill`、至少保留最近 3 份、内容锁拒绝覆盖、失败恢复旧目录/旧 lock | `test_update_failure_rolls_back_old_version_and_cleans_staging`、`test_locked_skill_protected_from_hub_update_and_uninstall` |
| D-TK-TK08-04 | `skills_hub.verify_hub_skills` + `skills_sync.verify_synced_skills` 只读校验；`skill_manage(action='hub_verify'/'hub_status')` | `test_verify_readonly_detects_tamper_without_network_or_writes`、`test_verify_synced_skills_manifest_states_readonly` |
| D-TK-TK08-05 | 移除 `skills_hub`/`skills_sync` 模块级静态路径，动态 `_skills_dir()`/`_hub_dir()` 等 + `__getattr__` 兼容 | `test_profile_isolation_dynamic_and_cross_profile_denied` |
| D-TK-TK08-06 | `append_audit_event` JSONL（`.hub/audit.jsonl`）、秘密脱敏、锁内 fsync、失败 `AuditError` 并回滚 | `test_structured_audit_redacts_secrets_and_is_concurrent_safe`、`test_audit_failure_rolls_back_install` |
| D-TK-TK08-07 | `hub_status_report`/`list_hub_skills` 输出 provenance/tier/url/sha256/verified_at/locked/provenance 状态；损坏 lock `lock_invalid` | `test_list_status_provenance_locked_and_skill_manage_actions` |
| D-TK-TK08-08 | 所有 `skills_hub` GET 统一 `_guarded_http_get`（安全重定向/peer 校验）；`_load_intellect_index` 走 guarded + profile 动态缓存 | `test_ssrf_unified_guarded_and_index_uses_guard` |
| D-TK-TK08-09 | `profile_lock`（`.hub/.skills.lock`，`fcntl.flock`/Windows fallback，超时可配置，线程重入）覆盖写操作 | `test_concurrent_hub_lock_record_install_preserves_all_entries`、`test_structured_audit_redacts_secrets_and_is_concurrent_safe` |
| D-TK-TK08-10 | v1→v2 规范化迁移、backfill v2 + 侧车、失败清理 backup/staging、内容哈希排除 `.lock.json`/`skill_audit.jsonl` 控制文件 | `test_lock_v2_v1_compat_and_corrupt_lock_fail_closed`、`test_update_failure_rolls_back_old_version_and_cleans_staging` |
| D-TK-TK08-11 | 手册 §8/§9 补录现有与实施后行为；quarantine/sync/taps/索引缓存/恢复备份回归保持 | Stage A/B 夹具 17/17、20/20 |
| D-TK-TK08-12 | 新增 `tests/test_skills_supply_chain.py`（14 行为用例）+ `skill_manage` 只读 action + Stage C 夹具 24 项 | 全量 pytest 67 passed/1 skipped |

### 9.3 决策项落地

1. 入口形态：库 API 为真源；`skill_manage` 新增只读 `hub_verify`/`hub_status`（`name` 可空）；不新增假 CLI。
2. Lock v2：新增完整 `sha256`，保留 `content_hash` 兼容；v1 读取兼容，成功写入/回填迁移；只读 verify 不写 `verified_at`。
3. 备份/回滚：`.hub/staging/` + `.hub/backups/<skill>/<ts>-<hash>/`；默认保留最近 3 份；失败自动恢复旧版本/lock 并清理残留。
4. external/未知来源：external 需显式启用、自报 trust 不提升；扫描器异常/非法 verdict 一律 fail-closed（`scan_result` 仅兼容保留，安装链始终重扫）。
5. 结构化审计：`.hub/audit.jsonl` JSONL，覆盖 install/update/rollback/uninstall/deny/verify 等；秘密脱敏；写失败 `AuditError` 并回滚敏感变更；旧 `audit.log` 只读兼容；verify 不写盘/不联网。
6. 并发锁：per-profile `.skills.lock`，默认 10s（`INTELLECT_SKILLS_LOCK_TIMEOUT`），覆盖写操作；Windows `msvcrt` fallback 实现但本次仅 macOS 验证。
7. 验收口径：行为断言为主（14 pytest）+ Stage C 夹具 24 项 + Stage A/B/发布冒烟全量回归；grep 仅辅助。

## 10. 残余注记（R6）

- R6-C-01：无浏览器 UI、无 `intellect_cli`；verify 通过库 API 与 `skill_manage` 只读 action 暴露。
- R6-C-02：无真实第三方技能中心网络/生产部署；SSRF/索引用本地 monkeypatch/fixture 验证。
- R6-C-03：未修改 `intellect-team`；跨仓真实宿主集成回归未执行，保留 toolkit 侧接口兼容与发布冒烟。
- R6-C-04：Windows `msvcrt` 文件锁 fallback 未在 macOS 实测。
- R6-C-05：v1→v2 迁移仅在临时 profile 验证，未在真实生产 profile 数据演练。
- R6-C-06：未做生产规模性能/并发压测（本地 8 线程并发验证）。
- R6-C-07：`scan_result` 参数保留兼容但不再被安装信任（始终重扫），旧调用方若传入伪造/缓存扫描结果将失效（安全取舍）。

详细审查与加固记录见 `tests/e2e-tests/results/hermes-toolkit-stage-c/regression-2026-12-22.md`；最终报告见 `tests/e2e-tests/reports/REPORT-hermes-toolkit-stage-c-2026-12-22.md`。

## 11. 质量安全评审修复（2026-12-22 第二轮）

按质量/安全评审完成修复：
1. `install_from_quarantine` 改为 staging 快照优先：先在私有副本上校验无 symlink、`bundle_sha256 == stage content`（`bundle_mismatch`）、期望 hash（未显式提供则默认绑定 bundle 完整 sha256）、tier/真实扫描，再原子移动；消除扫描/复制 TOCTOU 与隔离区/来源元数据不一致；`scan_result` 仅保留兼容并显式忽略。
2. `_guarded_http_get` 跨 origin 重定向剥离敏感头（Authorization/Cookie/Proxy-Authorization/X-Api-Key 等）；全部调用点处理 `None` 响应不再解引用崩溃。
3. `rollback_skill` 校验 `backup.json`（skill/install_path/sha256/content_hash）与 payload，并重新执行 tier/`scan_skill` fail-closed；不一致 `backup_rejected` + deny 审计；成功/失败后清理并 prune 备份。
4. 列表 provenance 输出 allowlist 脱敏；lock metadata 递归脱敏/限深/限键/限长；审计扩展 GitHub/AWS key/query sig/X-Api-Key/Cookie 模式并对 extra 限界；`_reject_install` 审计失败显式标注 `; audit_write_failed`。
5. `_write_manifest_locked` 失败上抛；`verify_synced_skills` 严格解析 manifest（64-hex/重复键）返回 `manifest_invalid/unreadable`，`skill_names=[]` 按空集；backfill 侧车改原子写并在失败时跳过；profile 锁栈按 profile 区分，`restore_official_optional_skill`/`reset_bundled_skill` 整体加锁；更新前先检查隔离区 symlink 再读取。
6. 测试扩充：`tests/test_skills_supply_chain.py` **24** 行为用例；全量 pytest **77 passed, 1 skipped**；Stage C 24/24、Stage B 20/20、Stage A 17/17、发布冒烟 PASS；`py_compile` PASS；无 `uv.lock`。
7. 新增残余 R6-C-08：为保持只读零写盘，verify/list 不加 profile 文件锁；并发变更瞬间可能观察到短暂漂移，重跑稳定。

证据与详细映射见 `tests/e2e-tests/results/hermes-toolkit-stage-c/regression-2026-12-22.md` §7；报告见 `tests/e2e-tests/reports/REPORT-hermes-toolkit-stage-c-2026-12-22.md` §7。

## 12. verify/list 并发重试加固（R6-C-08 收敛，2026-12-22）

- 按方案 1 实现：`verify_hub_skills`、`hub_status_report`/`list_hub_skills`、`verify_synced_skills` 增加只读指纹复核（lock.json/.bundled_manifest 的 size+mtime_ns+inode）与短暂退避重试（默认 2 次重试/0.05s，可调 `max_retries`/`retry_delay`）；不创建锁文件、不写盘、不联网。
- 稳定失败保留真实分类（`hash_mismatch/missing/provenance_mismatch/...`、`lock_invalid/manifest_invalid/manifest_unreadable` 立即返回）；最终仍检测到指纹变化返回 `ok:false`、`status:"concurrent_modification"`、`concurrent_modification:true`，并输出 `attempts`/`items`/`summary`；`verify_synced_skills` 对 hub 并发状态显式合并处理。
- 测试扩充至 **28** 行为用例（新增瞬时漂移重试、持续并发 `concurrent_modification`、sync 重试、真实线程并发更新+verify 稳定测试）；全量 pytest **81 passed, 1 skipped**；Stage C 夹具 **24/24 PASS**；无 `uv.lock`。
- R6-C-08 更新：持续并发不再笼统报 `hash_mismatch`，而是明确 `concurrent_modification`（调用方退避重试）；零写盘约束下仍不提供严格线性一致快照。
