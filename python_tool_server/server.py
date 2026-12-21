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
import os
import signal
import sys
import traceback
from typing import Any

logger = logging.getLogger(__name__)

# ── MCP Protocol Constants ─────────────────────────────────────────────

MCP_PROTOCOL_VERSION = "2025-03-26"
BUFFER_SIZE = 65536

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
    ):
        from tools.registry import discover_builtin_tools, registry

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
            logger.warning("Plugin discovery failed (non-fatal): %s", exc)
        self._registry = registry
        self._toolset_filter = toolset_filter
        self._expose_all = expose_all
        self._deny_dangerous = deny_dangerous
        self._withheld: list[str] = []
        self._dangerous_exposed: list[str] = []
        self._tools: dict[str, dict[str, Any]] = {}
        self._capabilities = {"tools": {}}
        self._initialized = False

        # Build the tool index at init time
        self._build_tool_index()

    def _build_tool_index(self):
        """Scan the registry and build our tool index."""
        for entry in self._registry._snapshot_entries():
            if self._toolset_filter and entry.toolset not in self._toolset_filter:
                continue

            # stdio 服务直接调用 handler，没有主程序的审批/人工确认层。默认保持
            # 与既有契约一致（不裁剪工具集），但下面会告警；宿主可用
            # --deny-dangerous-tools 把命令执行/写盘/外发三类工具整体摘掉。
            if entry.toolset in _DANGEROUS_TOOLSETS:
                if self._deny_dangerous:
                    self._withheld.append(entry.name)
                    continue
                self._dangerous_exposed.append(entry.name)

            name = entry.name
            schema = entry.schema
            description = schema.get("description", "")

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
            self._tools[name] = {
                "mcp_spec": mcp_tool,
                "handler": entry.handler,
                "is_async": entry.is_async,
                "requires_scope": list(entry.requires_scope),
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
                    self._tools[meta_name] = {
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

        if self._withheld:
            logger.warning(
                "withheld %d dangerous tool(s): %s (--deny-dangerous-tools)",
                len(self._withheld),
                ", ".join(sorted(self._withheld)),
            )
        elif self._dangerous_exposed:
            logger.warning(
                "exposing %d tool(s) from dangerous toolsets without an approval layer "
                "over stdio: %s — pass --deny-dangerous-tools if this client is not trusted",
                len(self._dangerous_exposed),
                ", ".join(sorted(self._dangerous_exposed)),
            )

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

    # ── Method handlers ──────────────────────────────────────────────

    def _handle_initialize(self, params: dict | None, id: Any):
        """MCP initialize handshake."""
        client_version = (params or {}).get("protocolVersion", "")
        self._initialized = True
        return {
            "protocolVersion": MCP_PROTOCOL_VERSION,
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
        tools = [t["mcp_spec"] for t in self._tools.values()]
        return {"tools": tools}

    def _handle_tools_call(self, params: dict | None, id: Any):
        """MCP tools/call — invoke a tool by name with arguments."""
        if not params:
            self._send_error(id, -32602, "Missing params")
            return None

        name = params.get("name", "")
        arguments = params.get("arguments", {})

        if not name:
            self._send_error(id, -32602, "Missing tool name")
            return None

        tool = self._tools.get(name)
        if not tool:
            available = list(self._tools.keys())
            self._send_error(id, -32602, f"Unknown tool: {name}. Available: {available}")
            return None

        # Invoke the tool handler
        try:
            handler = tool["handler"]
            is_async = tool["is_async"]
            # 会话归属只能来自宿主通过 MCP 元数据传入的上下文，不能从模型
            # arguments 中提取。每次调用使用局部变量，避免共享桥接串会话。
            import inspect
            meta = params.get("_meta", {})
            context = meta.get("intellect", {}) if isinstance(meta, dict) else {}
            task_id = context.get("task_id") if isinstance(context, dict) else None
            from tools.registry import (
                ToolCallContext,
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
            kwargs = {}
            signature = inspect.signature(handler)
            if ctx_obj is not None and (
                "context" in signature.parameters
                or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in signature.parameters.values()
                )
            ):
                kwargs["context"] = ctx_obj
            if isinstance(task_id, str) and 0 < len(task_id) <= 256:
                if "task_id" in signature.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values()
                ):
                    kwargs["task_id"] = task_id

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
            return mcp_result

        except Exception as exc:
            tb = traceback.format_exc()
            logger.error("Tool %s failed:\n%s", name, tb)
            return {
                "content": [{"type": "text", "text": f"Error: {exc}"}],
                "isError": True,
            }

    # ── Main loop ────────────────────────────────────────────────────

    def serve_forever(self):
        """Read JSON-RPC messages from stdin and respond on stdout."""
        while True:
            msg = self._read_message()
            if msg is None:
                break  # EOF

            req_id = msg.get("id")
            method = msg.get("method", "")
            params = msg.get("params")

            # Handle notifications (no id)
            if req_id is None:
                if method == "notifications/initialized":
                    pass  # client confirmed initialization
                elif method == "notifications/cancelled":
                    pass
                continue

            # Route to handler
            try:
                if method == "initialize":
                    result = self._handle_initialize(params, req_id)
                elif method == "ping":
                    result = self._handle_ping(params, req_id)
                elif method == "tools/list":
                    result = self._handle_tools_list(params, req_id)
                elif method == "tools/call":
                    result = self._handle_tools_call(params, req_id)
                else:
                    self._send_error(req_id, -32601, f"Method not found: {method}")
                    continue

                if result is not None:
                    self._send_result(req_id, result)

            except Exception as exc:
                tb = traceback.format_exc()
                logger.error("Unhandled error in method %s:\n%s", method, tb)
                try:
                    self._send_error(req_id, -32603, f"Internal error: {exc}")
                except SystemExit:
                    # 保留退出码（0=对端断开，1=其它 stdout 写失败）
                    raise
                except (BrokenPipeError, OSError):
                    break  # stdout 断开，退出主循环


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

    server = MCPToolServer(
        toolset_filter=toolset_filter,
        expose_all=args.expose_all,
        deny_dangerous=args.deny_dangerous_tools,
    )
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
