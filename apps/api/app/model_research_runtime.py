import importlib.util
from typing import Final

ALGORITHM_MODULES: Final[dict[str, str | None]] = {
    "linear_factor": None,
    "lightgbm_lambdarank_5d": "lightgbm",
    "lightgbm_lambdarank": "lightgbm",
    "lightgbm_lambdarank_60d": "lightgbm",
    "xgboost_ranker": "xgboost",
}


def runtime_available(algorithm_code: str) -> bool:
    module_name = ALGORITHM_MODULES.get(algorithm_code)
    if algorithm_code not in ALGORITHM_MODULES:
        return False
    return module_name is None or importlib.util.find_spec(module_name) is not None


def runtime_detail(algorithm_code: str) -> str:
    module_name = ALGORITHM_MODULES.get(algorithm_code)
    if algorithm_code not in ALGORITHM_MODULES:
        return "未登记的研究算法"
    if module_name is None:
        return "现有线性基线运行时"
    if runtime_available(algorithm_code):
        return f"{module_name}研究运行时已安装"
    return f"缺少{module_name}研究依赖；不影响现有系统运行"
