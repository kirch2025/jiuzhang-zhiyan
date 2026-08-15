from __future__ import annotations

import argparse
import json

from .model_v14_forward_trial_service import ModelV14ForwardTrialService
from .persistence import governed_json_value


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare the immutable V1.4 forward trial")
    parser.add_argument("--created-by", default="codex")
    args = parser.parse_args()
    state = ModelV14ForwardTrialService().prepare(created_by=args.created_by)
    print(json.dumps(governed_json_value(state), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
