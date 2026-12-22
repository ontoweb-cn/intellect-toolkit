# TC-TK-TK08-02 更新失败完整回滚/备份恢复、staging 清理与锁定技能保护

| 项 | 内容 |
|---|---|
| 目的 | 验证正常更新、失败完整回滚（旧版本字节不变）、备份恢复/清理、staging 残留处理、锁定技能不被 hub 更新覆盖、更新/回滚审计 |
| 前置条件 | toolkit `6f0f41a`；Python 3.13.2 + `.venv`；临时 profile/`INTELLECT_HOME`；可写隔离目录；模拟失败（hash/扫描/写锁/权限） |
| 测试数据 | `e2e-hermes-toolkit-stage-c-20261222-c02-*`；夹具 `run_stage_c_checks.sh c02`；v1/v2 bundle fixture 由脚本生成 |
| 优先级 | P1 |
| 关联手册 | §2、§5、§7 |
| 关联缺陷 | D-TK-TK08-02/03/10 |

| # | 操作（库 API / 工具等价入口，临时 profile） | 预期结果（目标口径） | 证据 |
|---|---|---|---|
| 1 | 安装 v1 bundle（记录目录树/哈希/lock/provenance），再提供 v2 合法 bundle 执行更新 | 先 staging/quarantine 校验+扫描；通过后备份 v1、原子切换到 v2；lock/provenance 更新；写入 UPDATE 结构化审计（含 from/to hash）；staging 清理或按策略保留 | `results/hermes-toolkit-stage-c/step5-tk08-c02.log` |
| 2 | 更新时分别注入：期望 hash 不符、扫描拒绝、lock 写失败/权限异常、移动后异常 | 更新失败：旧版本目录/文件字节与旧 lock/provenance 完整保留或恢复；无半成品/staging 残留；记录 DENY/ROLLBACK 审计；可重试 | 同上 |
| 3 | 显式回滚到上一次备份（或从备份恢复），授权/未授权两种调用 | 授权回滚后内容与 hash 回到旧版本并同步 lock；未授权/越界备份路径拒绝；回滚事件结构化 | 同上 |
| 4 | 对技能写入内容锁 `.lock.json` 后尝试 hub 更新/覆盖，再显式解锁并确认更新 | 锁定状态拒绝 hub 更新/覆盖，技能与 lock 不变并记拒绝审计；解锁后按正常流程更新成功 | 同上 |
| 5 | 同版本重复更新、跨 category 路径、多个备份并存/过期清理 | 幂等或明确提示；路径合法；备份按策略保留/清理且不越出当前 profile | 同上 |
| 6 | 检查失败路径无用户可感知的部分注册/半写状态 | 工具列表/技能列表仍显示旧版本；扫描结果与 lock 一致 | 同上 |

> 步骤 5 结果：PARTIAL（既有内容锁基线 PASS；staging/备份/回滚/update apply/内容锁保护/非直接 rmtree 覆盖 5 项目标检查 FAIL；见 `results/hermes-toolkit-stage-c/step5-tk08-c02.log` 与 `execution-2026-12-22.md`）
> 步骤 8 回归修订：**PASS**（`test_install_update_backup_rollback_and_audit`、`test_update_failure_rolls_back_old_version_and_cleans_staging`、`test_locked_skill_protected_from_hub_update_and_uninstall` 通过；夹具 `step5-tk08-c02.log` 6/6 PASS；见 `results/hermes-toolkit-stage-c/regression-2026-12-22.md`）
