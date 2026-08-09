import argparse
import json

from .backtest_stability_service import BacktestStabilityService


def main() -> int:
    parser = argparse.ArgumentParser(description="九章智研固定参数多窗口稳定性复核")
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args()
    service = BacktestStabilityService()
    result = service.plan() if args.plan_only else service.run()
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
