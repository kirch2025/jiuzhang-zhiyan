from app.data_sync import FoundationSyncService


def test_sync_failure_summary_redacts_credentials_and_uris() -> None:
    error = RuntimeError(
        "request https://data.example.test/path?token=visible failed; "
        "password=visible api_key:visible"
    )

    summary = FoundationSyncService._safe_exception_summary(error)

    assert summary.startswith("RuntimeError:")
    assert "visible" not in summary
    assert "<redacted-uri>" in summary
    assert "password=<redacted>" in summary
    assert "api_key=<redacted>" in summary
