"""intellect-toolkit：可独立安装的工具层。

承载 `tools/` + `python_tool_server/` 运行时所需的最小能力，不含 Agent 循环、
provider registry、OAuth 凭据刷新、HTTP/SSE 服务、DB schema、memory、TUI/WebUI。

当前模块：
- `aux_llm`：旁路 LLM 注入点与内置最小实现（S1）
- `config` / `colors` / `default_soul` / `secret_prompt`：配置与展示基础件（S2）
- `_subprocess_compat`：跨平台子进程细节（S2，内部模块，不对外导出）
- `agent`：原 `agent/` 中与工具层共享的 7 个模块（S3，主仓留同名模块别名 shim）
- `compiled_plugins`：编译发布的插件索引（S3，工具发现无法离开它）
- `cron_jobs`：cron 作业存储（S3，`tools/cronjob_tools.py` 直接依赖）
- `toolsets` / `intellect_constants` / `intellect_time` / `utils`：原主仓 4 个
  根模块（INV-8，顶层模块单归属；主仓不再保留同名 `.py`）
"""

__all__ = [
    "agent",
    "aux_llm",
    "colors",
    "compiled_plugins",
    "config",
    "cron_jobs",
    "default_soul",
    "host_api",
    "intellect_constants",
    "intellect_time",
    "secret_prompt",
    "toolsets",
    "utils",
]

from . import host_api  # noqa: E402

# 独立环境下安装宿主导入守卫；主程序环境下为 no-op（见 host_api.install）。
host_api.install()
