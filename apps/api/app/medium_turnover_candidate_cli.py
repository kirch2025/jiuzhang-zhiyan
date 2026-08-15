import argparse
import json
from uuid import UUID

from .medium_turnover_candidate_service import MediumTurnoverCandidateService


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the preregistered PORT-TURN-M1 LightGBM comparison."
    )
    parser.add_argument("--batch-id", type=UUID, default=None)
    args = parser.parse_args()
    result = MediumTurnoverCandidateService().run(args.batch_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
