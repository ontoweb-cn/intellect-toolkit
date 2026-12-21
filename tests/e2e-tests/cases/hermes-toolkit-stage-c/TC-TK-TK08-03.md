# TC-TK-TK08-03 多 profile 并发同步不互相影响、越权路径拒绝与 SSRF 隔离

| 项 | 内容 |
|---|---|
| 目的 | 验证 profile 动态解析与跨 profile 隔离、多 profile 并发 sync/install/verify 不互相影响、绝对路径/穿越/symlink 拒绝、下载/索引入口统一 SSRF 防护 |
| 前置条件 | toolkit `6f0f41a`；Python 3.13.2 + `.venv`；两个隔离 profile（`INTELLECT_HOME` 或 override）+ 本地 HTTP fixture；不写真实 `~/.intellect` |
| 测试数据 | `e2e-hermes-toolkit-stage-c-20261222-c03-*`；夹具 `run_stage_c_checks.sh c03`；本地 HTTP server 与 fake redirect/内网 URL fixture |
| 优先级 | P1 |
| 关联手册 | §1、§3、§4、§6 |
| 关联缺陷 | D-TK-TK08-05/08/09 |

| # | 操作（库 API / 工具等价入口，临时 profile） | 预期结果（目标口径） | 证据 |
|---|---|---|---|
| 1 | 同一进程创建 profile A/B，先后切换 `INTELLECT_HOME`/override 并安装/同步/列表技能 | 每次操作按当前 profile 动态解析目录；A/B 的技能、lock、audit、manifest、备份、usage 互不读写；切换后不使用旧 profile 静态路径 | `results/hermes-toolkit-stage-c/step5-tk08-c03.log` |
| 2 | 并发运行 A/B 的 sync、install、verify、audit 追加（多进程/线程） | 各自 per-profile 文件锁串行化写操作；无混合文件、无丢 lock/manifest/audit 行、无损坏 JSON；verify 只读不阻塞/不改文件；锁超时可诊断恢复 | 同上 |
| 3 | 路径越权：绝对路径、`../`、技能名/分类含斜杠、category 逃逸、隔离区逃逸、install_dir 指向 symlink/junction、lock 内恶意 install_path | 全部拒绝；技能目录/profile 外无创建/删除/读取；拒绝事件写入当前 profile 审计（无敏感路径正文之外的秘密） | 同上 |
| 4 | 不安全下载/索引 URL：`file://`/`ftp://`/内网/回环/云 metadata、重定向到内网、超时/非 200 | 统一经 `_guarded_http_get`/网站策略与 `is_safe_url` 阻止并记录；`_load_intellect_index` 等所有网络入口不得 raw `httpx.get` 绕过；不泄漏内部响应 | 同上 |
| 5 | 跨 profile 请求访问对方技能/备份/lock/审计路径，或伪造 profile 标识 | 拒绝/不可见；不自动回退默认 profile 写入；错误不含对方敏感内容 | 同上 |
| 6 | 回归 Stage A/B 隔离与 MCP/技能测试 | 既有隔离/auto_load/技能锁行为不回归 | 同上 |

> 步骤 5 结果：PARTIAL（既有动态 `_skills_dir`/路径逃逸守卫基线 PASS；hub/sync 动态 profile 路径/resolver/文件锁/SSRF 统一入口 4 项目标检查 FAIL；见 `results/hermes-toolkit-stage-c/step5-tk08-c03.log` 与 `execution-2026-12-22.md`）
> 步骤 8 回归修订：**PASS**（`test_profile_isolation_dynamic_and_cross_profile_denied`、`test_path_escape_symlink_and_poisoned_lock_rejected`、`test_ssrf_unified_guarded_and_index_uses_guard`、`test_concurrent_hub_lock_record_install_preserves_all_entries` 通过；夹具 `step5-tk08-c03.log` 6/6 PASS；见 `results/hermes-toolkit-stage-c/regression-2026-12-22.md`）
