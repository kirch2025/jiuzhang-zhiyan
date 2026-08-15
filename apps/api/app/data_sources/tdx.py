from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from .base import DataSourceError, RawRow


class TdxAdapter:
    source = "tdx"

    def __init__(
        self,
        endpoint: str = "http://127.0.0.1:17709/",
        *,
        transport: httpx.BaseTransport | None = None,
        timeout_seconds: float = 20.0,
    ) -> None:
        self._endpoint = endpoint
        self._transport = transport
        self._timeout_seconds = timeout_seconds

    def fetch_latest_daily(self, stock_list: list[str]) -> dict[str, RawRow]:
        return self.fetch_daily(stock_list, count=1)

    def fetch_daily(
        self,
        stock_list: list[str],
        *,
        count: int,
        field_list: list[str] | None = None,
        fill_data: bool = False,
    ) -> dict[str, RawRow]:
        return self.fetch_market_data(
            stock_list,
            period="1d",
            count=count,
            field_list=field_list,
            fill_data=fill_data,
        )

    def fetch_market_data(
        self,
        stock_list: list[str],
        *,
        period: str,
        count: int,
        field_list: list[str] | None = None,
        fill_data: bool = False,
    ) -> dict[str, RawRow]:
        if not stock_list:
            return {}
        request = {
            "id": 1,
            "method": "get_market_data",
            "params": {
                "stock_list": stock_list,
                "count": count,
                "dividend_type": "none",
                "period": period,
                "field_list": field_list or [],
                # Forward-filled K-lines can make an unchanged or missing source
                # row look current.  Governed callers must opt in explicitly.
                "fill_data": fill_data,
            },
        }
        try:
            with httpx.Client(
                timeout=self._timeout_seconds,
                transport=self._transport,
            ) as client:
                response = client.post(self._endpoint, json=request)
                response.raise_for_status()
                payload: dict[str, Any] = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise DataSourceError("通达信本地行情接口调用失败") from exc
        result = payload.get("result") or {}
        if str(result.get("ErrorId")) != "0":
            raise DataSourceError("通达信本地行情接口返回错误")
        values = result.get("Value")
        if not isinstance(values, dict):
            raise DataSourceError("通达信本地行情响应缺少Value")
        return {str(code): row for code, row in values.items() if isinstance(row, dict)}

    def fetch_daily_bars(
        self,
        stock_list: list[str],
        trade_date: date,
        *,
        chunk_size: int = 100,
        history_count: int = 15,
    ) -> list[RawRow]:
        rows: list[RawRow] = []
        fields = [
            "Date",
            "Open",
            "High",
            "Low",
            "Close",
            "LastClose",
            "Volume",
            "Amount",
        ]
        target = trade_date.strftime("%Y%m%d")
        for offset in range(0, len(stock_list), chunk_size):
            payload = self.fetch_daily(
                stock_list[offset : offset + chunk_size],
                count=history_count,
                field_list=fields,
            )
            for ts_code, series in payload.items():
                row = self._daily_row(ts_code, series, target)
                if row is not None:
                    rows.append(row)
        return rows

    @classmethod
    def _daily_row(
        cls,
        ts_code: str,
        series: RawRow,
        target: str,
    ) -> RawRow | None:
        dates = cls._series(series, "Date")
        try:
            index = [str(value).replace("-", "") for value in dates].index(target)
        except ValueError:
            return None

        def _fallback_pre_close() -> Decimal | None:
            fallback_fields = ("LastClose", "PreClose", "lastClose", "preClose")
            for fallback_field in fallback_fields:
                fallback = cls._series(series, fallback_field)
                if index < len(fallback):
                    value = cls._decimal(fallback[index])
                    if value is not None:
                        return value

            closes = cls._series(series, "Close")
            if index - 1 >= 0:
                value = cls._decimal(closes[index - 1])
                if value is not None:
                    return value
            return None

        def value(*names: str) -> Any:
            for name in names:
                values = cls._series(series, name)
                if index < len(values):
                    return values[index]
            return None

        close = cls._decimal(value("Close", "close"))
        pre_close = _fallback_pre_close()
        change = close - pre_close if close is not None and pre_close is not None else None
        pct_change = (
            change / pre_close * Decimal("100")
            if change is not None and pre_close is not None and pre_close != Decimal("0")
            else None
        )
        volume = cls._decimal(value("Volume", "volume"))
        amount = cls._decimal(value("Amount", "amount"))
        return {
            "ts_code": ts_code,
            "trade_date": target,
            "open": value("Open", "open"),
            "high": value("High", "high"),
            "low": value("Low", "low"),
            "close": str(close) if close is not None else None,
            "pre_close": str(pre_close) if pre_close is not None else None,
            "change": str(change) if change is not None else None,
            "pct_chg": str(pct_change) if pct_change is not None else None,
            # 本地采集器返回股和万元；标准RAW契约使用手和千元。
            "vol": (str(volume / Decimal("100")) if volume is not None else None),
            "amount": (str(amount * Decimal("10")) if amount is not None else None),
        }

    @staticmethod
    def _series(row: RawRow, name: str) -> list[Any]:
        value = row.get(name)
        return value if isinstance(value, list) else []

    @staticmethod
    def _decimal(value: Any) -> Decimal | None:
        if value in (None, ""):
            return None
        try:
            return Decimal(str(value))
        except (InvalidOperation, ValueError):
            return None
