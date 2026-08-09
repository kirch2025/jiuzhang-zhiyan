import json

from .backtest_turnover_diagnostic_service import BacktestTurnoverDiagnosticService


def main() -> int:
    result = BacktestTurnoverDiagnosticService().run()
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
