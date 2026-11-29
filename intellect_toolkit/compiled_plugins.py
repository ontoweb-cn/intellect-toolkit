"""编译发布的插件模块索引；源码安装与用户扩展保持原有加载行为。"""
import importlib
import os
from pathlib import Path
import sys
import types


def registry():
    """索引只在发布构建中生成；索引内部导入失败不能伪装成源码模式。"""
    try:
        return importlib.import_module("intellect_compiled_registry")
    except ModuleNotFoundError as exc:
        if exc.name != "intellect_compiled_registry":
            raise
        return None


def module_name(path):
    """仅映射编译资源根目录下的文件，不截获用户插件的同名文件。"""
    index = registry()
    if index is None:
        return None
    roots = []
    if os.environ.get("INTELLECT_BUNDLED_PLUGINS"):
        roots.append(Path(os.environ["INTELLECT_BUNDLED_PLUGINS"]))
    package = sys.modules.get("plugins")
    if package is not None and getattr(package, "__file__", None):
        roots.append(Path(package.__file__).parent)
    for root in roots:
        try:
            relative = Path(path).resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            continue
        if relative in index.PLUGIN_MODULES:
            return index.PLUGIN_MODULES[relative]
    return None


def exists(path):
    """兼容编译模块的发现判断，不要求交付虚假的空 Python 源文件。"""
    return Path(path).exists() or module_name(path) is not None


def load(path, alias=None):
    """导入编译模块并保留旧命名空间别名，相对导入仍由真实包处理。"""
    name = module_name(path)
    if name is None:
        return None
    module = importlib.import_module(name)
    if alias:
        # 兼容旧的 intellect_plugins 命名空间，父包也必须存在；真实相对导入
        # 仍使用规范化包名，避免同一插件以两套名称重复执行注册副作用。
        parts = alias.split(".")
        for i in range(1, len(parts)):
            parent = ".".join(parts[:i])
            if parent not in sys.modules:
                namespace = types.ModuleType(parent)
                namespace.__path__ = []
                namespace.__package__ = parent
                sys.modules[parent] = namespace
        sys.modules[alias] = module
    return module
