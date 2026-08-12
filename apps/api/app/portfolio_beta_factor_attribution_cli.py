import argparse
import json
from uuid import UUID

from .portfolio_beta_factor_attribution_service import (
    PortfolioBetaFactorAttributionService,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Attribute frozen LightGBM beta tilt to governed model features."
    )
    parser.add_argument("--diagnostic-id", type=UUID)
    arguments = parser.parse_args()
    result = PortfolioBetaFactorAttributionService().run(arguments.diagnostic_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
