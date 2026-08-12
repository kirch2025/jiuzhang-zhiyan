import argparse
import json
from uuid import UUID

from .portfolio_beta_exposure_diagnostic_service import (
    PortfolioBetaExposureDiagnosticService,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Diagnose frozen LightGBM beta exposure by rank depth."
    )
    parser.add_argument("--batch-id", type=UUID, default=None)
    args = parser.parse_args()
    result = PortfolioBetaExposureDiagnosticService().run(args.batch_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
