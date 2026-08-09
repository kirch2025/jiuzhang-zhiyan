import argparse
import json

from .model_stability_service import ModelStabilityService


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Jiuzhang frozen LightGBM/XGBoost non-overlap stability audit"
    )
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args()
    service = ModelStabilityService()
    result = service.plan() if args.plan_only else service.run()
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
