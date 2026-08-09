import json

from .backtest_center_service import BacktestCenterService


def main() -> int:
    state = BacktestCenterService().readiness()
    print(json.dumps(state, ensure_ascii=False, default=str))
    return 0 if state["input_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
