# Hermes Toolkit Stage C 使用手册：技能中心供应链、同步校验与隔离加固（TK-08）

> **日期**：2026-12-22 ｜ **版本**：v1（步骤 2 目标口径；现状差异见 [Stage C 调研](../tests/e2e-tests/outline/hermes-toolkit-stage-c-research.md)）
> **读者**：技能维护者、工具/插件开发者、宿主集成方、安全与运维
> **前提**：Stage A（`6b1537b`）/Stage B（`6f0f41a`）已交付；本手册覆盖阶段 C / TK-08（技能中心/同步供应链与隔离加固）。
> **入口形态注记**：本仓无 `intellect_cli/`；目标口径中的“安装/更新/同步/校验”通过技能库 API（`tools.skills_hub` / `tools.skills_sync` / 技能工具）与真实临时 profile/`INTELLECT_HOME` 执行，具体对外入口（库 API / 工具 action）在 Spec 批准门确认，不假设不存在的 CLI。

## 1. 术语

| 术语 | 含义 |
|---|---|
| 技能中心（Skills Hub） | 外部/官方技能来源、隔离区、安装目录、hub 状态目录与锁文件的统称 |
| Lock v2 | `$INTELLECT_HOME/skills/.hub/lock.json` 的供应链记录格式：记录来源/URL/信任级/内容哈希/文件清单/安装时间/最近校验时间等；需兼容读取 v1 |
| 内容哈希 / sha256 | 技能目录内容（排序相对路径 + 文件内容）的 SHA-256 校验值；用于完整性、更新探测与防篡改 |
| 信任级（tier / provenance） | 技能来源的可信分类（official/verified/community/external/builtin 等）；自报的 frontmatter/`trust_level` 不可作为最终信任依据 |
| 隔离区（quarantine） | 下载/读取后的技能暂存目录，先校验路径/内容/扫描，再决定安装 |
| staging / 备份 | 安装/更新前的临时落盘区与旧版本备份；失败时可恢复旧技能，不留下半成品 |
| 锁定状态（`.lock.json`） | 单个技能目录内的内容锁（`locked_by`/`content_hash`/`locked_at`），锁定技能拒绝非显式解锁写入与 curator 归档；与 hub lock 不同 |
| 同步（sync） | 将随包 bundled 技能按 manifest 复制/更新到用户技能目录；不覆盖用户修改的技能 |
| 只读校验（verify） | 不联网、不写盘地核对 manifest、lock、磁盘文件、provenance 与锁定状态并输出结构化差异 |
| 结构化审计（audit JSONL） | `$INTELLECT_HOME/skills/.hub/` 下的 JSONL 审计事件，记录安装/更新/回滚/卸载/校验/拒绝，禁止记录 token/密钥/敏感正文 |
| profile 隔离 | 按 `INTELLECT_HOME`/profile 解析技能目录、隔离区、备份、lock、审计与 usage；不同 profile 互不读写 |

## 2. Lock v2 与安装/更新供应链

### 入口与操作
- 通过技能中心安装/更新技能：来源拉取 → 隔离区（quarantine）校验 → 安全扫描（复用 Stage A `skills_guard`）→ staging/备份 → 原子切换安装目录 → 写 `.provenance.json` 与 Lock v2 → 结构化审计。
- 校验来源与期望哈希：安装/更新前核对来源标识、信任级策略、预期 `sha256`/`content_hash`、文件清单；不匹配直接拒绝，不移动旧版本。
- 更新失败/扫描失败/写锁失败/文件系统异常：自动回滚到旧版本，旧 lock 条目保持可用。
- Lock 读取兼容 v1：读取旧 v1 条目时补齐缺失字段并在下一次成功写入/校验后按 v2 规范化；损坏/缺失的 lock 不导致误判已安装技能为可信。

### 预期结果
| 场景 | 预期结果 |
|---|---|
| 新技能安装 | 校验通过后安装到目标目录；Lock v2 记录 `source/url/tier/sha256/content_hash/files/installed_at/verified_at` 等；`.provenance.json` 与 lock 一致 |
| 更新已有技能 | 先备份当前版本/staging 新版本；校验/扫描通过后切换；记录更新审计（旧/新哈希）；旧备份按策略保留/清理 |
| 安装/更新校验失败 | 明确拒绝；旧技能与旧 lock 不变；无部分安装/残留 staging；记录拒绝审计 |
| 备份/回滚 | 更新或安装异常可恢复上一次可用版本；回滚事件结构化记录（含目标哈希/备份标识） |
| 同版本重复安装 | 幂等或明确提示；不重复写入重复条目、不破坏已锁内容技能 |
| 锁定技能 | 内容锁技能不被 hub 更新覆盖；需先显式解锁/确认后再更新（规则与 Stage A 内容锁兼容） |

### 错误路径
| 情形 | 结果 |
|---|---|
| 下载内容/文件与期望 hash 不符 | 拒绝安装/更新，记录拒绝原因；旧版本保留 |
| 来源/信任级不符合策略（如 external 未显式启用） | fail-closed 拒绝；不因自报 `trust_level`/frontmatter 降级信任 |
| bundle 含绝对路径、`..`、符号链接/junction、非法名称 | 拒绝并清理隔离区；不写出技能目录外 |
| 隔离区/安装目录/备份路径跨出 skills 根目录 | 拒绝；不执行任何删除/覆盖 |
| lock 损坏、缺字段、被篡改 | fail-closed 拒绝可信判断；不自动覆盖用户技能；可报告/重建（需显式确认） |
| 磁盘满/权限不足/进程中断 | 回滚旧版本；保留可诊断错误；不残留半成品或损坏 lock |
| 锁文件损坏/哈希不匹配 | 按内容锁 fail-closed 拒绝写入/更新，提示解锁并复核 |

## 3. 同步与只读校验（`sync` / `verify`）

### 入口与操作
- **同步**：按 `.bundled_manifest`（v2 `name:origin_hash`，兼容 v1）将随包技能同步到当前 profile 技能目录；新技能复制、用户已修改技能跳过、已删除技能不重新加入；更新前备份、失败恢复。
- **只读校验（verify）**：核对 manifest、hub lock、磁盘技能文件、`.provenance.json`、内容锁状态与内置源是否一致；**不发起网络请求、不修改任何文件/目录/lock/manifest**；返回结构化结果（每条：技能名、状态、期望/实际哈希、来源/tier、锁定状态、差异说明）。
- 可选校验目标：当前 profile 全量技能 / 指定技能名 / 仅 hub 安装技能 / 仅 bundled 同步技能。
- 本仓的实现入口：`tools.skills_sync.verify_synced_skills(skill_names=None)`、`tools.skills_hub.verify_hub_skills(skill_names=None)`，以及只读工具 action `skill_manage(action="hub_verify")` / `skill_manage(action="hub_status")`（`name` 可留空查全量；不写盘、不联网）。

### 预期结果
| 场景 | 预期结果 |
|---|---|
| 同步新 bundled 技能 | 复制到技能目录并写入 manifest；不覆盖同名用户自建/已修改技能 |
| 同步 bundled 更新 | 仅覆盖未被用户修改（hash 与 origin 一致）的技能；更新前备份，成功清理 |
| 用户修改/删除 bundled 技能 | 同步跳过/尊重删除；manifest 不错误覆盖用户改动 |
| verify 正常状态 | 全部 `ok`；manifest/lock/provenance/文件哈希一致；锁定状态正确呈现；输出只读、零写入 |
| verify 发现漂移 | 明确区分 `missing`/`extra`/`hash_mismatch`/`manifest_mismatch`/`lock_invalid`/`lock_tampered`/`provenance_mismatch`/`lock_state` 等；给出可操作建议但不自动修复 |
| verify 不联网 | 断网/禁网环境仍可完成并返回一致结果；不触发上游 fetch |

### 错误路径
| 情形 | 结果 |
|---|---|
| verify 遇损坏 manifest/lock/provenance | fail-closed 标记异常条目并返回非零/失败状态；不写盘“修复” |
| verify 遇非法路径/符号链接/越界条目 | 标记为不安全并拒绝读取越界内容；不跟随逃逸路径 |
| 并发执行 sync/verify | 通过 per-profile 文件锁串行化写操作；verify 只读不阻塞/不修改；不出现半写 manifest/lock |
| 同步网络/权限失败 | 回滚/保留旧状态；报告失败技能；下次可重试 |
| 用户请求 `--verify` 同时要求修复 | 明确区分：verify 只读；修复需显式同步/更新操作并审计 |

## 4. 隔离与 profile 边界

### 入口与操作
- 所有路径（技能目录、`.hub`、quarantine、备份、audit、usage、`.lock.json`、`INTELLECT_HOME`）按当前 profile 动态解析：优先请求上下文/override → 实时 `get_intellect_home()`；不得在模块导入时固化旧路径。
- 安装/更新/同步/校验/列表操作只读/写当前 profile；禁止跨 profile 目录写入、复制或删除。
- 下载/远程索引继续走 SSRF 防护（`is_safe_url` + 网站策略 + 安全 HTTP 客户端校验实际连接 IP/重定向）；verify 不得联网。

### 预期结果
| 场景 | 预期结果 |
|---|---|
| 同一进程内切换 profile/`INTELLECT_HOME` | 后续操作自动指向新 profile；不读写前一 profile 技能/lock/audit |
| 并发两个 profile 同步/安装 | 各自独立锁与目录；互不覆盖/串用技能与凭据 |
| 路径安全 | 拒绝绝对路径、`..`、symlink/junction、越出当前 profile skills 根；卸载/回滚删除前逐段校验 |
| 审核/日志 | 拒绝事件写入当前 profile 结构化审计（仅标识/原因，不含凭据与敏感正文） |

### 错误路径
| 情形 | 结果 |
|---|---|
| 跨 profile 路径/请求另一 profile 技能 | 拒绝/不可见；必要时 403/清晰错误；不泄漏其他 profile 文件 |
| 符号链接/目录逃逸/锁路径篡改 | 拒绝安装、卸载、回滚与读取；记录拒绝审计 |
| profile 目录不存在/权限不足 | 明确错误；不自动回退到默认 profile 写入 |
| 不安全 URL/重定向到内网 | 阻止请求并记录；不泄漏内部信息 |

## 5. 审计与列表（provenance / tier / 锁定状态）

### 入口与操作
- 结构化审计（JSONL）：记录 `timestamp`、`action`（如 install/update/rollback/uninstall/verify/deny）、`skill`、`source`、`url`（脱敏）、`tier`、`result`、`reason`、`from_hash`/`to_hash`、`backup`（相对标识）、`actor`（可为 unverified）等；禁止记录 token/密钥/文件正文/凭据头。
- 列表/报告：展示已安装技能的 source/url/tier/trust、scan_verdict、content_hash/sha256、files、installed_at/verified_at、install_path、锁定状态（`.lock.json`）、provenance/verify 状态；兼容 v1 缺字段条目。

### 预期结果
| 场景 | 预期结果 |
|---|---|
| 安装/更新/回滚/卸载/拒绝 | 每次动作追加一条结构化审计；并发追加不丢行/不损坏 JSONL；轮转/失败可诊断 |
| 列表查看 | 展示来源/tier/哈希/时间/锁定/来源侧车状态；不输出敏感正文/凭据；v1 条目可读 |
| 审计不含敏感内容 | 仅 ID/哈希/枚举/相对路径/结果；不记录 token、Authorization、prompt 原文 |
| 历史文本 audit 兼容 | 旧 `audit.log` 可保留只读或按策略迁移；新事件写 JSONL（具体路径在 Spec 明确） |

### 错误路径
| 情形 | 结果 |
|---|---|
| 审计写失败 | 对安全敏感操作（安装/回滚/拒绝）fail-closed 或显式告警并保留可追踪错误；不得静默吞掉造成审计缺口 |
| 审计文件损坏/权限不足 | 拒绝继续敏感写操作或明确降级记录；verify/列表可报告异常 |
| 列表读取到损坏 lock/provenance | 标记 `invalid` 并继续或 fail-closed 输出错误；不把损坏条目当可信 |

## 6. 权限与隔离矩阵

| 资源 \ 操作者 | 当前 profile 维护者 | 同 profile 其他技能 | 其他 profile / 目录外 | 未声明/未知来源 | 恶意 bundle（路径/链接/篡改） |
|---|---|---|---|---|---|
| 安装/更新/回滚 | 允许（经校验+扫描+审计） | 不覆盖用户修改；锁定技能需解锁 | 拒绝 | 按 tier fail-closed/external 需显式启用 | 拒绝并清理 staging；必要时回滚旧版本 |
| 卸载/删除 | 允许（逐段路径校验） | 不误删同名前缀/根目录 | 拒绝 | 未安装/非 hub 条目拒绝 | 逃逸路径拒绝并审计 |
| 同步 | 仅当前 profile/manifest 管理 | 不覆盖用户修改/删除 | 拒绝/不触碰 | 不信任自报来源 | 异常回滚备份 |
| 只读 verify/列表 | 允许（不写盘/不联网） | 只读 | 不可见 | 标记异常/不可信 | 不跟随逃逸路径 |
| 锁定技能写入 | 显式解锁+审计后允许 | 拒绝修改 | 拒绝 | — | 内容哈希不匹配 fail-closed |

## 7. 回滚、兼容与诊断

- **回滚原则**：安装/更新以 `.hub/staging/` + `.hub/backups/<skill>/<timestamp>-<hash>/` 备份实现可回滚；默认保留最近 3 份备份（`rollback_skill(skill_name, backup_id=None)` 默认最近备份）；失败保留/恢复旧版本与旧 lock（含事务内恢复 lock 文件与清理残留 backup/staging）；备份与 staging 路径位于当前 profile 下并受路径校验约束。
- **兼容**：Lock v1 可读并迁移；旧 `.bundled_manifest` v1 可读；旧 `.lock.json` 内容锁/审计继续生效；旧技能目录与既有 `skill_manage` API 不回归；`auto_load`/`.provenance.json` 行为保持 Stage A/B 兼容。
- **复跑/验证口径（阶段 C 落地后）**：
  - 单元/契约：`.venv/bin/python -m pytest -q`（新增 `tests/test_skills_supply_chain.py`）；
  - 夹具：`bash tests/e2e-tests/fixtures/hermes-toolkit-stage-c/run_stage_c_checks.sh all`（步骤 4 创建）；
  - 既有回归：Stage A/B 夹具 + `tests/e2e-tests/fixtures/hermes-toolkit-stage-a/release_smoke.sh`（10/10）；运行 `uv`/pytest 后清理工作区 `uv.lock`。
- **R6 预登记**：无浏览器 UI；无生产/真实第三方技能中心网络验证；无 `intellect_cli` 时 `--verify` 等价入口以 Spec 决策为准；Windows 文件锁分支与跨平台范围记 R6；hash 格式升级取舍在 Spec 记录。

## 9. 实施后入口与落点（步骤 6–9，2026-12-22）

> 对应 Spec：[hermes-toolkit-stage-c-spec.md](../tests/e2e-tests/spec/hermes-toolkit-stage-c-spec.md)；回归：[regression-2026-12-22.md](../tests/e2e-tests/results/hermes-toolkit-stage-c/regression-2026-12-22.md)。

| 能力 | 实现入口/落点 | 说明 |
|---|---|---|
| Lock v2 / v1 兼容 | `tools/skills_hub.py` `HubLockFile`（`version:2`，字段 `source/url/tier/sha256/content_hash/files/installed_at/updated_at/verified_at` 等）；`LockFileError` | 空 lock 默认 v2；v1 可读；损坏/非法版本 fail-closed；save 原子写并受 profile 锁保护；`__getattr__` 保持动态路径兼容 |
| 安装/更新/回滚/卸载 | `quarantine_bundle`、`install_from_quarantine(..., expected_sha256=..., explicit_external=..., force=...)`、`update_skill_from_quarantine`/`update_skill`、`rollback_skill`、`uninstall_skill` | staging/备份/失败回滚/扫描 fail-closed/内容锁保护；来源 tier 由 `resolve_source_tier`/`external_tier_decision` 判定；成功/失败写结构化审计 |
| 只读校验/列表 | `verify_hub_skills`、`verify_synced_skills`、`hub_status_report`、`list_hub_skills`；`skill_manage(action="hub_verify"/"hub_status")` | verify 不联网/不写盘/不写 `verified_at`；状态含 `ok/missing/hash_mismatch/manifest_mismatch/update_available/lock_invalid/lock_tampered/provenance_mismatch/unsafe_path` 等；列表含 locked/provenance 状态 |
| 动态 profile/锁/SSRF | `_skills_dir()/_hub_dir()/...`（`skills_hub`/`skills_sync` 动态解析）；`profile_lock`（`.hub/.skills.lock`，超时 `INTELLECT_SKILLS_LOCK_TIMEOUT` 默认 10s）；`_guarded_http_get` | 所有 `skills_hub` GET 统一 guarded client；`_load_intellect_index` 走 guarded + profile 动态缓存；跨 profile 拒绝 |
| 结构化审计 | `append_audit_event` → `$INTELLECT_HOME/skills/.hub/audit.jsonl`（JSONL） | 字段 `schema_version/timestamp/action/skill/source/url/tier/result/reason/from_hash/to_hash/backup/actor`；秘密脱敏；锁内 flush/fsync；失败抛 `AuditError` 并回滚敏感变更；旧 `audit.log` 只读兼容 |
| 测试/回归 | `tests/test_skills_supply_chain.py`（14 行为用例）；Stage C/B/A 夹具与发布冒烟 | 全量 pytest 67 passed/1 skipped；Stage C 24/24、Stage B 20/20、Stage A 17/17、发布冒烟 PASS（无 `uv.lock`） |

> 实施后口径与 R6：`scan_result` 参数保留兼容但安装/更新始终重新执行真实扫描（更严格 fail-closed）；无浏览器 UI/无 `intellect_cli`、无真实第三方中心网络/生产部署；Windows 文件锁 fallback 未在 macOS 实测；详细残余见回归记录 §5。

## 8. 现有实现行为速查（步骤 3 代码→手册补录）

> 以下为当前代码已有行为与现状边界，供手册口径对照；标注“缺口”的条目为阶段 C 待修复项（见 [大纲差异清单](../tests/e2e-tests/outline/hermes-toolkit-stage-c.md)）。

- **路径与状态文件**：`$INTELLECT_HOME/skills/` 为技能目录，`.hub/` 下含 `lock.json`（hub 安装源记录）、`quarantine/`（隔离区）、`audit.log`（当前文本审计）、`taps.json`（自定义源）；`.bundled_manifest` 为 bundled 同步清单；`.restore-backups/` 用于可选技能恢复备份。当前 `skills_hub.py:49-56`、`skills_sync.py:39-41` 为 import 时静态路径（缺口 D-TK-TK08-05：需动态 profile 解析）。
- **Hub Lock v1 现状**：`lock.json` 当前为 `{"version":1,"installed":{...}}`，条目含 `source/identifier/trust_level/scan_verdict/content_hash/install_path/files/metadata/installed_at/updated_at`；读取损坏 JSON/无读权限时静默回退空 installed；保存直接覆盖写。`content_hash` 为 `sha256:<16hex>` 截断值。v1 不含 `url/tier/verified_at`（目标 Lock v2，缺口 D-TK-TK08-01）。
- **现有安装校验**：`quarantine_bundle` 拒绝绝对/穿越路径；`install_from_quarantine` 校验 quarantine 根目录、拒绝技能目录中有符号链接/junction、写 `.provenance.json`；`scan_result`/信任级由调用方传入，当前安装函数不重算期望哈希或校验 tier 策略（缺口 D-TK-TK08-02/03）。
- **现有同步行为**：`sync_skills` 复制新 bundled 技能；用户修改（hash 与 origin 不一致）跳过；仅用户未修改且 bundled 更新时用 `dest.with_suffix(".bak")` 备份并更新，失败尽量恢复；用户已删除的 bundled 技能不重新加入；清理 manifest 中已下架 bundled 条目；兼容 v1→v2 manifest（`name:origin_hash`）。当前无 `verify` 只读校验（缺口 D-TK-TK08-04）。
- **更新探测**：`bundle_content_hash` 比较 lock 的 `content_hash` 与上游 bundle，返回 `up_to_date`/`update_available`/`unavailable`；无 apply/rollback 入口；source 不匹配时回退其他 source 查找；会访问网络，不能代替只读 verify。
- **内容锁 vs Hub 锁**：技能目录内 `.lock.json` 是内容锁（`locked_by`/`content_hash`/`locked_at`，由 `skill_manage(action='lock'/'unlock')` 管理，锁定技能拒绝写操作与 curator 归档）；hub `lock.json` 是安装来源/哈希记录，两者独立，当前 hub 安装前不检查内容锁（缺口 D-TK-TK08-03）。
- **SSRF 防护**：`_guarded_http_get` 对下载 URL 做安全 URL、网站访问策略与实际 TCP peer 校验，手动限制重定向；但集中索引拉取 `_load_intellect_index` 直接 `httpx.get(follow_redirects=True)` 并带 6 小时本地缓存/stale fallback（缺口 D-TK-TK08-08）。
- **审计现状**：`append_audit_log` 写空格分隔文本行（时间/动作/技能名/来源:信任级/结论/extra），仅少量动作接入，无锁/轮转/结构化字段，写失败只 debug 日志（缺口 D-TK-TK08-06）。


## 10. 质量安全评审加固（2026-12-22 第二轮）

- **安装/更新快照**：隔离区先复制到私有 staging 快照，再在快照上一次性执行无 symlink 校验、`bundle`↔隔离区完整 sha256 一致性（`bundle_mismatch`）、期望 hash（未显式提供则默认绑定 bundle 完整 sha256）、tier/真实扫描；通过后直接原子移动，避免扫描与复制之间的 TOCTOU；`scan_result` 仅兼容保留且始终重扫。
- **网络请求**：跨 origin 重定向自动剥离 `Authorization`/`Cookie`/`Proxy-Authorization`/`X-Api-Key` 等敏感头；被 SSRF/网站策略拦截或网络失败返回 `None` 时各调用方安全返回空结果，不再崩溃。
- **回滚保护**：`rollback_skill` 先校验 `backup.json`（skill、install_path、sha256、content_hash）与备份 payload，再重新执行 tier/`scan_skill` fail-closed；备份被篡改返回 `backup_rejected` 并记录 deny 审计，当前版本不变；回滚后清理并按最近 3 份 prune。
- **脱敏与限界**：列表输出的 provenance 仅保留 allowlist 字段并脱敏截断；lock `metadata` 递归脱敏并限深/限键/限长；审计额外覆盖 `ghp_`/`github_pat_`/`AKIA`/query `sig=`/`X-Api-Key`/Cookie，`extra` 限界；拒绝事件审计失败会在错误中附加 `; audit_write_failed`。
- **持久化与锁**：manifest 写入失败不再吞掉；`verify_synced_skills` 严格解析 manifest（64-hex、重复键）并返回 `manifest_invalid/manifest_unreadable`；`skill_names=[]` 按空集校验；optional backfill 侧车改原子写、失败跳过；profile 锁按 lock 路径可重入且支持同线程不同 profile 嵌套；`restore_official_optional_skill`/`reset_bundled_skill` 整体持有 profile 锁；更新重构 bundle 前先检查隔离区 symlink。
- **测试**：`tests/test_skills_supply_chain.py` 24 行为用例；全量 pytest 77 passed/1 skipped；Stage C 24/24、Stage B 20/20、Stage A 17/17、发布冒烟 PASS。
- **新增 R6-C-08**：为保持 verify/list 零写盘，不 acquire profile 锁；并发变更瞬间可能观察到短暂漂移，重跑稳定。

## 11. verify/list 并发重试与 `concurrent_modification` 语义（方案 1，2026-12-22）

- **零写盘/无锁**：`verify_hub_skills`、`hub_status_report`/`list_hub_skills`、`verify_synced_skills` 仍不创建 `.hub/.skills.lock`、不写任何文件、不联网；不阻塞写操作。
- **指纹复核**：每次尝试前/后记录 `lock.json`（hub）或 `.bundled_manifest`（sync）的只读指纹 `(size, mtime_ns, inode)`；若结果 `ok` 且指纹未变则立即返回。
- **自动重试**：遇到瞬时漂移（`missing/hash_mismatch/lock_tampered/provenance_mismatch/manifest_mismatch/...`）或指纹变化时，短暂退避后重试（默认最多重试 2 次、间隔 0.05s；可通过 `max_retries`/`retry_delay` 调整）。
- **稳定失败**：重试后仍为稳定漂移则按真实分类返回（如 `hash_mismatch`/`missing`/`provenance_mismatch`），不会把真实篡改误记为并发；`lock_invalid`/`manifest_invalid`/`manifest_unreadable` 在指纹稳定时立即返回。
- **持续并发**：最终一次尝试仍检测到 lock/manifest 指纹变化时，返回 `ok: false`、`status: "concurrent_modification"`、`concurrent_modification: true`，`errors` 含 `concurrent_modification`（并保留 `items`/`summary`/`attempts` 便于诊断）；`verify_synced_skills` 遇到 hub 并发状态时也会显式标明并重试。
- 返回结构新增 `attempts`（实际尝试次数）与 `concurrent_modification`（bool）。`hub_status_report` 稳定漂移条目保持既有输出语义（`ok: true` + 条目状态），仅并发未稳定时置 `ok: false/status: concurrent_modification`。
- **R6-C-08 更新**：由“无锁可能瞬时漂移”收敛为“自动重试+指纹复核；持续并发返回明确 `concurrent_modification`，调用方应短暂重试/退避”；仍不提供严格线性一致快照（只读零写盘契约），但不再把瞬时并发误判为篡改。
