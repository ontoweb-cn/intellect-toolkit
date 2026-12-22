# TC-TK-TK08-01 篡改 lock/hash/源校验失败并阻断；Lock v1/v2 兼容与只读 verify

| 项 | 内容 |
|---|---|
| 目的 | 验证 Lock v2 字段与 v1 兼容、安装/更新前源/hash/tier 校验 fail-closed、篡改被识别阻断、`verify` 只读不联网不写盘 |
| 前置条件 | toolkit `6f0f41a`（Stage A/B 已交付）；Python 3.13.2 + `.venv`；断网或记录网络访问；临时 profile/`INTELLECT_HOME` |
| 测试数据 | `e2e-hermes-toolkit-stage-c-20261222-c01-*`；夹具 `fixtures/hermes-toolkit-stage-c/run_stage_c_checks.sh c01`；临时 v1 lock/Bundle fixture（脚本内生成） |
| 优先级 | P1 |
| 关联手册 | §1、§2、§3、§7 |
| 关联缺陷 | D-TK-TK08-01/02/04/08/11 |

| # | 操作（库 API / 工具等价入口，临时 profile） | 预期结果（目标口径） | 证据 |
|---|---|---|---|
| 1 | 建立隔离 `INTELLECT_HOME`，构造合法技能 bundle 放入隔离区并安装；检查 lock/provenance | 安装成功；lock 为 v2（含 `source/url/tier/sha256/content_hash/files/installed_at/verified_at`），hash 与磁盘一致；provenance 与 lock 一致 | `results/hermes-toolkit-stage-c/step5-tk08-c01.log` |
| 2 | 写入 v1 格式 lock 并读取/校验/升级 | v1 可读兼容，缺字段不误判可信；下一次成功写入按 v2 规范化；损坏 lock fail-closed 标记而非静默当空/可信 | 同上 |
| 3 | 篡改 lock 的 `content_hash`/`source`/`url`/tier，或修改技能目录文件，或伪造 frontmatter `trust_level=official` | 安装/更新/verify 识别 `hash_mismatch/lock_tampered/source_mismatch/tier_mismatch` 并阻断；自报 trust 不降级信任；外部来源未显式启用 fail-closed | 同上 |
| 4 | 构造非法 bundle（绝对路径/`..`/symlink/缺失文件）安装 | 拒绝并清理隔离区/staging；技能目录外无任何写入 | 同上 |
| 5 | 记录技能目录树、mtime、lock/manifest 哈希与网络状态后执行只读 `verify` | 返回结构化 `ok/missing/extra/hash_mismatch/manifest_mismatch/lock_invalid/provenance_mismatch`；**零写盘、零联网**；断网环境可完成 | 同上 |
| 6 | 回归现有 `pytest` 与 Stage A 技能治理测试 | 既有行为不回归（auto_load/provenance/lock 等） | `results/hermes-toolkit-stage-c/step5-tk08-c01.log` |

> 步骤 5 结果：PARTIAL（既有 v1 lock 可读 PASS；lock v2/source-hash-tier 校验/verify/篡改检测/网络统一防护 5 项目标检查 FAIL；见 `results/hermes-toolkit-stage-c/step5-tk08-c01.log` 与 `execution-2026-12-22.md`）
> 步骤 8 回归修订：**PASS**（`test_lock_v2_v1_compat_and_corrupt_lock_fail_closed`、`test_install_validation_hash_source_tier_and_scan_fail_closed`、`test_verify_readonly_detects_tamper_without_network_or_writes` 等 14 行为用例通过；夹具 `step5-tk08-c01.log` 6/6 PASS；全量 pytest 67 passed/1 skipped；见 `results/hermes-toolkit-stage-c/regression-2026-12-22.md`）
