import json

from .industry_leader_observation_service import IndustryLeaderObservationService


def main() -> None:
    result = IndustryLeaderObservationService().ensure_weekly_draft(
        requested_by="manual_harness"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
