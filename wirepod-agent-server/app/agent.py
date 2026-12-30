from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from .config import DEFAULT_PLUGIN_PORT, DEFAULT_TTS_URL, PLUGIN_NAME, AgentSettings
from .discovery import PluginDescriptor, parse_plugins
from .errors import AgentError
from .mcp import McpError, McpSession

API_KEY_HEADER = "Authorization"
BASE_URL_HEADER = "X-Wirepod-Base-Url"
logger = logging.getLogger(__name__)
_THINK_RE = re.compile(r"<think>.*?</think>", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class ProviderInfo:
    id: str
    name: str
    plugin: str
    requires_api_key: bool
    supports_base_url: bool
    default_base_url: str | None
    base_url_required: bool
    chat_path: str
    models_path: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "plugin": self.plugin,
            "requires_api_key": self.requires_api_key,
            "supports_base_url": self.supports_base_url,
            "default_base_url": self.default_base_url,
            "base_url_required": self.base_url_required,
        }


@dataclass(frozen=True)
class ToolBinding:
    exposed_name: str
    kind: str
    plugin: str
    tool_name: str
    call_path: str = ""
    mcp_path: str = ""


@dataclass(frozen=True)
class ToolExecution:
    name: str
    arguments: dict[str, Any]
    result: str


class AgentRuntime:
    def __init__(
        self,
        core_url: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 300.0,
        plugin_port: int = DEFAULT_PLUGIN_PORT,
        tts_url: str | None = None,
    ) -> None:
        self._core_url = core_url.rstrip("/")
        self._transport = transport
        self._timeout = timeout
        self._plugin_port = plugin_port
        resolved_tts = tts_url or os.environ.get("WIREPOD_TTS_URL", DEFAULT_TTS_URL)
        self._tts_url = resolved_tts.rstrip("/")

    def load_settings(self) -> AgentSettings:
        url = f"{self._core_url}/api/plugins/{PLUGIN_NAME}/options"
        response = self._request("GET", url)
        if response.status_code >= 400:
            raise AgentError(
                502,
                f"core returned {response.status_code} for plugin options: "
                f"{_response_detail(response)}",
                "core_error",
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise AgentError(502, "core returned invalid options JSON", "core_error") from exc
        values = data.get("values") if isinstance(data, dict) else None
        return AgentSettings.from_values(values if isinstance(values, dict) else {})

    def discover_plugins(self) -> list[PluginDescriptor]:
        response = self._request("GET", f"{self._core_url}/api/plugins")
        if response.status_code >= 400:
            raise AgentError(
                502,
                f"core returned {response.status_code} for plugin list: "
                f"{_response_detail(response)}",
                "core_error",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise AgentError(502, "core returned invalid plugin list JSON", "core_error") from exc
        return parse_plugins(payload)

    def discover_providers(
        self, descriptors: list[PluginDescriptor] | None = None
    ) -> list[ProviderInfo]:
        plugins = descriptors if descriptors is not None else self.discover_plugins()
        providers: list[ProviderInfo] = []
        for descriptor in plugins:
            info_method = descriptor.method("info")
            if info_method is None:
                continue
            response = self._request("GET", self._plugin_url(descriptor.name, info_method.path))
            if response.status_code >= 400:
                continue
            try:
                info = response.json()
            except ValueError:
                continue
            if not isinstance(info, dict) or not isinstance(info.get("id"), str):
                continue
            chat_method = descriptor.method("chat")
            models_method = descriptor.method("models")
            default_base_url = info.get("default_base_url")
            providers.append(
                ProviderInfo(
                    id=info["id"],
                    name=str(info.get("name", info["id"])),
                    plugin=descriptor.name,
                    requires_api_key=bool(info.get("requires_api_key", False)),
                    supports_base_url=bool(info.get("supports_base_url", True)),
                    default_base_url=(
                        default_base_url if isinstance(default_base_url, str) else None
                    ),
                    base_url_required=bool(info.get("base_url_required", False)),
                    chat_path=chat_method.path if chat_method else "/v1/chat/completions",
                    models_path=models_method.path if models_method else "/v1/models",
                )
            )
        return providers

    def resolve_provider(
        self,
        settings: AgentSettings,
        descriptors: list[PluginDescriptor] | None = None,
    ) -> tuple[ProviderInfo, list[PluginDescriptor]]:
        plugins = descriptors if descriptors is not None else self.discover_plugins()
        providers = self.discover_providers(plugins)
        selector = settings.provider.strip()
        if not selector:
            raise AgentError(
                400, "provider is not configured in wirepod-agent-server options", "config_error"
            )
        for provider in providers:
            if selector in (provider.id, provider.plugin):
                return provider, plugins
        raise AgentError(
            400,
            f"provider '{selector}' is not installed or has an invalid manifest",
            "config_error",
        )

    def option_choices_providers(self) -> dict[str, Any]:
        providers = self.discover_providers()
        return {
            "options": [
                {
                    "value": provider.id,
                    "label": provider.name,
                    "meta": {
                        "requires_api_key": provider.requires_api_key,
                        "api_key_supported": True,
                        "supports_base_url": provider.supports_base_url,
                        "base_url_required": provider.base_url_required,
                        "default_base_url": provider.default_base_url,
                    },
                }
                for provider in providers
            ]
        }

    def option_choices_models(self, values: dict[str, Any]) -> dict[str, Any]:
        draft = AgentSettings.from_values(values)
        payload = self.list_models(draft)
        raw_models = payload.get("data") if isinstance(payload, dict) else None
        options: list[dict[str, str]] = []
        seen: set[str] = set()
        if isinstance(raw_models, list):
            for item in raw_models:
                if not isinstance(item, dict):
                    continue
                model_id = item.get("id")
                if not isinstance(model_id, str) or not model_id or model_id in seen:
                    continue
                seen.add(model_id)
                display = item.get("name")
                label = display if isinstance(display, str) and display else model_id
                options.append({"value": model_id, "label": label})
        return {"options": options}

    def provider_headers(self, settings: AgentSettings) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        api_key = settings.api_key.strip()
        if api_key:
            headers[API_KEY_HEADER] = (
                api_key if api_key.lower().startswith("bearer ") else f"Bearer {api_key}"
            )
        base_url = settings.base_url.strip()
        if base_url:
            headers[BASE_URL_HEADER] = base_url
        return headers

    def list_models(self, settings: AgentSettings) -> dict[str, Any]:
        provider, _ = self.resolve_provider(settings)
        response = self._request(
            "GET",
            self._plugin_url(provider.plugin, provider.models_path),
            headers=self.provider_headers(settings),
        )
        if response.status_code >= 400:
            raise AgentError(
                response.status_code,
                f"provider '{provider.id}' returned {response.status_code}: "
                f"{_response_detail(response)}",
                "upstream_error",
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise AgentError(
                502, f"provider '{provider.id}' returned invalid JSON", "upstream_error"
            ) from exc
        return body if isinstance(body, dict) else {"data": body}

    def collect_tools(
        self, descriptors: list[PluginDescriptor]
    ) -> tuple[list[dict[str, Any]], dict[str, ToolBinding]]:
        definitions: list[dict[str, Any]] = []
        bindings: dict[str, ToolBinding] = {}
        for descriptor in descriptors:
            if descriptor.name == PLUGIN_NAME:
                continue
            self._add_http_tools(descriptor, definitions, bindings)
            mcp_method = descriptor.method("mcp")
            if mcp_method is not None:
                self._add_mcp_tools(descriptor.name, mcp_method.path, definitions, bindings)
        return definitions, bindings

    def _add_http_tools(
        self,
        descriptor: PluginDescriptor,
        definitions: list[dict[str, Any]],
        bindings: dict[str, ToolBinding],
    ) -> None:
        list_method = descriptor.method("tools")
        call_method = descriptor.method("tool_call")
        if list_method is None or call_method is None:
            return
        response = self._request("GET", self._plugin_url(descriptor.name, list_method.path))
        if response.status_code >= 400:
            return
        try:
            payload = response.json()
        except ValueError:
            return
        raw_tools = payload.get("tools") if isinstance(payload, dict) else None
        if not isinstance(raw_tools, list):
            return
        prefix = _tool_prefix(descriptor.name)
        for raw in raw_tools:
            if not isinstance(raw, dict):
                continue
            function = raw.get("function")
            if not isinstance(function, dict):
                continue
            original_name = function.get("name")
            if not isinstance(original_name, str) or not original_name:
                continue
            exposed = _unique_tool_name(f"{prefix}__{original_name}", bindings)
            parameters = function.get("parameters")
            if not isinstance(parameters, dict):
                parameters = {"type": "object", "properties": {}}
            definitions.append(
                {
                    "type": "function",
                    "function": {
                        "name": exposed,
                        "description": str(function.get("description") or ""),
                        "parameters": parameters,
                    },
                }
            )
            bindings[exposed] = ToolBinding(
                exposed_name=exposed,
                kind="http",
                plugin=descriptor.name,
                tool_name=original_name,
                call_path=call_method.path,
            )

    def _add_mcp_tools(
        self,
        plugin: str,
        mcp_path: str,
        definitions: list[dict[str, Any]],
        bindings: dict[str, ToolBinding],
    ) -> None:
        try:
            with McpSession(
                self._plugin_base(plugin),
                mcp_path,
                transport=self._transport,
                timeout=self._timeout,
            ) as session:
                session.initialize()
                tools = session.list_tools()
        except McpError:
            return
        prefix = _tool_prefix(plugin)
        for tool in tools:
            original_name = tool.get("name")
            if not isinstance(original_name, str) or not original_name:
                continue
            exposed = _unique_tool_name(f"{prefix}__mcp_{original_name}", bindings)
            schema = tool.get("inputSchema")
            if not isinstance(schema, dict):
                schema = {"type": "object", "properties": {}}
            definitions.append(
                {
                    "type": "function",
                    "function": {
                        "name": exposed,
                        "description": str(tool.get("description") or ""),
                        "parameters": schema,
                    },
                }
            )
            bindings[exposed] = ToolBinding(
                exposed_name=exposed,
                kind="mcp",
                plugin=plugin,
                tool_name=original_name,
                mcp_path=mcp_path,
            )

    def execute_tool(self, binding: ToolBinding, arguments: dict[str, Any]) -> str:
        try:
            if binding.kind == "http":
                url = self._plugin_url(binding.plugin, binding.call_path)
                response = self._request(
                    "POST",
                    url,
                    headers={"Content-Type": "application/json"},
                    json_body={"name": binding.tool_name, "arguments": arguments},
                )
                if response.status_code >= 400:
                    return f"tool error {response.status_code}: {_response_detail(response)}"
                try:
                    payload = response.json()
                except ValueError:
                    return response.text
                if isinstance(payload, dict) and "content" in payload:
                    payload = payload["content"]
                return payload if isinstance(payload, str) else json.dumps(
                    payload, ensure_ascii=False
                )
            if binding.kind == "mcp":
                with McpSession(
                    self._plugin_base(binding.plugin),
                    binding.mcp_path,
                    transport=self._transport,
                    timeout=self._timeout,
                ) as session:
                    session.initialize()
                    return session.call_tool(binding.tool_name, arguments)
        except (AgentError, McpError) as exc:
            return f"tool error: {exc}"
        return f"tool error: unsupported tool binding '{binding.kind}'"

    def run_message(
        self,
        message: str,
        history: list[dict[str, Any]],
        *,
        on_response: Callable[[str], Any] | None = None,
    ) -> dict[str, Any]:
        settings = self.load_settings()
        descriptors = self.discover_plugins()
        provider, descriptors = self.resolve_provider(settings, descriptors)
        definitions, bindings = self.collect_tools(descriptors)
        messages: list[dict[str, Any]] = []
        if settings.system_prompt.strip():
            messages.append({"role": "system", "content": settings.system_prompt})
        messages.extend(history)
        messages.append({"role": "user", "content": message})

        spoken: list[str] = []
        voice_errors: list[str] = []

        def emit_response(text: str) -> None:
            if not text or on_response is None:
                return
            try:
                on_response(text)
            except Exception as exc:  # noqa: BLE001 - voice failure must not break the dialog
                logger.warning("failed to voice assistant response: %s", exc)
                voice_errors.append(str(exc))
                return
            spoken.append(text)

        def build_result(reply: str) -> dict[str, Any]:
            result: dict[str, Any] = {
                "reply": reply,
                "messages": messages,
                "tool_calls": [
                    {
                        "name": item.name,
                        "arguments": item.arguments,
                        "result": item.result,
                    }
                    for item in executed
                ],
            }
            if on_response is not None:
                result["spoken_responses"] = spoken
                result["voice_errors"] = voice_errors
            return result

        headers = self.provider_headers(settings)
        chat_url = self._plugin_url(provider.plugin, provider.chat_path)
        executed: list[ToolExecution] = []
        for _round in range(max(1, settings.max_tool_rounds)):
            payload: dict[str, Any] = {"messages": messages}
            if settings.model.strip():
                payload["model"] = settings.model.strip()
            if definitions:
                payload["tools"] = definitions
            response = self._request("POST", chat_url, headers=headers, json_body=payload)
            if response.status_code >= 400:
                raise AgentError(
                    response.status_code,
                    f"provider '{provider.id}' returned {response.status_code}: "
                    f"{_response_detail(response)}",
                    "upstream_error",
                )
            assistant = _assistant_message(response, provider.id)
            visible = _visible_content(assistant.get("content"))
            tool_calls = assistant.get("tool_calls")
            messages.append(_clean_assistant_message(visible, tool_calls))
            emit_response(visible)
            if not isinstance(tool_calls, list) or not tool_calls:
                return build_result(visible)
            for index, call in enumerate(tool_calls):
                self._handle_tool_call(call, index, bindings, messages, executed)
        raise AgentError(502, "maximum tool call rounds exceeded", "agent_error")

    def run_voice_message(
        self,
        esn: str,
        message: str,
        history: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        esn_clean = esn.strip()
        if not esn_clean:
            raise AgentError(400, "esn is required for voice message", "config_error")
        settings = self.load_settings()
        on_response = (
            (lambda text: self.speak_text(esn_clean, text))
            if settings.speak_responses
            else None
        )
        result = self.run_message(message, history or [], on_response=on_response)
        result["esn"] = esn_clean
        return result

    def speak_text(self, esn: str, text: str) -> Any:
        response = self._request(
            "POST",
            f"{self._tts_url}/speak",
            headers={"Content-Type": "application/json"},
            json_body={"text": text, "esn": esn},
        )
        if response.status_code >= 400:
            raise AgentError(
                response.status_code,
                f"tts returned {response.status_code}: {_response_detail(response)}",
                "upstream_error",
            )
        try:
            body = response.json()
        except ValueError:
            body = response.text
        logger.info("voiced response for %s: %s", esn, text)
        return body

    def _handle_tool_call(
        self,
        call: Any,
        index: int,
        bindings: dict[str, ToolBinding],
        messages: list[dict[str, Any]],
        executed: list[ToolExecution],
    ) -> None:
        raw_id = call.get("id") if isinstance(call, dict) else None
        call_id = raw_id if isinstance(raw_id, str) and raw_id else f"call_{len(executed)}_{index}"
        function = call.get("function") if isinstance(call, dict) else None
        exposed = function.get("name") if isinstance(function, dict) else None
        raw_arguments = function.get("arguments", "{}") if isinstance(function, dict) else "{}"
        arguments, error = _parse_arguments(raw_arguments)
        binding = bindings.get(exposed) if isinstance(exposed, str) else None
        if binding is None:
            result = f"tool error: unknown tool '{exposed}'"
        elif arguments is None:
            result = f"tool error: invalid arguments for '{exposed}': {error}"
        else:
            result = self.execute_tool(binding, arguments)
        image = _extract_tool_image(result)
        tool_content = result
        if image is not None:
            tool_content = "Photo captured from the robot camera; attached in the next message."
        messages.append({"role": "tool", "tool_call_id": call_id, "content": tool_content})
        if image is not None:
            image_base64, mime_type = image
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "Photo from the robot camera (take_photo tool):",
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime_type};base64,{image_base64}",
                            },
                        },
                    ],
                }
            )
        executed.append(
            ToolExecution(
                name=str(exposed or ""),
                arguments=arguments if arguments is not None else {},
                result=result,
            )
        )

    def _plugin_base(self, plugin: str) -> str:
        return f"http://{plugin}:{self._plugin_port}"

    def _plugin_url(self, plugin: str, path: str) -> str:
        return f"{self._plugin_base(plugin)}{path}"

    def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                return client.request(method, url, headers=headers, json=json_body)
        except httpx.HTTPError as exc:
            raise AgentError(502, f"cannot reach {url}: {exc}", "upstream_error") from exc


def _tool_prefix(plugin_name: str) -> str:
    short = plugin_name.removeprefix("wirepod-")
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", short)


def _unique_tool_name(candidate: str, bindings: dict[str, ToolBinding]) -> str:
    base = candidate[:64]
    name = base
    index = 2
    while name in bindings:
        suffix = f"_{index}"
        name = f"{base[: 64 - len(suffix)]}{suffix}"
        index += 1
    return name


def _parse_arguments(raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    if isinstance(raw, dict):
        return raw, None
    if raw is None or raw == "":
        return {}, None
    if not isinstance(raw, str):
        return None, "arguments must be a JSON object string"
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON: {exc}"
    if not isinstance(parsed, dict):
        return None, "arguments must decode to a JSON object"
    return parsed, None


def _assistant_message(response: httpx.Response, provider_id: str) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError as exc:
        raise AgentError(
            502, f"provider '{provider_id}' returned invalid JSON", "upstream_error"
        ) from exc
    choices = data.get("choices") if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise AgentError(
            502, f"provider '{provider_id}' returned no choices", "upstream_error"
        )
    assistant = choices[0].get("message")
    if not isinstance(assistant, dict):
        raise AgentError(
            502, f"provider '{provider_id}' returned no assistant message", "upstream_error"
        )
    return assistant


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if content is None:
        return ""
    if isinstance(content, list):
        parts = [
            part["text"]
            for part in content
            if isinstance(part, dict)
            and part.get("type") == "text"
            and isinstance(part.get("text"), str)
        ]
        if parts:
            return "\n".join(parts)
    return json.dumps(content, ensure_ascii=False)


def _visible_content(content: Any) -> str:
    text = _message_text(content)
    text = _THINK_RE.sub("", text)
    return text.strip()


def _clean_assistant_message(visible: str, tool_calls: Any) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant"}
    if visible:
        message["content"] = visible
    elif isinstance(tool_calls, list) and tool_calls:
        message["content"] = None
    else:
        message["content"] = ""
    if isinstance(tool_calls, list) and tool_calls:
        message["tool_calls"] = tool_calls
    return message


def _extract_tool_image(result: str) -> tuple[str, str] | None:
    if not result.lstrip().startswith("{"):
        return None
    try:
        payload = json.loads(result)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    image_base64 = payload.get("image_base64")
    if not isinstance(image_base64, str) or not image_base64:
        return None
    mime_type = payload.get("mime_type")
    if not isinstance(mime_type, str) or not mime_type:
        mime_type = "image/jpeg"
    return image_base64, mime_type


def _response_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip() or response.reason_phrase
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
        if isinstance(payload.get("detail"), str):
            return payload["detail"]
    return json.dumps(payload, ensure_ascii=False)
