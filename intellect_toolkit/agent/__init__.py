"""``agent/`` 共享内核子集（S3 迁出）。

这里放的是被 ``tools/``、``python_tool_server/`` 与 provider 插件在**模块级**
依赖的模块——它们不是 Agent 循环的一部分，必须随 toolkit 一起分发，否则
wheel 无法在无主程序的环境（Rust 容器）里运行。

主仓 ``agent/<name>.py`` 保留同名模块别名 shim（``sys.modules`` 指向本包内
对应模块），因此两侧始终解析到同一 module 对象。

本 ``__init__`` 不导入任何子模块：``intellect_toolkit.config`` 依赖
``intellect_toolkit.agent.skill_utils``，预导入会造成循环。
"""

__all__ = [
    "browser_provider",
    "browser_registry",
    "file_safety",
    "redact",
    "skill_utils",
    "video_gen_provider",
    "web_search_provider",
]
