import json

from .model_research_runtime import ALGORITHM_MODULES, runtime_available, runtime_detail


def main() -> None:
    tracks = [
        {
            "algorithm_code": algorithm_code,
            "runtime_available": runtime_available(algorithm_code),
            "detail": runtime_detail(algorithm_code),
        }
        for algorithm_code in ALGORITHM_MODULES
    ]
    print(json.dumps({"research_tracks": tracks}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
