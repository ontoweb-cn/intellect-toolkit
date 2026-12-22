"""Python 子进程插件宿主与 JSON-RPC 协议（Stage B TK-04 / TK-05）。

协议字段参考 Rust ``intellect-core/src/plugin/subprocess_protocol.rs``：
- 行分隔 JSON（newline-delimited JSON）over 子进程 stdin/stdout；
- 消息形如 ``{jsonrpc:"2.0", id, method, params}`` / ``{jsonrpc:"2.0", id, result}``
  / ``{jsonrpc:"2.0", id, error}`` / notification（无 id）；
- 协议版本化：``SUBPROCESS_PROTOCOL_VERSION = "1.0"``，initialize 返回的
  ``protocol_version`` 必须在本宿主支持列表内，否则 fail-closed；
- 方法：``initialize`` / ``register`` / ``invoke_tool`` / ``invoke_hook`` /
  ``invoke_command`` / ``shutdown`` / ``cancel``（或
  ``notifications/cancelled``）；
- 能力门面：宿主仅允许发送 ``allowed_methods`` 内的方法（``method_whitelist``
  同义），子进程反向调用宿主只允许 ``method_whitelist`` 中声明的
  capability RPC 方法，越权方法一律返回 ``-32601`` 并记录拒绝（fail-closed）。

本模块既提供宿主侧客户端 :class:`SubprocessPluginHost`，也提供子进程侧
``python -m intellect_toolkit.subprocess_host --serve <plugin_dir>`` 运行器。
子进程插件模块（``<plugin_dir>/__init__.py``）可选实现以下约定函数：

- ``initialize(params) -> dict | None`` 返回 capabilities（可选）；
- ``register() -> list[dict] | {"registrations": list[dict]}``；
- ``invoke_tool(name, args, context, cancel_event=None, progress_callback=None) -> str``；
- ``invoke_hook(hook, payload, cancel_event=None) -> Any``；
- ``invoke_command(name, raw_args, cancel_event=None) -> Any``；
- ``shutdown() -> None``。
"""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import logging
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

JSONRPC_VERSION = "2.0"
SUBPROCESS_PROTOCOL_VERSION = "1.0"
SUPPORTED_PROTOCOL_VERSIONS = ("1.0",)
DEFAULT_INIT_TIMEOUT = 10.0
DEFAULT_CALL_TIMEOUT = 15.0
DEFAULT_SHUTDOWN_TIMEOUT = 5.0

# Minimal environment allowlist for plugin subprocesses (never inherit host secrets).
_SAFE_ENV_KEYS = frozenset({
    "PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TMPDIR",
    "TEMP", "TMP", "SYSTEMROOT", "PYTHONIOENCODING",
})

# 宿主 -> 子进程允许发送的方法白名单（capability guard）。
DEFAULT_ALLOWED_METHODS = frozenset({
    "initialize",
    "register",
    "invoke_tool",
    "invoke_hook",
    "invoke_command",
    "shutdown",
    "ping",
})

# 子进程 -> 宿主的反向调用 capability RPC 白名单。
CAPABILITY_RPC_WHITELIST = frozenset({
    "host.ping",
    "host.metadata",
    "host.log",
})
HOST_METHOD_WHITELIST = CAPABILITY_RPC_WHITELIST


class SubprocessPluginError(RuntimeError):
    """子进程插件调用失败的基类（错误信息已脱敏）。"""

    code = "subprocess_plugin_error"


class SubprocessProtocolError(SubprocessPluginError):
    code = "subprocess_protocol_error"


class SubprocessTimeoutError(SubprocessPluginError):
    code = "subprocess_timeout"


class SubprocessCancelledError(SubprocessPluginError):
    code = "subprocess_cancelled"


class SubprocessCrashedError(SubprocessPluginError):
    code = "subprocess_crashed"


class CapabilityDeniedError(SubprocessPluginError):
    code = "capability_denied"


class RPCError(SubprocessPluginError):
    """JSON-RPC error response from the subprocess plugin."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        self.rpc_code = code
        self.data = data
        self.message = message
        super().__init__(f"rpc error {code}: {message}")


_SENSITIVE_RE = re.compile(
    r"(?:\b(?:sk|ghp|gho|ghu|xoxb|xoxp)-[A-Za-z0-9_-]{6,}|Bearer\s+\S+|"
    r"(?:api[_-]?key|password|secret|token)\s*[=:]\s*\S+)",
    re.IGNORECASE,
)
_PATH_RE = re.compile(
    r"(?:/Users/|/home/|/private/|/tmp/|/var/|/opt/|/etc/|/usr/|[A-Za-z]:\\)[^\s\"']*"
)


def sanitize_subprocess_error(text: Any, limit: int = 300) -> str:
    """Strip credentials and absolute host paths from error text."""
    msg = str(text or "")
    msg = _SENSITIVE_RE.sub("[REDACTED]", msg)
    msg = _PATH_RE.sub("<path>", msg)
    msg = " ".join(msg.split())
    return msg[:limit]


def _serialize_context(context: Any) -> dict:
    """Build the subprocess context payload from host-provided context only."""
    allowed = (
        "tenant_id", "profile", "member_id", "team_id", "project_id",
        "session_id", "run_id", "client_id",
    )
    if context is None:
        return {}
    if isinstance(context, dict):
        data = context
    elif hasattr(context, "to_dict"):
        try:
            data = context.to_dict()
        except Exception:
            data = {}
    else:
        data = {name: getattr(context, name, None) for name in allowed}
    result: dict = {}
    for key in allowed:
        value = data.get(key) if isinstance(data, dict) else None
        if isinstance(value, str) and value.strip() and len(value) <= 256:
            result[key] = value.strip()
    return result


# 显式保留 subprocess context 命名别名（Stage B TK-05 能力门面约定）。
def _subprocess_context(context: Any) -> dict:
    return _serialize_context(context)


class _PendingRequest:
    __slots__ = ("queue", "request_id", "method")

    def __init__(self, request_id: Any, method: str) -> None:
        self.queue: "queue.Queue[dict]" = queue.Queue()
        self.request_id = request_id
        self.method = method


class SubprocessPluginHost:
    """Python 子进程插件宿主（JSON-RPC over stdio，版本化协议）。"""

    def __init__(
        self,
        plugin_dir: Optional[str | Path] = None,
        *,
        command: Optional[str] = None,
        args: Optional[Sequence[str]] = None,
        env: Optional[Dict[str, str]] = None,
        cwd: Optional[str | Path] = None,
        timeout: float = DEFAULT_CALL_TIMEOUT,
        init_timeout: float = DEFAULT_INIT_TIMEOUT,
        allowed_methods: Optional[Iterable[str]] = None,
        method_whitelist: Optional[Iterable[str]] = None,
        host_version: str = "0.8.20",
        host_capabilities: Optional[Dict[str, Callable[..., Any]]] = None,
        intellect_home: Optional[str] = None,
    ) -> None:
        self.plugin_dir = str(plugin_dir) if plugin_dir is not None else None
        self.command = command
        self.args = list(args or [])
        self.env = dict(env or {})
        self.cwd = str(cwd) if cwd is not None else None
        self.timeout = float(timeout)
        self.init_timeout = float(init_timeout)
        self.host_version = host_version
        self.intellect_home = intellect_home
        # allowed_methods: 宿主->子进程方法白名单；method_whitelist: 子->宿反向能力白名单。
        self.allowed_methods = frozenset(allowed_methods or DEFAULT_ALLOWED_METHODS)
        self.method_whitelist = frozenset(method_whitelist or HOST_METHOD_WHITELIST)
        self.host_capabilities: Dict[str, Callable[..., Any]] = dict(host_capabilities or {})
        self.capabilities: Dict[str, Any] = {}
        self.registrations: List[dict] = []
        self.generation: int = 0
        self.initialized: bool = False
        self._proc: Optional[subprocess.Popen] = None
        self._write_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: Dict[Any, _PendingRequest] = {}
        self._reader: Optional[threading.Thread] = None
        self._stderr_reader: Optional[threading.Thread] = None
        self._stderr_tail: Deque[str] = deque(maxlen=40)
        self._alive = False
        self._closed = False
        self._request_seq = 0
        self._notifications: Deque[dict] = deque(maxlen=64)
        self._cancelled_ids: set = set()
        self._capability_denials: List[dict] = []

    # ── process lifecycle ────────────────────────────────────────────
    def _build_command(self) -> List[str]:
        if self.command:
            return [self.command, *self.args]
        if not self.plugin_dir:
            raise SubprocessPluginError("subprocess plugin requires plugin_dir or command")
        return [
            sys.executable,
            "-m",
            "intellect_toolkit.subprocess_host",
            "--serve",
            self.plugin_dir,
        ]

    def start(self) -> None:
        if self._alive:
            return
        if self._closed:
            raise SubprocessPluginError("subprocess host already closed")
        cmd = self._build_command()
        # Minimal environment: only safe base keys + explicit plugin env.
        parent_env = os.environ
        child_env = {
            k: v
            for k, v in parent_env.items()
            if k in _SAFE_ENV_KEYS or k.startswith("XDG_")
        }
        # 确保子进程可 import 当前仓库/安装包的 intellect_toolkit。
        pkg_root = str(Path(__file__).resolve().parent.parent)
        existing_py = child_env.get("PYTHONPATH", "")
        child_env["PYTHONPATH"] = (
            pkg_root + (os.pathsep + existing_py if existing_py else "")
        )
        if self.intellect_home:
            child_env["INTELLECT_HOME"] = self.intellect_home
        child_env.update(self.env)
        try:
            popen_kwargs: Dict[str, Any] = {}
            if os.name != "nt":
                popen_kwargs["start_new_session"] = True
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=child_env,
                cwd=self.cwd,
                **popen_kwargs,
            )
        except Exception as exc:  # noqa: BLE001
            raise SubprocessPluginError(
                f"failed to start subprocess plugin: {sanitize_subprocess_error(exc)}"
            ) from None
        self._alive = True
        self._closed = False
        self._reader = threading.Thread(
            target=self._reader_loop, name="subprocess-plugin-reader", daemon=True
        )
        self._reader.start()
        self._stderr_reader = threading.Thread(
            target=self._stderr_loop, name="subprocess-plugin-stderr", daemon=True
        )
        self._stderr_reader.start()

    def _stderr_loop(self) -> None:
        stream = getattr(self._proc, "stderr", None)
        if stream is None:
            return
        try:
            for line in stream:
                line = line.strip()
                if line:
                    self._stderr_tail.append(sanitize_subprocess_error(line))
        except Exception:
            pass

    def _reader_loop(self) -> None:
        stream = getattr(self._proc, "stdout", None)
        if stream is None:
            return
        try:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    logger.debug("subprocess plugin emitted non-JSON line")
                    continue
                if not isinstance(msg, dict):
                    continue
                has_id = "id" in msg
                has_method = "method" in msg
                req_id = msg.get("id")
                scalar_id = isinstance(req_id, (str, int)) and not isinstance(req_id, bool)
                if has_id and has_method:
                    # 反向请求：子进程调用宿主能力，按 method_whitelist 守卫。
                    if not scalar_id:
                        continue
                    self._handle_reverse_request(msg)
                elif has_id:
                    if not scalar_id:
                        continue
                    self._dispatch_response(msg)
                elif has_method:
                    self._handle_notification(msg)
        except Exception as exc:  # noqa: BLE001
            logger.debug("subprocess plugin reader stopped: %s", sanitize_subprocess_error(exc))
        finally:
            self._mark_dead("subprocess plugin stdout closed")

    def _mark_dead(self, reason: str) -> None:
        was_alive = self._alive
        self._alive = False
        crash = {
            "__crash__": True,
            "reason": sanitize_subprocess_error(reason),
        }
        with self._pending_lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for req in pending:
            try:
                req.queue.put_nowait(crash)
            except Exception:
                pass
        if was_alive:
            logger.debug("subprocess plugin marked dead: %s", crash["reason"])

    def _handle_reverse_request(self, msg: dict) -> None:
        req_id = msg.get("id")
        method = msg.get("method", "")
        params = msg.get("params") or {}
        if method not in self.method_whitelist:
            self._capability_denials.append({"method": str(method)[:80], "reason": "not_whitelisted"})
            logger.warning(
                "subprocess plugin attempted non-whitelisted host method: %s",
                sanitize_subprocess_error(method, 80),
            )
            self._write_message({
                "jsonrpc": JSONRPC_VERSION,
                "id": req_id,
                "error": {"code": -32601, "message": "Method not found"},
            })
            return
        handler = self.host_capabilities.get(method)

        def _dispatch() -> None:
            try:
                if handler is None:
                    if method == "host.ping":
                        result: Any = {"ok": True, "protocol_version": SUBPROCESS_PROTOCOL_VERSION}
                    elif method == "host.metadata":
                        result = {
                            "host_version": self.host_version,
                            "protocol_version": SUBPROCESS_PROTOCOL_VERSION,
                        }
                    elif method == "host.log":
                        logger.info(
                            "subprocess plugin log: %s",
                            sanitize_subprocess_error((params or {}).get("message", "")),
                        )
                        result = {"ok": True}
                    else:
                        raise RPCError(-32601, "Method not found")
                else:
                    result = handler(**params) if isinstance(params, dict) else handler(params)
            except Exception as exc:  # noqa: BLE001
                try:
                    self._write_message({
                        "jsonrpc": JSONRPC_VERSION,
                        "id": req_id,
                        "error": {
                            "code": int(getattr(exc, "rpc_code", -32000)),
                            "message": sanitize_subprocess_error(getattr(exc, "message", exc)),
                        },
                    })
                except Exception:
                    pass
                return
            try:
                self._write_message({"jsonrpc": JSONRPC_VERSION, "id": req_id, "result": result})
            except Exception:
                pass

        if handler is None:
            _dispatch()
        else:
            # Custom host capabilities may block; run them outside the reader
            # thread so responses/notifications are not stalled.
            threading.Thread(
                target=_dispatch,
                name="subprocess-plugin-host-rpc",
                daemon=True,
            ).start()

    def _handle_notification(self, msg: dict) -> None:
        method = msg.get("method", "")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if method in ("notifications/cancelled", "cancel"):
            req_id = params.get("requestId", params.get("id"))
            if not isinstance(req_id, (str, int)) or isinstance(req_id, bool):
                logger.warning("subprocess plugin sent invalid cancelled request id")
                return
            self._cancelled_ids.add(req_id)
            with self._pending_lock:
                req = self._pending.pop(req_id, None)
            if req is not None:
                try:
                    req.queue.put_nowait({"__cancelled__": True})
                except Exception:
                    pass
            return
        self._notifications.append({"method": str(method)[:80]})

    def _dispatch_response(self, msg: dict) -> None:
        if msg.get("jsonrpc") != JSONRPC_VERSION:
            logger.warning("subprocess plugin sent invalid jsonrpc version")
        req_id = msg.get("id")
        has_result = "result" in msg
        has_error = "error" in msg
        if has_result and has_error:
            # JSON-RPC 2.0 §5.1：result/error 互斥。
            with self._pending_lock:
                req = self._pending.pop(req_id, None)
            if req is not None:
                req.queue.put_nowait({
                    "__protocol_error__": True,
                    "reason": "response has both result and error",
                })
            return
        with self._pending_lock:
            req = self._pending.pop(req_id, None)
        if req is not None:
            req.queue.put_nowait(msg)

    def _write_message(self, msg: dict) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise SubprocessCrashedError("subprocess plugin stdin unavailable")
        payload = json.dumps(msg, ensure_ascii=False)
        with self._write_lock:
            try:
                proc.stdin.write(payload + "\n")
                proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                self._mark_dead("subprocess plugin stdin closed")
                raise SubprocessCrashedError("subprocess plugin pipe closed") from None

    def _next_request_id(self) -> int:
        with self._pending_lock:
            self._request_seq += 1
            return self._request_seq

    def is_alive(self) -> bool:
        if not self._alive or self._proc is None:
            return False
        return self._proc.poll() is None

    def request(
        self,
        method: str,
        params: Optional[dict] = None,
        *,
        timeout: Optional[float] = None,
    ) -> Any:
        """Send a whitelisted JSON-RPC request and wait for its result."""
        if method not in self.allowed_methods:
            raise CapabilityDeniedError(
                f"method not allowed by subprocess whitelist: {sanitize_subprocess_error(method, 80)}"
            )
        if not self.is_alive():
            raise SubprocessCrashedError("subprocess plugin is not running")
        req_id = self._next_request_id()
        pending = _PendingRequest(req_id, method)
        with self._pending_lock:
            self._pending[req_id] = pending
        msg: dict = {"jsonrpc": JSONRPC_VERSION, "id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        try:
            self._write_message(msg)
        except SubprocessCrashedError:
            with self._pending_lock:
                self._pending.pop(req_id, None)
            raise
        effective_timeout = self.timeout if timeout is None else float(timeout)
        try:
            reply = pending.queue.get(timeout=effective_timeout)
        except queue.Empty:
            # 超时：取消并清理子进程，避免遗留挂死进程/请求状态。
            self.cancel(req_id, reason="timeout")
            with self._pending_lock:
                self._pending.pop(req_id, None)
            self.stop(force=True)
            raise SubprocessTimeoutError(
                f"subprocess method '{method}' timed out after {effective_timeout:g}s"
            ) from None
        if reply.get("__crash__"):
            raise SubprocessCrashedError(
                reply.get("reason") or "subprocess plugin crashed"
            )
        if reply.get("__protocol_error__"):
            raise SubprocessProtocolError(reply.get("reason") or "invalid JSON-RPC response")
        if reply.get("__cancelled__"):
            raise SubprocessCancelledError(f"subprocess method '{method}' cancelled")
        if "error" in reply:
            err = reply.get("error") or {}
            raise RPCError(
                int(err.get("code", -32000)),
                sanitize_subprocess_error(err.get("message", "rpc error")),
                data=err.get("data"),
            )
        return reply.get("result")

    def notify(self, method: str, params: Optional[dict] = None) -> None:
        if not self.is_alive():
            raise SubprocessCrashedError("subprocess plugin is not running")
        msg: dict = {"jsonrpc": JSONRPC_VERSION, "method": method}
        if params is not None:
            msg["params"] = params
        self._write_message(msg)

    def cancel(self, request_id: Any, reason: str = "") -> None:
        """Send ``notifications/cancelled`` and unblock any local waiter."""
        self._cancelled_ids.add(request_id)
        try:
            if self.is_alive():
                self.notify(
                    "notifications/cancelled",
                    {"requestId": request_id, "reason": sanitize_subprocess_error(reason, 80)},
                )
        except SubprocessPluginError:
            pass
        with self._pending_lock:
            req = self._pending.pop(request_id, None)
        if req is not None:
            try:
                req.queue.put_nowait({"__cancelled__": True})
            except Exception:
                pass

    # ── protocol methods ─────────────────────────────────────────────
    def initialize(self, capabilities: Optional[dict] = None) -> dict:
        """Perform versioned initialize handshake (fail-closed)."""
        if not self.is_alive():
            self.start()
        home = self.intellect_home
        if home is None:
            try:
                from intellect_toolkit.intellect_constants import get_intellect_home

                home = str(get_intellect_home())
            except Exception:
                home = os.environ.get("INTELLECT_HOME", "")
        params = {
            "protocol_version": SUBPROCESS_PROTOCOL_VERSION,
            "host_version": self.host_version,
            "intellect_home": home,
            "capabilities": dict(capabilities or {}),
        }
        try:
            result = self.request("initialize", params, timeout=self.init_timeout)
        except Exception:
            self.stop(force=True)
            raise
        if not isinstance(result, dict):
            self.stop(force=True)
            raise SubprocessProtocolError("initialize result must be an object")
        version = result.get("protocol_version")
        if version not in SUPPORTED_PROTOCOL_VERSIONS:
            self.stop(force=True)
            raise SubprocessProtocolError(
                f"unsupported subprocess protocol version: {sanitize_subprocess_error(version, 32)}"
            )
        caps = result.get("capabilities", {})
        if caps is None:
            caps = {}
        if not isinstance(caps, dict):
            self.stop(force=True)
            raise SubprocessProtocolError("initialize capabilities must be an object")
        self.capabilities = dict(caps)
        self.initialized = True
        return result

    def register(self) -> List[dict]:
        if not self.initialized:
            raise SubprocessProtocolError("subprocess plugin not initialized")
        result = self.request("register", {})
        if isinstance(result, dict):
            regs = result.get("registrations", [])
        elif isinstance(result, list):
            regs = result
        else:
            raise SubprocessProtocolError("register result must be a list or object")
        if not isinstance(regs, list):
            raise SubprocessProtocolError("register registrations must be a list")
        cleaned: List[dict] = []
        for item in regs:
            if not isinstance(item, dict):
                continue
            entry: dict = {"type": str(item.get("type", ""))[:32]}
            for key in ("name", "toolset", "hook", "description", "args_hint"):
                if isinstance(item.get(key), str):
                    entry[key] = item[key][:128]
            if isinstance(item.get("schema"), dict):
                entry["schema"] = item["schema"]
            if isinstance(item.get("requires_env"), list):
                entry["requires_env"] = [str(x)[:64] for x in item["requires_env"]]
            cleaned.append(entry)
        self.registrations = cleaned
        self.generation += 1
        return cleaned

    def invoke_tool(
        self,
        name: str,
        args: Optional[dict] = None,
        context: Any = None,
        *,
        timeout: Optional[float] = None,
        progress_token: Any = None,
    ) -> str:
        if not self.initialized:
            raise SubprocessProtocolError("subprocess plugin not initialized")
        params: dict = {
            "name": name,
            "args": args if isinstance(args, dict) else {},
            "context": _subprocess_context(context),
        }
        if progress_token is not None and isinstance(progress_token, (str, int)) and not isinstance(progress_token, bool):
            params["_meta"] = {"progressToken": progress_token}
        result = self.request(
            "invoke_tool",
            params,
            timeout=timeout,
        )
        if not isinstance(result, dict) or not isinstance(result.get("result"), str):
            raise SubprocessProtocolError("invoke_tool result must contain string 'result'")
        return result["result"]

    def invoke_hook(
        self,
        hook: str,
        payload: Optional[dict] = None,
        *,
        timeout: Optional[float] = None,
    ) -> Any:
        if not self.initialized:
            raise SubprocessProtocolError("subprocess plugin not initialized")
        result = self.request(
            "invoke_hook",
            {"hook": hook, "payload": payload if isinstance(payload, dict) else {}},
            timeout=timeout,
        )
        if not isinstance(result, dict):
            raise SubprocessProtocolError("invoke_hook result must be an object")
        return result.get("result")

    def invoke_command(
        self,
        name: str,
        raw_args: str = "",
        *,
        timeout: Optional[float] = None,
    ) -> Any:
        if not self.initialized:
            raise SubprocessProtocolError("subprocess plugin not initialized")
        result = self.request(
            "invoke_command",
            {"name": name, "raw_args": str(raw_args)},
            timeout=timeout,
        )
        if not isinstance(result, dict):
            raise SubprocessProtocolError("invoke_command result must be an object")
        return result.get("result")

    def ping(self) -> dict:
        result = self.request("ping", {}, timeout=self.init_timeout)
        return result if isinstance(result, dict) else {"ok": True}

    def shutdown(self, timeout: float = DEFAULT_SHUTDOWN_TIMEOUT) -> None:
        if not self.is_alive():
            self._cleanup()
            return
        try:
            self.request("shutdown", {}, timeout=timeout)
        except Exception:
            pass
        self._cleanup()

    def stop(self, *, force: bool = False) -> None:
        """Terminate the subprocess and release all pending state."""
        if force:
            self._cleanup(force=True)
        else:
            self.shutdown()

    def _signal_process_group(self, proc: subprocess.Popen, sig: int) -> None:
        if proc.poll() is not None:
            return
        try:
            if hasattr(os, "killpg") and proc.pid:
                pgid = os.getpgid(proc.pid)
                if pgid and pgid != os.getpgid(0):
                    os.killpg(pgid, sig)
                    return
        except Exception:
            pass
        try:
            if sig == signal.SIGKILL:
                proc.kill()
            else:
                proc.terminate()
        except Exception:
            pass

    def _cleanup(self, force: bool = False) -> None:
        proc = self._proc
        if proc is not None:
            try:
                if proc.stdin is not None and not force:
                    try:
                        proc.stdin.close()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=0.2 if force else 1.5)
                except Exception:
                    self._signal_process_group(proc, signal.SIGTERM)
                    try:
                        proc.wait(timeout=1.0)
                    except Exception:
                        self._signal_process_group(proc, signal.SIGKILL)
                        try:
                            proc.wait(timeout=1.0)
                        except Exception:
                            pass
            except Exception:
                pass
        self._mark_dead("closed")
        self._alive = False
        self._closed = True
        self.initialized = False

    def close(self) -> None:
        self.shutdown()

    def __enter__(self) -> "SubprocessPluginHost":
        self.start()
        self.initialize()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.shutdown()


# Compatibility alias used in some integrations.
SubprocessHost = SubprocessPluginHost


# ---------------------------------------------------------------------------
# Subprocess-side plugin runner (``python -m intellect_toolkit.subprocess_host --serve``)
# ---------------------------------------------------------------------------


def _load_plugin_module(plugin_dir: Path):
    init_file = plugin_dir / "__init__.py"
    if not init_file.is_file():
        raise FileNotFoundError("plugin __init__.py not found")
    digest = uuid.uuid5(uuid.NAMESPACE_URL, str(plugin_dir.resolve())).hex[:12]
    module_name = f"intellect_subprocess_plugin_{digest}"
    spec = importlib.util.spec_from_file_location(
        module_name, init_file, submodule_search_locations=[str(plugin_dir)]
    )
    if spec is None or spec.loader is None:
        raise ImportError("cannot build plugin module spec")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _call_with_optional_kwargs(fn: Callable, args: Sequence[Any], **optional) -> Any:
    try:
        sig = inspect.signature(fn)
        params = sig.parameters.values()
        accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
        names = {p.name for p in params}
    except (TypeError, ValueError):
        return fn(*args)
    kwargs = {}
    for key, value in optional.items():
        if accepts_kwargs or key in names:
            kwargs[key] = value
    return fn(*args, **kwargs)


def _serve_plugin(plugin_dir: str) -> int:
    """Run the subprocess side of the plugin JSON-RPC protocol."""
    path = Path(plugin_dir)
    try:
        module = _load_plugin_module(path)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"plugin load failed: {sanitize_subprocess_error(exc)}\n")
        return 1

    write_lock = threading.Lock()
    state_lock = threading.Lock()
    inflight: Dict[Any, dict] = {}
    plugins_regs: List[dict] = []

    def send(msg: dict) -> None:
        payload = json.dumps(msg, ensure_ascii=False)
        with write_lock:
            try:
                sys.stdout.write(payload + "\n")
                sys.stdout.flush()
            except (BrokenPipeError, OSError):
                pass

    def send_error(req_id: Any, code: int, message: str) -> None:
        send({
            "jsonrpc": JSONRPC_VERSION,
            "id": req_id,
            "error": {"code": code, "message": sanitize_subprocess_error(message)},
        })

    def run_invocation(req_id: Any, method: str, params: dict, state: dict) -> None:
        cancel_event: threading.Event = state["cancel"]
        progress_token = None
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        if "progressToken" in meta and isinstance(meta.get("progressToken"), (str, int)) and not isinstance(meta.get("progressToken"), bool):
            progress_token = meta.get("progressToken")

        def progress_callback(progress: float = 0, total: float | None = None, message: str = "") -> None:
            if progress_token is None:
                return
            payload: dict = {
                "progressToken": progress_token,
                "progress": progress,
            }
            if total is not None:
                payload["total"] = total
            if message:
                payload["message"] = sanitize_subprocess_error(message, 120)
            send({"jsonrpc": JSONRPC_VERSION, "method": "notifications/progress", "params": payload})

        try:
            if method == "invoke_tool":
                fn = getattr(module, "invoke_tool", None)
                if fn is None:
                    raise RPCError(-32601, "Method not found: invoke_tool")
                value = _call_with_optional_kwargs(
                    fn,
                    (params.get("name", ""), params.get("args", {}), params.get("context", {})),
                    cancel_event=cancel_event,
                    progress_callback=progress_callback,
                )
                result_payload: Any = {"result": value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}
            elif method == "invoke_hook":
                fn = getattr(module, "invoke_hook", None)
                if fn is None:
                    raise RPCError(-32601, "Method not found: invoke_hook")
                value = _call_with_optional_kwargs(
                    fn,
                    (params.get("hook", ""), params.get("payload", {})),
                    cancel_event=cancel_event,
                )
                result_payload = {"result": value}
            elif method == "invoke_command":
                fn = getattr(module, "invoke_command", None)
                if fn is None:
                    raise RPCError(-32601, "Method not found: invoke_command")
                value = _call_with_optional_kwargs(
                    fn,
                    (params.get("name", ""), params.get("raw_args", "")),
                    cancel_event=cancel_event,
                )
                result_payload = {"result": value}
            else:
                raise RPCError(-32601, "Method not found")
        except Exception as exc:  # noqa: BLE001
            with state_lock:
                if state.get("responded"):
                    return
                state["responded"] = True
                inflight.pop(req_id, None)
            send_error(req_id, int(getattr(exc, "rpc_code", -32000)), getattr(exc, "message", exc))
            return
        with state_lock:
            if state.get("responded"):
                return
            state["responded"] = True
            inflight.pop(req_id, None)
        send({"jsonrpc": JSONRPC_VERSION, "id": req_id, "result": result_payload})

    initialized = False
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            send_error(None, -32700, "Parse error")
            continue
        if not isinstance(msg, dict):
            send_error(None, -32600, "Invalid Request")
            continue
        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if req_id is None:
            if method in ("notifications/cancelled", "cancel"):
                target_id = params.get("requestId", params.get("id"))
                if not isinstance(target_id, (str, int)) or isinstance(target_id, bool):
                    continue
                with state_lock:
                    st = inflight.get(target_id)
                    if st is not None:
                        st["cancel"].set()
                        if not st.get("responded"):
                            st["responded"] = True
                            inflight.pop(target_id, None)
                            send_error(target_id, -32800, "Request cancelled")
            continue
        if (
            msg.get("jsonrpc") != JSONRPC_VERSION
            or not isinstance(method, str)
            or not method
            or (not isinstance(req_id, (str, int)) or isinstance(req_id, bool))
        ):
            send_error(req_id, -32600, "Invalid Request")
            continue

        if method == "initialize":
            if "protocol_version" not in params:
                send_error(req_id, -32602, "Missing protocol_version")
                continue
            version = params.get("protocol_version")
            if version not in SUPPORTED_PROTOCOL_VERSIONS:
                send_error(req_id, -32602, "Unsupported protocol version")
                continue
            caps: dict = {}
            init_fn = getattr(module, "initialize", None)
            if init_fn is not None:
                try:
                    raw_caps = _call_with_optional_kwargs(init_fn, (params,))
                    if isinstance(raw_caps, dict):
                        caps = raw_caps
                except Exception as exc:  # noqa: BLE001
                    send_error(req_id, -32000, exc)
                    continue
            initialized = True
            send({
                "jsonrpc": JSONRPC_VERSION,
                "id": req_id,
                "result": {
                    "protocol_version": SUBPROCESS_PROTOCOL_VERSION,
                    "capabilities": caps,
                },
            })
            continue
        if method in ("register", "invoke_tool", "invoke_hook", "invoke_command", "shutdown") and not initialized:
            send_error(req_id, -32600, "Not initialized: send initialize first")
            continue
        if method == "register":
            try:
                reg_fn = getattr(module, "register", None)
                if reg_fn is None:
                    regs: Any = []
                else:
                    regs = _call_with_optional_kwargs(reg_fn, ())
                    if isinstance(regs, dict):
                        regs = regs.get("registrations", [])
                    if not isinstance(regs, list):
                        regs = []
                plugins_regs = [r for r in regs if isinstance(r, dict)]
                send({
                    "jsonrpc": JSONRPC_VERSION,
                    "id": req_id,
                    "result": {"registrations": plugins_regs},
                })
            except Exception as exc:  # noqa: BLE001
                send_error(req_id, -32000, exc)
            continue
        if method == "shutdown":
            shutdown_fn = getattr(module, "shutdown", None)
            if shutdown_fn is not None:
                try:
                    _call_with_optional_kwargs(shutdown_fn, ())
                except Exception:
                    pass
            send({"jsonrpc": JSONRPC_VERSION, "id": req_id, "result": {}})
            break
        if method == "ping":
            send({"jsonrpc": JSONRPC_VERSION, "id": req_id, "result": {"ok": True}})
            continue
        if method in ("invoke_tool", "invoke_hook", "invoke_command"):
            state = {"cancel": threading.Event(), "responded": False}
            with state_lock:
                inflight[req_id] = state
            thread = threading.Thread(
                target=run_invocation,
                args=(req_id, method, params, state),
                name=f"plugin-{method}-{req_id}",
                daemon=True,
            )
            thread.start()
            continue
        send_error(req_id, -32601, "Method not found")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Intellect subprocess plugin host/runner")
    parser.add_argument("--serve", metavar="PLUGIN_DIR", help="Run plugin JSON-RPC server mode")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.serve:
        return _serve_plugin(args.serve)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
