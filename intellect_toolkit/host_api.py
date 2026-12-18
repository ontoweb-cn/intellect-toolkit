"""宿主能力层：把「工具层 → 主程序」的反向依赖收敛到一处。

背景
----
独立工程化之前，`tools/` 里 35 个文件会惰性 import 主程序的 52 个模块
（`gateway.*` / `agent.*` / `intellect_cli.*` / `cron` / `providers`）。这些
import 全在函数体内，所以独立安装时**导入**不会失败，但**调用**会抛
`ModuleNotFoundError`，错误信息指向一个用户无法理解的内部模块名。

本模块做三件事：

1. `HOST_MODULES`：反向依赖的完整清单（也是漂移守卫的比对基准）；
2. `host_available()` / `require(module)`：显式能力探测；
3. `install()`：仅当主程序**不可用**时，为清单内模块注册导入守卫，把
   `ModuleNotFoundError` 转成带处置建议的 `HostCapabilityUnavailable`。

主程序环境（`intellect_cli` 可导入）下 `install()` 是 no-op，不改变任何
现有行为。独立环境可用 `INTELLECT_TOOLKIT_NO_HOST_GUARD=1` 关闭守卫以便排查。
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import os
import sys
import threading
from typing import Iterable

__all__ = [
    "HOST_MODULES",
    "HostCapabilityUnavailable",
    "host_available",
    "require",
    "install",
    "is_installed",
]

# 反向依赖清单：由
#   grep -rhoE '(from|import) (agent|intellect_platform|intellect_cli|cron|providers|plugins\.platforms)(\.[a-zA-Z0-9_]+)*' \
#     tools/ python_tool_server/ plugins/ intellect_toolkit/ --include='*.py' \
#   | sed -E 's/^(from|import) //' | sort -u
# 生成；`tests/test_host_api.py::test_registry_covers_all_imports` 守卫漂移。
HOST_MODULES: frozenset[str] = frozenset(
    {
        "agent.agents",
        "agent.async_utils",
        "agent.credential_pool",
        "agent.display",
        "agent.i18n",
        "agent.image_gen_registry",
        "agent.image_routing",
        "agent.lsp",
        "agent.lsp.range_shift",
        "agent.lsp.reporter",
        "agent.lsp.servers",
        "agent.membership",
        "agent.models_dev",
        "agent.portal_tags",
        "agent.prompt_builder",
        "agent.quota",
        "agent.skill_preprocessing",
        "agent.storage",
        "agent.storage.postgres_backend",
        "agent.transcription_registry",
        "agent.tts_registry",
        "agent.video_gen_registry",
        "cron",
        "intellect_cli",
        "intellect_cli.auth",
        "intellect_cli.dep_ensure",
        "intellect_cli.env_loader",
        "intellect_cli.intellect_auth_account",
        "intellect_cli.plugins",
        "intellect_cli.profiles",
        "intellect_cli.runtime_provider",
        "intellect_cli.wiki_guard",
        "intellect_platform.channel_directory",
        "intellect_platform.config",
        "intellect_platform.mirror",
        "intellect_platform.platform_registry",
        "intellect_platform.platforms.base",
        "intellect_platform.platforms.signal_rate_limit",
        "intellect_platform.platforms.yuanbao_sticker",
        "intellect_platform.runtime_bridge",
        "intellect_platform.status",
        "plugins.platforms.bluebubbles.adapter",
        "plugins.platforms.feishu.adapter",
        "plugins.platforms.matrix.adapter",
        "plugins.platforms.slack.adapter",
        "plugins.platforms.telegram.adapter",
        "plugins.platforms.wecom.adapter",
        "plugins.platforms.weixin.adapter",
        "plugins.platforms.yuanbao.adapter",
        "providers",
    }
)

_HOST_ROOT = "intellect_cli"


class HostCapabilityUnavailable(ImportError, RuntimeError):
    """独立模式下访问了主程序专属能力。

    同时继承 `ImportError`，让既有的 `try: from gateway... except ImportError:`
    降级分支保持原语义；`code` 与网关侧能力缺失码同形，便于统一映射为 503。
    """

    code = "HOST_CAPABILITY_UNAVAILABLE"

    def __init__(self, module: str, detail: str = "") -> None:
        self.module = module
        message = (
            f"该能力由 Intellect 主程序提供（{module}），当前为独立工具层环境。"
            "请安装主程序，或在独立模式下改用不依赖宿主的工具。"
        )
        if detail:
            message = f"{message} {detail}"
        super().__init__(message)


_bypass = threading.local()


def _lookup(module: str) -> bool:
    """绕过自身守卫做真实探测，避免 `install()` 被自己的 finder 拦截。"""
    previous = getattr(_bypass, "on", False)
    _bypass.on = True
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, AttributeError, ValueError):
        return False
    finally:
        _bypass.on = previous


def host_available() -> bool:
    """主程序是否可导入（以 `intellect_cli` 为锚点）。"""
    return _lookup(_HOST_ROOT)


def require(module: str) -> None:
    """显式能力断言：主程序模块不可用时抛 `HostCapabilityUnavailable`。"""
    if not _lookup(module):
        raise HostCapabilityUnavailable(module)


def _module_available(module: str) -> bool:
    return _lookup(module)


# 父包也要拦截：清单只登记用到的子模块，若只拦子模块，用户会先撞上
# ModuleNotFoundError，看不到处置建议。
_ROOTS = ("agent", "intellect_platform", "intellect_cli", "cron", "providers", "plugins.platforms")


def _matches(fullname: str) -> bool:
    return fullname in HOST_MODULES or any(
        fullname == root or fullname.startswith(f"{root}.") for root in _ROOTS
    )


class _HostImportGuard(importlib.abc.MetaPathFinder):
    """把宿主模块的 ModuleNotFoundError 转成可诊断的领域错误。"""

    def find_spec(self, fullname, path=None, target=None):  # noqa: D401
        if getattr(_bypass, "on", False) or not _matches(fullname):
            return None
        # 让真实 finder 有机会命中（例如主程序以 namespace/zip 形式存在），
        # 只有确实找不到时才改写错误。
        for finder in sys.meta_path:
            if finder is self or not hasattr(finder, "find_spec"):
                continue
            try:
                spec = finder.find_spec(fullname, path, target)
            except (ImportError, AttributeError, ValueError):
                continue
            if spec is not None:
                return None
        raise HostCapabilityUnavailable(fullname)


_guard_lock = threading.Lock()
_guard_installed = False


def install(force: bool = False) -> bool:
    """独立环境下安装导入守卫；主子程序环境或显式关闭时返回 False。"""
    global _guard_installed
    if os.environ.get("INTELLECT_TOOLKIT_NO_HOST_GUARD") == "1":
        return False
    if not force and host_available():
        return False
    with _guard_lock:
        if _guard_installed:
            return False
        sys.meta_path.insert(0, _HostImportGuard())
        _guard_installed = True
        return True


def is_installed() -> bool:
    return _guard_installed


def _reset_for_tests() -> None:
    """仅供测试：卸载守卫，避免污染同进程的后续用例。"""
    global _guard_installed
    with _guard_lock:
        sys.meta_path[:] = [f for f in sys.meta_path if not isinstance(f, _HostImportGuard)]
        _guard_installed = False
