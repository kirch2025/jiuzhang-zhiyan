import json

from .model_v14_horizon_service import ModelV14HorizonService
from .persistence import governed_json_value


def main() -> None:
    result = ModelV14HorizonService().run()
    print(json.dumps(governed_json_value(result), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
