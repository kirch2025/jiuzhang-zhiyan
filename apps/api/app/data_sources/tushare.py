import os
from datetime import date
from time import monotonic, sleep
from typing import Any

import httpx

from .base import DataSourceError, RawRow

TUSHARE_ENDPOINT = os.getenv(
    "JIUZHANG_TUSHARE_ENDPOINT",
    "http://api.tushare.pro",
)


class TushareAdapter:
    source = "tushare"

    def __init__(
        self,
        token: str,
        *,
        endpoint: str = TUSHARE_ENDPOINT,
        transport: httpx.BaseTransport | None = None,
        min_interval_seconds: float = 0.0,
    ) -> None:
        self._token = token
        self._endpoint = endpoint
        self._transport = transport
        self._min_interval_seconds = max(0.0, min_interval_seconds)
        self._last_request_at = 0.0
        self._stock_st_available: bool | None = None
        self._name_history: list[RawRow] | None = None

    def _query(
        self,
        api_name: str,
        params: dict[str, Any],
        fields: list[str],
    ) -> list[RawRow]:
        request = {
            "api_name": api_name,
            "token": self._token,
            "params": params,
            "fields": ",".join(fields),
        }
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                elapsed = monotonic() - self._last_request_at
                remaining = self._min_interval_seconds - elapsed
                if remaining > 0:
                    sleep(remaining)
                with httpx.Client(timeout=20, transport=self._transport) as client:
                    response = client.post(self._endpoint, json=request)
                    self._last_request_at = monotonic()
                    response.raise_for_status()
                    payload = response.json()
                if payload.get("code") != 0:
                    error_code = payload.get("code")
                    raise DataSourceError(f"Tushare接口{api_name}返回业务错误代码{error_code}")
                data = payload.get("data") or {}
                response_fields = data.get("fields") or []
                items = data.get("items") or []
                if not isinstance(response_fields, list) or not isinstance(items, list):
                    raise DataSourceError(f"Tushare接口{api_name}响应结构无效")
                return [dict(zip(response_fields, values, strict=True)) for values in items]
            except DataSourceError:
                raise
            except (httpx.HTTPError, ValueError, TypeError) as exc:
                last_error = exc
                if self._transport is None and attempt < 2:
                    sleep(2**attempt)
        if isinstance(last_error, DataSourceError):
            raise last_error
        error_type = type(last_error).__name__ if last_error else "UnknownError"
        raise DataSourceError(f"Tushare接口{api_name}网络调用失败（{error_type}）") from last_error

    def _query_paginated(
        self,
        api_name: str,
        params: dict[str, Any],
        fields: list[str],
        *,
        page_limit: int,
        max_pages: int,
    ) -> list[RawRow]:
        """Read a supplier-limited endpoint without accepting silent truncation."""
        rows: list[RawRow] = []
        for page_index in range(max_pages):
            page = self._query(
                api_name,
                params
                | {
                    "limit": page_limit,
                    "offset": page_index * page_limit,
                },
                fields,
            )
            rows.extend(page)
            if len(page) < page_limit:
                return rows
        raise DataSourceError(
            f"Tushare {api_name}超过{max_pages}页有界分页上限，拒绝写入可能截断的数据集"
        )

    def fetch_security_master(self) -> list[RawRow]:
        fields = [
            "ts_code",
            "symbol",
            "name",
            "area",
            "industry",
            "market",
            "list_date",
            "exchange",
            "list_status",
            "delist_date",
        ]
        securities: dict[str, RawRow] = {}
        for list_status in ("L", "D", "P", "G"):
            rows = self._query(
                "stock_basic",
                {"exchange": "", "list_status": list_status},
                fields,
            )
            securities.update({str(row["ts_code"]): row for row in rows if row.get("ts_code")})
        return list(securities.values())

    def fetch_company_profiles(self) -> list[RawRow]:
        fields = [
            "ts_code",
            "com_name",
            "chairman",
            "manager",
            "reg_capital",
            "setup_date",
            "province",
            "city",
            "website",
            "employees",
            "main_business",
        ]
        profiles: dict[str, RawRow] = {}
        for exchange in ("SSE", "SZSE", "BSE"):
            rows = self._query("stock_company", {"exchange": exchange}, fields)
            profiles.update({str(row["ts_code"]): row for row in rows if row.get("ts_code")})
        return list(profiles.values())

    def fetch_bse_code_mapping(self) -> list[RawRow]:
        """Return Tushare's authoritative old-to-current BSE code mapping."""
        return self._query(
            "bse_mapping",
            {},
            ["o_code", "n_code", "list_date"],
        )

    def fetch_sw_industry_classification(
        self,
        *,
        level: str = "L1",
        classification_source: str = "SW2021",
    ) -> list[RawRow]:
        return self._query(
            "index_classify",
            {"level": level, "src": classification_source},
            [
                "index_code",
                "industry_name",
                "parent_code",
                "level",
                "industry_code",
                "is_pub",
                "src",
            ],
        )

    def fetch_sw_industry_members(
        self,
        l1_code: str,
        *,
        is_new: str,
    ) -> list[RawRow]:
        if is_new not in {"Y", "N"}:
            raise ValueError("is_new must be Y or N")
        return self._query(
            "index_member_all",
            {"l1_code": l1_code, "is_new": is_new},
            [
                "l1_code",
                "l1_name",
                "l2_code",
                "l2_name",
                "l3_code",
                "l3_name",
                "ts_code",
                "name",
                "in_date",
                "out_date",
                "is_new",
            ],
        )

    def fetch_trade_calendar(
        self,
        exchange: str,
        start_date: date,
        end_date: date,
    ) -> list[RawRow]:
        return self._query(
            "trade_cal",
            {
                "exchange": exchange,
                "start_date": start_date.strftime("%Y%m%d"),
                "end_date": end_date.strftime("%Y%m%d"),
            },
            ["exchange", "cal_date", "is_open", "pretrade_date"],
        )

    def fetch_daily(self, trade_date: date) -> list[RawRow]:
        return self._query(
            "daily",
            {"trade_date": trade_date.strftime("%Y%m%d")},
            [
                "ts_code",
                "trade_date",
                "open",
                "high",
                "low",
                "close",
                "pre_close",
                "change",
                "pct_chg",
                "vol",
                "amount",
            ],
        )

    def fetch_adjustment_factors(self, trade_date: date) -> list[RawRow]:
        return self._query(
            "adj_factor",
            {"trade_date": trade_date.strftime("%Y%m%d")},
            ["ts_code", "trade_date", "adj_factor"],
        )

    def fetch_daily_basic_metrics(self, trade_date: date) -> list[RawRow]:
        return self._query(
            "daily_basic",
            {"trade_date": trade_date.strftime("%Y%m%d")},
            [
                "ts_code",
                "trade_date",
                "close",
                "turnover_rate",
                "turnover_rate_f",
                "volume_ratio",
                "pe_ttm",
                "pb",
                "ps_ttm",
                "dv_ttm",
                "total_share",
                "float_share",
                "free_share",
                "total_mv",
                "circ_mv",
            ],
        )

    def fetch_chip_performance(self, ts_code: str, trade_date: date) -> list[RawRow]:
        return self._query(
            "cyq_perf",
            {"ts_code": ts_code, "trade_date": trade_date.strftime("%Y%m%d")},
            [
                "ts_code",
                "trade_date",
                "his_low",
                "his_high",
                "cost_5pct",
                "cost_15pct",
                "cost_50pct",
                "cost_85pct",
                "cost_95pct",
                "weight_avg",
                "winner_rate",
            ],
        )

    def fetch_chip_distribution(self, ts_code: str, trade_date: date) -> list[RawRow]:
        return self._query(
            "cyq_chips",
            {"ts_code": ts_code, "trade_date": trade_date.strftime("%Y%m%d")},
            ["ts_code", "trade_date", "price", "percent"],
        )

    def fetch_income_statements(
        self,
        ts_code: str,
        start_date: date,
        end_date: date,
    ) -> list[RawRow]:
        return self._query(
            "income",
            {
                "ts_code": ts_code,
                "start_date": start_date.strftime("%Y%m%d"),
                "end_date": end_date.strftime("%Y%m%d"),
            },
            [
                "ts_code",
                "ann_date",
                "f_ann_date",
                "end_date",
                "report_type",
                "comp_type",
                "end_type",
                "total_revenue",
                "n_income_attr_p",
                "update_flag",
            ],
        )

    def fetch_cashflow_statements(
        self,
        ts_code: str,
        start_date: date,
        end_date: date,
    ) -> list[RawRow]:
        return self._query(
            "cashflow",
            {
                "ts_code": ts_code,
                "start_date": start_date.strftime("%Y%m%d"),
                "end_date": end_date.strftime("%Y%m%d"),
            },
            [
                "ts_code",
                "ann_date",
                "f_ann_date",
                "end_date",
                "report_type",
                "comp_type",
                "end_type",
                "n_cashflow_act",
                "update_flag",
            ],
        )

    def fetch_financial_indicators(
        self,
        ts_code: str,
        start_date: date,
        end_date: date,
    ) -> list[RawRow]:
        return self._query(
            "fina_indicator",
            {
                "ts_code": ts_code,
                "start_date": start_date.strftime("%Y%m%d"),
                "end_date": end_date.strftime("%Y%m%d"),
            },
            [
                "ts_code",
                "ann_date",
                "end_date",
                "eps",
                "profit_dedt",
                "netprofit_margin",
                "grossprofit_margin",
                "roe",
                "current_ratio",
                "debt_to_assets",
                "netprofit_yoy",
                "dt_netprofit_yoy",
                "tr_yoy",
                "update_flag",
            ],
        )

    def fetch_income_period(self, period: date) -> list[RawRow]:
        return self._query(
            "income_vip",
            {"period": period.strftime("%Y%m%d")},
            [
                "ts_code",
                "ann_date",
                "f_ann_date",
                "end_date",
                "report_type",
                "comp_type",
                "end_type",
                "total_revenue",
                "n_income_attr_p",
                "update_flag",
            ],
        )

    def fetch_cashflow_period(self, period: date) -> list[RawRow]:
        return self._query(
            "cashflow_vip",
            {"period": period.strftime("%Y%m%d")},
            [
                "ts_code",
                "ann_date",
                "f_ann_date",
                "end_date",
                "report_type",
                "comp_type",
                "end_type",
                "n_cashflow_act",
                "update_flag",
            ],
        )

    def fetch_cashflow_period_by_announcement(
        self,
        period: date,
        announcement_date: date,
    ) -> list[RawRow]:
        """Fetch one bounded cash-flow partition without sending security codes."""
        return self._query(
            "cashflow_vip",
            {
                "period": period.strftime("%Y%m%d"),
                "ann_date": announcement_date.strftime("%Y%m%d"),
            },
            [
                "ts_code",
                "ann_date",
                "f_ann_date",
                "end_date",
                "report_type",
                "comp_type",
                "end_type",
                "n_cashflow_act",
                "update_flag",
            ],
        )

    def fetch_financial_indicator_period(self, period: date) -> list[RawRow]:
        return self._query(
            "fina_indicator_vip",
            {"period": period.strftime("%Y%m%d")},
            [
                "ts_code",
                "ann_date",
                "end_date",
                "eps",
                "profit_dedt",
                "netprofit_margin",
                "grossprofit_margin",
                "roe",
                "current_ratio",
                "debt_to_assets",
                "netprofit_yoy",
                "dt_netprofit_yoy",
                "tr_yoy",
                "update_flag",
            ],
        )

    def fetch_balance_sheet_period(self, period: date) -> list[RawRow]:
        """Fetch a full-market balance-sheet partition for one report period."""
        return self._query(
            "balancesheet_vip",
            {"period": period.strftime("%Y%m%d")},
            [
                "ts_code",
                "ann_date",
                "f_ann_date",
                "end_date",
                "report_type",
                "comp_type",
                "end_type",
                "money_cap",
                "accounts_receiv",
                "inventories",
                "goodwill",
                "total_cur_assets",
                "total_assets",
                "st_borr",
                "lt_borr",
                "bond_payable",
                "total_cur_liab",
                "total_liab",
                "update_flag",
            ],
        )

    def fetch_trading_halts(self, trade_date: date) -> list[RawRow]:
        return self._query(
            "suspend_d",
            {"trade_date": trade_date.strftime("%Y%m%d")},
            ["ts_code", "trade_date", "suspend_timing", "suspend_type"],
        )

    def fetch_price_limits(self, trade_date: date) -> list[RawRow]:
        return self._query(
            "stk_limit",
            {"trade_date": trade_date.strftime("%Y%m%d")},
            ["ts_code", "trade_date", "pre_close", "up_limit", "down_limit"],
        )

    def fetch_st_statuses(self, trade_date: date) -> list[RawRow]:
        if trade_date < date(2016, 1, 1):
            raise DataSourceError("Tushare逐日ST名单仅覆盖2016-01-01以后")
        if self._stock_st_available is not False:
            try:
                rows = self._query(
                    "stock_st",
                    {"trade_date": trade_date.strftime("%Y%m%d")},
                    ["ts_code", "name", "trade_date", "type", "type_name"],
                )
                self._stock_st_available = True
                return rows
            except DataSourceError as exc:
                if "40203" not in str(exc):
                    raise
                self._stock_st_available = False
        return self._derive_st_statuses_from_name_history(trade_date)

    def _load_name_history(self) -> list[RawRow]:
        if self._name_history is not None:
            return self._name_history
        today = date.today()
        rows_by_key: dict[tuple[Any, ...], RawRow] = {}
        fields = [
            "ts_code",
            "name",
            "start_date",
            "end_date",
            "ann_date",
            "change_reason",
        ]
        for year in range(1990, today.year + 1):
            period_start = date(year, 1, 1)
            period_end = min(date(year, 12, 31), today)
            rows = self._query(
                "namechange",
                {
                    "start_date": period_start.strftime("%Y%m%d"),
                    "end_date": period_end.strftime("%Y%m%d"),
                },
                fields,
            )
            if len(rows) >= 10000:
                raise DataSourceError(f"Tushare namechange {year} 年数据可能被截断")
            for row in rows:
                key = (
                    row.get("ts_code"),
                    row.get("name"),
                    row.get("start_date"),
                    row.get("end_date"),
                )
                rows_by_key[key] = row
        self._name_history = list(rows_by_key.values())
        return self._name_history

    def _derive_st_statuses_from_name_history(
        self,
        trade_date: date,
    ) -> list[RawRow]:
        target = trade_date.strftime("%Y%m%d")
        derived: list[RawRow] = []
        for row in self._load_name_history():
            name = str(row.get("name") or "").strip()
            start_date = str(row.get("start_date") or "")
            end_date = str(row.get("end_date") or "")
            announcement_date = str(row.get("ann_date") or "")
            if (
                "ST" not in name.upper()
                or not start_date
                or start_date > target
                or (end_date and end_date < target)
                or (announcement_date and announcement_date > target)
            ):
                continue
            derived.append(
                {
                    "ts_code": row.get("ts_code"),
                    "name": name,
                    "trade_date": target,
                    "type": "ST",
                    "type_name": "namechange_derived_risk_warning",
                }
            )
        return derived

    def fetch_dividends(
        self,
        ts_code: str,
        start_date: date,
        end_date: date,
    ) -> list[RawRow]:
        rows = self._query(
            "dividend",
            {"ts_code": ts_code},
            [
                "ts_code",
                "end_date",
                "ann_date",
                "div_proc",
                "stk_div",
                "stk_bo_rate",
                "stk_co_rate",
                "cash_div",
                "cash_div_tax",
                "record_date",
                "ex_date",
                "pay_date",
                "div_listdate",
                "imp_ann_date",
                "base_date",
                "base_share",
            ],
        )
        start_value = start_date.strftime("%Y%m%d")
        end_value = end_date.strftime("%Y%m%d")
        relevant_fields = (
            "ann_date",
            "record_date",
            "ex_date",
            "pay_date",
            "div_listdate",
            "imp_ann_date",
        )
        return [
            row
            for row in rows
            if any(
                start_value <= str(row.get(field) or "") <= end_value for field in relevant_fields
            )
        ]

    def fetch_moneyflow(self, trade_date: date) -> list[RawRow]:
        return self._query(
            "moneyflow",
            {"trade_date": trade_date.strftime("%Y%m%d")},
            [
                "ts_code",
                "trade_date",
                "buy_sm_amount",
                "sell_sm_amount",
                "buy_md_amount",
                "sell_md_amount",
                "buy_lg_amount",
                "sell_lg_amount",
                "buy_elg_amount",
                "sell_elg_amount",
                "net_mf_amount",
            ],
        )

    def fetch_industry_moneyflow(self, trade_date: date) -> list[RawRow]:
        """Return THS industry capital flow, which is available after close."""
        return self._query(
            "moneyflow_ind_ths",
            {"trade_date": trade_date.strftime("%Y%m%d")},
            [
                "trade_date",
                "ts_code",
                "industry",
                "lead_stock",
                "close",
                "pct_change",
                "company_num",
                "pct_change_stock",
                "close_price",
                "net_buy_amount",
                "net_sell_amount",
                "net_amount",
            ],
        )

    def fetch_concept_moneyflow(self, trade_date: date) -> list[RawRow]:
        """Return THS concept capital flow, which is available after close."""
        return self._query(
            "moneyflow_cnt_ths",
            {"trade_date": trade_date.strftime("%Y%m%d")},
            [
                "trade_date",
                "ts_code",
                "name",
                "lead_stock",
                "close_price",
                "pct_change",
                "industry_index",
                "company_num",
                "pct_change_stock",
                "net_buy_amount",
                "net_sell_amount",
                "net_amount",
            ],
        )

    def fetch_ths_concepts(self) -> list[RawRow]:
        return self._query(
            "ths_index",
            {"exchange": "A", "type": "N"},
            ["ts_code", "name", "count", "exchange", "list_date", "type"],
        )

    def fetch_ths_concept_members(self, concept_code: str) -> list[RawRow]:
        rows = self._query(
            "ths_member",
            {"ts_code": concept_code},
            [
                "ts_code",
                "con_code",
                "con_name",
                "weight",
                "in_date",
                "out_date",
                "is_new",
            ],
        )
        return [dict(row) | {"concept_code": concept_code} for row in rows]

    def fetch_pledge_statistics(self, ts_code: str) -> list[RawRow]:
        return self._query(
            "pledge_stat",
            {"ts_code": ts_code},
            [
                "ts_code",
                "end_date",
                "pledge_count",
                "unrest_pledge",
                "rest_pledge",
                "total_share",
                "pledge_ratio",
            ],
        )

    def fetch_repurchase_events(self, announcement_date: date) -> list[RawRow]:
        return self._query(
            "repurchase",
            {"ann_date": announcement_date.strftime("%Y%m%d")},
            [
                "ts_code",
                "ann_date",
                "end_date",
                "proc",
                "exp_date",
                "vol",
                "amount",
                "high_limit",
                "low_limit",
            ],
        )

    def fetch_holder_trades(self, announcement_date: date) -> list[RawRow]:
        return self._query(
            "stk_holdertrade",
            {"ann_date": announcement_date.strftime("%Y%m%d")},
            [
                "ts_code",
                "ann_date",
                "holder_name",
                "holder_type",
                "in_de",
                "change_vol",
                "change_ratio",
                "after_share",
                "after_ratio",
                "avg_price",
                "total_share",
                "begin_date",
                "close_date",
            ],
        )

    def fetch_shareholder_numbers(self, announcement_date: date) -> list[RawRow]:
        return self._query_paginated(
            "stk_holdernumber",
            {"ann_date": announcement_date.strftime("%Y%m%d")},
            ["ts_code", "ann_date", "end_date", "holder_num"],
            page_limit=3000,
            max_pages=5,
        )

    def fetch_top_holders(
        self,
        announcement_date: date,
        *,
        floating: bool,
    ) -> list[RawRow]:
        api_name = "top10_floatholders" if floating else "top10_holders"
        return self._query_paginated(
            api_name,
            {"ann_date": announcement_date.strftime("%Y%m%d")},
            [
                "ts_code",
                "ann_date",
                "end_date",
                "holder_name",
                "hold_amount",
                "hold_ratio",
            ],
            page_limit=2000,
            max_pages=40,
        )

    def fetch_margin_detail(self, trade_date: date) -> list[RawRow]:
        return self._query(
            "margin_detail",
            {"trade_date": trade_date.strftime("%Y%m%d")},
            [
                "trade_date",
                "ts_code",
                "name",
                "rzye",
                "rqye",
                "rzmre",
                "rqyl",
                "rzche",
                "rqchl",
                "rqmcl",
                "rzrqye",
            ],
        )

    def fetch_index_weights(
        self,
        index_code: str,
        start_date: date,
        end_date: date,
    ) -> list[RawRow]:
        return self._query(
            "index_weight",
            {
                "index_code": index_code,
                "start_date": start_date.strftime("%Y%m%d"),
                "end_date": end_date.strftime("%Y%m%d"),
            },
            ["index_code", "con_code", "trade_date", "weight"],
        )

    def fetch_disclosure_schedule(self, announcement_date: date) -> list[RawRow]:
        return self._query(
            "disclosure_date",
            {"ann_date": announcement_date.strftime("%Y%m%d")},
            [
                "ts_code",
                "ann_date",
                "end_date",
                "pre_date",
                "actual_date",
                "modify_date",
            ],
        )

    def fetch_share_float(self, announcement_date: date) -> list[RawRow]:
        rows = self._query(
            "share_float",
            {"ann_date": announcement_date.strftime("%Y%m%d")},
            [
                "ts_code",
                "ann_date",
                "float_date",
                "float_share",
                "float_ratio",
                "holder_name",
                "share_type",
            ],
        )
        if len(rows) >= 6000:
            raise DataSourceError("Tushare share_float达到单次返回上限，拒绝写入可能截断的事件集")
        return rows

    def fetch_dragon_tiger_daily(self, trade_date: date) -> list[RawRow]:
        return self._query(
            "top_list",
            {"trade_date": trade_date.strftime("%Y%m%d")},
            [
                "trade_date",
                "ts_code",
                "name",
                "close",
                "pct_change",
                "turnover_rate",
                "amount",
                "l_sell",
                "l_buy",
                "l_amount",
                "net_amount",
                "net_rate",
                "amount_rate",
                "reason",
            ],
        )

    def fetch_dragon_tiger_seats(self, trade_date: date) -> list[RawRow]:
        return self._query(
            "top_inst",
            {"trade_date": trade_date.strftime("%Y%m%d")},
            [
                "trade_date",
                "ts_code",
                "exalter",
                "side",
                "buy",
                "buy_rate",
                "sell",
                "sell_rate",
                "net_buy",
                "reason",
            ],
        )

    def fetch_exchange_funds(self) -> list[RawRow]:
        """Return listed exchange-market funds with an explicit pagination bound."""
        return self._query_paginated(
            "fund_basic",
            {"market": "E", "status": "L"},
            [
                "ts_code", "name", "management", "custodian", "fund_type",
                "found_date", "due_date", "list_date", "issue_date",
                "delist_date", "issue_amount", "m_fee", "c_fee",
                "duration_year", "p_value", "min_amount", "exp_return",
                "benchmark", "status", "invest_type", "type", "trustee",
                "purc_startdate", "redm_startdate", "market",
            ],
            page_limit=5000,
            max_pages=5,
        )

    def fetch_futures_contracts(self) -> list[RawRow]:
        """Return ordinary contracts from the six domestic futures exchanges."""
        fields = [
            "ts_code", "symbol", "exchange", "name", "fut_code",
            "multiplier", "trade_unit", "per_unit", "quote_unit",
            "quote_unit_desc", "d_mode_desc", "list_date", "delist_date",
            "d_month", "last_ddate", "trade_time_desc",
        ]
        rows = [
            row
            for exchange in ("CFFEX", "DCE", "CZCE", "SHFE", "INE", "GFEX")
            for row in self._query_paginated(
                "fut_basic",
                {"exchange": exchange, "fut_type": "1"},
                fields,
                page_limit=10000,
                max_pages=2,
            )
        ]
        return list({str(row.get("ts_code")): row for row in rows}.values())

    def fetch_hk_securities(self) -> list[RawRow]:
        """Return currently listed Hong Kong securities only."""
        return self._query_paginated(
            "hk_basic",
            {"list_status": "L"},
            [
                "ts_code", "name", "fullname", "enname", "cn_spell",
                "market", "list_status", "list_date", "delist_date",
                "trade_unit", "isin", "curr_type",
            ],
            page_limit=5000,
            max_pages=2,
        )

    def fetch_fx_instruments(self) -> list[RawRow]:
        """Return the overseas FXCM instrument directory without price semantics."""
        return self._query(
            "fx_obasic",
            {},
            [
                "ts_code", "name", "classify", "exchange", "min_unit",
                "max_unit", "pip", "pip_cost", "traget_spread",
                "min_stop_distance", "trading_hours", "break_time",
            ],
        )

    def fetch_cn_schedule(self, month: str) -> list[RawRow]:
        return self._query(
            "cn_schedule",
            {"m": month},
            ["month", "publish_date", "title", "issuing_org", "data_api"],
        )

    def fetch_cn_gdp(self) -> list[RawRow]:
        return self._query(
            "cn_gdp",
            {},
            [
                "quarter", "gdp", "gdp_yoy", "pi", "pi_yoy", "si",
                "si_yoy", "ti", "ti_yoy",
            ],
        )

    def fetch_shibor(self, start_date: date, end_date: date) -> list[RawRow]:
        return self._query_paginated(
            "shibor",
            {
                "start_date": start_date.strftime("%Y%m%d"),
                "end_date": end_date.strftime("%Y%m%d"),
            },
            ["date", "on", "1w", "2w", "1m", "3m", "6m", "9m", "1y"],
            page_limit=2000,
            max_pages=5,
        )

    def fetch_broker_recommendations(self, month: str) -> list[RawRow]:
        return self._query_paginated(
            "broker_recommend",
            {"month": month},
            ["month", "broker", "ts_code", "name"],
            page_limit=1000,
            max_pages=10,
        )
