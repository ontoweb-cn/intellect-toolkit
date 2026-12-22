# hermes-toolkit-contracts 跨仓契约样例（toolkit 侧镜像）

模块：R6 清单第 4 项「跨仓契约样例镜像与校验」。

本目录是 `intellect-team/tests/e2e-tests/fixtures/hermes-team-contracts/` 的逐字节镜像；toolkit 侧测试只读取本目录，不依赖 team 仓绝对路径。

## 文件

- `tool_metadata.v1.json`、`auto_load.v1.json`、`result_metadata.v1.json`、`plugin_reload_events.v1.json`、`versions.json`、`SHA256SUMS`：冻结契约样例与校验和。
- `check_contracts.sh`：校验文件存在、checksums、JSON shape、版本配对（含不匹配负向探针）及与 team 侧镜像逐字节一致。

## 镜像规则与复跑

- 对端镜像：`intellect-team/tests/e2e-tests/fixtures/hermes-team-contracts/`（可用 `CONTRACT_MIRROR_DIR` 覆盖）。
- 单仓 CI 在对端缺失时输出 `SKIP` 记 R6；双仓联调/发版前使用 `REQUIRE_CONTRACT_MIRROR=1` 强制校验。
- 复跑：
  ```bash
  bash tests/e2e-tests/fixtures/hermes-toolkit-contracts/check_contracts.sh
  REQUIRE_CONTRACT_MIRROR=1 bash tests/e2e-tests/fixtures/hermes-toolkit-contracts/check_contracts.sh
  ```
