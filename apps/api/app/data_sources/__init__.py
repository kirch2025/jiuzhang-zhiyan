"""九章智研标准数据源适配器。"""

from .akshare import AkshareAdapter
from .router import DataSourceFailoverError, DataSourceRouter, RoutedRows
from .tdx import TdxAdapter
from .tushare import TushareAdapter

__all__ = [
    "AkshareAdapter",
    "DataSourceFailoverError",
    "DataSourceRouter",
    "RoutedRows",
    "TdxAdapter",
    "TushareAdapter",
]
