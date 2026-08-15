import argparse
import json

from .model_v14_attribution_service import ModelV14AttributionService
from .persistence import governed_json_value


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate the frozen V1.4 inference-only economic attribution."
    )
    parser.add_argument("--created-by", default="local-researcher")
    args = parser.parse_args()
    result = ModelV14AttributionService().diagnose(created_by=args.created_by)
    print(json.dumps(governed_json_value(result), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
