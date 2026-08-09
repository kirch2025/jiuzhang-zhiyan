from pathlib import Path

import httpx
from cryptography.fernet import Fernet

from app.config_store import EncryptedBootstrapStore
from app.data_sources.tdx import TdxAdapter
from app.schemas import DataSourcesInput
from app.tdx_connectivity_service import TdxConnectivityService


def make_store(tmp_path: Path, *, configured: bool) -> EncryptedBootstrapStore:
    store = EncryptedBootstrapStore(tmp_path, Fernet.generate_key().decode("ascii"))
    if configured:
        store.save_data_sources(
            DataSourcesInput(
                tushare_token="tushare-token-for-tests",
                tdx_access_key="TDX-access-key-for-tests",
            )
        )
    return store


def test_tdx_connectivity_reports_real_collector_success(tmp_path: Path) -> None:
    adapter = TdxAdapter(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "result": {
                        "ErrorId": 0,
                        "Value": {"000001.SZ": {"close": 12.3}},
                    }
                },
            )
        )
    )

    result = TdxConnectivityService(adapter, cache_ttl_seconds=0).check(
        make_store(tmp_path, configured=True)
    )

    assert result.status == "ok"
    assert result.configured is True
    assert result.latency_ms is not None
    assert "通信正常" in result.message


def test_tdx_connectivity_does_not_treat_configuration_as_communication(
    tmp_path: Path,
) -> None:
    adapter = TdxAdapter(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(503, json={"detail": "offline"})
        )
    )

    result = TdxConnectivityService(adapter, cache_ttl_seconds=0).check(
        make_store(tmp_path, configured=True)
    )

    assert result.status == "error"
    assert result.configured is True
    assert "通信异常" in result.message


def test_tdx_connectivity_skips_probe_when_unconfigured(tmp_path: Path) -> None:
    result = TdxConnectivityService(cache_ttl_seconds=0).check(
        make_store(tmp_path, configured=False)
    )

    assert result.status == "unconfigured"
    assert result.configured is False
    assert result.latency_ms is None
