from datetime import date

from app.domain_job_dispatcher import FactorDateRange, _config
from app.durable_task_queue import DOMAIN_JOB_TYPES
from app.sync_worker import SUPPORTED_JOB_TYPES


def test_all_long_running_domain_jobs_are_worker_supported() -> None:
    assert len(DOMAIN_JOB_TYPES) == 14
    assert DOMAIN_JOB_TYPES <= SUPPORTED_JOB_TYPES


def test_worker_rehydrates_governed_date_parameters() -> None:
    restored = _config(
        FactorDateRange,
        {
            "run_id": "00000000-0000-0000-0000-000000000000",
            "start_date": "2026-01-01",
            "end_date": "2026-06-30",
        },
    )

    assert restored.start_date == date(2026, 1, 1)
    assert restored.end_date == date(2026, 6, 30)
