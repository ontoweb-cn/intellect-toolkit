# intellect-toolkit

Intellect 工具层的独立工程：工具注册表、MCP 工具服务、配置与安全基础件，以及随包分发的
web / browser provider 插件。它可以脱离主程序单独安装与运行，也可以作为主程序的依赖被装配。

## 定位

| 维度 | 说明 |
|---|---|
| 提供 | `tools/`（工具实现与注册表）、`python_tool_server/`（MCP stdio 服务）、`intellect_toolkit/`（配置、cron、插件最小宿主等基础件）、`plugins/web/*`、`plugins/browser/*` |
| 不提供 | Agent 循环、provider registry、OAuth 凭据刷新、HTTP/SSE 网关、DB schema、memory、TUI/WebUI |
| 与主仓关系 | 主仓 `intellect-team` 以 `intellect-toolkit>=0.7.3,<0.8` 依赖本工程；两个 wheel 必须同装（D-TK5=A） |
| 发布形态 | 独立仓库、独立 wheel；版本号沿用主程序主版本号（与 `intellect-team` 的 `[project].version` 同步） |

## 安装

```bash
uv pip install -e ".[dev]"     # 开发
uv build                        # 产出 dist/intellect_toolkit-0.7.3-*.whl
```

要求 Python `>=3.12,<3.14`。

## 运行

```bash
# MCP stdio 服务（全部工具）
python -m python_tool_server

# 只暴露某个 toolset
python -m python_tool_server --toolset file,terminal

# 忽略 check_fn，暴露全部（供 Rust agent 使用）
python -m python_tool_server --expose-all

# 安装后的等价入口
intellect-tool-server
```

## 宿主能力边界（S-2）

工具层有 35 个文件会按需使用主程序能力（`gateway.*` / `agent.*` / `intellect_cli.*`，
共 52 个模块）。这些 import 全部在函数体内，因此：

- **独立安装时导入不会失败**；
- 只有真正调用到宿主专属工具时，才会通过 `intellect_toolkit.host_api` 抛出
  `HostCapabilityUnavailable`（`code = HOST_CAPABILITY_UNAVAILABLE`），并附带处置建议。

```python
from intellect_toolkit import host_api

host_api.host_available()          # 主程序是否可导入
host_api.require("gateway.session_context")   # 不可用时抛领域错误
host_api.HOST_MODULES              # 反向依赖清单（漂移守卫的基准）
```

环境变量：

| 变量 | 作用 |
|---|---|
| `INTELLECT_TOOLKIT_NO_HOST_GUARD=1` | 关闭导入守卫，保留原始 `ModuleNotFoundError`，便于排查 |

新增宿主依赖时必须同步 `host_api.HOST_MODULES`，否则
`tests/test_host_api.py::test_registry_covers_all_imports` 会失败。

## 目录结构

```
intellect_toolkit/     基础件（config / cron_jobs / plugin_host / host_api …）
tools/                 工具实现与 registry
python_tool_server/    MCP stdio 服务与插件服务入口
plugins/web/           web search provider（随包分发）
plugins/browser/       browser provider（随包分发）
tests/                 独立安装冒烟测试与宿主边界守卫
```

## 开发

```bash
uv run pytest -q
```

## 版本配对

主仓 `[tool.intellect.toolkit] version-range` 是配对区间的唯一真值；
本仓 `pyproject.toml` 的 `version` 变更需与主仓同步，主仓由
`tests/scripts/test_toolkit_boundary.py` 守卫。
