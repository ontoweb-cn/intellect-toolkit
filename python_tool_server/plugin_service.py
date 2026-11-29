"""Gateway 的内部插件服务入口，仅通过受信任的父进程 stdio 调用。"""
import contextlib
import json
import sys


def dispatch(request):
    """只调用插件显式公开的服务，权限级别由插件声明，不能由请求降级。"""
    # S-3：不再硬依赖 `intellect_cli.plugins`。主程序在线时
    # `ensure_plugins_discovered()` 委托给主程序 PluginManager，独立模式下返回
    # 工具层自带的 MinimalPluginHost（见 intellect_toolkit.plugin_host）。
    from intellect_toolkit.plugin_host import ensure_plugins_discovered

    if not isinstance(request, dict) or set(request) != {"plugin", "service", "action", "payload", "context", "domain"}:
        return {"status": 400, "data": {"code": "INPUT_INVALID", "error": "插件服务请求格式错误"}}
    context = request["context"]
    if not isinstance(context, dict) or not context.get("actor") or context.get("permission") not in {"admin", "session"}:
        return {"status": 403, "data": {"code": "FORBIDDEN", "error": "缺少宿主授权上下文"}}
    try:
        host = ensure_plugins_discovered()
        find_loaded = getattr(host, "_find_loaded", None)
        if callable(find_loaded):
            loaded = find_loaded(request["plugin"])
        else:
            loaded = getattr(host, "plugins", {}).get(request["plugin"])
        if not loaded or not loaded.enabled or loaded.status != "loaded" or loaded.module is None:
            raise KeyError("plugin")
        factory = getattr(loaded.module, "get_remote_service", None)
        if not callable(factory):
            raise KeyError("service")
        permission, service = factory(request["service"])
        if permission != context["permission"]:
            return {"status": 403, "data": {"code": "FORBIDDEN", "error": "插件服务权限不匹配"}}
        kwargs = {"actor": context["actor"]}
        if permission == "session":
            if not isinstance(context.get("session_id"), str) or not context["session_id"]:
                return {"status": 403, "data": {"code": "FORBIDDEN", "error": "缺少会话授权"}}
            kwargs["session_id"] = context["session_id"]
        if request["domain"] is not None:
            kwargs["domain"] = request["domain"]
        return {"status": 200, "data": service(request["action"], request["payload"], **kwargs)}
    except KeyError:
        return {"status": 404, "data": {"code": "SERVICE_NOT_FOUND", "error": "插件未启用或服务未公开"}}
    except Exception as exc:
        # 不回传未知异常原文，避免把连接串或密钥写入 HTTP 响应。
        code = getattr(exc, "code", "SERVICE_UNAVAILABLE")
        statuses = {"FORBIDDEN": 403, "PACK_NOT_FOUND": 404, "ARTIFACT_NOT_FOUND": 404,
                    "REVISION_CONFLICT": 409, "VERSION_EXISTS": 409, "VALIDATION_REQUIRED": 409,
                    "ARTIFACT_CHANGED": 409, "CATALOG_STORAGE_UNAVAILABLE": 503,
                    "MODEL_CONFIG_UNAVAILABLE": 503}
        inputs = {"CATALOG_INVALID", "PACK_INVALID", "PARAM_INVALID", "INPUT_INVALID", "CONFIG_INVALID",
                  "PACK_HASH_MISMATCH", "CATALOG_NOT_INITIALIZED", "DOMAIN_UNSUPPORTED"}
        known = code in statuses or code in inputs
        return {"status": statuses.get(code, 400 if known else 503), "data": {
            "code": code if known else "SERVICE_UNAVAILABLE",
            "error": str(exc) if known else "插件服务不可用，请检查服务日志"}}


def main():
    """有界读取单条 JSON，插件的普通输出转 stderr，stdout 只返回协议数据。"""
    raw = sys.stdin.buffer.read(2 * 1024 * 1024 + 1)
    try:
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError()
        request = json.loads(raw)
        with contextlib.redirect_stdout(sys.stderr):
            response = dispatch(request)
    except (ValueError, UnicodeError):
        response = {"status": 400, "data": {"code": "INPUT_INVALID", "error": "请求不是有效 JSON"}}
    sys.stdout.write(json.dumps(response, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
