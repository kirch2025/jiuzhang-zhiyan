import argparse
import json
from uuid import UUID

from .lightgbm_ablation_service import LightGBMAblationService


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run fixed LightGBM liquidity and size single-feature ablations."
    )
    parser.add_argument("--attribution-id", type=UUID)
    arguments = parser.parse_args()
    result = LightGBMAblationService().run(arguments.attribution_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
