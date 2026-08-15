from __future__ import annotations

from typing import Any

import httpx

from .outbound_http import governed_http_client_options


class AiModelGatewayError(RuntimeError):
    """Raised when a configured model endpoint violates or fails the gateway contract."""


def ai_provider_id(config: dict[str, Any]) -> str:
    return str(config.get("provider") or "mimo")


def ai_provider_name(config: dict[str, Any]) -> str:
    return str(config.get("provider_name") or ai_provider_id(config))


def openai_compatible_headers(config: dict[str, Any]) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    api_key = str(config.get("api_key") or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
        if ai_provider_id(config) == "mimo":
            headers["api-key"] = api_key
    return headers


def openai_compatible_endpoint(config: dict[str, Any], path: str) -> str:
    if str(config.get("protocol") or "openai_compatible") != "openai_compatible":
        raise AiModelGatewayError("当前AI协议尚未接入受控模型网关")
    return f"{str(config['base_url']).rstrip('/')}/{path.lstrip('/')}"


def request_chat_completion(
    config: dict[str, Any],
    payload: dict[str, Any],
    *,
    transport: httpx.BaseTransport | None,
    timeout: httpx.Timeout,
    retry_without_response_format: bool = True,
) -> dict[str, Any]:
    endpoint = openai_compatible_endpoint(config, "chat/completions")
    request_payload = dict(payload)
    with httpx.Client(
        timeout=timeout,
        **governed_http_client_options(transport),
    ) as client:
        response = client.post(
            endpoint,
            headers=openai_compatible_headers(config),
            json=request_payload,
        )
        if (
            retry_without_response_format
            and response.status_code == 400
            and "response_format" in request_payload
        ):
            request_payload.pop("response_format", None)
            response = client.post(
                endpoint,
                headers=openai_compatible_headers(config),
                json=request_payload,
            )
        response.raise_for_status()
        body = response.json()
    if not isinstance(body, dict):
        raise AiModelGatewayError("AI供应商响应不是JSON对象")
    return body


def response_message_content(body: dict[str, Any]) -> str:
    try:
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AiModelGatewayError("AI供应商响应缺少choices[0].message.content") from exc
    if not isinstance(content, str):
        raise AiModelGatewayError("AI供应商响应正文格式无效")
    return content
