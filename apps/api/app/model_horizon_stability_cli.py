import json

from .model_horizon_stability_service import ModelHorizonStabilityService


def main() -> None:
    result = ModelHorizonStabilityService().run(requested_by="manual_harness")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
