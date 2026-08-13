from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from time import monotonic
from typing import Any
from zoneinfo import ZoneInfo

from .base import DataSourceError, RawRow


class AkshareAdapter:
    source = "akshare"

    def __init__(
        self,
        client: Any | None = None,
        *,
        realtime_cache_seconds: float = 30.0,
    ) -> None:
        self._client = client
        self._realtime_cache_seconds = max(1.0, realtime_cache_seconds)
        self._realtime_cache_at = 0.0
        self._realtime_cache: list[RawRow] = []
        self._em_retry_after = 0.0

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

    def fetch_realtime_quotes(self, stock_list: list[str]) -> list[RawRow]:
        """Return target A-share quotes from a bounded full-market public snapshot.

        Eastmoney is attempted first.  The Sina-backed AKShare endpoint is the
        secondary endpoint inside the same P3 provider.  The full snapshot is
        cached because polling it every few seconds is both slow and likely to
        trigger upstream throttling.
        """
        if not stock_list:
            return []
        now_point = monotonic()
        if (
            self._realtime_cache
            and now_point - self._realtime_cache_at <= self._realtime_cache_seconds
        ):
            rows = self._realtime_cache
        else:
            errors: list[str] = []
            rows = []
            if now_point >= self._em_retry_after:
                try:
                    rows = self._normalize_realtime_frame(
                        self._akshare().stock_zh_a_spot_em(),
                        provider="akshare_em",
                        volume_unit="auto",
                    )
                except Exception as exc:
                    errors.append(type(exc).__name__)
                    self._em_retry_after = monotonic() + 60.0
            if not rows:
                try:
                    rows = self._normalize_realtime_frame(
                        self._akshare().stock_zh_a_spot(),
                        provider="akshare_sina",
                        volume_unit="share",
                    )
                except Exception as exc:
                    errors.append(type(exc).__name__)
            if not rows:
                detail = "/".join(errors) if errors else "empty"
                raise DataSourceError(f"AKShare实时行情双端点调用失败（{detail}）")
            self._realtime_cache = rows
            self._realtime_cache_at = now_point
        targets = set(stock_list)
        return [row for row in rows if str(row.get("ts_code")) in targets]

    @classmethod
    def _normalize_realtime_frame(
        cls,
        frame: Any,
        *,
        provider: str,
        volume_unit: str,
    ) -> list[RawRow]:
        required = {"代码", "最新价", "昨收", "今开", "最高", "最低", "成交量", "成交额"}
        if frame is None or frame.empty or not required.issubset(frame.columns):
            return []
        rows: list[RawRow] = []
        for record in frame.to_dict("records"):
            raw_code = str(record.get("代码") or "").lower()
            symbol = "".join(character for character in raw_code if character.isdigit()).zfill(6)
            exchange = cls._exchange(symbol)
            if exchange is None:
                continue
            price = cls._decimal(record.get("最新价"))
            volume = cls._decimal(record.get("成交量"))
            amount = cls._decimal(record.get("成交额"))
            resolved_volume_unit = volume_unit
            if volume_unit == "auto" and price and volume and amount and price > 0 and volume > 0:
                turnover_ratio = amount / (price * volume)
                resolved_volume_unit = (
                    "hand"
                    if Decimal("50") <= turnover_ratio <= Decimal("150")
                    else "share"
                )
            rows.append(
                {
                    "ts_code": f"{symbol}.{exchange}",
                    "close": cls._clean(record.get("最新价")),
                    "pre_close": cls._clean(record.get("昨收")),
                    "open": cls._clean(record.get("今开")),
                    "high": cls._clean(record.get("最高")),
                    "low": cls._clean(record.get("最低")),
                    "vol": cls._clean(record.get("成交量")),
                    "amount": cls._clean(record.get("成交额")),
                    "pct_chg": cls._clean(record.get("涨跌幅")),
                    "trade_time": cls._clean(record.get("时间戳")),
                    "provider": provider,
                    "volume_unit": resolved_volume_unit,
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
