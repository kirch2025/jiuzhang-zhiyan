import argparse
import json
from datetime import date

from .model_fair_backtest_service import ModelFairBacktestService


def main() -> int:
    parser = argparse.ArgumentParser(description="九章智研三模型同成本中期回测")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 4, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 7, 1))
    args = parser.parse_args()
    result = ModelFairBacktestService().run(args.start, args.end)
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
