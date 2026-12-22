# hermes-toolkit-stage-c 调研笔记（步骤 1，2026-12-22）

> 模块：hermes-toolkit-stage-c（阶段 C / TK-08 技能中心、同步供应链与隔离加固）
> 状态：**步骤 1 调研完成**；尚未进入步骤 2–5（手册/检视/用例/基线/Spec 批准门）
> 基线：分支 `docs/hermes-toolkit-design-2026-12-21`@`6f0f41a`（Stage A/B 已推送），版本 `0.8.20`；Python 3.13.2，`uv 0.11.19`
> 依据：[toolkit 九步开发计划](../../../../docs/plans/2026-12-21-hermes-toolkit-nine-step-dev-plan.md) 阶段 C / TK-08；[Stage A 调研](./hermes-toolkit-stage-a-research.md)；[Stage B 调研](./hermes-toolkit-stage-b-research.md)
> 前置基线：全量 pytest `53 passed, 1 skipped`；Stage A 夹具 17/17、Stage B 夹具 20/20、`release_smoke.sh` 10/10；工作区干净，无 `uv.lock`
> 约束：本仓无浏览器 UI；用户等价面为真实 Python API/工具调用（`skill_manage`/`skills_tool`/`skills_hub`/`skills_sync`）、真实 MCP stdio 子进程与临时 profile/`INTELLECT_HOME`；不得修改 `intellect-team` 实现。

## 1. 模块定位与用户等价面

- TK-08 目标：技能中心安装/更新/同步的供应链完整性与多 profile 隔离加固，覆盖 Lock v2、安装/更新前源与 hash 校验、失败备份回滚、`skills sync --verify` 只读校验（不联网写盘）、profile/路径隔离、结构化审计与列表 provenance/tier/锁定状态。
- 本仓（toolkit）**没有 `intellect_cli/` 目录**；`tools/skills_hub.py` 是供主程序 CLI/`/skills` 命令消费的库模块。当前 toolkit 内可用的用户等价入口：
  - `tools/skill_manager_tool.py` 的 `skill_manage(action=...)`（create/edit/patch/delete/write_file/remove_file/create_dir/lock/unlock，**无 hub install/update/sync action**）；
  - `tools/skills_tool.py` 的 `skills_list`/`skill_view`/`resolve_auto_load_skills`；
  - Python 库函数 `tools.skills_hub` / `tools.skills_sync` / `tools.skills_guard` / `tools.skill_usage`（当前测试 `tests/test_stage_a.py` 即通过此层 + 真实工具函数验证）；
  - 真实 `python -m python_tool_server` MCP stdio（`skills` 工具集与 meta 工具）。
- **阶段 C 需要决策并在 Spec 明确**：`skills sync --verify` 与 hub 安装/更新入口在本仓的用户等价形态（新增库 API/`skill_manage` action/独立 CLI 脚本/仅测试级库调用），避免假设主仓不存在的 CLI 已存在。

## 2. 现有代码锚点

| 模块 | 现有实现与锚点 |
|---|---|
| 路径常量 | `tools/skills_hub.py:49-56`：`INTELLECT_HOME = get_intellect_home()`、`SKILLS_DIR = INTELLECT_HOME / "skills"`、`HUB_DIR`、`LOCK_FILE = HUB_DIR / "lock.json"`、`QUARANTINE_DIR`、`AUDIT_LOG = HUB_DIR / "audit.log"`、`TAPS_FILE`、`INDEX_CACHE_DIR`（**均为 import 时模块常量**）；`tools/skills_sync.py:39-41` 同样为模块常量 `INTELLECT_HOME/SKILLS_DIR/MANIFEST_FILE` |
| 动态 profile 解析（已有参照） | `tools/skill_usage.py:59-60` 的 `_skills_dir()` 动态调用 `get_intellect_home()`；`tools/skills_tool.py:104-117` 的 `_skills_dir()` 支持 `get_intellect_home_override()` → 测试 patched `SKILLS_DIR` → 实时 `get_intellect_home()` |
| Lock 文件 | `tools/skills_hub.py:3027-3092` `HubLockFile`：`load()` 读取 `{"version": 1, "installed": {name: {source, identifier, trust_level, scan_verdict, content_hash, install_path, files, metadata, installed_at, updated_at}}}`；损坏/读取失败静默回退空 lock；`save()` 直接 `write_text`（无文件锁/非原子）；`record_install` 仅校验 name/install_path 形态；无 `url`/显式 `tier`/`verified_at`/备份策略 |
| 安装/隔离 | `tools/skills_hub.py:127-189` `_normalize_lock_install_path`/`_resolve_lock_install_path`（拒绝空/`.`/绝对/穿越、末尾必须技能名、逐段拒绝 symlink/junction、拒绝 `SKILLS_DIR` 根）；`3177-3200` `quarantine_bundle`（仅校验 bundle 内相对路径）；`3202-3302` `install_from_quarantine`（校验 quarantine 路径根、拒绝 symlink、`if install_dir.exists(): shutil.rmtree(install_dir)` 后直接 `shutil.move`，随后写 `.provenance.json` 与 lock，失败仅在 provenance 写入时有回滚，lock 写入失败不回滚） |
| 更新探测 | `tools/skills_hub.py:3335-3412` `bundle_content_hash` + `check_for_skill_updates`：按锁内 `content_hash` 与上游 bundle hash 比较，返回 `up_to_date/update_available/unavailable` 与 bundle；**无 apply update/回滚入口**，source 不匹配时回退遍历全部 sources；hash 使用 `skills_guard.content_hash` 的 `sha256:<16hex>` 截断格式 |
| 卸载/审计 | `tools/skills_hub.py:3305-3332` `uninstall_skill`（锁路径校验后 `rmtree` + `record_uninstall` + 文本 audit）；`3144-3157` `append_audit_log` 空格分隔单行文本、仅 `OSError` debug 吞掉、无结构化 JSON/锁/轮转；`ensure_hub_dirs` 写 v1 lock 文本 |
| SSRF/网络 | `tools/skills_hub.py:192-232` `_guarded_http_get`（`is_safe_url` + `check_website_access` + `safe_httpx_client` 校验实际 TCP peer + 手动重定向上限 5）；**例外**：`_load_intellect_index`（`3442`）直接 `httpx.get(intellect_INDEX_URL, follow_redirects=True)`，未走 guarded client/website policy |
| 同步 | `tools/skills_sync.py:59-117` `.bundled_manifest` v2 `name:origin_hash` 读写（原子写、v1 兼容迁移）；`419-566` `sync_skills`：bundled 新技能复制、用户修改跳过、更新前 `.bak` 备份失败恢复、manifest 清理；`326-416` `_backfill_optional_provenance` 写 hub lock（原子写，但直接 raw JSON 固定 v1 字段）；`241-323` `restore_official_optional_skill` 备份到 `.restore-backups`；**无 `--verify` 只读校验入口**，无跨进程锁（仅写临时文件原子 replace），无独立 hash/source 校验模式 |
| 扫描/信任 | `tools/skills_guard.py:544-710` `scan_file`/`scan_skill`/`should_allow_install`（外部/agent 创建策略）；`748-776` `content_hash`（`sha256:<16hex>` 截断，按路径+内容排序）；`993-1017` `resolve_source_tier`/`external_tier_decision`（external 需 explicit enable，trusted/verified/official/community 分层）；`EXTERNAL_TIER_POLICY` 中 `auto_update` 仅策略表，**未见安装/更新调用链使用** |
| 技能写入口/锁 | `tools/skill_manager_tool.py:845-974` `skill_manage`（锁定技能写拒、create_dir/lock/unlock；`_skills_dir()` 动态解析；无 hub/sync action）；`1116-1260` Stage A 内容锁 `.lock.json`（`content_hash` 校验、`locked_by`、`skill_audit.jsonl`）；`tools/skills_tool.py:1675-1745` auto_load 读取 `.provenance.json` 侧车（Stage A/B 加固） |
| 现有测试 | 仅有 `tests/test_stage_a.py`（含技能治理/锁/external tier 断言）、`tests/test_stage_b.py`；**无 `tests/test_skills_supply_chain.py`**，Stage C 夹具/用例/outline/执行/spec 均未创建 |

## 3. 阶段 C 目标与现状差距（步骤 3 差异清单预输出）

| 目标（计划 §3.2 TK-08） | 现状 | 结论/风险 |
|---|---|---|
| Lock v2：`source/url/tier/sha256/content_hash/files/installed_at/verified_at` | v1 固定 `version:1`；字段为 `source/identifier/trust_level/scan_verdict/content_hash/install_path/files(list[str])/metadata/installed_at/updated_at`；无 `url`、显式 `tier`、`verified_at`、逐文件 hash/完整 sha256；`scan_verdict` 代替 tier | 缺失；需要 v1 兼容读取/迁移与 v2 写入，明确 `sha256` 是否升级为完整 64 hex（会影响 `bundle_content_hash`/update 比较/Stage A 测试） |
| 安装/更新前源与 hash 校验 | `install_from_quarantine` 不重算/比对期望 hash，不校验 lock 内 source/tier 与 bundle 一致性；`check_for_skill_updates` 无 apply/update 函数；无下载内容与源 manifest hash 绑定 | 缺失；需在 install/update 前置校验源标识、tier 策略、期望 sha256；update 流程需先 staging/quarantine + 扫描 + 备份 + 原子切换 |
| 失败恢复备份/回滚 | 安装前 `rmtree(install_dir)` 直接覆盖旧版本，无安装前备份；provenance 写失败有清理，但 lock 写入失败/移动中途失败无旧版本恢复；`sync_skills` 有 `.bak` 但无统一原子事务/崩溃恢复 | 缺失；需统一备份目录（如 `.hub/backups/<skill>/<timestamp>`）、失败回滚、启动/verify 检测残留 staging/备份 |
| `skills sync --verify` 只读校验 | 无 verify 函数/命令；`sync_skills` 只做同步写操作；`check_for_skill_updates` 会联网 fetch | 缺失；需 `verify_synced_skills()`/只读校验：比对 manifest/hash/lock/provenance、不联网、不写盘，返回结构化差异；用户入口形态需 Spec 决策 |
| profile/路径隔离 | `skills_hub.py`/`skills_sync.py` 使用 import 时模块常量，切换 `INTELLECT_HOME`/profile 后仍指向旧目录；`_resolve_lock_install_path` 基于静态 `SKILLS_DIR`；`skills_tool`/`skill_usage` 已动态解析，存在不一致 | 高风险缺口；需统一动态 `get_intellect_home()`/override 路径解析（类似 `skills_tool._skills_dir`），并验证跨 profile 不读写彼此技能、拒绝目录外/符号链接逃逸 |
| 下载 SSRF 防护 | `_guarded_http_get` 已具备 SSRF/重定向防护；`_load_intellect_index` raw `httpx.get` 绕过；部分 source 可能直接使用 `httpx`/`_fetch_text` 需审计 | 部分缺口；Stage C 统一所有网络入口经 guarded client/website policy；verify 不联网可测 |
| 结构化审计（无敏感内容） | `append_audit_log` 纯文本、非结构化、无文件锁、异常吞掉；无 UPDATE/ROLLBACK/VERIFY/DENIED 结构化事件；无 actor/结果/旧新版本/hash 字段约定 | 缺失；需 JSONL schema（timestamp/action/skill/source/tier/result/reason/hash/from_hash/actor/backup_path?），禁止 token/路径敏感内容；并发追加安全；兼容/迁移旧 audit.log |
| 列表 provenance/tier/锁定状态 | `HubLockFile.list_installed` 仅返回锁条目；`skill_usage.agent_created_report` 有 `locked` 字段；无统一列表输出（source/url/tier/verified/locked/install_path/scan_verdict） | 缺失；需统一只读列表/报告 API（或扩展 `skill_manager_tool`/库函数），兼容 v1 缺字段 |
| 多 profile 并发同步 | `skill_usage` 有 `.usage.json.lock`；`skills_hub` lock/audit 无锁，`skills_sync` manifest 仅单文件原子写无跨进程锁；并发 sync/install 可能丢更新/互相覆盖 | 缺失；需按 profile 的 lock 文件锁、原子写、并发测试与超时/异常恢复 |

### 3.1 依赖与既有基础可复用

- 已有：`tools/skills_guard.py` 的扫描器/信任层级/`should_allow_install`/`external_tier_decision`（Stage A）；`tools/skill_manager_tool.py` 的 `.lock.json` 内容锁/`skill_audit.jsonl`（Stage A）；`tools/skills_tool.py` 的 `.provenance.json` 侧车校验（Stage A/B）；`tools/skills_hub.py` 的 `_guarded_http_get` / `_resolve_lock_install_path` / `_is_path_redirect` / quarantine 根校验；`tools/skills_sync.py` 的 manifest v2/备份恢复（Stage A）；`intellect_toolkit/intellect_constants.py` 的 `get_intellect_home()` 与 `skills_tool` 的 override 机制。
- 需要新增/统一：
  1. 动态路径解析 helper（`skills_hub`/`skills_sync` 共用，per-profile 且支持测试覆盖；禁止模块 import 时固化）；
  2. Lock v2 schema + v1 兼容迁移/原子锁写；
  3. 安装/更新 staging→校验→扫描→备份→原子切换→审计 流程与失败回滚；
  4. `verify` 只读校验 API；
  5. JSONL 结构化审计 + 统一列表报告（provenance/tier/locked/verified）；
  6. 网络入口统一 SSRF 防护；
  7. `tests/test_skills_supply_chain.py` + Stage C 夹具/用例/outline/执行/spec/report。

### 3.2 R6/环境与口径注记（预登记）

- R6-C-01：无浏览器 UI；用户等价面=真实 Python 工具/库调用、临时 profile/`INTELLECT_HOME`、真实 MCP stdio 子进程；本仓无 `intellect_cli`，`skills sync --verify` 若只提供库函数，需在手册与 Spec 明确等价入口（不伪造 CLI）。
- R6-C-02：无真实第三方技能中心网络/生产部署权限；下载与 lock 校验用本地 fixture source/HTTP fixture 模拟，真实远端源与生产 profile 验证记 R6。
- R6-C-03：跨仓 `intellect-team` 不修改；Stage C 只验证 toolkit 侧技能供应链与 profile 隔离。
- R6-C-04：Windows 无 `fcntl` 分支按现有 `skill_usage`/`msvcrt` 模式兼容，当前运行环境 macOS；跨平台文件锁验证范围写入 Spec。
- R6-C-05：现有 hash 为 `sha256:<16hex>` 截断格式；锁 v2 若升级完整 hash 需决定是否保留旧字段兼容/迁移策略，并在 Spec 记录取舍。

## 4. 基线确认

- Git：`6f0f41a`（工作区干净）。
- 测试基线：`.venv/bin/python -m pytest -q` → **53 passed, 1 skipped**（Stage A/B 现有用例；无 `test_skills_supply_chain.py`）。
- 夹具基线：Stage A 17/17、Stage B 20/20、Stage A `release_smoke.sh` 10/10（均已在 Stage B 后回归）。
- 运行环境：Python 3.13.2，`uv 0.11.19`；测试使用临时 `INTELLECT_HOME`/profile，不写真实 `~/.intellect`；`uv` 可能生成 `uv.lock`，提交前清理。
- 既有产物路径：`tests/e2e-tests/outline/hermes-toolkit-stage-{a,b}-research.md`、`docs/hermes-toolkit-stage-{a,b}-manual.md`、`tests/e2e-tests/fixtures/hermes-toolkit-stage-{a,b}/`、`tests/e2e-tests/results/hermes-toolkit-stage-b/`；Stage C 按同样约定创建 `outline/cases/fixtures/results/spec/reports` 与 `docs/hermes-toolkit-stage-c-manual.md`。

## 5. 步骤 1 结论与下一步

- 结论：TK-08/阶段 C 的现状缺口明确——核心集中在 **Lock v2、安装/更新校验与备份回滚、verify 只读校验、动态 profile 隔离、结构化审计/列表、网络入口统一防护**；现有 Stage A/B 基础可复用，但 `skills_hub`/`skills_sync` 静态路径与 v1 lock 是首要风险。
- 下一步（严格按九步）：
  1. 步骤 2：编写 `docs/hermes-toolkit-stage-c-manual.md`（业务术语/入口/预期/错误/权限与受影响资产说明）；
  2. 步骤 3：手册↔代码双向检视，固化差异清单与缺陷编号（D-TK-TK08-*）；
  3. 步骤 4：`tests/e2e-tests/outline/hermes-toolkit-stage-c.md`、4+ 用例 `cases/hermes-toolkit-stage-c/TC-TK-TK08-*.md`、夹具 `fixtures/hermes-toolkit-stage-c/`；
  4. 步骤 5：执行基线并写 `spec/hermes-toolkit-stage-c-spec.md`，停在 Spec 批准门待用户批准（不提前改业务源码）。
