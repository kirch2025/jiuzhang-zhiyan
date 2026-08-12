import argparse
import json
from uuid import UUID

from .portfolio_beta_soft_adjustment_service import (
    PortfolioBetaSoftAdjustmentService,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the preregistered PORT-BETA-SOFT-R1 comparison."
    )
    parser.add_argument("--ablation-batch-id", type=UUID, default=None)
    args = parser.parse_args()
    result = PortfolioBetaSoftAdjustmentService().run(args.ablation_batch_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
