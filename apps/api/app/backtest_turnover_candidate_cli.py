import argparse
import json

from .backtest_turnover_candidate_service import BacktestTurnoverCandidateService


def main() -> int:
    parser = argparse.ArgumentParser(description="九章智研TURN-R1受控候选对照")
    parser.add_argument("--approve-only", action="store_true")
    args = parser.parse_args()
    service = BacktestTurnoverCandidateService()
    result = service.approve() if args.approve_only else service.run()
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
