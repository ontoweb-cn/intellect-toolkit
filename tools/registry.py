"""Central registry for all intellect-agent tools.

Each tool file calls ``registry.register()`` at module level to declare its
schema, handler, toolset membership, and availability check.  ``model_tools.py``
queries the registry instead of maintaining its own parallel data structures.

Import chain (circular-import safe):
    tools/registry.py  (no imports from model_tools or tool files)
           ^
    tools/*.py  (import from tools.registry at module level)
           ^
    model_tools.py  (imports tools.registry + all tool modules)
           ^
    run_agent.py, cli.py, batch_runner.py, etc.
"""

import ast
import importlib
import json
import logging
import os
import threading
import contextvars
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set

logger = logging.getLogger(__name__)


def _is_registry_register_call(node: ast.AST) -> bool:
    """Return True when *node* is a ``registry.register(...)`` call expression."""
    if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
        return False
    func = node.value.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "register"
        and isinstance(func.value, ast.Name)
        and func.value.id == "registry"
    )


def _module_registers_tools(module_path: Path) -> bool:
    """Return True when the module contains a top-level ``registry.register(...)`` call.

    Only inspects module-body statements so that helper modules which happen
    to call ``registry.register()`` inside a function are not picked up.
    """
    try:
        source = module_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(module_path))
    except (OSError, SyntaxError):
        return False

    return any(_is_registry_register_call(stmt) for stmt in tree.body)


def _resolve_tools_dir(tools_dir: Optional[Path] = None) -> Optional[Path]:
    """Return the absolute path to the ``tools/`` directory on the filesystem.

    In source installs ``__file__`` for this module points to the real
    ``tools/registry.py``, so ``parent`` resolves correctly.  In Nuitka-compiled
    deployments ``__file__`` points to a compile-time or virtual path that does
    not exist at runtime — we fall back to well-known runtime paths.
    """
    if tools_dir is not None:
        return Path(tools_dir).resolve()

    # Primary: sibling directory of this module (works for source installs)
    candidate = Path(__file__).resolve().parent
    if candidate.is_dir():
        return candidate

    # Nuitka onefile fallback — the compiled binary has no source tree on disk.
    # Probe the runtime install prefix and INTELLECT_HOME for the tools/ dir.
    for env_var in ("INTELLECT_INSTALL_PREFIX", "INTELLECT_HOME"):
        root = os.environ.get(env_var)
        if root:
            p = Path(root) / "tools"
            if p.is_dir():
                return p

    return None


def _edge_tool_names() -> Set[str]:
    """Return the set of tool names in the 'edge' toolset (lazy + cached)."""
    try:
        from intellect_toolkit.toolsets import TOOLSETS
        return set(TOOLSETS.get("edge", {}).get("tools", []))
    except ImportError:
        return set()


def _module_exports_edge_tool(module_path: Path, edge_names: Set[str]) -> bool:
    """Return True when the module registers at least one edge-toolset tool."""
    try:
        source = module_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(module_path))
    except (OSError, SyntaxError):
        return False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
            continue
        call = node.value
        # Match: registry.register(name="tool_name", toolset=...)
        if not (isinstance(call.func, ast.Attribute)
                and call.func.attr == "register"
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "registry"):
            continue
        for kw in call.keywords:
            if kw.arg == "name" and isinstance(kw.value, ast.Constant):
                if kw.value.value in edge_names:
                    return True
    return False


def discover_builtin_tools(tools_dir: Optional[Path] = None) -> List[str]:
    """Import built-in self-registering tool modules and return their module names.

    In edge mode (``INTELLECT_EDGE=1``), only modules that register tools
    belonging to the ``edge`` toolset are imported — all other modules are
    skipped, reducing startup time and memory on resource-constrained devices.
    """
    # 内置工具的注册清单在构建阶段解析一次，编译运行时不再读取/分析源码。
    from intellect_toolkit.compiled_plugins import registry as compiled_registry
    from intellect_toolkit.utils import env_var_enabled
    index = compiled_registry() if tools_dir is None else None
    if index is not None:
        edge_names = _edge_tool_names() if env_var_enabled("INTELLECT_EDGE") else set()
        imported = []
        for module, names in index.BUILTIN_TOOLS.items():
            if edge_names and not edge_names.intersection(names):
                continue
            importlib.import_module(module)
            imported.append(module)
        return imported
    tools_path = _resolve_tools_dir(tools_dir)
    if tools_path is None:
        logger.warning(
            "Cannot discover tools: tools/ directory not found "
            "(running in compiled mode with no filesystem tools?)"
        )
        return []

    candidate_paths = sorted(
        p for p in tools_path.glob("*.py")
        if p.name not in {"__init__.py", "registry.py", "mcp_tool.py"}
        and _module_registers_tools(p)
    )

    # EDGE mode: filter to modules that register edge-toolset tools.
    from intellect_toolkit.utils import env_var_enabled
    if env_var_enabled("INTELLECT_EDGE"):
        edge_names = _edge_tool_names()
        if edge_names:
            candidate_paths = [
                p for p in candidate_paths
                if _module_exports_edge_tool(p, edge_names)
            ]
            logger.info(
                "EDGE mode: importing %d tool module(s) (edge set: %s)",
                len(candidate_paths), sorted(edge_names),
            )

    module_names = [f"tools.{p.stem}" for p in candidate_paths]
    imported: List[str] = []
    for mod_name in module_names:
        try:
            importlib.import_module(mod_name)
            imported.append(mod_name)
        except Exception as e:
            logger.warning("Could not import tool module %s: %s", mod_name, e)
    return imported


class ToolCallContext:
    """Host-provided call context (never extracted from model arguments)."""

    __slots__ = (
        "tenant_id", "profile", "member_id", "team_id", "project_id",
        "session_id", "run_id", "client_id",
    )

    def __init__(self, tenant_id=None, profile=None, member_id=None, team_id=None,
                 project_id=None, session_id=None, run_id=None, client_id=None):
        self.tenant_id = tenant_id
        self.profile = profile
        self.member_id = member_id
        self.team_id = team_id
        self.project_id = project_id
        self.session_id = session_id
        self.run_id = run_id
        self.client_id = client_id

    def has(self, field: str) -> bool:
        return bool(getattr(self, field, None))

    def to_dict(self) -> dict:
        return {name: getattr(self, name) for name in self.__slots__}

    @classmethod
    def from_meta(cls, meta: dict | None):
        """Build a context strictly from host-provided MCP `_meta.intellect`.

        Only known string fields (length <= 256) are accepted; identity is
        never read from model arguments.
        """
        if not isinstance(meta, dict):
            return None
        allowed = (
            "tenant_id", "profile", "member_id", "team_id", "project_id",
            "session_id", "run_id", "client_id",
        )
        data = {}
        for key in allowed:
            val = meta.get(key)
            if isinstance(val, str) and val.strip() and len(val) <= 256:
                data[key] = val.strip()
        task_id = meta.get("task_id")
        if "run_id" not in data and isinstance(task_id, str) and 0 < len(task_id) <= 256:
            data["run_id"] = task_id.strip()
        if not data:
            return None
        return cls(**data)


_current_tool_context = contextvars.ContextVar("tool_call_context", default=None)


def get_current_tool_call_context():
    return _current_tool_context.get()


def set_current_tool_call_context(context):
    return _current_tool_context.set(context)


def reset_current_tool_call_context(token) -> None:
    _current_tool_context.reset(token)


def resolve_toolset_with_override(toolset: str, config_override: Optional[dict] = None) -> str:
    """Pure toolsets override resolver (Stage A config override compatibility)."""
    if not config_override:
        return toolset
    value = config_override.get(toolset)
    return value if isinstance(value, str) and value else toolset


class ToolEntry:
    """Metadata for a single registered tool."""

    __slots__ = (
        "name", "toolset", "schema", "handler", "check_fn",
        "requires_env", "is_async", "description", "emoji",
        "max_result_size_chars", "dynamic_schema_overrides",
        "capabilities", "side_effect", "cost", "risk_level",
        "requires_scope", "schema_version", "default_enabled",
    )

    def __init__(self, name, toolset, schema, handler, check_fn,
                 requires_env, is_async, description, emoji,
                 max_result_size_chars=None, dynamic_schema_overrides=None,
                 capabilities=None, side_effect="unknown", cost="unknown",
                 risk_level="unknown", requires_scope=None,
                 schema_version="1", default_enabled=True):
        self.name = name
        self.toolset = toolset
        self.schema = schema
        self.handler = handler
        self.check_fn = check_fn
        self.requires_env = requires_env
        self.is_async = is_async
        self.description = description
        self.emoji = emoji
        self.max_result_size_chars = max_result_size_chars
        # Optional zero-arg callable returning a dict of schema overrides
        # applied at get_definitions() time.
        self.dynamic_schema_overrides = dynamic_schema_overrides
        self.capabilities = list(capabilities or [])
        self.side_effect = side_effect if side_effect else "unknown"
        self.cost = cost if cost else "unknown"
        self.risk_level = risk_level if risk_level else "unknown"
        self.requires_scope = list(requires_scope or [])
        self.schema_version = schema_version or "1"
        self.default_enabled = bool(default_enabled)


# ---------------------------------------------------------------------------
# check_fn TTL cache
#
# check_fn callables like tools/terminal_tool.check_terminal_requirements
# probe external state (Docker daemon, Modal SDK install, playwright binary
# availability). For a long-lived CLI or gateway process, calling them on
# every get_definitions() is pure waste — external state changes on human
# timescales. Cache results for ~30 s so env-var flips via ``intellect tools``
# or live credential file changes propagate within a turn or two without
# requiring any explicit invalidation.
# ---------------------------------------------------------------------------

_CHECK_FN_TTL_SECONDS = 30.0
_check_fn_cache: Dict[Callable, tuple[float, bool]] = {}
_check_fn_cache_lock = threading.Lock()


def _check_fn_cached(fn: Callable) -> bool:
    """Return bool(fn()), TTL-cached across calls. Swallows exceptions as False."""
    now = time.monotonic()
    with _check_fn_cache_lock:
        cached = _check_fn_cache.get(fn)
        if cached is not None:
            ts, value = cached
            if now - ts < _CHECK_FN_TTL_SECONDS:
                return value
    try:
        value = bool(fn())
    except Exception:
        value = False
    with _check_fn_cache_lock:
        _check_fn_cache[fn] = (now, value)
    return value


def invalidate_check_fn_cache() -> None:
    """Drop all cached ``check_fn`` results. Call after config changes that
    affect tool availability (e.g. ``intellect tools enable``)."""
    with _check_fn_cache_lock:
        _check_fn_cache.clear()


class ToolRegistry:
    """Singleton registry that collects tool schemas + handlers from tool files."""

    def __init__(self):
        self._tools: Dict[str, ToolEntry] = {}
        self._toolset_checks: Dict[str, Callable] = {}
        self._toolset_aliases: Dict[str, str] = {}
        # MCP dynamic refresh can mutate the registry while other threads are
        # reading tool metadata, so keep mutations serialized and readers on
        # stable snapshots.
        self._lock = threading.RLock()
        # Monotonically-increasing generation counter. Bumped on every
        # mutation (register / deregister / register_toolset_alias / MCP
        # refresh). External callers (e.g. get_tool_definitions) can memoize
        # against it: a cache entry keyed on the generation is valid for as
        # long as the generation hasn't changed.
        self._generation: int = 0

    def _snapshot_state(self) -> tuple[List[ToolEntry], Dict[str, Callable]]:
        """Return a coherent snapshot of registry entries and toolset checks."""
        with self._lock:
            return list(self._tools.values()), dict(self._toolset_checks)

    def _snapshot_entries(self) -> List[ToolEntry]:
        """Return a stable snapshot of registered tool entries."""
        return self._snapshot_state()[0]

    def _snapshot_toolset_checks(self) -> Dict[str, Callable]:
        """Return a stable snapshot of toolset availability checks."""
        return self._snapshot_state()[1]

    def _evaluate_toolset_check(self, toolset: str, check: Callable | None) -> bool:
        """Run a toolset check, treating missing or failing checks as unavailable/available."""
        if not check:
            return True
        try:
            return bool(check())
        except Exception:
            logger.debug("Toolset %s check raised; marking unavailable", toolset)
            return False

    def get_entry(self, name: str) -> Optional[ToolEntry]:
        """Return a registered tool entry by name, or None."""
        with self._lock:
            return self._tools.get(name)

    def get_registered_toolset_names(self) -> List[str]:
        """Return sorted unique toolset names present in the registry."""
        return sorted({entry.toolset for entry in self._snapshot_entries()})

    def get_tool_names_for_toolset(self, toolset: str) -> List[str]:
        """Return sorted tool names registered under a given toolset."""
        return sorted(
            entry.name for entry in self._snapshot_entries()
            if entry.toolset == toolset
        )

    def register_toolset_alias(self, alias: str, toolset: str) -> None:
        """Register an explicit alias for a canonical toolset name."""
        with self._lock:
            existing = self._toolset_aliases.get(alias)
            if existing and existing != toolset:
                logger.warning(
                    "Toolset alias collision: '%s' (%s) overwritten by %s",
                    alias, existing, toolset,
                )
            self._toolset_aliases[alias] = toolset
            self._generation += 1

    def get_registered_toolset_aliases(self) -> Dict[str, str]:
        """Return a snapshot of ``{alias: canonical_toolset}`` mappings."""
        with self._lock:
            return dict(self._toolset_aliases)

    def get_toolset_alias_target(self, alias: str) -> Optional[str]:
        """Return the canonical toolset name for an alias, or None."""
        with self._lock:
            return self._toolset_aliases.get(alias)

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(
        self,
        name: str,
        toolset: str,
        schema: dict,
        handler: Callable,
        check_fn: Callable = None,
        requires_env: list = None,
        is_async: bool = False,
        description: str = "",
        emoji: str = "",
        max_result_size_chars: int | float | None = None,
        dynamic_schema_overrides: Callable = None,
        override: bool = False,
        capabilities: list = None,
        side_effect: str = "unknown",
        cost: str = "unknown",
        risk_level: str = "unknown",
        requires_scope: list = None,
        schema_version: str = "1",
        default_enabled: bool = True,
    ):
        """Register a tool.  Called at module-import time by each tool file.

        ``override=True`` is an explicit opt-in for plugins that intend to
        replace an existing built-in tool implementation (e.g. swap the
        default browser tool for a headed-Chrome CDP backend). Without it,
        registrations that would shadow an existing tool from a different
        toolset are rejected to prevent accidental overwrites.
        """
        with self._lock:
            existing = self._tools.get(name)
            if existing and existing.toolset != toolset:
                # Allow MCP-to-MCP overwrites (legitimate: server refresh,
                # or two MCP servers with overlapping tool names).
                both_mcp = (
                    existing.toolset.startswith("mcp-")
                    and toolset.startswith("mcp-")
                )
                if both_mcp:
                    logger.debug(
                        "Tool '%s': MCP toolset '%s' overwriting MCP toolset '%s'",
                        name, toolset, existing.toolset,
                    )
                elif override:
                    # Explicit plugin opt-in: replace the existing tool.
                    # Logged at INFO so the override is auditable in agent.log.
                    logger.info(
                        "Tool '%s': toolset '%s' overriding existing toolset '%s' "
                        "(override=True opt-in)",
                        name, toolset, existing.toolset,
                    )
                else:
                    # Reject shadowing — prevent plugins/MCP from overwriting
                    # built-in tools or vice versa.
                    logger.error(
                        "Tool registration REJECTED: '%s' (toolset '%s') would "
                        "shadow existing tool from toolset '%s'. Pass "
                        "override=True to register() if the replacement is "
                        "intentional, or deregister the existing tool first.",
                        name, toolset, existing.toolset,
                    )
                    return
            self._tools[name] = ToolEntry(
                name=name,
                toolset=toolset,
                schema=schema,
                handler=handler,
                check_fn=check_fn,
                requires_env=requires_env or [],
                is_async=is_async,
                description=description or schema.get("description", ""),
                emoji=emoji,
                max_result_size_chars=max_result_size_chars,
                dynamic_schema_overrides=dynamic_schema_overrides,
                capabilities=capabilities,
                side_effect=side_effect,
                cost=cost,
                risk_level=risk_level,
                requires_scope=requires_scope,
                schema_version=schema_version,
                default_enabled=default_enabled,
            )
            if check_fn and toolset not in self._toolset_checks:
                self._toolset_checks[toolset] = check_fn
            self._generation += 1

    def deregister(self, name: str) -> None:
        """Remove a tool from the registry.

        Also cleans up the toolset check if no other tools remain in the
        same toolset.  Used by MCP dynamic tool discovery to nuke-and-repave
        when a server sends ``notifications/tools/list_changed``.
        """
        with self._lock:
            entry = self._tools.pop(name, None)
            if entry is None:
                return
            # Drop the toolset check and aliases if this was the last tool in
            # that toolset.
            toolset_still_exists = any(
                e.toolset == entry.toolset for e in self._tools.values()
            )
            if not toolset_still_exists:
                self._toolset_checks.pop(entry.toolset, None)
                self._toolset_aliases = {
                    alias: target
                    for alias, target in self._toolset_aliases.items()
                    if target != entry.toolset
                }
            self._generation += 1
        logger.debug("Deregistered tool: %s", name)

    # ------------------------------------------------------------------
    # Schema retrieval
    # ------------------------------------------------------------------

    def get_definitions(self, tool_names: Set[str], quiet: bool = False) -> List[dict]:
        """Return OpenAI-format tool schemas for the requested tool names.

        Only tools whose ``check_fn()`` returns True (or have no check_fn)
        are included. ``check_fn()`` results are cached for ~30 s via
        :func:`_check_fn_cached` to amortize repeat probes (check_terminal_
        requirements probes modal/docker, browser checks probe playwright,
        etc.); TTL chosen so env-var changes (``intellect tools enable foo``)
        still take effect in near-real-time without forcing a full cache
        flush on every call.
        """
        result = []
        # Per-call cache on top of the 30 s TTL — handles repeat probes of the
        # same check_fn within one definitions pass without re-reading the
        # TTL clock.
        check_results: Dict[Callable, bool] = {}
        entries_by_name = {entry.name: entry for entry in self._snapshot_entries()}
        for name in sorted(tool_names):
            entry = entries_by_name.get(name)
            if not entry:
                continue
            if entry.check_fn:
                if entry.check_fn not in check_results:
                    check_results[entry.check_fn] = _check_fn_cached(entry.check_fn)
                if not check_results[entry.check_fn]:
                    if not quiet:
                        logger.debug("Tool %s unavailable (check failed)", name)
                    continue
            # Ensure schema always has a "name" field — use entry.name as fallback
            schema_with_name = {**entry.schema, "name": entry.name}
            # Apply runtime-dynamic overrides (e.g. delegate_task description
            # depends on current delegation.max_concurrent_children /
            # max_spawn_depth). Caller side (model_tools.get_tool_definitions)
            # already keys its memo on config.yaml mtime + size, so changes
            # to delegation.* in config invalidate the cache automatically.
            if entry.dynamic_schema_overrides is not None:
                try:
                    overrides = entry.dynamic_schema_overrides()
                    if isinstance(overrides, dict):
                        schema_with_name.update(overrides)
                except Exception as exc:
                    logger.warning(
                        "dynamic_schema_overrides for tool %s raised %s; "
                        "using static schema",
                        name, exc,
                    )
            result.append({"type": "function", "function": schema_with_name})
        return result

    # ------------------------------------------------------------------
    # Describe tools (Stage A TK-01)
    # ------------------------------------------------------------------

    def _context_satisfies(self, entry: ToolEntry, context: ToolCallContext | None) -> bool:
        if not entry.requires_scope:
            return True
        if context is None:
            return False
        return all(context.has(field) for field in entry.requires_scope)

    def describe_tools(self, toolset: str | None = None,
                       context: ToolCallContext | None = None) -> dict:
        """Stable metadata snapshot for host consumption (T-10 contract)."""
        tools = []
        for entry in sorted(self._snapshot_entries(), key=lambda e: e.name):
            if not entry.default_enabled:
                continue
            if toolset is not None and entry.toolset != toolset:
                continue
            if not self._context_satisfies(entry, context):
                continue
            tools.append({
                "name": entry.name,
                "toolset": entry.toolset,
                "description": entry.description,
                "schema_version": entry.schema_version,
                "risk_level": entry.risk_level or "unknown",
                "capabilities": list(entry.capabilities),
                "cost": entry.cost or "unknown",
                "side_effect": entry.side_effect or "unknown",
                "requires_scope": list(entry.requires_scope),
                "default_enabled": entry.default_enabled,
                "parameters": entry.schema.get("parameters", {}),
            })
        return {"schema_version": "1", "tools": tools}

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------

    def dispatch(self, name: str, args: dict, context: ToolCallContext | None = None,
                 **kwargs) -> str:
        """Execute a tool handler by name with host-provided context."""
        entry = self.get_entry(name)
        if not entry:
            return json.dumps({"error": f"Unknown tool: {name}"})
        if not self._context_satisfies(entry, context):
            return json.dumps({
                "error": "SCOPE_CONTEXT_REQUIRED",
                "code": "SCOPE_CONTEXT_REQUIRED",
                "tool": name,
            })
        # Required-args gate: handlers historically raise bare KeyError on a
        # missing key (args["agent_id"]), which surfaces to the model as the
        # cryptic {"error": "'agent_id'"} and misleads diagnosis.  Return an
        # explicit, actionable message naming the missing parameters instead.
        missing = missing_required_args(entry.schema, args)
        if missing:
            return tool_error(
                f"Missing required parameter(s) for tool '{name}': "
                + ", ".join(missing)
            )
        token = _current_tool_context.set(context)
        try:
            if entry.is_async:
                from model_tools import _run_async
                return _run_async(entry.handler(args, **kwargs))
            return entry.handler(args, **kwargs)
        except Exception as e:
            logger.exception("Tool %s dispatch error: %s", name, e)
            # Route through the sanitizer so framing tokens / CDATA / fences
            # in exception strings don't reach the model as structural noise.
            # See model_tools._sanitize_tool_error for rationale.
            raw = f"Tool execution failed: {type(e).__name__}: {e}"
            try:
                from model_tools import _sanitize_tool_error
                sanitized = _sanitize_tool_error(raw)
            except Exception:
                sanitized = raw  # defensive: never let the sanitizer block error propagation
            return json.dumps({"error": sanitized})
        finally:
            _current_tool_context.reset(token)

    # ------------------------------------------------------------------
    # Query helpers  (replace redundant dicts in model_tools.py)
    # ------------------------------------------------------------------

    def get_max_result_size(self, name: str, default: int | float | None = None) -> int | float:
        """Return per-tool max result size, or *default* (or global default)."""
        entry = self.get_entry(name)
        if entry and entry.max_result_size_chars is not None:
            return entry.max_result_size_chars
        if default is not None:
            return default
        from tools.budget_config import DEFAULT_RESULT_SIZE_CHARS
        return DEFAULT_RESULT_SIZE_CHARS

    def get_all_tool_names(self) -> List[str]:
        """Return sorted list of all registered tool names."""
        return sorted(entry.name for entry in self._snapshot_entries())

    def get_schema(self, name: str) -> Optional[dict]:
        """Return a tool's raw schema dict, bypassing check_fn filtering.

        Useful for token estimation and introspection where availability
        doesn't matter — only the schema content does.
        """
        entry = self.get_entry(name)
        return entry.schema if entry else None

    def get_toolset_for_tool(self, name: str) -> Optional[str]:
        """Return the toolset a tool belongs to, or None."""
        entry = self.get_entry(name)
        return entry.toolset if entry else None

    def get_emoji(self, name: str, default: str = "⚡") -> str:
        """Return the emoji for a tool, or *default* if unset."""
        entry = self.get_entry(name)
        return (entry.emoji if entry and entry.emoji else default)

    def get_tool_to_toolset_map(self) -> Dict[str, str]:
        """Return ``{tool_name: toolset_name}`` for every registered tool."""
        return {entry.name: entry.toolset for entry in self._snapshot_entries()}

    def is_toolset_available(self, toolset: str) -> bool:
        """Check if a toolset's requirements are met.

        Returns False (rather than crashing) when the check function raises
        an unexpected exception (e.g. network error, missing import, bad config).
        """
        with self._lock:
            check = self._toolset_checks.get(toolset)
        return self._evaluate_toolset_check(toolset, check)

    def check_toolset_requirements(self) -> Dict[str, bool]:
        """Return ``{toolset: available_bool}`` for every toolset."""
        entries, toolset_checks = self._snapshot_state()
        toolsets = sorted({entry.toolset for entry in entries})
        return {
            toolset: self._evaluate_toolset_check(toolset, toolset_checks.get(toolset))
            for toolset in toolsets
        }

    def get_available_toolsets(self) -> Dict[str, dict]:
        """Return toolset metadata for UI display."""
        toolsets: Dict[str, dict] = {}
        entries, toolset_checks = self._snapshot_state()
        for entry in entries:
            ts = entry.toolset
            if ts not in toolsets:
                toolsets[ts] = {
                    "available": self._evaluate_toolset_check(
                        ts, toolset_checks.get(ts)
                    ),
                    "tools": [],
                    "description": "",
                    "requirements": [],
                }
            toolsets[ts]["tools"].append(entry.name)
            if entry.requires_env:
                for env in entry.requires_env:
                    if env not in toolsets[ts]["requirements"]:
                        toolsets[ts]["requirements"].append(env)
        return toolsets

    def get_toolset_requirements(self) -> Dict[str, dict]:
        """Build a TOOLSET_REQUIREMENTS-compatible dict for backward compat."""
        result: Dict[str, dict] = {}
        entries, toolset_checks = self._snapshot_state()
        for entry in entries:
            ts = entry.toolset
            if ts not in result:
                result[ts] = {
                    "name": ts,
                    "env_vars": [],
                    "check_fn": toolset_checks.get(ts),
                    "setup_url": None,
                    "tools": [],
                }
            if entry.name not in result[ts]["tools"]:
                result[ts]["tools"].append(entry.name)
            for env in entry.requires_env:
                if env not in result[ts]["env_vars"]:
                    result[ts]["env_vars"].append(env)
        return result

    def check_tool_availability(self, quiet: bool = False):
        """Return (available_toolsets, unavailable_info) like the old function."""
        available = []
        unavailable = []
        seen = set()
        entries, toolset_checks = self._snapshot_state()
        for entry in entries:
            ts = entry.toolset
            if ts in seen:
                continue
            seen.add(ts)
            if self._evaluate_toolset_check(ts, toolset_checks.get(ts)):
                available.append(ts)
            else:
                unavailable.append({
                    "name": ts,
                    "env_vars": entry.requires_env,
                    "tools": [e.name for e in entries if e.toolset == ts],
                })
        return available, unavailable


# Module-level singleton
registry = ToolRegistry()


# ---------------------------------------------------------------------------
# Helpers for tool response serialization
# ---------------------------------------------------------------------------
# Every tool handler must return a JSON string.  These helpers eliminate the
# boilerplate ``json.dumps({"error": msg}, ensure_ascii=False)`` that appears
# hundreds of times across tool files.
#
# Usage:
#   from tools.registry import registry, tool_error, tool_result
#
#   return tool_error("something went wrong")
#   return tool_error("not found", code=404)
#   return tool_result(success=True, data=payload)
#   return tool_result(items)            # pass a dict directly


def tool_error(message, **extra) -> str:
    """Return a JSON error string for tool handlers.

    >>> tool_error("file not found")
    '{"error": "file not found"}'
    >>> tool_error("bad input", success=False)
    '{"error": "bad input", "success": false}'
    """
    result = {"error": str(message)}
    if extra:
        result.update(extra)
    return json.dumps(result, ensure_ascii=False)


def tool_result(data=None, **kwargs) -> str:
    """Return a JSON result string for tool handlers.

    Accepts a dict positional arg *or* keyword arguments (not both):

    >>> tool_result(success=True, count=42)
    '{"success": true, "count": 42}'
    >>> tool_result({"key": "value"})
    '{"key": "value"}'
    """
    if data is not None:
        return json.dumps(data, ensure_ascii=False)
    return json.dumps(kwargs, ensure_ascii=False)


def missing_required_args(schema, args) -> list:
    """Return schema-required parameter names absent from *args* (top level).

    Handles both registered schema shapes: the full OpenAI function shape
    (``{"parameters": {..., "required": [...]}}``) and the bare JSON-Schema
    shape (``{"required": [...]}``) that a few tool files pass directly.
    Only keys *absent* from args are flagged — explicit nulls stay the
    handler's business.

    Used by ``Registry.dispatch`` and the MCP tool server's call path so a
    model omitting a required parameter gets an actionable error message
    instead of the handler's bare ``KeyError`` string (e.g. the cryptic
    ``{"error": "'agent_id'"}``).
    """
    if not isinstance(schema, dict):
        return []
    if not isinstance(args, dict):
        args = {}
    containers = []
    params = schema.get("parameters")
    if isinstance(params, dict):
        containers.append(params)
    containers.append(schema)
    for container in containers:
        required = container.get("required")
        if isinstance(required, list):
            return [
                r for r in required
                if isinstance(r, str) and r not in args
            ]
    return []
