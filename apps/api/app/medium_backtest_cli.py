import argparse
import json
from datetime import date

from .short_backtest_service import ShortBacktestService


def main() -> int:
    parser = argparse.ArgumentParser(description="九章智研P2中期20日受控日频回测")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 4, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 7, 1))
    args = parser.parse_args()
    service = ShortBacktestService()
    run_id = service.prepare(
        args.start,
        args.end,
        horizon_profile="medium",
    )
    result = service.run(run_id)
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
