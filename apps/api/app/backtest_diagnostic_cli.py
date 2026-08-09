import argparse
import json
from uuid import UUID

from .backtest_diagnostic_service import BacktestDiagnosticService


def main() -> int:
    parser = argparse.ArgumentParser(description="九章智研P2短期基线证据诊断")
    parser.add_argument("--run-id", type=UUID)
    args = parser.parse_args()
    result = BacktestDiagnosticService().diagnose(args.run_id)
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
