from datetime import date

from app.data_repository import DataRepository


class _Result:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class _Connection:
    def __init__(self, *, coverage: dict[str, bool], job_succeeded: bool = True):
        self.coverage = coverage
        self.job_succeeded = job_succeeded

    def execute(self, sql, params=None):
        if "from sync_job" in sql:
            return _Result(
                {
                    "active_count": 0,
                    "target_succeeded": self.job_succeeded,
                    "automatic_attempt_count": 1,
                    "last_automatic_completed_at": None,
                }
            )
        if "moneyflow_ready" in sql:
            return _Result(self.coverage)
        raise AssertionError(f"unexpected SQL: {sql}")


def _complete_coverage() -> dict[str, bool]:
    return {
        "moneyflow_ready": True,
        "industry_moneyflow_ready": True,
        "concept_moneyflow_ready": True,
        "margin_detail_ready": True,
        "dragon_tiger_ready": True,
    }


def test_post_close_job_is_not_complete_when_target_rows_are_missing() -> None:
    coverage = _complete_coverage() | {"concept_moneyflow_ready": False}
    state = DataRepository(
        _Connection(coverage=coverage)
    ).market_evidence_automation_state(
        date(2026, 8, 13),
        ["moneyflow", "industry_moneyflow", "concept_moneyflow"],
    )

    assert state["target_succeeded"] is False
    assert state["automatic_attempt_count"] == 1


def test_post_close_job_completes_only_after_all_target_rows_exist() -> None:
    state = DataRepository(
        _Connection(coverage=_complete_coverage())
    ).market_evidence_automation_state(
        date(2026, 8, 13),
        ["moneyflow", "industry_moneyflow", "concept_moneyflow"],
    )

    assert state["target_succeeded"] is True


def test_non_daily_bundle_keeps_job_status_contract() -> None:
    state = DataRepository(
        _Connection(coverage={}, job_succeeded=True)
    ).market_evidence_automation_state(
        date(2026, 8, 13),
        ["index_weight", "concept_membership"],
    )

    assert state["target_succeeded"] is True
