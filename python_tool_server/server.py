"""
Lightweight Python Tool MCP Server — direct JSON-RPC over stdio.

Speaks the MCP protocol (JSON-RPC 2.0) directly, without the FastMCP
framework, so we have full control over tool schemas.

Protocol:
    {"jsonrpc":"2.0","method":"initialize","params":{"protocolVersion":"2025-03-26",...},"id":1}
    {"jsonrpc":"2.0","method":"tools/list","id":2}
    {"jsonrpc":"2.0","method":"tools/call","params":{"name":"read","arguments":{"path":"..."}},"id":3}
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import signal
import sys
import threading
import time
import traceback
from collections import deque
from typing import Any

logger = logging.getLogger(__name__)

# ── MCP Protocol Constants ─────────────────────────────────────────────

MCP_PROTOCOL_VERSION = "2025-03-26"
# Stage B TK-07: 兼容旧客户端 2024-11-05 与当前 2025-03-26；其它版本拒绝。
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26")
BUFFER_SIZE = 65536
DEFAULT_TOOL_CALL_TIMEOUT = 120.0
MCP_FAIL_CLOSED_ENV = "INTELLECT_TOOL_SERVER_FAIL_CLOSED"

# 错误脱敏：凭据模式与宿主绝对路径。
_SENSITIVE_TEXT_RE = re.compile(
    r"(?:\b(?:sk|ghp|gho|ghu|xoxb|xoxp)-[A-Za-z0-9_-]{6,}|Bearer\s+\S+|"
    r"(?:api[_-]?key|password|secret|token)\s*[=:]\s*\S+)",
    re.IGNORECASE,
)
_ABS_PATH_RE = re.compile(r"(?:/Users/|/home/|/private/|/tmp/|[A-Za-z]:\\)[^\s\"'<>]*")


def sanitize_error_text(text: Any, limit: int = 400) -> str:
    """Strip credentials/absolute paths/stack frames from error text."""
    msg = str(text or "")
    msg = _SENSITIVE_TEXT_RE.sub("[REDACTED]", msg)
    msg = _ABS_PATH_RE.sub("<path>", msg)
    msg = " ".join(msg.split())
    return msg[:limit]


def _resolve_fail_closed(value: bool | None) -> bool:
    """Resolve fail-closed mode: explicit arg > env > production default True."""
    if value is not None:
        return bool(value)
    raw = os.environ.get(MCP_FAIL_CLOSED_ENV)
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() not in ("0", "false", "no", "off")
    # 生产默认 fail-closed；开发/测试可 --no-fail-closed 或 env 显式关闭。
    return True

# stdio 服务直接调用工具 handler，没有主程序的审批/人工确认层。这些 toolset
# 的工具能执行任意命令、操控桌面、对外发消息，或通过子代理/定时任务/看板等
# 延迟通道间接拿到上述能力，默认一律不裁剪（保持既有契约），但启动告警，
# 由 --deny-dangerous-tools 整体摘除。
_DANGEROUS_TOOLSETS = frozenset({
    "terminal",          # terminal / process：本机命令执行
    "code_execution",    # execute_code
    "messaging",         # send_message
    "computer_use",      # 键鼠/桌面控制，等价于命令执行
    "cronjob",           # 写入定时任务，稍后由调度器以完整工具集执行
    "delegation",        # 子代理默认带 terminal/file/web
    "kanban",            # 派发 worker 执行任务
    "discord",           # 其他外发渠道
    "discord_admin",
    "intellect-yuanbao",
})


class MCPToolServer:
    """MCP-compliant tool server that wraps the intellect-agent tool registry.

    Reads JSON-RPC 2.0 messages from stdin, dispatches to the appropriate
    handler, and writes responses to stdout.  Stderr is reserved for logging.
    """

    def __init__(
        self,
        toolset_filter: list[str] | None = None,
        expose_all: bool = False,
        deny_dangerous: bool = False,
        fail_closed: bool | None = None,
        call_timeout: float = DEFAULT_TOOL_CALL_TIMEOUT,
    ):
        from tools.registry import discover_builtin_tools, registry

        self._fail_closed = _resolve_fail_closed(fail_closed)
        self._call_timeout = float(call_timeout)
        discover_builtin_tools()
        # Remote 入口没有导入 model_tools 的副作用，必须显式发现已启用插件。
        # 沿用宿主插件白名单；不能仅暴露内置 tools/ 而遗漏领域插件。
        # 主程序在线时 plugin_host 委托给 intellect_cli.plugins；toolkit 独立
        # 安装 / Rust 容器下走最小宿主，随包分发的 web / browser provider 插件
        # 仍会注册（其余需要主程序子系统的插件按 kind 跳过）。
        from intellect_toolkit.plugin_host import discover_plugins

        try:
            discover_plugins()
        except Exception as exc:  # noqa: BLE001
            if self._fail_closed:
                logger.error(
                    "Plugin discovery failed (fail-closed): %s",
                    sanitize_error_text(exc),
                )
                raise RuntimeError("plugin discovery failed (fail-closed)") from None
            logger.warning("Plugin discovery failed (non-fatal): %s", exc)
        # Capture the Rust-owned generation baseline right after startup
        # discovery so any later plugin mutation triggers a reload on the very
        # next tools/list or tools/call (not just after a second mutation).
        try:
            from intellect_toolkit.plugin_host import mark_runtime_generation_baseline

            mark_runtime_generation_baseline()
        except Exception:  # noqa: BLE001
            logger.debug("runtime generation baseline capture skipped", exc_info=True)
        self._registry = registry
        self._toolset_filter = toolset_filter
        self._expose_all = expose_all
        self._deny_dangerous = deny_dangerous
        self._withheld: list[str] = []
        self._dangerous_exposed: list[str] = []
        self._tools: dict[str, dict[str, Any]] = {}
        self._capabilities = {"tools": {}}
        self._initialized = False
        self._negotiated_version: str | None = None
        self._active_calls = 0
        self._max_concurrent_calls = 16
        self._write_lock = threading.RLock()
        self._inflight_lock = threading.Lock()
        self._inflight: dict[Any, dict] = {}
        self._cancelled_requests: deque = deque(maxlen=64)
        self._client_info: dict = {}
        self._server_closed = False

        # Build the tool index at init time
        self._build_tool_index()
        if self._fail_closed and not self._tools:
            raise RuntimeError("no tools available (fail-closed)")

    def _build_tool_index(self):
        """Scan the registry and build our tool index (atomic swap)."""
        built_tools: dict[str, dict[str, Any]] = {}
        withheld: list[str] = []
        dangerous_exposed: list[str] = []
        for entry in self._registry._snapshot_entries():
            if self._toolset_filter and entry.toolset not in self._toolset_filter:
                continue

            # stdio 服务直接调用 handler，没有主程序的审批/人工确认层。默认保持
            # 与既有契约一致（不裁剪工具集），但下面会告警；宿主可用
            # --deny-dangerous-tools 把命令执行/写盘/外发三类工具整体摘掉。
            if entry.toolset in _DANGEROUS_TOOLSETS:
                if self._deny_dangerous:
                    withheld.append(entry.name)
                    continue
                dangerous_exposed.append(entry.name)

            name = entry.name
            schema = entry.schema
            # closeout-1212（intellect-team CI 修复外溢）：kwarg 式注册的工具
            # （schema 顶层无 description 键，如 agents_*）此前服务端永远
            # 返回空 description——registry 登记 entry.description 却不被
            # 本索引消费。回退到 entry.description 修复（CI 契约
            # test_mcp_surface 断言非空 description；本地 PG 可达时 agents
            # 工具入选即暴露）。
            description = schema.get("description", "") or entry.description

            # Run availability check.  When expose_all is set, unavailable
            # tools are still listed but their description is annotated so
            # the LLM knows they require setup.
            tool_available = True
            unavailable_reason = ""
            if entry.check_fn:
                try:
                    tool_available = entry.check_fn()
                except Exception:
                    tool_available = False
                if not tool_available:
                    unavailable_reason = self._check_failure_reason(name)

            if not tool_available and not self._expose_all:
                continue  # Strict mode: hide unavailable tools entirely

            if not tool_available and self._expose_all:
                description = (
                    f"{description}\n\n"
                    f"⚠️  UNAVAILABLE in current environment. {unavailable_reason}"
                )

            # MCP tool format: {name, description, inputSchema}
            input_schema = schema.get("parameters", {"type": "object", "properties": {}, "required": []})
            mcp_tool = {
                "name": name,
                "description": description,
                "inputSchema": input_schema,
                "_meta": {
                    "intellect": {
                        "schema_version": entry.schema_version,
                        "risk_level": entry.risk_level,
                        "capabilities": list(entry.capabilities),
                        "cost": entry.cost,
                        "side_effect": entry.side_effect,
                        "requires_scope": list(entry.requires_scope),
                        "default_enabled": entry.default_enabled,
                    }
                },
            }
            built_tools[name] = {
                "mcp_spec": mcp_tool,
                "handler": entry.handler,
                "is_async": entry.is_async,
                "requires_scope": list(entry.requires_scope),
                # Raw registered schema (may be full OpenAI function shape or
                # bare JSON-Schema shape) — used by the required-args gate in
                # the call path below, which mirrors registry.dispatch.
                "schema": entry.schema,
            }

        # Stage A: expose metadata/auto_load host helpers over MCP without
        # increasing the registry tool count.
        if not self._toolset_filter or "meta" in self._toolset_filter:
            try:
                def _describe_tools_handler(args, context=None, **kwargs):
                    from tools.registry import registry
                    toolset = args.get("toolset") if isinstance(args, dict) else None
                    return json.dumps(registry.describe_tools(toolset=toolset, context=context))

                def _auto_load_handler(args, context=None, **kwargs):
                    # Host-only policy: never accept `config`/`allow_external`
                    # from model-controlled tool arguments. Config comes from
                    # the host-controlled env `INTELLECT_AUTO_LOAD_CONFIG`.
                    import os as _os
                    from tools.skills_tool import resolve_auto_load_skills
                    cfg = None
                    raw_cfg = _os.environ.get("INTELLECT_AUTO_LOAD_CONFIG")
                    if raw_cfg:
                        try:
                            cfg = json.loads(raw_cfg)
                        except Exception:
                            cfg = None
                    return json.dumps(resolve_auto_load_skills(
                        context.to_dict() if context is not None else {},
                        config=cfg,
                    ))

                for meta_name, meta_desc, meta_handler in (
                    ("describe_tools", "Return stable tool metadata snapshot", _describe_tools_handler),
                    ("resolve_auto_load_skills", "Resolve configured auto_load skills for host context", _auto_load_handler),
                ):
                    built_tools[meta_name] = {
                        "mcp_spec": {
                            "name": meta_name,
                            "description": meta_desc,
                            "inputSchema": {"type": "object", "properties": {}},
                            "_meta": {"intellect": {"schema_version": "1", "risk_level": "low",
                                                    "capabilities": ["meta"], "cost": "unknown",
                                                    "side_effect": "none", "requires_scope": [],
                                                    "default_enabled": True}},
                        },
                        "handler": meta_handler,
                        "is_async": False,
                        "requires_scope": [],
                    }
            except Exception as exc:  # noqa: BLE001
                logger.debug("meta tool registration skipped: %s", exc)

        with self._write_lock:
            self._tools = built_tools
            self._withheld = withheld
            self._dangerous_exposed = dangerous_exposed

        if withheld:
            logger.warning(
                "withheld %d dangerous tool(s): %s (--deny-dangerous-tools)",
                len(withheld),
                ", ".join(sorted(withheld)),
            )
        elif dangerous_exposed:
            logger.warning(
                "exposing %d tool(s) from dangerous toolsets without an approval layer "
                "over stdio: %s — pass --deny-dangerous-tools if this client is not trusted",
                len(dangerous_exposed),
                ", ".join(sorted(dangerous_exposed)),
            )

    def _maybe_reload_runtime(self) -> None:
        """Refresh plugin runtime + rebuild tool index when Rust bumped the generation."""
        try:
            from intellect_toolkit.plugin_host import ensure_runtime_fresh
        except Exception:
            return
        try:
            changed = ensure_runtime_fresh()
        except Exception as exc:  # noqa: BLE001
            logger.warning("plugin runtime refresh check failed: %s", exc)
            return
        if not changed:
            return
        try:
            self._build_tool_index()
            logger.info("tool index rebuilt after plugin runtime refresh (%d tools)", len(self._tools))
        except Exception as exc:  # noqa: BLE001
            logger.warning("tool index rebuild after plugin refresh failed: %s", exc)

    # ── Tool availability diagnostics ──────────────────────────────────

    def _check_failure_reason(self, tool_name: str) -> str:
        """Return a human-readable reason why a tool is unavailable."""
        import os as _os
        name_lower = tool_name.lower()

        if "browser" in name_lower:
            # Check whether the browser environment is actually available.
            try:
                from tools.browser_tool import check_browser_requirements
                if check_browser_requirements():
                    return ""  # available — no reason needed
            except Exception:
                pass

            # Determine whether the user is in cloud or local mode so we can
            # give a targeted hint instead of listing every possible fix.
            try:
                from tools.browser_tool import _get_cloud_provider
                cloud_provider = _get_cloud_provider()
            except Exception:
                cloud_provider = None

            if cloud_provider is not None:
                return (
                    "Cloud browser provider is configured but credentials or "
                    "network access are unavailable. Check BROWSERBASE_API_KEY "
                    "or your cloud provider configuration."
                )
            else:
                return (
                    "Browser tools require the agent-browser CLI and a "
                    "Chromium-based browser.\n"
                    "Install: npm i -g @anthropic-ai/agent-browser\n"
                    "Then: npx agent-browser install --with-deps\n"
                    "Or switch to cloud mode by setting BROWSERBASE_API_KEY "
                    "in your .env file."
                )

        if name_lower in ("web_search", "web_extract"):
            keys = ["FIRECRAWL_API_KEY", "EXA_API_KEY", "PARALLEL_API_KEY",
                    "TAVILY_API_KEY", "BRAVE_SEARCH_API_KEY"]
            has_any = any(_os.getenv(k) for k in keys)
            has_gateway = bool(_os.getenv("TOOL_GATEWAY_USER_TOKEN"))
            if not has_any and not has_gateway:
                return (
                    "No web search API key configured. Set one of: "
                    + ", ".join(keys)
                    + " in ~/.intellect/.env. Or log into ONTOWEB Portal for managed access."
                )
            return "Web tool requirements not met — check API key configuration."

        return "Tool requirements not met — check documentation for setup instructions."

    def _read_message(self) -> dict | None:
        """Read a single JSON-RPC message from stdin (newline-delimited JSON)."""
        line = sys.stdin.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            return None
        try:
            return json.loads(line)
        except json.JSONDecodeError as e:
            logger.warning("Invalid JSON-RPC message: %s — %s", e, line[:200])
            return None

    def _read_message_checked(self) -> tuple[str, Any]:
        """Read one line; distinguish EOF / empty / parse error / message."""
        line = sys.stdin.readline()
        if line == "":
            return "eof", None
        line = line.strip()
        if not line:
            return "empty", None
        try:
            return "message", json.loads(line)
        except json.JSONDecodeError as exc:
            logger.warning("Invalid JSON-RPC message: %s", sanitize_error_text(exc, 120))
            return "parse_error", None

    def _send_message(self, msg: dict):
        """Write a JSON-RPC message to stdout.

        捕获 BrokenPipeError，防止因对端（Rust reader）已关闭而导致
        Python 进程崩溃 — 这是 MCP Bridge 断开的主要根因。
        断开时静默退出，让 Rust reader thread 通过 EOF 检测到断开。
        其他 OSError（ENOSPC/EBADF/EIO…）不是"断开"，记录后以非零码
        退出，避免真实写失败被误当成正常断线静默吞掉。
        """
        try:
            payload = json.dumps(msg, ensure_ascii=False)
            with self._write_lock:
                sys.stdout.write(payload + "\n")
                sys.stdout.flush()
        except BrokenPipeError:
            # Rust reader 已关闭 — 退出主循环
            raise SystemExit(0)
        except OSError as exc:
            logger.error("stdout write failed (not a pipe close): %s", exc)
            raise SystemExit(1)

    def _send_error(self, id: Any, code: int, message: str, data: Any = None):
        """Send a JSON-RPC error response."""
        error: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        self._send_message({"jsonrpc": "2.0", "error": error, "id": id})

    def _send_result(self, id: Any, result: Any):
        """Send a JSON-RPC success response."""
        self._send_message({"jsonrpc": "2.0", "result": result, "id": id})

    # ── Stage B TK-07 helpers: progress / cancel / timeout ───────────

    def _require_initialized(self, id: Any) -> bool:
        if self._initialized:
            return True
        self._send_error(id, -32600, "Server not initialized: send initialize first")
        return False

    def _emit_progress(
        self,
        progress_token: Any,
        progress: float,
        total: float | None = None,
        message: str = "",
    ) -> None:
        if progress_token is None:
            return
        params: dict[str, Any] = {
            "progressToken": progress_token,
            "progress": progress,
        }
        if total is not None:
            params["total"] = total
        if message:
            params["message"] = sanitize_error_text(message, 120)
        try:
            self._send_message({
                "jsonrpc": "2.0",
                "method": "notifications/progress",
                "params": params,
            })
        except (BrokenPipeError, OSError):
            pass

    def _handle_cancelled(self, params: Any) -> None:
        """Track notifications/cancelled, release waiter and cleanup state."""
        if not isinstance(params, dict):
            return
        request_id = params.get("requestId", params.get("id"))
        if not isinstance(request_id, (str, int)) or isinstance(request_id, bool):
            logger.warning("Ignoring cancelled notification with invalid requestId type")
            return
        reason = sanitize_error_text(params.get("reason", ""), 120)
        self._cancelled_requests.append(request_id)
        with self._inflight_lock:
            state = self._inflight.pop(request_id, None)
            if state is not None and not state.get("responded"):
                state["responded"] = True
                state["cancelled"] = True
                state["cancel"].set()
                should_reply = True
            else:
                should_reply = False
        if state is not None:
            self._cleanup_call_processes(state)
        logger.info("Cancelled request id=%s reason=%s", request_id, reason)
        if should_reply:
            try:
                self._send_error(request_id, -32800, "Request cancelled")
            except (BrokenPipeError, OSError):
                pass

    def _descendant_pids(self) -> set[int]:
        try:
            import psutil

            return {
                p.pid
                for p in psutil.Process(os.getpid()).children(recursive=True)
            }
        except Exception:
            return set()

    def _cleanup_call_processes(self, state: dict, *, force: bool = False) -> None:
        """Best-effort kill subprocesses spawned by a timed-out/cancelled call.

        Pure-Python work in the worker thread cannot be forcibly killed by
        Python; this covers process-level side effects (terminal/execute_code
        style tools). To avoid killing another concurrent call's children we
        only perform cleanup when this is the sole active call, unless force
        is true (server EOF/shutdown).
        """
        baseline = state.get("baseline_pids")
        if baseline is None:
            return
        with self._inflight_lock:
            active = self._active_calls
        if active > 1 and not force:
            return
        targets = self._descendant_pids() - set(baseline)
        if not targets:
            return
        try:
            import psutil

            procs = [psutil.Process(pid) for pid in targets]
        except Exception:
            return
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass
        gone, alive = psutil.wait_procs(procs, timeout=0.5)
        for p in alive:
            try:
                p.kill()
            except Exception:
                pass
        if alive:
            try:
                psutil.wait_procs(alive, timeout=0.5)
            except Exception:
                pass

    def _run_tool_call_worker(self, request_id: Any, params: Any, state: dict) -> None:
        timeout = float(state.get("timeout") or self._call_timeout)
        timer = None

        def _on_timeout() -> None:
            with self._inflight_lock:
                if state.get("responded"):
                    return
                state["responded"] = True
                state["timed_out"] = True
                state["cancel"].set()
                self._inflight.pop(request_id, None)
            try:
                self._send_error(request_id, -32001, "Request timed out")
            except SystemExit:
                raise
            except Exception:
                pass
            self._cleanup_call_processes(state)

        if state.get("slot") and "baseline_pids" not in state:
            state["baseline_pids"] = self._descendant_pids()
        if timeout > 0:
            timer = threading.Timer(timeout, _on_timeout)
            timer.daemon = True
            timer.start()
        try:
            result = self._handle_tools_call(params, request_id, state=state)
        except SystemExit:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error("Worker error in tools/call:\n%s", traceback.format_exc())
            with self._inflight_lock:
                if state.get("responded"):
                    return
                state["responded"] = True
            try:
                self._send_error(
                    request_id, -32603, f"Internal error: {sanitize_error_text(exc)}"
                )
            except (BrokenPipeError, OSError):
                pass
            return
        finally:
            if timer is not None:
                timer.cancel()
            with self._inflight_lock:
                if self._inflight.get(request_id) is state:
                    self._inflight.pop(request_id, None)
                if state.get("slot"):
                    state["slot"] = False
                    self._active_calls = max(0, self._active_calls - 1)
        with self._inflight_lock:
            if state.get("responded"):
                return
            if state["cancel"].is_set() and not state.get("timed_out"):
                state["responded"] = True
                cancelled = True
            else:
                cancelled = False
                if result is not None:
                    state["responded"] = True
        if cancelled:
            try:
                self._send_error(request_id, -32800, "Request cancelled")
            except (BrokenPipeError, OSError):
                pass
            return
        if result is not None:
            try:
                self._send_result(request_id, result)
            except (BrokenPipeError, OSError):
                pass

    # ── Method handlers ──────────────────────────────────────────────

    def _handle_initialize(self, params: dict | None, id: Any):
        """MCP initialize handshake with strict version/field validation."""
        if self._initialized:
            self._send_error(id, -32600, "Server already initialized")
            return None
        if not isinstance(params, dict):
            self._send_error(id, -32602, "Invalid initialize params: expected object")
            return None
        protocol_version = params.get("protocolVersion")
        if not isinstance(protocol_version, str) or protocol_version not in SUPPORTED_PROTOCOL_VERSIONS:
            self._send_error(
                id,
                -32602,
                "Unsupported protocolVersion",
                data={"supported": list(SUPPORTED_PROTOCOL_VERSIONS)},
            )
            return None
        errors: list[str] = []
        capabilities = params.get("capabilities")
        if not isinstance(capabilities, dict):
            errors.append("capabilities must be an object")
        client_info = params.get("clientInfo")
        if not isinstance(client_info, dict):
            errors.append("clientInfo is required")
        else:
            name = client_info.get("name")
            if not isinstance(name, str) or not name.strip():
                errors.append("clientInfo.name is required")
            version = client_info.get("version")
            if version is not None and not isinstance(version, str):
                errors.append("clientInfo.version must be a string")
        if errors:
            self._send_error(
                id, -32602, "Invalid initialize params", data={"errors": errors}
            )
            return None
        self._initialized = True
        self._negotiated_version = protocol_version
        self._client_info = {
            "name": str(client_info.get("name", ""))[:128],
            "version": str(client_info.get("version", ""))[:64],
        }
        return {
            "protocolVersion": self._negotiated_version,
            "capabilities": {
                "tools": {},  # signal that tools are supported
            },
            "serverInfo": {
                "name": "intellect-tools",
                "version": "0.8.20",
            },
        }

    def _handle_ping(self, params: dict | None, id: Any):
        """MCP ping — keepalive."""
        return {}

    def _handle_tools_list(self, params: dict | None, id: Any):
        """MCP tools/list — return all available tools with schemas."""
        if not self._require_initialized(id):
            return None
        self._maybe_reload_runtime()
        with self._write_lock:
            tools = [t["mcp_spec"] for t in self._tools.values()]
        return {"tools": tools}

    def _handle_tools_call(
        self,
        params: dict | None,
        id: Any,
        *,
        state: dict | None = None,
    ):
        """MCP tools/call — invoke a tool by name with arguments."""

        def fail(code: int, message: str, data: Any = None) -> None:
            if state is not None:
                with self._inflight_lock:
                    if state.get("responded"):
                        return
                    state["responded"] = True
            self._send_error(id, code, message, data=data)

        if not isinstance(params, dict):
            fail(-32602, "Missing params")
            return None

        name = params.get("name", "")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not name:
            fail(-32602, "Missing tool name")
            return None
        if not isinstance(arguments, dict):
            fail(-32602, "Invalid arguments: expected object")
            return None

        self._maybe_reload_runtime()
        tool = self._tools.get(name)
        if not tool:
            # 只返回错误码，不回显内部路径/完整可用列表之外的敏感信息。
            fail(-32602, f"Unknown tool: {sanitize_error_text(name, 80)}")
            return None

        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        progress_token = meta.get("progressToken")
        if isinstance(progress_token, bool) or not isinstance(progress_token, (str, int)):
            progress_token = None
        cancel_event = state["cancel"] if state is not None else threading.Event()

        # Invoke the tool handler
        try:
            handler = tool["handler"]
            is_async = tool["is_async"]
            # 会话归属只能来自宿主通过 MCP 元数据传入的上下文，不能从模型
            # arguments 中提取（arguments 里的 tenant_id/budget_token 等一律忽略）。
            import inspect
            context = meta.get("intellect", {})
            task_id = context.get("task_id") if isinstance(context, dict) else None
            from tools.registry import (
                ToolCallContext,
                missing_required_args,
                reset_current_tool_call_context,
                set_current_tool_call_context,
            )
            ctx_obj = ToolCallContext.from_meta(context if isinstance(context, dict) else None)
            requires_scope = tool.get("requires_scope") or []
            if requires_scope and (
                ctx_obj is None or not all(ctx_obj.has(f) for f in requires_scope)
            ):
                return {
                    "content": [{"type": "text", "text": json.dumps({
                        "error": "SCOPE_CONTEXT_REQUIRED",
                        "code": "SCOPE_CONTEXT_REQUIRED",
                        "tool": name,
                    })}],
                    "isError": True,
                }
            # Required-args gate (same contract as registry.dispatch): this
            # path bypasses dispatch(), so without it a handler's bare
            # KeyError would surface to the model as the cryptic
            # {"error": "'agent_id'"} instead of naming the missing params.
            missing = missing_required_args(tool.get("schema"), arguments)
            if missing:
                return {
                    "content": [{"type": "text", "text": json.dumps({
                        "error": (
                            f"Missing required parameter(s) for tool '{name}': "
                            + ", ".join(missing)
                        ),
                    })}],
                    "isError": True,
                }
            kwargs: dict[str, Any] = {}
            signature = inspect.signature(handler)
            accepts_kwargs = any(
                p.kind == inspect.Parameter.VAR_KEYWORD
                for p in signature.parameters.values()
            )
            if ctx_obj is not None and ("context" in signature.parameters or accepts_kwargs):
                kwargs["context"] = ctx_obj
            if isinstance(task_id, str) and 0 < len(task_id) <= 256:
                if "task_id" in signature.parameters or accepts_kwargs:
                    kwargs["task_id"] = task_id
            if "progress_callback" in signature.parameters or accepts_kwargs:
                progress_counter = {"value": 0}

                def progress_callback(progress=None, total=None, message="") -> None:
                    if progress_token is None:
                        return
                    if progress is None:
                        progress_counter["value"] += 1
                        progress = progress_counter["value"]
                    self._emit_progress(progress_token, progress, total, str(message or ""))

                kwargs["progress_callback"] = progress_callback
            if "cancel_event" in signature.parameters or accepts_kwargs:
                kwargs["cancel_event"] = cancel_event

            if progress_token is not None:
                self._emit_progress(progress_token, 0, 1)
            token = set_current_tool_call_context(ctx_obj)
            try:
                if is_async:
                    # Run async handler synchronously in the event loop
                    import asyncio
                    result = asyncio.run(handler(arguments, **kwargs))
                else:
                    result = handler(arguments, **kwargs)
            finally:
                reset_current_tool_call_context(token)

            if isinstance(result, str):
                # The tool result is a JSON string (e.g.
                # {"content": "1|...", "total_lines": 7, ...}).
                # Pass it through verbatim so the bridge preserves all fields.
                content_text = result
            else:
                content_text = json.dumps(result, ensure_ascii=False)

            mcp_result = {"content": [{"type": "text", "text": content_text}]}
            if progress_token is not None:
                self._emit_progress(progress_token, 1, 1)
            return mcp_result

        except Exception as exc:
            tb = traceback.format_exc()
            logger.error("Tool %s failed:\n%s", name, tb)
            return {
                "content": [{
                    "type": "text",
                    "text": f"Error: {sanitize_error_text(f'{type(exc).__name__}: {exc}')}",
                }],
                "isError": True,
            }

    # ── Main loop ────────────────────────────────────────────────────

    def serve_forever(self):
        """Read JSON-RPC messages from stdin and respond on stdout."""
        while True:
            kind, msg = self._read_message_checked()
            if kind == "eof":
                break
            if kind == "empty":
                continue
            if kind == "parse_error":
                try:
                    self._send_error(None, -32700, "Parse error")
                except (BrokenPipeError, OSError):
                    break
                continue
            if not isinstance(msg, dict):
                try:
                    self._send_error(None, -32600, "Invalid Request")
                except (BrokenPipeError, OSError):
                    break
                continue
            if msg.get("jsonrpc") != "2.0":
                try:
                    self._send_error(msg.get("id"), -32600, "Invalid Request")
                except (BrokenPipeError, OSError):
                    break
                continue

            req_id = msg.get("id")
            method = msg.get("method", "")
            params = msg.get("params")

            # Handle notifications (no id)
            if req_id is None:
                try:
                    if method == "notifications/initialized":
                        pass  # client confirmed initialization
                    elif method == "notifications/cancelled":
                        self._handle_cancelled(params)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Ignoring malformed notification: %s", sanitize_error_text(exc, 120))
                continue

            try:
                if (
                    not isinstance(method, str)
                    or not method
                    or not isinstance(req_id, (str, int))
                    or isinstance(req_id, bool)
                ):
                    self._send_error(req_id, -32600, "Invalid Request")
                    continue
                if method == "initialize":
                    result = self._handle_initialize(params, req_id)
                elif method == "ping":
                    result = self._handle_ping(params, req_id)
                elif method == "tools/list":
                    result = self._handle_tools_list(params, req_id)
                elif method == "tools/call":
                    if not self._require_initialized(req_id):
                        continue
                    timeout = self._call_timeout
                    if isinstance(params, dict):
                        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
                        intellect_meta = (
                            meta.get("intellect") if isinstance(meta.get("intellect"), dict) else {}
                        )
                        raw_timeout = intellect_meta.get("timeout")
                        if (
                            isinstance(raw_timeout, (int, float))
                            and not isinstance(raw_timeout, bool)
                            and math.isfinite(float(raw_timeout))
                            and 0 < float(raw_timeout) <= 3600
                        ):
                            timeout = float(raw_timeout)
                    state = {
                        "cancel": threading.Event(),
                        "responded": False,
                        "cancelled": False,
                        "timed_out": False,
                        "timeout": timeout,
                        "started_at": time.monotonic(),
                        "slot": True,
                    }
                    with self._inflight_lock:
                        if self._active_calls >= self._max_concurrent_calls:
                            self._send_error(
                                req_id,
                                -32000,
                                "Too many concurrent tool calls; retry later",
                            )
                            continue
                        self._active_calls += 1
                        self._inflight[req_id] = state
                    worker = threading.Thread(
                        target=self._run_tool_call_worker,
                        args=(req_id, params, state),
                        name=f"tools-call-{req_id}",
                        daemon=True,
                    )
                    worker.start()
                    continue
                else:
                    self._send_error(req_id, -32601, f"Method not found: {sanitize_error_text(method, 80)}")
                    continue

                if result is not None:
                    self._send_result(req_id, result)

            except SystemExit:
                raise
            except Exception as exc:
                tb = traceback.format_exc()
                logger.error("Unhandled error in method %s:\n%s", method, tb)
                try:
                    self._send_error(req_id, -32603, f"Internal error: {sanitize_error_text(exc)}")
                except SystemExit:
                    # 保留退出码（0=对端断开，1=其它 stdout 写失败）
                    raise
                except (BrokenPipeError, OSError):
                    break  # stdout 断开，退出主循环
        # EOF / 断开：取消并清理所有 in-flight 请求状态。
        with self._inflight_lock:
            pending = list(self._inflight.values())
            self._inflight.clear()
        for state in pending:
            try:
                state["cancel"].set()
            except Exception:
                pass
            try:
                self._cleanup_call_processes(state, force=True)
            except Exception:
                pass


def main():
    # 同一编译产物提供 MCP 长连接与管理服务单次调用；不需要 Python 源码入口。
    if sys.argv[1:] == ["--plugin-service"]:
        from python_tool_server.plugin_service import main as service_main
        service_main()
        return
    # 忽略 SIGPIPE，防止在 stdout 写入时因对端关闭而崩溃（MCP Bridge
    # 断开根因之一）。只在服务进程本身设置：SIG_IGN 会随 execve 继承给
    # 工具 handler 派生的子进程（改变它们的失败模式），且模块级设置会
    # 污染所有 import 本模块的进程（测试、其他工具）。
    try:
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    except (AttributeError, ValueError):
        pass  # Windows 无 SIGPIPE

    parser = argparse.ArgumentParser(description="Intellect Tool MCP Server (stdio)")
    parser.add_argument(
        "--toolset", "-t",
        help="Comma-separated list of toolsets (default: all)",
    )
    parser.add_argument(
        "--expose-all",
        action="store_true",
        help="Expose all tools regardless of check_fn (for Rust agent)",
    )
    parser.add_argument(
        "--deny-dangerous-tools",
        action="store_true",
        help=(
            "Withhold tools that can execute commands, control the desktop, send messages, "
            "or reach those abilities indirectly (terminal/process, execute_code, "
            "send_message, computer_use, cronjob, delegation, kanban, discord*, "
            "intellect-yuanbao). The stdio server has no approval layer — use this for "
            "untrusted MCP clients."
        ),
    )
    fail_group = parser.add_mutually_exclusive_group()
    fail_group.add_argument(
        "--fail-closed",
        dest="fail_closed",
        action="store_true",
        default=None,
        help=(
            "Fail-closed mode (production default): reject invalid protocol/config/plugin "
            "startup instead of silently degrading."
        ),
    )
    fail_group.add_argument(
        "--no-fail-closed",
        dest="fail_closed",
        action="store_false",
        help="Explicitly disable fail-closed mode for development/tests.",
    )
    parser.add_argument(
        "--call-timeout",
        type=float,
        default=DEFAULT_TOOL_CALL_TIMEOUT,
        help=f"Default tools/call timeout seconds (default: {DEFAULT_TOOL_CALL_TIMEOUT:g})",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable debug logging",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        stream=sys.stderr,
        format="%(levelname)s: %(message)s",
    )

    toolset_filter = args.toolset.split(",") if args.toolset else None

    try:
        server = MCPToolServer(
            toolset_filter=toolset_filter,
            expose_all=args.expose_all,
            deny_dangerous=args.deny_dangerous_tools,
            fail_closed=args.fail_closed,
            call_timeout=args.call_timeout,
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("MCP server startup failed: %s", sanitize_error_text(exc))
        sys.stderr.write(f"ERROR: MCP server startup failed: {sanitize_error_text(exc)}\n")
        raise SystemExit(1) from None
    logger.info(
        "Intellect Tool MCP Server starting with %d tools on stdio",
        len(server._tools),
    )
    try:
        server.serve_forever()
    finally:
        # 解释器退出前会再次 flush sys.stdout；对端已关闭时这会重新抛出
        # BrokenPipeError 并在 stderr 打印 traceback——违背"断开时静默退出"
        # 的承诺。把 stdout 重定向到 devnull，让退出保持静默。finally 保证
        # 即使断开是通过 SystemExit 传播退出的，重定向也会先执行。
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except (AttributeError, OSError):
            pass


if __name__ == "__main__":
    main()
