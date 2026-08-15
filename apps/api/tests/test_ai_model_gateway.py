from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.ai_model_catalog import provider_presets
from app.ai_model_gateway import openai_compatible_headers
from app.config_store import ConfigStoreError, EncryptedBootstrapStore
from app.credential_probe import probe_ai_model
from app.system_settings_schemas import AiModelInput


def _openai_input(*, api_key: str | None = "sk-test-openai-protected") -> AiModelInput:
    return AiModelInput(
        provider="openai",
        provider_name="OpenAI",
        protocol="openai_compatible",
        base_url="https://api.openai.com/v1",
        model="gpt-5.2",
        api_key=api_key,
    )


def test_provider_catalog_includes_mainstream_and_custom_compatible_endpoints() -> None:
    presets = provider_presets()
    ids = {item.id for item in presets}

    assert {
        "mimo",
        "openai",
        "deepseek",
        "qwen",
        "zhipu",
        "moonshot",
        "doubao",
        "hunyuan",
        "qianfan",
        "openrouter",
        "siliconflow",
        "custom",
    } <= ids
    assert all(item.protocol == "openai_compatible" for item in presets)


def test_ai_config_preserves_masked_key_only_for_same_provider_endpoint(
    tmp_path: Path,
) -> None:
    store = EncryptedBootstrapStore(tmp_path, Fernet.generate_key().decode("ascii"))
    state = store.save_ai_model(_openai_input())

    assert state.provider == "openai"
    assert state.provider_name == "OpenAI"
    assert state.api_key_configured is True

    updated = _openai_input(api_key=None).model_copy(update={"model": "gpt-5-mini"})
    store.save_ai_model(updated)
    assert store.raw_ai_model()["api_key"] == "sk-test-openai-protected"  # type: ignore[index]

    changed_endpoint = AiModelInput(
        provider="openai",
        provider_name="OpenAI",
        base_url="https://example.com/v1",
        model="gpt-5-mini",
    )
    with pytest.raises(ConfigStoreError, match="API Key"):
        store.save_ai_model(changed_endpoint)


def test_public_plain_http_ai_endpoint_is_rejected_but_loopback_is_allowed() -> None:
    with pytest.raises(ValidationError, match="HTTPS"):
        AiModelInput(
            provider="custom",
            provider_name="Unsafe",
            base_url="http://example.com/v1",
            model="example-model",
        )

    local = AiModelInput(
        provider="custom",
        provider_name="Local model",
        base_url="http://127.0.0.1:11434/v1",
        model="local-model",
    )
    assert local.api_key is None


def test_generic_probe_falls_back_to_minimal_chat_when_models_is_unsupported() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(404, json={"detail": "unsupported"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"finish_reason": "stop", "message": {"content": "OK"}},
                ],
            },
        )

    result = probe_ai_model(_openai_input(), httpx.MockTransport(handler))

    assert result.ok is True
    assert result.provider == "openai"
    assert [request.url.path for request in requests] == [
        "/v1/models",
        "/v1/chat/completions",
    ]
    assert requests[-1].headers["authorization"] == "Bearer sk-test-openai-protected"
    assert "api-key" not in requests[-1].headers


def test_mimo_keeps_legacy_dual_auth_header_compatibility() -> None:
    headers = openai_compatible_headers(
        {"provider": "mimo", "api_key": "tp-protected"},
    )

    assert headers["Authorization"] == "Bearer tp-protected"
    assert headers["api-key"] == "tp-protected"
