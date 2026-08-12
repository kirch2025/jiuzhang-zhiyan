import argparse
import json
from uuid import UUID

from .model_portfolio_attribution_service import ModelPortfolioAttributionService


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Diagnose fair-backtest ranking-to-portfolio transmission."
    )
    parser.add_argument("--batch-id", type=UUID)
    arguments = parser.parse_args()
    result = ModelPortfolioAttributionService().diagnose(arguments.batch_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
