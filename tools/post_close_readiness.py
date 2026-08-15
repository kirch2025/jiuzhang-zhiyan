from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
API_ROOT = ROOT / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.config_store import EncryptedBootstrapStore  # noqa: E402
from app.credential_probe import probe_akshare, probe_tushare  # noqa: E402
from app.database import open_database  # noqa: E402
from app.schemas import DataSourcesInput  # noqa: E402
from app.tdx_connectivity_service import TdxConnectivityService  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read-only readiness check for the next post-close workflow"
    )
    parser.add_argument("--target-date", type=date.fromisoformat)
    parser.add_argument(
        "--sources-only",
        action="store_true",
        help="Only verify TDX, Tushare and AKShare connectivity for Worker startup",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    store = EncryptedBootstrapStore()
    schedule = store.automation_schedule_state()
    raw_sources = store.raw_data_sources()
    if raw_sources is None:
        print(json.dumps({"ready": False, "reason": "data_sources_unconfigured"}))
        return 2

    with open_database(store) as connection:
        target_date = args.target_date
        if target_date is None:
            row = connection.execute(
                """
                select min(cal_date) as target_date
                from trade_calendar
                where exchange='SSE' and is_open=true and cal_date > current_date
                """
            ).fetchone()
            target_date = (row or {}).get("target_date")
        if target_date is None:
            print(json.dumps({"ready": False, "reason": "next_open_date_missing"}))
            return 3
        calendar = connection.execute(
            """
            select is_open from trade_calendar
            where exchange='SSE' and cal_date=%s
            """,
            (target_date,),
        ).fetchone()
        attempt_row = connection.execute(
            """
            select count(*)::integer as attempt_count
            from sync_job
            where job_type='daily_workflow'
              and parameters->>'workflow_type'='post_close_closeout'
              and parameters->>'target_trade_date'=%s
              and parameters->>'trigger'='automatic'
            """,
            (target_date.isoformat(),),
        ).fetchone()

    source_config = DataSourcesInput.model_validate(raw_sources)
    tdx = TdxConnectivityService(cache_ttl_seconds=0).check(store)
    tushare = probe_tushare(source_config)
    akshare = probe_akshare()
    attempt_count = int((attempt_row or {}).get("attempt_count") or 0)
    target_is_open = bool((calendar or {}).get("is_open"))
    source_execution_ready = bool(
        tdx.status == "ok" and tushare.ok and akshare.ok
    )
    ready = (
        source_execution_ready
        if args.sources_only
        else bool(
            schedule.enabled
            and target_is_open
            and attempt_count < schedule.max_attempts
            and source_execution_ready
        )
    )
    result: dict[str, Any] = {
        "ready": ready,
        "mode": "sources_only" if args.sources_only else "workflow",
        "target_trade_date": target_date.isoformat(),
        "calendar_open": target_is_open,
        "schedule": {
            "enabled": schedule.enabled,
            "primary_time": schedule.primary_time,
            "retry_time": schedule.retry_time,
            "max_attempts": schedule.max_attempts,
            "used_attempts": attempt_count,
        },
        "sources": {
            "tdx": {"ok": tdx.status == "ok", "latency_ms": tdx.latency_ms},
            "tushare": {"ok": tushare.ok},
            "akshare": {"ok": akshare.ok},
        },
        "writes_performed": False,
        "task_created": False,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
