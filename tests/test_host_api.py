"""宿主能力层（S-2）的守卫测试。

两类断言：
1. 清单漂移：源码里出现的宿主模块必须都在 `HOST_MODULES`，反之亦然；
2. 行为：独立环境下访问宿主模块抛 `HostCapabilityUnavailable`，主程序环境不受影响。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from intellect_toolkit import host_api

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIRS = ("intellect_toolkit", "tools", "python_tool_server", "plugins")
HOST_IMPORT = re.compile(
    r"^\s*(?:from|import)\s+((?:agent|intellect_platform|intellect_cli|cron|providers|plugins\.platforms)(?:\.[a-zA-Z0-9_]+)*)",
    re.MULTILINE,
)


def _scan_host_modules() -> set[str]:
    found: set[str] = set()
    for directory in SOURCE_DIRS:
        for path in (ROOT / directory).rglob("*.py"):
            found.update(HOST_IMPORT.findall(path.read_text(encoding="utf-8")))
    return found


def test_registry_covers_all_imports():
    """源码新增宿主依赖时必须同步清单，否则独立模式会漏掉诊断。"""
    missing = _scan_host_modules() - host_api.HOST_MODULES
    assert not missing, f"未登记的宿主模块：{sorted(missing)}"


def test_registry_has_no_stale_entries():
    stale = host_api.HOST_MODULES - _scan_host_modules()
    assert not stale, f"清单中已不再被引用的模块：{sorted(stale)}"


def test_require_raises_typed_error_when_host_missing():
    if host_api.host_available():
        pytest.skip("主程序可用，独立模式断言不适用")
    with pytest.raises(host_api.HostCapabilityUnavailable) as exc:
        host_api.require("intellect_platform.status")
    assert exc.value.code == "HOST_CAPABILITY_UNAVAILABLE"
    assert "intellect_platform.status" in str(exc.value)


def test_guard_is_noop_when_host_available():
    if not host_api.host_available():
        pytest.skip("独立环境，无主程序可探测")
    assert host_api.install(force=True) is False


def test_standalone_process_gets_actionable_error():
    """子进程模拟独立安装：import tools 不炸，碰宿主模块给可读错误。"""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    env.pop("INTELLECT_TOOLKIT_NO_HOST_GUARD", None)
    # 主程序若在当前解释器的 sys.path 上，该用例无意义。
    probe = "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('intellect_cli') else 1)"
    if subprocess.run([sys.executable, "-c", probe], env=env).returncode == 0:
        pytest.skip("解释器可导入主程序，无法模拟独立环境")

    code = (
        "import tools\n"
        "try:\n"
        "    import intellect_platform.status\n"
        "except Exception as exc:\n"
        "    assert type(exc).__name__ == 'HostCapabilityUnavailable', type(exc).__name__\n"
        "    assert 'HOST' not in str(exc) or '主程序' in str(exc)\n"
        "else:\n"
        "    raise SystemExit('expected HostCapabilityUnavailable')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr
