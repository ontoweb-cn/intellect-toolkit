"""Aux LLM 注入点与内置最小实现（D-TK1=C）。

`tools/` 里的 vision / web 摘要 / browser / 审批分类 / mcp 等能力需要一次"旁路 LLM 调用"。
这些调用原先直接依赖 `agent.auxiliary_client`（5,891 行，附带 provider registry 与 OAuth 刷新）。
本模块把该依赖收敛成一个**可注入的协议**：

1. **注入优先**：宿主（主程序）调用 `set_aux_llm_provider(agent.auxiliary_client)` 注册实现，
   全部调用转发过去，行为与改造前逐字节一致。
2. **内置最小实现**：无宿主时（Rust 容器 / 独立安装的 wheel）只用 `config.yaml` 里的
   `base_url`/`api_key`/`model` 走 OpenAI 兼容接口，单次调用，不做 OAuth、不接 provider registry。
3. **不可用即降级**：无配置或需要主程序专属能力（订阅制 OAuth、provider registry）时抛
   `tools.lazy_deps.FeatureUnavailable`，错误信息含 "aux LLM not configured"，由调用方降级。

解析顺序（`_impl`）：已注册的 provider → 主程序模块（延迟导入，开发期与全量测试期自动生效）
→ 内置实现。第三级在主程序环境里是死路径，仅在独立安装时启用。
"""

from __future__ import annotations

import importlib
import logging
import os
import re
from typing import Any, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

# 宿主注册的实现：模块对象或任意带同名方法的对象。
_PROVIDER: Any | None = None

# 只提示一次的降级告警（避免每次旁路调用都刷日志）。
_WARNED: set[str] = set()

# 回环地址：允许空 api_key（本地无鉴权端点）。
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

# 按配置键缓存的 OpenAI 客户端（避免每次旁路调用新建连接池）。
_CLIENT_CACHE: dict[tuple, Any] = {}


# ---------------------------------------------------------------------------
# 注入点
# ---------------------------------------------------------------------------


def set_aux_llm_provider(provider: Any) -> None:
    """注册宿主实现（通常是 `agent.auxiliary_client` 模块）。"""
    global _PROVIDER
    _PROVIDER = provider


def clear_aux_llm_provider() -> None:
    """撤销注入，回到"主程序模块 → 内置实现"的解析链（测试用）。"""
    global _PROVIDER
    _PROVIDER = None


def get_aux_llm_provider() -> Any | None:
    """返回当前显式注入的实现（未注入时为 None）。"""
    return _PROVIDER


def install_main_provider() -> bool:
    """把主程序 `agent.auxiliary_client` 注册为 provider。

    主程序入口（`run_agent.py`、`cli.py`、`gateway/run.py`、`tui_gateway/server.py`）调用。
    独立安装环境里 `agent` 不可导入，返回 False，调用方继续走内置实现。
    """
    module = _main_module()
    if module is None:
        return False
    set_aux_llm_provider(module)
    return True


def _warn_once(key: str, message: str, *args: Any) -> None:
    """同类降级只告警一次，避免旁路调用刷屏。"""
    if key in _WARNED:
        return
    _WARNED.add(key)
    logger.warning(message, *args, exc_info=True)


def _main_module() -> Any | None:
    """返回主程序的 `agent.auxiliary_client` 模块，不可用时返回 None。

    只有"宿主不存在"（缺 `agent*`）才静默回落；其他导入期异常说明环境有问题，
    告警一次再回落，避免把依赖缺失伪装成"未配置 aux"。
    """
    try:
        return importlib.import_module("agent.auxiliary_client")
    except ModuleNotFoundError as exc:
        missing = exc.name or ""
        if missing == "agent" or missing.startswith("agent."):
            return None
        _warn_once(
            f"main-import:{missing}",
            "aux_llm: agent.auxiliary_client 导入失败（缺依赖 %s），回落到内置实现",
            missing,
        )
        return None
    except Exception as exc:  # 导入期副作用异常
        _warn_once(
            f"main-import:{type(exc).__name__}",
            "aux_llm: agent.auxiliary_client 导入异常（%s），回落到内置实现",
            exc,
        )
        return None


_BUILTIN: "_BuiltinAuxLLM | None" = None


def _builtin() -> "_BuiltinAuxLLM":
    global _BUILTIN
    if _BUILTIN is None:
        _BUILTIN = _BuiltinAuxLLM()
    return _BUILTIN


def _impl(name: str) -> Any:
    """按 注入 → 主程序模块 → 内置实现 解析协议方法。"""
    provider = _PROVIDER
    if provider is not None:
        candidate = getattr(provider, name, None)
        if candidate is not None:
            return candidate
    module = _main_module()
    if module is not None:
        candidate = getattr(module, name, None)
        if candidate is not None:
            return candidate
    return getattr(_builtin(), name)


# ---------------------------------------------------------------------------
# 协议符号（`tools/*` 唯一入口）
# ---------------------------------------------------------------------------


def call_llm(*args: Any, **kwargs: Any) -> Any:
    """同步旁路 LLM 调用。签名与 `agent.auxiliary_client.call_llm` 完全一致。"""
    return _impl("call_llm")(*args, **kwargs)


async def async_call_llm(*args: Any, **kwargs: Any) -> Any:
    """异步旁路 LLM 调用。签名与 `agent.auxiliary_client.async_call_llm` 完全一致。"""
    return await _impl("async_call_llm")(*args, **kwargs)


def extract_content_or_reasoning(*args: Any, **kwargs: Any) -> str:
    """从响应中取文本，content 为空时回退到 reasoning 字段。"""
    return _impl("extract_content_or_reasoning")(*args, **kwargs)


def get_async_text_auxiliary_client(*args: Any, **kwargs: Any) -> Any:
    """返回 (async client, model)。无可用配置时返回 (None, None)。"""
    return _impl("get_async_text_auxiliary_client")(*args, **kwargs)


def get_auxiliary_extra_body(*args: Any, **kwargs: Any) -> dict:
    """返回请求体附加字段（portal tags 等），内置实现返回空 dict。"""
    return _impl("get_auxiliary_extra_body")(*args, **kwargs)


def resolve_provider_client(*args: Any, **kwargs: Any) -> Any:
    """按 provider 名解析客户端。需要 provider registry，内置实现抛 FeatureUnavailable。"""
    return _impl("resolve_provider_client")(*args, **kwargs)


def resolve_vision_provider_client(*args: Any, **kwargs: Any) -> Any:
    """解析 (provider, client, model) 供 vision 使用。"""
    return _impl("resolve_vision_provider_client")(*args, **kwargs)


def _read_main_provider() -> str:
    """读取主模型 provider（小写）。"""
    return _impl("_read_main_provider")()


def _read_main_model() -> str:
    """读取主模型名。"""
    return _impl("_read_main_model")()


# ---------------------------------------------------------------------------
# 内置最小实现
# ---------------------------------------------------------------------------


def _unavailable(reason: str, missing: tuple[str, ...] = ("openai",)) -> Exception:
    """构造 FeatureUnavailable（延迟导入，避免 toolkit 对 tools 的模块级依赖）。"""
    from tools.lazy_deps import FeatureUnavailable

    return FeatureUnavailable("aux_llm", missing, f"aux LLM not configured: {reason}")


def _missing_sdk(exc: Exception) -> Exception:
    from tools.lazy_deps import FeatureUnavailable

    return FeatureUnavailable("aux_llm", ("openai",), f"内置 aux LLM 需要 openai SDK（{exc}）")


def _validate_base_url(base_url: str) -> None:
    """最小合法性校验：协议白名单 + 主机名 + 端口可解析。

    不做内网/明文拦截（与主程序 `agent.auxiliary_client._validate_base_url` 口径一致），
    只保证畸形地址在构造客户端前给出明确错误。
    """
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https"):
        raise _unavailable(
            f"base_url 协议不支持：{parsed.scheme or base_url!r}（内置实现仅支持 http/https）"
        )
    if not parsed.hostname:
        raise _unavailable(f"base_url 缺少主机名：{base_url!r}")
    try:
        parsed.port
    except ValueError as exc:
        raise _unavailable(f"base_url 端口非法：{base_url!r}") from exc


def _is_loopback(base_url: str) -> bool:
    if not base_url:
        return False
    return (urlparse(base_url).hostname or "").lower() in _LOOPBACK_HOSTS


def _cached_client(client_kwargs: dict, *, is_async: bool) -> Any:
    """按 (async, base_url, timeout, api_key 指纹) 缓存客户端。

    配置变更会得到新的键，因此热更新仍然生效；缓存避免每次旁路调用新建
    httpx 连接池导致句柄泄漏。
    """
    key = (
        is_async,
        client_kwargs.get("base_url"),
        client_kwargs.get("timeout"),
        hash(client_kwargs.get("api_key") or ""),
    )
    client = _CLIENT_CACHE.get(key)
    if client is None:
        try:
            import openai
        except ImportError as exc:
            raise _missing_sdk(exc) from exc
        factory = openai.AsyncOpenAI if is_async else openai.OpenAI
        client = factory(**client_kwargs)
        _CLIENT_CACHE[key] = client
    return client


def _load_config() -> dict:
    """读取 config.yaml：优先 toolkit 自带实现，其次主程序 `intellect_cli.config`。

    读取失败会告警一次并返回空 dict（调用方随后报 "aux LLM not configured"），
    避免配置损坏被静默吞掉。
    """
    for module_name in ("intellect_toolkit.config", "intellect_cli.config"):
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError:
            continue
        try:
            config = module.load_config()
        except Exception as exc:
            _warn_once(
                f"config:{module_name}",
                "aux_llm: 读取 %s 配置失败，按空配置处理",
                module_name,
            )
            logger.debug("aux_llm: %s.load_config() 抛错: %s", module_name, exc)
            continue
        if isinstance(config, dict):
            return config
    return {}


def _string_field(section: Any, key: str) -> str:
    if isinstance(section, str):
        return section.strip() if key == "default" else ""
    if isinstance(section, dict):
        value = section.get(key, "")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


class _BuiltinAuxLLM:
    """只用 `config.yaml` 的 OpenAI 兼容最小实现。

    明确**不**做：provider registry 查找、OAuth 刷新（codex / xai / intellect-auth 订阅）、
    anthropic messages 与 codex responses 协议转换。这些路径统一抛 FeatureUnavailable。
    """

    SUPPORTED_API_MODES = ("", "chat_completions", "auto")

    # -- 配置解析 ---------------------------------------------------------

    def _settings(
        self,
        task: Optional[str],
        provider: Optional[str],
        model: Optional[str],
        base_url: Optional[str],
        api_key: Optional[str],
    ) -> dict:
        config = _load_config()
        auxiliary = config.get("auxiliary")
        task_cfg = {}
        if isinstance(auxiliary, dict) and task:
            candidate = auxiliary.get(task)
            if isinstance(candidate, dict):
                task_cfg = candidate
        model_cfg = config.get("model")

        resolved_provider = (
            provider
            or _string_field(task_cfg, "provider")
            or _string_field(model_cfg, "provider")
        )
        resolved_model = (
            model
            or _string_field(task_cfg, "model")
            or _string_field(model_cfg, "default")
        )
        resolved_base_url = (
            base_url
            or _string_field(task_cfg, "base_url")
            or _string_field(model_cfg, "base_url")
        )
        resolved_api_key = (
            api_key
            or _string_field(task_cfg, "api_key")
            or _string_field(model_cfg, "api_key")
            or os.getenv("OPENAI_API_KEY", "").strip()
        )
        timeout = 60.0
        for section in (task_cfg, auxiliary if isinstance(auxiliary, dict) else {}):
            raw = section.get("timeout") if isinstance(section, dict) else None
            if isinstance(raw, (int, float)) and raw > 0:
                timeout = float(raw)
                break
        return {
            "provider": resolved_provider,
            "model": resolved_model,
            "base_url": resolved_base_url,
            "api_key": resolved_api_key,
            "timeout": timeout,
        }

    def _client_kwargs(self, api_mode: Optional[str], settings: dict) -> dict:
        """配置完整性闸门 + OpenAI 客户端参数。"""
        mode = (api_mode or "").strip().lower()
        if mode not in self.SUPPORTED_API_MODES:
            raise _unavailable(
                f"api_mode={mode!r} 需要主程序（内置实现仅支持 OpenAI 兼容 chat completions）"
            )
        if not settings["base_url"] and not settings["api_key"]:
            raise _unavailable(
                "config.yaml 未配置 auxiliary.<task> 或 model 段的 base_url/api_key"
            )
        if not settings["model"]:
            raise _unavailable(
                "未配置模型（auxiliary.<task>.model 或 model.default），内置实现不做默认值兜底"
            )
        base_url = settings["base_url"]
        if base_url:
            _validate_base_url(base_url)
        api_key = settings["api_key"]
        if not api_key:
            if not _is_loopback(base_url):
                raise _unavailable(
                    "base_url 指向非本机端点但缺少 api_key；拒绝发送占位凭证"
                )
            api_key = "not-configured"
        return {
            "base_url": base_url or None,
            "api_key": api_key,
            "timeout": settings["timeout"],
        }

    def _request_kwargs(
        self,
        settings: dict,
        messages: list,
        temperature: Optional[float],
        max_tokens: Optional[int],
        tools: Optional[list],
        extra_body: Optional[dict],
    ) -> dict:
        request: dict[str, Any] = {
            "model": settings["model"],
            "messages": messages,
        }
        if temperature is not None:
            request["temperature"] = temperature
        if max_tokens is not None:
            request["max_tokens"] = max_tokens
        if tools:
            request["tools"] = tools
        if extra_body:
            request["extra_body"] = extra_body
        return request

    # -- 调用 -------------------------------------------------------------

    def call_llm(
        self,
        task: Optional[str] = None,
        *,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        api_mode: Optional[str] = None,
        main_runtime: Optional[dict] = None,
        messages: list,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        tools: Optional[list] = None,
        timeout: Optional[float] = None,
        extra_body: Optional[dict] = None,
        single_request: bool = False,
    ) -> Any:
        settings = self._settings(task, provider, model, base_url, api_key)
        client_kwargs = self._client_kwargs(api_mode, settings)
        if timeout is not None:
            client_kwargs["timeout"] = timeout
        client = _cached_client(client_kwargs, is_async=False)
        return client.chat.completions.create(
            **self._request_kwargs(settings, messages, temperature, max_tokens, tools, extra_body)
        )

    async def async_call_llm(
        self,
        task: Optional[str] = None,
        *,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        api_mode: Optional[str] = None,
        main_runtime: Optional[dict] = None,
        messages: list,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        tools: Optional[list] = None,
        timeout: Optional[float] = None,
        extra_body: Optional[dict] = None,
    ) -> Any:
        settings = self._settings(task, provider, model, base_url, api_key)
        client_kwargs = self._client_kwargs(api_mode, settings)
        if timeout is not None:
            client_kwargs["timeout"] = timeout
        client = _cached_client(client_kwargs, is_async=True)
        return await client.chat.completions.create(
            **self._request_kwargs(settings, messages, temperature, max_tokens, tools, extra_body)
        )

    # -- 解析类能力（主程序专属） -----------------------------------------

    def get_async_text_auxiliary_client(
        self, task: str = "", *, main_runtime: Optional[dict] = None
    ) -> tuple[Any | None, Optional[str]]:
        """返回 (async client, model)；未配置时统一返回 (None, None)。

        已配置时返回真实客户端，调用方（`tools/web_tools.py`）用 `client is None`
        判定"aux 是否可用"，因此不能只给模型不给客户端。
        """
        settings = self._settings(task or None, None, None, None, None)
        if not settings["base_url"] and not settings["api_key"]:
            return None, None
        client_kwargs = self._client_kwargs(None, settings)
        return _cached_client(client_kwargs, is_async=True), settings["model"]

    def get_auxiliary_extra_body(self) -> dict:
        return {}

    def resolve_provider_client(self, provider: str = "", **kwargs: Any) -> Any:
        raise _unavailable(
            "provider registry 与 OAuth 凭据由主程序提供，内置实现不做按名解析"
        )

    def resolve_vision_provider_client(self, **kwargs: Any) -> Any:
        """返回 (provider, client, model)，供 `tools/vision_tools` 判断 vision 可用性。

        已配置时直接给出 OpenAI 兼容客户端（与 `call_llm` 走同一套配置）；
        未配置则抛 FeatureUnavailable，让 vision 工具按"缺依赖"隐藏。
        """
        settings = self._settings(
            "vision",
            kwargs.get("provider"),
            kwargs.get("model"),
            kwargs.get("base_url"),
            kwargs.get("api_key"),
        )
        client_kwargs = self._client_kwargs(kwargs.get("api_mode"), settings)
        client = _cached_client(client_kwargs, is_async=bool(kwargs.get("async_mode")))
        return settings["provider"] or "custom", client, settings["model"]

    def _read_main_provider(self) -> str:
        config = _load_config()
        return _string_field(config.get("model"), "provider").lower()

    def _read_main_model(self) -> str:
        config = _load_config()
        return _string_field(config.get("model"), "default")

    # -- 纯函数 -----------------------------------------------------------

    def extract_content_or_reasoning(self, response: Any) -> str:
        """content 为空时回退 reasoning 字段（与主程序同口径的纯函数实现）。"""
        message = response.choices[0].message
        content = (message.content or "").strip()

        if content:
            cleaned = re.sub(
                r"<(?:think|thinking|reasoning|thought|REASONING_SCRATCHPAD)>"
                r".*?"
                r"</(?:think|thinking|reasoning|thought|REASONING_SCRATCHPAD)>",
                "",
                content,
                flags=re.DOTALL | re.IGNORECASE,
            ).strip()
            if cleaned:
                return cleaned

        reasoning_parts: list[str] = []
        for field in ("reasoning", "reasoning_content"):
            value = getattr(message, field, None)
            if value and isinstance(value, str) and value.strip() and value not in reasoning_parts:
                reasoning_parts.append(value.strip())

        details = getattr(message, "reasoning_details", None)
        if details and isinstance(details, list):
            for detail in details:
                if isinstance(detail, dict):
                    summary = (
                        detail.get("summary")
                        or detail.get("content")
                        or detail.get("text")
                    )
                    if summary and summary not in reasoning_parts:
                        reasoning_parts.append(
                            summary.strip() if isinstance(summary, str) else str(summary)
                        )

        if reasoning_parts:
            return "\n\n".join(reasoning_parts)

        return ""
