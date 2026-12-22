"""
ToolMCPBridge — routes tool dispatch through a Python MCP server subprocess.

Provides a drop-in replacement for ``registry.dispatch()`` that sends tool
calls over MCP JSON-RPC to a ``python_tool_server`` subprocess.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from typing import Any

logger = logging.getLogger(__name__)


class ToolMCPBridge:
    """Manages a Python Tool MCP Server subprocess and routes tool calls through it.

    Usage::

        bridge = ToolMCPBridge(toolset_filter=["core", "file"])
        bridge.start()
        result = bridge.dispatch("read_file", {"path": "...", "limit": 5})
        bridge.stop()
    """

    def __init__(
        self,
        toolset_filter: list[str] | None = None,
        server_args: list[str] | None = None,
        read_timeout: float = 10.0,
    ):
        self._toolset_filter = toolset_filter
        self._server_args = server_args or []
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._next_id = 1
        self._started = False
        self._read_timeout = read_timeout

    # ── Lifecycle ─────────────────────────────────────────────────────

    def start(self) -> None:
        """Launch the Python MCP tool server subprocess."""
        if self._started:
            return

        cmd = [sys.executable, "-m", "python_tool_server"]
        if self._toolset_filter:
            cmd.extend(["--toolset", ",".join(self._toolset_filter)])
        cmd.extend(self._server_args)

        logger.info("Starting MCP tool bridge: %s", " ".join(cmd))

        self._process = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,  # capture Python logs
            text=True,
            bufsize=1,  # line-buffered
        )

        # Perform MCP initialize handshake
        init_response = self._send_request("initialize", {
            "protocolVersion": "2025-03-26",
            "clientInfo": {"name": "intellect-agent", "version": "0.8.20"},
        })
        if init_response is None:
            self._check_stderr()
            raise RuntimeError("MCP bridge initialize failed — see stderr above")

        # Send initialized notification
        self._send_notification("notifications/initialized")

        self._started = True
        logger.info(
            "MCP tool bridge ready: %s v%s",
            init_response.get("serverInfo", {}).get("name", "?"),
            init_response.get("serverInfo", {}).get("version", "?"),
        )

    def stop(self) -> None:
        """Terminate the MCP tool server subprocess."""
        with self._lock:
            if self._process:
                try:
                    self._process.terminate()
                    self._process.wait(timeout=5)
                except Exception:
                    self._process.kill()
                    self._process.wait(timeout=5)
                self._process = None
            self._started = False

    def restart(self) -> None:
        """Restart the bridge (useful after tool additions/changes)."""
        self.stop()
        self.start()

    @property
    def is_running(self) -> bool:
        return self._started and self._process is not None and self._process.poll() is None

    # ── Tool dispatch ─────────────────────────────────────────────────

    def dispatch(self, name: str, args: dict[str, Any], **kwargs: Any) -> str | None:
        """Call a tool via MCP and return the result as a JSON string.

        Returns ``None`` when the bridge cannot handle this tool (tool not
        found, bridge unavailable, timeout, etc.) — the caller should fall
        through to ``registry.dispatch()``.

        Returns a JSON result string only when the tool was **successfully**
        executed by the bridge.
        """
        result = self._send_request(
            "tools/call",
            {"name": name, "arguments": args},
        )
        if result is None:
            # Request failed entirely (timeout, connection error, or
            # the bridge returned a JSON-RPC error such as "Unknown tool").
            # Return None so the caller falls through to direct dispatch.
            return None

        # Extract text content from MCP response
        content = result.get("content", [])
        texts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                texts.append(item.get("text", ""))
        text_result = "\n".join(texts)

        # If the tool returned an error, return None to cascade
        if result.get("isError"):
            logger.warning(
                "Bridge: tool %s returned isError — cascading to direct dispatch: %s",
                name, text_result[:200],
            )
            return None

        # If the result looks like valid JSON, return as-is
        # (Python tools return JSON strings; MCP wraps them in text content)
        if text_result.startswith("{") or text_result.startswith("["):
            return text_result

        return json.dumps({"content": text_result})

    # ── Internal JSON-RPC helpers ─────────────────────────────────────

    @staticmethod
    def _read_line_with_timeout(stream, timeout: float) -> str | None:
        """Read a line from a pipe stream with timeout. Returns None on timeout."""
        import select

        try:
            fd = stream.fileno()
        except (OSError, AttributeError):
            return None

        readable, _, _ = select.select([fd], [], [], timeout)
        if not readable:
            return None  # timeout
        return stream.readline()

    def _send_request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Send a JSON-RPC request and wait for the response (with timeout)."""
        with self._lock:
            if not self._process or self._process.stdin is None or self._process.stdout is None:
                return None

            req_id = self._next_id
            self._next_id += 1

            payload = {
                "jsonrpc": "2.0",
                "method": method,
                "id": req_id,
            }
            if params is not None:
                payload["params"] = params

            line = json.dumps(payload, ensure_ascii=False)
            self._process.stdin.write(line + "\n")
            self._process.stdin.flush()

            # Read response line with timeout (prevents hang on unresponsive child)
            response_line = self._read_line_with_timeout(
                self._process.stdout, self._read_timeout,
            )
            if response_line is None:
                logger.warning(
                    "MCP bridge: read timeout (%ss) on method=%s, tool=%s",
                    self._read_timeout, method,
                    params.get("name") if isinstance(params, dict) else "?",
                )
                self._check_stderr()
                return None
            if not response_line:
                self._check_stderr()
                return None

            try:
                response = json.loads(response_line.strip())
            except json.JSONDecodeError:
                logger.warning("MCP bridge: invalid JSON response: %s", response_line[:200])
                return None

            if "error" in response:
                err = response["error"]
                logger.warning(
                    "MCP bridge error [%s]: %s — method=%s, tool=%s",
                    err.get("code", "?"), err.get("message", "?"),
                    method, params.get("name") if isinstance(params, dict) else "?",
                )
                return None  # signal caller to fall through

            return response.get("result")

    def _send_notification(self, method: str, params: dict[str, Any] | None = None) -> None:
        """Send a JSON-RPC notification (no id, no response)."""
        with self._lock:
            if not self._process or self._process.stdin is None:
                return
            payload = {"jsonrpc": "2.0", "method": method}
            if params is not None:
                payload["params"] = params
            line = json.dumps(payload, ensure_ascii=False)
            self._process.stdin.write(line + "\n")
            self._process.stdin.flush()

    def _read_stderr(self) -> str:
        """Read any buffered stderr output (non-blocking)."""
        if not self._process or self._process.stderr is None:
            return ""
        import select
        try:
            if select.select([self._process.stderr], [], [], 0.1)[0]:
                return self._process.stderr.read()
        except Exception:
            pass
        return ""

    def _check_stderr(self) -> None:
        """Log any stderr output from the subprocess."""
        stderr = self._read_stderr()
        if stderr:
            for line in stderr.strip().splitlines():
                logger.warning("MCP bridge stderr: %s", line)


# ── Module-level bridge singleton ────────────────────────────────────

_bridge: ToolMCPBridge | None = None
"""The active MCP bridge instance. ``None`` = direct dispatch (default)."""


def get_bridge() -> ToolMCPBridge | None:
    return _bridge


def set_bridge(bridge: ToolMCPBridge | None) -> None:
    """Enable or disable the MCP tool bridge.

    When enabled, **every** tool call runs through a Python MCP Server
    subprocess instead of calling ``registry.dispatch()`` directly.

    Usage::

        from python_tool_server.bridge import set_bridge, ToolMCPBridge

        # Enable
        bridge = ToolMCPBridge()
        bridge.start()
        set_bridge(bridge)

        # Disable
        set_bridge(None)
    """
    global _bridge
    if _bridge is not None:
        _bridge.stop()
    _bridge = bridge


def dispatch_via_bridge(name: str, args: dict[str, Any], **kwargs: Any) -> str | None:
    """Dispatch a tool call through the active MCP bridge, or return None.

    Returns the result string if the bridge handled the call, or None
    if no bridge is active (caller should fall through to direct dispatch).
    """
    global _bridge
    # Lazy auto-init: when ``INTELLECT_MCP_BRIDGE=1``, start the bridge on
    # the first tool call.  This means components that never call tools
    # (e.g. a read-only webui page) don't spawn a subprocess.
    _ensure_auto_bridge()
    if _bridge is not None and _bridge.is_running:
        return _bridge.dispatch(name, args, **kwargs)
    return None


# ── Auto-init via environment variable ───────────────────────────────
#
# Set ``INTELLECT_MCP_BRIDGE=1`` (or any truthy value) to route **every**
# tool call through the MCP bridge automatically, without any code change::
#
#     INTELLECT_MCP_BRIDGE=1 python cli.py -q "read Cargo.toml"
#     INTELLECT_MCP_BRIDGE=1 python -m intellect_webui
#
# The bridge starts on the first import of this module (lazy: the
# subprocess is spawned only when ``dispatch_via_bridge()`` is first
# called, so components that never call tools don't pay the cost).

_AUTO_BRIDGE_TRIED = False


def _ensure_auto_bridge():
    """Called on the first ``dispatch_via_bridge()`` call when the env var is set."""
    global _bridge, _AUTO_BRIDGE_TRIED
    if _AUTO_BRIDGE_TRIED:
        return
    _AUTO_BRIDGE_TRIED = True

    if not os.environ.get("INTELLECT_MCP_BRIDGE"):
        return  # env var not set — stay with direct dispatch

    logger.info("INTELLECT_MCP_BRIDGE set — auto-starting MCP bridge")
    try:
        bridge = ToolMCPBridge(server_args=["--expose-all"])
        bridge.start()
        _bridge = bridge
        logger.info("MCP bridge auto-started (PID %s) with --expose-all", bridge._process.pid)
    except Exception as exc:
        logger.warning("MCP bridge auto-start failed (%s); using direct dispatch", exc)
