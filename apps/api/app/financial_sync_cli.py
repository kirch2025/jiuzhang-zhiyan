from __future__ import annotations

import argparse
import json
from datetime import date
from typing import Any
from uuid import UUID

from .financial_sync_service import FinancialReportSyncService


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Synchronize bounded full-market point-in-time financial reports."
    )
    result.add_argument("--run-id", type=UUID)
    result.add_argument("--quarter-limit", type=int, default=8)
    result.add_argument("--annual-years", type=int, default=5)
    result.add_argument("--complete-candidate-cashflows", action="store_true")
    result.add_argument("--max-announcement-dates", type=int, default=20)
    result.add_argument("--history-start-period", type=date.fromisoformat)
    result.add_argument("--history-end-period", type=date.fromisoformat)
    return result


def _json_default(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def main() -> int:
    args = parser().parse_args()
    service = FinancialReportSyncService()
    if args.history_start_period is not None or args.history_end_period is not None:
        if args.history_start_period is None or args.history_end_period is None:
            raise SystemExit(
                "--history-start-period and --history-end-period must be used together"
            )
        result = service.sync_historical_period_versions(
            args.history_start_period,
            args.history_end_period,
        )
    elif args.complete_candidate_cashflows:
        result = service.complete_candidate_cashflows(
            args.run_id,
            max_announcement_dates=args.max_announcement_dates,
        )
    else:
        result = service.sync_market_reports(
            args.run_id,
            quarter_limit=args.quarter_limit,
            annual_years=args.annual_years,
        )
    print(json.dumps(result, ensure_ascii=False, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
