import httpx

from .ai_model_gateway import (
    AiModelGatewayError,
    openai_compatible_endpoint,
    openai_compatible_headers,
    request_chat_completion,
    response_message_content,
)
from .outbound_http import governed_http_client_options
from .system_settings_schemas import AiModelInput, CredentialTestResult, DataSourcesInput

TUSHARE_ENDPOINT = "http://api.tushare.pro"


def probe_tushare(
    config: DataSourcesInput,
    transport: httpx.BaseTransport | None = None,
) -> CredentialTestResult:
    try:
        with httpx.Client(
            timeout=10,
            **governed_http_client_options(transport),
        ) as client:
            response = client.post(
                TUSHARE_ENDPOINT,
                json={
                    "api_name": "trade_cal",
                    "token": config.tushare_token.get_secret_value(),
                    "params": {"exchange": "SSE", "start_date": "20260101", "end_date": "20260102"},
                    "fields": "exchange,cal_date,is_open",
                },
            )
            response.raise_for_status()
            payload = response.json()
        if payload.get("code") != 0:
            return CredentialTestResult(
                provider="tushare",
                ok=False,
                message="Tushare凭据验证失败，请检查Token、权限或服务状态",
            )
        return CredentialTestResult(
            provider="tushare",
            ok=True,
            message="Tushare Pro连接与Token验证通过",
        )
    except (httpx.HTTPError, ValueError):
        return CredentialTestResult(
            provider="tushare",
            ok=False,
            message="无法连接Tushare Pro，请检查网络、Token和服务状态",
        )


def probe_tdx(config: DataSourcesInput) -> CredentialTestResult:
    access_key = config.tdx_access_key.get_secret_value()
    if not access_key.startswith("TDX-"):
        return CredentialTestResult(
            provider="tdx",
            ok=False,
            message="通达信访问凭据格式无效",
        )
    return CredentialTestResult(
        provider="tdx",
        ok=True,
        message="通达信凭据格式通过；实际行情连通性需由Windows采集器验证",
    )


def probe_akshare() -> CredentialTestResult:
    try:
        import akshare as ak  # type: ignore[import-untyped]

        trade_dates = ak.tool_trade_date_hist_sina()
        if trade_dates.empty or "trade_date" not in trade_dates.columns:
            return CredentialTestResult(
                provider="akshare",
                ok=False,
                message="AKShare接口返回为空或字段不完整",
            )
        return CredentialTestResult(
            provider="akshare",
            ok=True,
            message="AKShare安装正常，新浪交易日历接口返回有效数据",
        )
    except Exception:
        return CredentialTestResult(
            provider="akshare",
            ok=False,
            message="AKShare调用失败，请检查依赖版本、网络或上游数据源",
        )


def probe_ai_model(
    config: AiModelInput,
    transport: httpx.BaseTransport | None = None,
) -> CredentialTestResult:
    provider = config.provider
    provider_name = config.provider_name
    raw_config = config.model_dump(mode="json", exclude={"api_key"})
    raw_config["base_url"] = str(config.base_url).rstrip("/")
    raw_config["api_key"] = (
        config.api_key.get_secret_value() if config.api_key is not None else ""
    )
    endpoint = openai_compatible_endpoint(raw_config, "models")
    try:
        with httpx.Client(
            timeout=12,
            **governed_http_client_options(transport),
        ) as client:
            response = client.get(
                endpoint,
                headers=openai_compatible_headers(raw_config),
            )
        if response.status_code not in {404, 405}:
            response.raise_for_status()
            payload = response.json()
            models = payload.get("data", []) if isinstance(payload, dict) else []
            model_ids = {
                item.get("id")
                for item in models
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
        else:
            model_ids = set()
        if model_ids:
            if config.model not in model_ids:
                return CredentialTestResult(
                    provider=provider,
                    ok=False,
                    message=f"{provider_name}连接成功，但当前账号未返回所选模型ID。",
                )
            return CredentialTestResult(
                provider=provider,
                ok=True,
                message=f"{provider_name}连接、凭据和模型验证通过。",
            )
        body = request_chat_completion(
            raw_config,
            {
                "model": config.model,
                "temperature": 0,
                "max_tokens": 4,
                "messages": [{"role": "user", "content": "只回复OK"}],
            },
            transport=transport,
            timeout=httpx.Timeout(20.0, connect=8.0),
            retry_without_response_format=False,
        )
        response_message_content(body)
        return CredentialTestResult(
            provider=provider,
            ok=True,
            message=f"{provider_name}完成最小推理验证，当前模型可调用。",
        )
    except (AiModelGatewayError, httpx.HTTPError, ValueError, KeyError):
        return CredentialTestResult(
            provider=provider,
            ok=False,
            message=f"无法验证{provider_name}，请检查Base URL、API Key、模型ID、套餐或网络。",
        )


def probe_mimo(
    config: AiModelInput,
    transport: httpx.BaseTransport | None = None,
) -> CredentialTestResult:
    """Backward-compatible alias for the legacy MiMo-only probe contract."""

    return probe_ai_model(config, transport)
