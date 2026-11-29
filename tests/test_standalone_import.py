"""独立安装的冒烟测试：工具层所有模块必须可直接导入。"""

from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("intellect_toolkit", "tools", "python_tool_server", "plugins.web", "plugins.browser")


def iter_modules(package: str):
    module = importlib.import_module(package)
    yield module.__name__
    paths = getattr(module, "__path__", None)
    if not paths:
        return
    for info in pkgutil.walk_packages(paths, prefix=f"{module.__name__}."):
        # `__main__` 会执行 argparse，跳过
        if info.name.endswith(".__main__"):
            continue
        yield info.name


@pytest.mark.parametrize("package", PACKAGES)
def test_package_imports_without_host(package: str):
    failures = []
    for name in iter_modules(package):
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 - 汇总后一次报告
            failures.append(f"{name}: {type(exc).__name__}: {exc}")
    assert not failures, "以下模块无法独立导入：\n" + "\n".join(failures)


def test_tool_server_entrypoint_importable():
    from python_tool_server import create_mcp_server  # noqa: F401
    from python_tool_server.plugin_service import dispatch  # noqa: F401


def test_plugin_service_rejects_bad_input_without_host():
    from python_tool_server.plugin_service import dispatch

    assert dispatch(None)["status"] == 400
    assert dispatch({"plugin": "x"})["status"] == 400


def test_plugin_service_requires_host_auth():
    from python_tool_server.plugin_service import dispatch

    request = {
        "plugin": "x",
        "service": "s",
        "action": "a",
        "payload": {},
        "context": {},
        "domain": None,
    }
    assert dispatch(request)["status"] == 403
