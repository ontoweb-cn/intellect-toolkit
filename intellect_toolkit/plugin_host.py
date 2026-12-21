"""最小插件宿主（standalone 模式）
=====================================

工具层被单独安装（Rust 容器 / 独立 wheel）时没有 ``intellect_cli.plugins``。
没有宿主，随包分发的 web / browser provider 插件就永远不会执行
``register(ctx)``，于是 ``web_search`` / ``web_extract`` / ``browser_*``
虽然注册在工具表里，运行时却找不到任何后端。

本模块提供：随包插件的最小发现与加载，以及一个只依赖 toolkit 的
:class:`PluginContext`。它**不是**主程序 PluginManager 的替代品：

- 只扫描随包分发的 ``plugins/``（``INTELLECT_BUNDLED_PLUGINS`` 可覆盖），
  不处理用户目录、项目目录与 entry-point 插件；
- 只自动加载 ``kind: backend`` / ``kind: platform`` 的插件（与主程序
  「随包后端自动加载」规则一致），其余 kind 需要 ``plugins.enabled``
  配置，留给主程序；
- 不派发生命周期 hook、不注册 slash / CLI 命令、不加载 memory /
  RAG / model-provider 子系统。

主程序在 sys.path 上时，:func:`discover_plugins` /
:func:`ensure_plugins_discovered` 直接委托给它，行为与改造前完全一致；
只有主程序缺失时才启用最小宿主。两侧 ``PluginContext`` 的公开方法集合
由 ``tests/tools/test_toolkit_plugin_host.py`` 做契约守卫。
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

logger = logging.getLogger(__name__)

# 随包插件自动加载的 kind 集合 —— 与 intellect_cli/plugins.py 的
# `manifest.source == "bundled" and manifest.kind in {"backend", "platform"}`
# 规则保持一致。
_AUTO_LOAD_KINDS = frozenset({"backend", "platform"})


def get_bundled_plugins_dir() -> Optional[Path]:
    """返回随包插件目录；不存在时返回 None。

    与主程序同名函数同语义：``INTELLECT_BUNDLED_PLUGINS`` 优先（打包安装 /
    Nix store），否则取本模块上一级目录（源码布局是仓库根，wheel 安装是
    site-packages）。
    """
    override = os.getenv("INTELLECT_BUNDLED_PLUGINS")
    if override:
        return Path(override)
    candidate = Path(__file__).resolve().parent.parent / "plugins"
    return candidate if candidate.is_dir() else None


@dataclass
class PluginManifest:
    """``plugin.yaml`` 的子集字段 —— 与主程序 PluginManifest 同名对齐。"""

    name: str = ""
    version: str = ""
    description: str = ""
    author: str = ""
    requires_env: List[str] = field(default_factory=list)
    provides_tools: List[str] = field(default_factory=list)
    provides_hooks: List[str] = field(default_factory=list)
    provides_commands: List[str] = field(default_factory=list)
    legacy_names: List[str] = field(default_factory=list)
    source: str = "bundled"
    path: str = ""
    kind: str = "backend"
    key: str = ""
    # Stage A manifest v2 fields.
    schema_version: int = 1
    tier: str = "community"
    sha256: str = ""
    capabilities: List[str] = field(default_factory=list)
    config_schema: dict = field(default_factory=dict)
    requires_dependencies: List[str] = field(default_factory=list)
    min_host_version: str = ""
    data_flow: List[str] = field(default_factory=list)
    default: bool = True


@dataclass
class LoadedPlugin:
    """单个插件的加载结果（最小字段集，供日志与排查使用）。"""

    manifest: PluginManifest
    module: Any = None
    tools_registered: List[str] = field(default_factory=list)
    hooks_registered: List[str] = field(default_factory=list)
    enabled: bool = False
    status: Optional[str] = None
    error: Optional[str] = None


def _coerce_str_list(value: Any) -> List[str]:
    """``str`` / ``list`` / ``None`` → ``List[str]``（与主程序同口径）。"""
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple, set)):
        return []
    return [str(v).strip() for v in value if str(v).strip()]


def _parse_manifest(
    manifest_file: Path,
    plugin_dir: Path,
    key: str,
    *,
    root: Path | None = None,
    source_default: str = "community",
    explicit_external: bool = False,
) -> Optional[PluginManifest]:
    try:
        import yaml
    except ImportError:  # pragma: no cover - pyyaml 是 toolkit 基础依赖
        logger.warning("PyYAML 未安装，无法读取 %s", manifest_file)
        return None
    try:
        data = yaml.safe_load(manifest_file.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("解析 %s 失败：%s", manifest_file, exc)
        return None
    if not isinstance(data, dict):
        return None
    from intellect_toolkit.plugin_validate import validate_plugin_dir

    norm, errors = validate_plugin_dir(
        plugin_dir,
        root=root or plugin_dir.parent,
        explicit_external=explicit_external,
        source_default=source_default,
        data=data,
    )
    if errors or norm is None:
        logger.warning(
            "插件清单校验失败 %s: %s",
            manifest_file.name,
            "; ".join(errors or ["invalid manifest"]),
        )
        return None
    kind = norm.get("kind") or "backend"
    source = "bundled" if norm.get("tier") == "official" else str(norm.get("tier") or "community")
    return PluginManifest(
        name=norm.get("name") or plugin_dir.name,
        version=norm.get("version", ""),
        description=norm.get("description", ""),
        author=norm.get("author", ""),
        requires_env=_coerce_str_list(norm.get("requires_env")),
        provides_tools=_coerce_str_list(norm.get("provides_tools")),
        provides_hooks=_coerce_str_list(norm.get("provides_hooks")),
        provides_commands=_coerce_str_list(norm.get("provides_commands")),
        legacy_names=_coerce_str_list(norm.get("legacy_names")),
        source=source,
        path=str(plugin_dir),
        kind=str(kind),
        key=key,
        schema_version=int(norm.get("schema_version", 2)),
        tier=str(norm.get("tier") or "community"),
        sha256=str(norm.get("sha256") or ""),
        capabilities=list(norm.get("capabilities") or []),
        config_schema=dict(norm.get("config_schema") or {}),
        requires_dependencies=list(norm.get("requires_dependencies") or []),
        min_host_version=str(norm.get("min_host_version") or ""),
        data_flow=list(norm.get("data_flow") or []),
        default=bool(norm.get("default", True)),
    )


# ---------------------------------------------------------------------------
# PluginContext
# ---------------------------------------------------------------------------


class PluginContext:
    """交给插件 ``register(ctx)`` 的最小宿主门面。

    公开方法与主程序 :class:`intellect_cli.plugins.PluginContext` 同名同签名；
    依赖主程序子系统的部分在独立模式下记录一条 warning 后返回（插件不会因为
    宿主能力缺失而导入失败）。
    """

    def __init__(self, manifest: PluginManifest, host: "MinimalPluginHost"):
        self.manifest = manifest
        self._host = host

    # -- 宿主共享资源 --------------------------------------------------------

    @property
    def host_pools(self) -> Dict[str, ThreadPoolExecutor]:
        return self._host.host_pools

    @property
    def llm(self) -> Any:
        """独立模式没有宿主托管模型，访问即抛 ``FeatureUnavailable``。"""
        from tools.lazy_deps import FeatureUnavailable

        raise FeatureUnavailable(
            "plugin_llm",
            ("main_program",),
            "plugin LLM access requires the main program (ctx.llm is unavailable "
            "in standalone toolkit mode)",
        )

    # -- 工具注册 ------------------------------------------------------------

    def register_tool(
        self,
        name: str,
        toolset: str,
        schema: dict,
        handler: Callable,
        check_fn: Callable | None = None,
        requires_env: list | None = None,
        is_async: bool = False,
        description: str = "",
        emoji: str = "",
        override: bool = False,
    ) -> None:
        from tools.registry import registry

        registry.register(
            name=name,
            toolset=toolset,
            schema=schema,
            handler=handler,
            check_fn=check_fn,
            requires_env=requires_env,
            is_async=is_async,
            description=description,
            emoji=emoji,
            override=override,
        )
        self._host.tool_names.add(name)
        logger.debug("插件 %s 注册工具：%s", self.manifest.name, name)

    # -- provider 注册（独立模式的核心用途）---------------------------------

    def register_web_search_provider(self, provider) -> None:
        from intellect_toolkit.agent.web_search_provider import WebSearchProvider
        from intellect_toolkit.agent.web_search_registry import (
            register_provider as _register_web_provider,
        )

        if not isinstance(provider, WebSearchProvider):
            logger.warning(
                "插件 '%s' 注册的 web provider 未继承 WebSearchProvider，已忽略。",
                self.manifest.name,
            )
            return
        _register_web_provider(provider)
        logger.info("插件 '%s' 注册 web provider：%s", self.manifest.name, provider.name)

    def register_browser_provider(self, provider) -> None:
        from intellect_toolkit.agent.browser_provider import BrowserProvider
        from intellect_toolkit.agent.browser_registry import (
            register_provider as _register_browser_provider,
        )

        if not isinstance(provider, BrowserProvider):
            logger.warning(
                "插件 '%s' 注册的 browser provider 未继承 BrowserProvider，已忽略。",
                self.manifest.name,
            )
            return
        _register_browser_provider(provider)
        logger.info("插件 '%s' 注册 browser provider：%s", self.manifest.name, provider.name)

    # -- hook / 命令注册（记录但不派发）-------------------------------------

    def register_hook(self, hook_name: str, callback: Callable) -> None:
        self._host.hooks.setdefault(hook_name, []).append(callback)
        logger.debug("插件 %s 注册 hook：%s（独立模式不派发）", self.manifest.name, hook_name)

    def register_command(
        self,
        name: str,
        handler: Callable,
        description: str = "",
        args_hint: str = "",
    ) -> None:
        self._host.commands[name.lower().strip().lstrip("/")] = {
            "handler": handler,
            "description": description,
            "plugin": self.manifest.name,
        }
        logger.debug("插件 %s 注册 slash 命令 /%s（独立模式不派发）", self.manifest.name, name)

    def register_cli_command(
        self,
        name: str,
        help: str,
        setup_fn: Callable,
        handler_fn: Callable | None = None,
        description: str = "",
    ) -> None:
        self._host.cli_commands[name] = {
            "help": help,
            "description": description,
            "setup_fn": setup_fn,
            "handler_fn": handler_fn,
            "plugin": self.manifest.name,
        }
        logger.debug("插件 %s 注册 CLI 命令 %s（独立模式不派发）", self.manifest.name, name)

    # -- 工具派发 ------------------------------------------------------------

    def dispatch_tool(self, tool_name: str, args: dict, **kwargs) -> str:
        from tools.registry import registry

        return registry.dispatch(tool_name, args, **kwargs)

    # -- 独立模式不支持的主程序子系统 ---------------------------------------

    def inject_message(self, content: str, role: str = "user") -> bool:
        self._unsupported("inject_message", "没有会话可注入（独立模式无 agent 循环）")
        return False

    def register_context_engine(self, engine) -> None:
        self._unsupported("register_context_engine", "上下文引擎属于主程序")

    def register_image_gen_provider(self, provider) -> None:
        self._unsupported("register_image_gen_provider", "image_gen 注册表属于主程序")

    def register_video_gen_provider(self, provider) -> None:
        self._unsupported("register_video_gen_provider", "video_gen 注册表属于主程序")

    def register_tts_provider(self, provider) -> None:
        self._unsupported("register_tts_provider", "TTS 注册表属于主程序")

    def register_transcription_provider(self, provider) -> None:
        self._unsupported("register_transcription_provider", "STT 注册表属于主程序")

    def register_platform(
        self,
        name: str,
        label: str,
        adapter_factory: Callable,
        check_fn: Callable,
        validate_config: Callable | None = None,
        required_env: list | None = None,
        install_hint: str = "",
        **entry_kwargs: Any,
    ) -> None:
        self._unsupported("register_platform", "gateway 平台适配器属于主程序")

    def register_auxiliary_task(
        self,
        key: str,
        *,
        display_name: str,
        description: str,
        defaults: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._unsupported("register_auxiliary_task", "辅助模型任务路由属于主程序")

    def register_skill(self, name: str, path: Path, description: str = "") -> None:
        self._unsupported("register_skill", "插件技能索引属于主程序")

    def _unsupported(self, method: str, detail: str) -> None:
        logger.warning(
            "插件 '%s' 调用了 %s()，独立模式不支持：%s。已忽略。",
            self.manifest.name,
            method,
            detail,
        )


# ---------------------------------------------------------------------------
# MinimalPluginHost
# ---------------------------------------------------------------------------


class MinimalPluginHost:
    """扫描随包 ``plugins/`` 并调用 ``register(ctx)`` 的最小加载器。"""

    def __init__(self) -> None:
        self.plugins: Dict[str, LoadedPlugin] = {}
        self.hooks: Dict[str, List[Callable]] = {}
        self.commands: Dict[str, Dict[str, Any]] = {}
        self.cli_commands: Dict[str, Dict[str, Any]] = {}
        self.tool_names: Set[str] = set()
        self._discovered = False
        self._pools: Dict[str, ThreadPoolExecutor] = {}
        self._pools_lock = threading.Lock()

    # -- 共享线程池 ----------------------------------------------------------

    @property
    def host_pools(self) -> Dict[str, ThreadPoolExecutor]:
        with self._pools_lock:
            if not self._pools:
                for key, workers in (
                    ("host_cpu_pool", min(4, os.cpu_count() or 1)),
                    ("host_io_pool", 8),
                    ("host_thread_pool", 4),
                ):
                    self._pools[key] = ThreadPoolExecutor(
                        max_workers=workers, thread_name_prefix=key
                    )
            return dict(self._pools)

    def shutdown_pools(self) -> None:
        with self._pools_lock:
            for pool in self._pools.values():
                pool.shutdown(wait=False)
            self._pools.clear()

    # -- 发现与加载 ----------------------------------------------------------

    def discover_and_load(self, force: bool = False) -> None:
        if self._discovered and not force:
            return
        if force:
            self.plugins.clear()
            self.hooks.clear()
            self.commands.clear()
            self.cli_commands.clear()
            self.tool_names.clear()
        self._discovered = True

        root = get_bundled_plugins_dir()
        if root is None:
            logger.debug("未找到随包插件目录，跳过插件发现")
            return

        for manifest in self._scan(root):
            if manifest.kind not in _AUTO_LOAD_KINDS:
                logger.debug(
                    "跳过插件 '%s'（kind=%s，需要主程序的 plugins.enabled）",
                    manifest.key,
                    manifest.kind,
                )
                continue
            self._load(manifest, root)

        if self.plugins:
            logger.info(
                "随包插件发现完成：%d 个，%d 个已加载",
                len(self.plugins),
                sum(1 for p in self.plugins.values() if p.enabled),
            )

    def _scan(self, root: Path) -> List[PluginManifest]:
        """支持 flat（``<root>/<name>/plugin.yaml``）与 category
        （``<root>/<category>/<name>/plugin.yaml``）两种布局。"""
        bundled_root = (Path(__file__).resolve().parent.parent / "plugins").resolve()
        try:
            is_bundled = root.resolve() == bundled_root
        except OSError:
            is_bundled = False
        source_default = "bundled" if is_bundled else "community"
        manifests: List[PluginManifest] = []
        for entry in sorted(root.iterdir()):
            if not entry.is_dir() or entry.name.startswith((".", "_")):
                continue
            flat = entry / "plugin.yaml"
            if flat.is_file():
                manifest = _parse_manifest(
                    flat, entry, entry.name, root=root, source_default=source_default
                )
                if manifest is not None:
                    manifests.append(manifest)
                continue
            for sub in sorted(entry.iterdir()):
                nested = sub / "plugin.yaml"
                if sub.is_dir() and nested.is_file():
                    manifest = _parse_manifest(
                        nested,
                        sub,
                        f"{entry.name}/{sub.name}",
                        root=root,
                        source_default=source_default,
                    )
                    if manifest is not None:
                        manifests.append(manifest)
        return manifests

    @staticmethod
    def _sanitize_error(exc: Exception, root: Path) -> str:
        msg = f"{type(exc).__name__}: {exc}"
        try:
            msg = msg.replace(str(root.resolve()), "<plugin_root>")
            msg = msg.replace(str(root), "<plugin_root>")
        except Exception:
            pass
        return msg[:500]

    def _rollback_tools(self, before: Set[str]) -> None:
        # A failed plugin must not leave partially registered tools/hooks.
        extra = set(self.tool_names) - before
        if extra:
            try:
                from tools.registry import registry
                for name in extra:
                    registry.deregister(name)
            except Exception:
                pass
            self.tool_names.difference_update(extra)

    def _load(self, manifest: PluginManifest, root: Path) -> None:
        loaded = LoadedPlugin(manifest=manifest)
        key = manifest.key or manifest.name
        before = set(self.tool_names)
        try:
            module = self._import_plugin_module(Path(manifest.path), root)
        except ImportError as exc:
            # wheel 未携带该插件的代码，或插件依赖的第三方 SDK 未安装。
            loaded.status = "skipped_not_packaged"
            loaded.error = self._sanitize_error(exc, root)
            logger.debug("跳过插件 '%s'：%s", key, loaded.error)
            self.plugins[key] = loaded
            return
        except Exception as exc:  # noqa: BLE001
            self._rollback_tools(before)
            loaded.status = "failed"
            loaded.error = self._sanitize_error(exc, root)
            logger.warning("插件 '%s' 导入失败：%s", key, loaded.error)
            self.plugins[key] = loaded
            return

        loaded.module = module
        register_fn = getattr(module, "register", None)
        if register_fn is None:
            loaded.status = "skipped_no_register"
            logger.debug("插件 '%s' 没有 register()，跳过", key)
            self.plugins[key] = loaded
            return

        try:
            register_fn(PluginContext(manifest, self))
        except Exception as exc:  # noqa: BLE001
            self._rollback_tools(before)
            loaded.status = "failed"
            loaded.error = self._sanitize_error(exc, root)
            logger.warning("插件 '%s' 的 register() 失败：%s", key, loaded.error)
            self.plugins[key] = loaded
            return

        loaded.tools_registered = sorted(self.tool_names - before)
        loaded.enabled = True
        loaded.status = "loaded"
        logger.debug("插件 '%s' 已加载（%d 个工具）", key, len(loaded.tools_registered))
        self.plugins[key] = loaded

    def _import_plugin_module(self, plugin_dir: Path, root: Path):
        """按点分包名导入插件模块（``plugins.web.exa``）。

        路径不在可导入包内时回退到按文件加载，模块名加 ``intellect_toolkit_plugins.``
        前缀避免与主机模块冲突。
        """
        try:
            rel = plugin_dir.relative_to(root.parent)
        except ValueError:
            rel = None
        if rel is not None and rel.parts and all(p.isidentifier() for p in rel.parts):
            return importlib.import_module(".".join(rel.parts))

        slug = f"{root.name}__{plugin_dir.name}" if plugin_dir.parent == root else (
            f"{root.name}__{plugin_dir.parent.name}__{plugin_dir.name}"
        )
        module_name = f"intellect_toolkit_plugins.{slug}"
        init_file = plugin_dir / "__init__.py"
        spec = importlib.util.spec_from_file_location(
            module_name, init_file, submodule_search_locations=[str(plugin_dir)]
        )
        if spec is None or spec.loader is None:
            raise ImportError(f"无法为 {init_file} 构造模块 spec")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module


# ---------------------------------------------------------------------------
# 模块级入口
# ---------------------------------------------------------------------------

_host: Optional[MinimalPluginHost] = None
_host_lock = threading.Lock()


def get_plugin_host() -> MinimalPluginHost:
    """返回（并惰性创建）最小宿主单例。"""
    global _host
    with _host_lock:
        if _host is None:
            _host = MinimalPluginHost()
        return _host


def _main_host_module():
    """主程序插件框架可用时返回其模块，否则返回 None。"""
    try:
        import intellect_cli.plugins as _main  # noqa: PLC0415
    except ImportError:
        return None
    return _main


def discover_plugins(force: bool = False) -> None:
    """发现并加载插件；主程序在线时委托给它。"""
    main = _main_host_module()
    if main is not None:
        main.discover_plugins(force=force)
        return
    get_plugin_host().discover_and_load(force=force)


def ensure_plugins_discovered(force: bool = False):
    """同 :func:`discover_plugins`，返回宿主对象（主程序返回 PluginManager）。"""
    main = _main_host_module()
    if main is not None:
        return main._ensure_plugins_discovered(force=force)
    host = get_plugin_host()
    host.discover_and_load(force=force)
    return host
