from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from .base import DataSourceError, RawRow


class AkshareAdapter:
    source = "akshare"

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def _akshare(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            import akshare as ak  # type: ignore[import-untyped]
        except Exception as exc:
            raise DataSourceError("AKShare组件不可用") from exc
        return ak

    def fetch_trade_calendar(
        self,
        start_date: date,
        end_date: date,
        *,
        exchange: str = "SSE",
    ) -> list[RawRow]:
        try:
            frame = self._akshare().tool_trade_date_hist_sina()
        except Exception as exc:
            raise DataSourceError("AKShare交易日历接口调用失败") from exc
        if frame.empty or "trade_date" not in frame.columns:
            raise DataSourceError("AKShare交易日历接口返回为空或字段缺失")
        result: list[RawRow] = []
        for value in frame["trade_date"]:
            current = value.date() if hasattr(value, "date") else value
            if start_date <= current <= end_date:
                result.append(
                    {
                        "exchange": exchange,
                        "cal_date": current.isoformat(),
                        "is_open": 1,
                        "pretrade_date": None,
                    }
                )
        return result

    def fetch_security_master(self) -> list[RawRow]:
        try:
            frame = self._akshare().stock_info_a_code_name()
        except Exception as exc:
            raise DataSourceError("AKShare证券主数据接口调用失败") from exc
        if frame.empty or not {"code", "name"}.issubset(frame.columns):
            raise DataSourceError("AKShare证券主数据接口返回为空或字段缺失")
        rows: list[RawRow] = []
        for record in frame.to_dict("records"):
            symbol = str(record.get("code") or "").zfill(6)
            exchange = self._exchange(symbol)
            if exchange is None:
                continue
            rows.append(
                {
                    "ts_code": f"{symbol}.{exchange}",
                    "symbol": symbol,
                    "name": self._clean(record.get("name")),
                    "area": None,
                    "industry": None,
                    "market": None,
                    "exchange": exchange,
                    "list_status": "L",
                    "list_date": None,
                    "delist_date": None,
                }
            )
        return rows

    def fetch_daily(self, trade_date: date) -> list[RawRow]:
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        if trade_date > now.date():
            raise DataSourceError("AKShare不能提供未来交易日行情")
        recent_calendar = self.fetch_trade_calendar(
            now.date() - timedelta(days=14),
            now.date(),
        )
        latest_open = max(
            (date.fromisoformat(str(row["cal_date"])) for row in recent_calendar),
            default=None,
        )
        if latest_open is None or trade_date != latest_open:
            raise DataSourceError("AKShare全市场快照只允许兜底最新开放交易日")
        if trade_date == now.date() and now.time() < time(15, 10):
            raise DataSourceError("AKShare当日快照尚未收盘，禁止写入日线")
        try:
            frame = self._akshare().stock_zh_a_spot_em()
        except Exception as exc:
            raise DataSourceError("AKShare全市场行情接口调用失败") from exc
        required = {
            "代码",
            "最新价",
            "今开",
            "最高",
            "最低",
            "昨收",
            "成交量",
            "成交额",
        }
        if frame.empty or not required.issubset(frame.columns):
            raise DataSourceError("AKShare全市场行情接口返回为空或字段缺失")
        rows: list[RawRow] = []
        for record in frame.to_dict("records"):
            symbol = str(record.get("代码") or "").zfill(6)
            exchange = self._exchange(symbol)
            if exchange is None:
                continue
            amount = self._decimal(record.get("成交额"))
            rows.append(
                {
                    "ts_code": f"{symbol}.{exchange}",
                    "trade_date": trade_date.strftime("%Y%m%d"),
                    "open": self._clean(record.get("今开")),
                    "high": self._clean(record.get("最高")),
                    "low": self._clean(record.get("最低")),
                    "close": self._clean(record.get("最新价")),
                    "pre_close": self._clean(record.get("昨收")),
                    "change": self._clean(record.get("涨跌额")),
                    "pct_chg": self._clean(record.get("涨跌幅")),
                    "vol": self._clean(record.get("成交量")),
                    "amount": amount / Decimal("1000") if amount else amount,
                }
            )
        return rows

    @staticmethod
    def _exchange(symbol: str) -> str | None:
        if symbol.startswith(("4", "8", "92")):
            return "BJ"
        if symbol.startswith(("5", "6", "9")):
            return "SH"
        if symbol.startswith(("0", "1", "2", "3")):
            return "SZ"
        return None

    @staticmethod
    def _clean(value: Any) -> Any:
        if value is None or str(value).lower() in {"nan", "none", "-"}:
            return None
        return value

    @classmethod
    def _decimal(cls, value: Any) -> Decimal | None:
        clean = cls._clean(value)
        if clean is None:
            return None
        try:
            return Decimal(str(clean))
        except (InvalidOperation, ValueError):
            return None
