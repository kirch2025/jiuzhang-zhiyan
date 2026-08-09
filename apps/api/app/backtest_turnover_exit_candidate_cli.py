import json

from .backtest_turnover_exit_candidate_service import (
    BacktestTurnoverExitCandidateService,
)


def main() -> None:
    result = BacktestTurnoverExitCandidateService().run()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
