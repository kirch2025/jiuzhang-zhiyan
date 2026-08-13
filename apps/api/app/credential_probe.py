import httpx

from .system_settings_schemas import AiModelInput, CredentialTestResult, DataSourcesInput

TUSHARE_ENDPOINT = "http://api.tushare.pro"


def probe_tushare(
    config: DataSourcesInput,
    transport: httpx.BaseTransport | None = None,
) -> CredentialTestResult:
    try:
        with httpx.Client(timeout=10, transport=transport) as client:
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


def probe_mimo(
    config: AiModelInput,
    transport: httpx.BaseTransport | None = None,
) -> CredentialTestResult:
    endpoint = f"{str(config.base_url).rstrip('/')}/models"
    api_key = config.api_key.get_secret_value()
    try:
        with httpx.Client(timeout=12, transport=transport) as client:
            response = client.get(
                endpoint,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "api-key": api_key,
                },
            )
            response.raise_for_status()
            payload = response.json()
        models = payload.get("data", [])
        model_ids = {
            item.get("id")
            for item in models
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        if model_ids and config.model not in model_ids:
            return CredentialTestResult(
                provider="mimo",
                ok=False,
                message="MiMo连接成功，但当前账号未返回所选模型",
            )
        return CredentialTestResult(
            provider="mimo",
            ok=True,
            message="小米MiMo连接、凭据和模型验证通过",
        )
    except (httpx.HTTPError, ValueError):
        return CredentialTestResult(
            provider="mimo",
            ok=False,
            message="无法验证小米MiMo，请检查Token Plan地址、API Key或网络",
        )
