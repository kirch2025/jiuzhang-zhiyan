from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date
from typing import Any
from uuid import uuid4

import numpy as np
from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_portfolio_attribution_service import ATTRIBUTION_VERSION
from .model_research_service import FEATURE_COLUMNS, ModelResearchService
from .persistence import governed_json_value

DIAGNOSTIC_VERSION = "jz-v14-economic-attribution-v1.2"
PRIMARY_ALGORITHM = "lightgbm_lambdarank"
PRIMARY_MODEL_VERSION = "jz-lightgbm_lambdarank-research-v1.4"
FORWARD_HORIZON_DAYS = 20
DECILE_COUNT = 10
TOP_COUNT = 20
REGIME_UP_THRESHOLD = 0.02
REGIME_DOWN_THRESHOLD = -0.02


class ModelV14AttributionError(RuntimeError):
    """Raised when frozen V1.4 cannot be attributed without changing it."""


def _canonical(value: Any) -> str:
    return json.dumps(
        governed_json_value(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _rounded(value: float | np.floating[Any], digits: int = 10) -> float:
    return round(float(value), digits)


def _percentile_ranks(
    values: np.ndarray[Any, np.dtype[np.float64]],
) -> np.ndarray[Any, np.dtype[np.float64]]:
    if len(values) <= 1:
        return np.ones(len(values), dtype=np.float64)
    order = np.argsort(values, kind="stable")
    ranks = np.empty(len(values), dtype=np.float64)
    ranks[order] = np.arange(len(values), dtype=np.float64)
    return ranks / float(len(values) - 1)


def _style_bucket(percentile: float) -> int:
    if percentile < 1 / 3:
        return 0
    if percentile < 2 / 3:
        return 1
    return 2


def _analyze_day(
    *,
    trade_date: date,
    returns: np.ndarray[Any, np.dtype[np.float64]],
    scores: np.ndarray[Any, np.dtype[np.float64]],
    sizes: np.ndarray[Any, np.dtype[np.float64]],
    liquidities: np.ndarray[Any, np.dtype[np.float64]],
    industries: list[str],
) -> dict[str, Any]:
    if len(returns) < 100 or not (
        len(returns) == len(scores) == len(sizes) == len(liquidities) == len(industries)
    ):
        raise ModelV14AttributionError("单日完整市场归因样本不足或维度不一致")
    ranked = np.argsort(scores, kind="stable")[::-1]
    decile_indexes = np.array_split(ranked, DECILE_COUNT)
    decile_returns = [float(np.mean(returns[indexes])) for indexes in decile_indexes]
    top = ranked[:TOP_COUNT]
    top30 = ranked[:30]
    rank21_30 = ranked[20:30]
    d1_remainder = decile_indexes[0][TOP_COUNT:]
    market_return = float(np.mean(returns))
    top_return = float(np.mean(returns[top]))
    regime = (
        "up"
        if market_return > REGIME_UP_THRESHOLD
        else "down"
        if market_return < REGIME_DOWN_THRESHOLD
        else "balanced"
    )
    size_percentiles = _percentile_ranks(sizes)
    liquidity_percentiles = _percentile_ranks(liquidities)
    top_active = returns[top] - market_return

    style: dict[str, dict[str, dict[str, float]]] = {
        axis: {
            name: {"share": 0.0, "active_contribution": 0.0}
            for name in ("low", "middle", "high")
        }
        for axis in ("size", "liquidity")
    }
    style_labels = ("low", "middle", "high")
    for axis, percentiles in (("size", size_percentiles), ("liquidity", liquidity_percentiles)):
        for position, index in enumerate(top):
            label = style_labels[_style_bucket(float(percentiles[index]))]
            style[axis][label]["share"] += 1 / TOP_COUNT
            style[axis][label]["active_contribution"] += float(top_active[position]) / TOP_COUNT

    industry: dict[str, dict[str, float]] = defaultdict(
        lambda: {"share": 0.0, "active_contribution": 0.0}
    )
    for position, index in enumerate(top):
        name = industries[int(index)]
        industry[name]["share"] += 1 / TOP_COUNT
        industry[name]["active_contribution"] += float(top_active[position]) / TOP_COUNT

    return {
        "trade_date": trade_date.isoformat(),
        "security_count": len(returns),
        "market_forward_return": market_return,
        "regime": regime,
        "decile_returns": decile_returns,
        "top20_return": top_return,
        "top20_active_return": top_return - market_return,
        "top30_return": float(np.mean(returns[top30])),
        "top30_active_return": float(np.mean(returns[top30])) - market_return,
        "rank21_30_return": float(np.mean(returns[rank21_30])),
        "rank21_30_active_return": float(np.mean(returns[rank21_30])) - market_return,
        "top20_minus_rank21_30": top_return - float(np.mean(returns[rank21_30])),
        "top20_minus_d1_remainder": (
            top_return - float(np.mean(returns[d1_remainder]))
            if len(d1_remainder)
            else 0.0
        ),
        "top20_mean_size_percentile": float(np.mean(size_percentiles[top])),
        "top20_mean_liquidity_percentile": float(
            np.mean(liquidity_percentiles[top])
        ),
        "style": style,
        "industry": dict(industry),
    }


def _summarize_period(
    period: str,
    daily: list[dict[str, Any]],
    input_fingerprint: str,
) -> dict[str, Any]:
    if not daily:
        raise ModelV14AttributionError(f"{period}没有可归因的逐日证据")
    decile_returns = [
        float(np.mean([row["decile_returns"][index] for row in daily]))
        for index in range(DECILE_COUNT)
    ]
    adjacent = [
        decile_returns[index] > decile_returns[index + 1]
        for index in range(DECILE_COUNT - 1)
    ]
    middle_adjacent = [
        decile_returns[index] > decile_returns[index + 1]
        for index in range(1, DECILE_COUNT - 2)
    ]
    expected = np.arange(DECILE_COUNT, 0, -1, dtype=np.float64)
    correlation = float(np.corrcoef(expected, np.asarray(decile_returns))[0, 1])
    monotonic_ratio = sum(adjacent) / len(adjacent)
    middle_ratio = sum(middle_adjacent) / max(1, len(middle_adjacent))
    top_bottom = decile_returns[0] - decile_returns[-1]
    top20_minus_d1 = float(np.mean([row["top20_minus_d1_remainder"] for row in daily]))
    broad_unstable = correlation <= 0 or top_bottom <= 0
    strictly_monotonic = monotonic_ratio >= 0.7 and middle_ratio >= 0.7
    pattern_code = (
        "broad_ranking_instability"
        if broad_unstable
        else "top_tail_failure"
        if top20_minus_d1 <= 0 and middle_ratio >= 0.5
        else "directional_but_non_monotonic"
        if not strictly_monotonic
        else "ranking_effective"
    )

    regimes: list[dict[str, Any]] = []
    for code, label in (("up", "上涨"), ("balanced", "震荡"), ("down", "下跌")):
        selected = [row for row in daily if row["regime"] == code]
        if selected:
            regimes.append(
                {
                    "code": code,
                    "label": label,
                    "days": len(selected),
                    "mean_market_forward_return": _rounded(
                        np.mean([row["market_forward_return"] for row in selected])
                    ),
                    "mean_top20_return": _rounded(
                        np.mean([row["top20_return"] for row in selected])
                    ),
                    "mean_top20_active_return": _rounded(
                        np.mean([row["top20_active_return"] for row in selected])
                    ),
                    "positive_top20_active_ratio": _rounded(
                        np.mean([row["top20_active_return"] > 0 for row in selected])
                    ),
                }
            )

    style_summary: dict[str, Any] = {}
    for axis in ("size", "liquidity"):
        buckets = []
        for code, label in (("low", "低"), ("middle", "中"), ("high", "高")):
            buckets.append(
                {
                    "code": code,
                    "label": label,
                    "mean_top20_share": _rounded(
                        np.mean([row["style"][axis][code]["share"] for row in daily])
                    ),
                    "mean_active_contribution": _rounded(
                        np.mean(
                            [
                                row["style"][axis][code]["active_contribution"]
                                for row in daily
                            ]
                        )
                    ),
                }
            )
        style_summary[axis] = {
            "top20_mean_market_percentile": _rounded(
                np.mean(
                    [
                        row[
                            "top20_mean_size_percentile"
                            if axis == "size"
                            else "top20_mean_liquidity_percentile"
                        ]
                        for row in daily
                    ]
                )
            ),
            "buckets": buckets,
        }

    industries: dict[str, dict[str, float]] = defaultdict(
        lambda: {"share": 0.0, "active_contribution": 0.0}
    )
    for row in daily:
        for name, evidence in row["industry"].items():
            industries[name]["share"] += float(evidence["share"]) / len(daily)
            industries[name]["active_contribution"] += (
                float(evidence["active_contribution"]) / len(daily)
            )
    industry_items: list[dict[str, Any]] = sorted(
        (
            {
                "industry": name,
                "mean_top20_share": _rounded(value["share"]),
                "mean_active_contribution": _rounded(value["active_contribution"]),
            }
            for name, value in industries.items()
        ),
        key=lambda item: float(item["mean_active_contribution"]),
    )

    return {
        "period": period,
        "start": min(row["trade_date"] for row in daily),
        "end": max(row["trade_date"] for row in daily),
        "trade_days": len(daily),
        "input_fingerprint": input_fingerprint,
        "deciles": [
            {"code": f"D{index + 1}", "mean_forward_return": _rounded(value)}
            for index, value in enumerate(decile_returns)
        ],
        "decile_monotonic_pair_ratio": _rounded(monotonic_ratio),
        "middle_decile_monotonic_pair_ratio": _rounded(middle_ratio),
        "decile_rank_return_correlation": _rounded(correlation),
        "d1_minus_d10": _rounded(top_bottom),
        "mean_top20_return": _rounded(
            np.mean([row["top20_return"] for row in daily])
        ),
        "mean_top20_active_return": _rounded(
            np.mean([row["top20_active_return"] for row in daily])
        ),
        "mean_top30_active_return": _rounded(
            np.mean([row["top30_active_return"] for row in daily])
        ),
        "mean_rank21_30_active_return": _rounded(
            np.mean([row["rank21_30_active_return"] for row in daily])
        ),
        "top20_minus_rank21_30": _rounded(
            np.mean([row["top20_minus_rank21_30"] for row in daily])
        ),
        "positive_top20_active_ratio": _rounded(
            np.mean([row["top20_active_return"] > 0 for row in daily])
        ),
        "top20_minus_d1_remainder": _rounded(top20_minus_d1),
        "pattern_code": pattern_code,
        "market_regimes": regimes,
        "style_attribution": style_summary,
        "bottom_industry_contributors": industry_items[:5],
        "top_industry_contributors": list(reversed(industry_items[-5:])),
        "historical_replay_only": period == "historical_replay",
    }


class ModelV14AttributionService:
    """Build inference-only V1.4 economic attribution from frozen evidence."""

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.research = ModelResearchService(self.store)

    def latest(self) -> dict[str, Any] | None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            row = connection.execute(
                """
                select id, source_model_run_id, source_model_comparison_batch_id,
                       model_version, artifact_checksum, diagnostic_version,
                       status, diagnostic, evidence_fingerprint, created_by, created_at
                from model_v14_economic_attribution_snapshot
                order by created_at desc limit 1
                """
            ).fetchone()
            return dict(row) if row else None

    def diagnose(self, *, created_by: str) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            source = self._source(connection)
            existing = connection.execute(
                """
                select id, source_model_run_id, source_model_comparison_batch_id,
                       model_version, artifact_checksum, diagnostic_version,
                       status, diagnostic, evidence_fingerprint, created_by, created_at
                from model_v14_economic_attribution_snapshot
                where source_model_run_id=%s and artifact_checksum=%s
                  and diagnostic_version=%s
                """,
                (
                    source["model_run_id"],
                    source["artifact_checksum"],
                    DIAGNOSTIC_VERSION,
                ),
            ).fetchone()
            if existing:
                return dict(existing)

            dates, split = self.research._select_dates(
                connection, dict(source["parameters"])
            )
            del dates
            periods = {
                "validation": sorted(split["validation"]),
                "historical_replay": sorted(split["test"]),
            }
            summaries = {
                name: self._evaluate_period(connection, source, name, period_dates)
                for name, period_dates in periods.items()
            }
            portfolio = self._portfolio_attribution(connection, source)
            diagnosis = self._diagnosis(source, summaries, portfolio)
            fingerprint = hashlib.sha256(
                _canonical(diagnosis).encode("utf-8")
            ).hexdigest()
            snapshot_id = uuid4()
            connection.execute(
                """
                insert into model_v14_economic_attribution_snapshot(
                    id, source_model_run_id, source_model_comparison_batch_id,
                    model_version, artifact_checksum, diagnostic_version,
                    status, diagnostic, evidence_fingerprint, created_by,
                    training_performed, model_changed, portfolio_rule_changed,
                    promotion_authorized, automatic_execution_allowed
                ) values (
                    %s, %s, %s, %s, %s, %s,
                    'evidence_ready', %s, %s, %s,
                    false, false, false, false, false
                )
                """,
                (
                    snapshot_id,
                    source["model_run_id"],
                    portfolio["batch_id"],
                    source["model_version"],
                    source["artifact_checksum"],
                    DIAGNOSTIC_VERSION,
                    Jsonb(governed_json_value(diagnosis)),
                    fingerprint,
                    created_by,
                ),
            )
            connection.commit()
            return {
                "id": snapshot_id,
                "source_model_run_id": source["model_run_id"],
                "source_model_comparison_batch_id": portfolio["batch_id"],
                "model_version": source["model_version"],
                "artifact_checksum": source["artifact_checksum"],
                "diagnostic_version": DIAGNOSTIC_VERSION,
                "status": "evidence_ready",
                "diagnostic": diagnosis,
                "evidence_fingerprint": fingerprint,
                "created_by": created_by,
            }

    @staticmethod
    def _source(connection: Any) -> dict[str, Any]:
        row = connection.execute(
            """
            select run.id as model_run_id, run.parameters,
                   run.validation_start, run.validation_end,
                   run.test_start, run.test_end,
                   artifact.model_version, artifact.artifact_format,
                   artifact.artifact_payload, artifact.artifact_checksum,
                   artifact.hyperparameters
            from model_research_run run
            join model_research_artifact artifact
              on artifact.run_id=run.id
             and artifact.algorithm_code=%s
            where run.status='succeeded'
              and artifact.lifecycle_status='research_candidate'
              and artifact.model_version=%s
            order by run.completed_at desc limit 1
            """,
            (PRIMARY_ALGORITHM, PRIMARY_MODEL_VERSION),
        ).fetchone()
        if not row:
            raise ModelV14AttributionError("没有可归因的冻结V1.4制品")
        return dict(row)

    def _evaluate_period(
        self,
        connection: Any,
        source: dict[str, Any],
        period: str,
        dates: list[date],
    ) -> dict[str, Any]:
        parameters = dict(source["parameters"])
        chunk_days = max(1, int(parameters.get("full_universe_chunk_days", 20)))
        daily: list[dict[str, Any]] = []
        feature_columns = [column for _, column in FEATURE_COLUMNS]
        for start in range(0, len(dates), chunk_days):
            chunk = dates[start : start + chunk_days]
            rows = self._load_rows(connection, chunk, parameters)
            observed = {row["trade_date"] for row in rows}
            missing = sorted(set(chunk) - observed)
            if missing:
                raise ModelV14AttributionError(
                    f"{period}完整市场缺少交易日{missing[0].isoformat()}"
                )
            features = np.asarray(
                [[float(row[column]) for column in feature_columns] for row in rows],
                dtype=np.float64,
            )
            scores = self.research._predict_artifact(source, features)
            indexes_by_date: dict[date, list[int]] = defaultdict(list)
            for index, row in enumerate(rows):
                indexes_by_date[row["trade_date"]].append(index)
            for trade_date in chunk:
                indexes = np.asarray(indexes_by_date[trade_date], dtype=np.int64)
                daily.append(
                    _analyze_day(
                        trade_date=trade_date,
                        returns=np.asarray(
                            [float(rows[index]["target_return"]) for index in indexes],
                            dtype=np.float64,
                        ),
                        scores=scores[indexes],
                        sizes=np.asarray(
                            [float(rows[index]["raw_size_log_mv"]) for index in indexes],
                            dtype=np.float64,
                        ),
                        liquidities=np.asarray(
                            [float(rows[index]["raw_liquidity_20"]) for index in indexes],
                            dtype=np.float64,
                        ),
                        industries=[str(rows[index]["industry_name"]) for index in indexes],
                    )
                )
        input_fingerprint = hashlib.sha256(
            _canonical(daily).encode("utf-8")
        ).hexdigest()
        return _summarize_period(period, daily, input_fingerprint)

    @staticmethod
    def _load_rows(
        connection: Any,
        dates: list[date],
        parameters: dict[str, Any],
    ) -> list[Any]:
        feature_columns = [column for _, column in FEATURE_COLUMNS]
        selected = ", ".join(f"processed.{column}" for column in feature_columns)
        completeness = " and ".join(
            f"processed.{column} is not null" for column in feature_columns
        )
        connection.execute(
            "select set_config(%s, %s, true)", ("statement_timeout", "120000")
        )
        return list(
            connection.execute(
                f"""
                select processed.ts_code, processed.trade_date, {selected},
                       snapshot.size_log_mv as raw_size_log_mv,
                       snapshot.liquidity_20 as raw_liquidity_20,
                       label.forward_return_20 as target_return,
                       case when industry.membership_count=1
                            then industry.l1_name
                            when industry.membership_count>1 then '行业歧义'
                            else '行业未知' end as industry_name
                from daily_factor_processed processed
                join daily_factor_snapshot snapshot
                  on snapshot.ts_code=processed.ts_code
                 and snapshot.trade_date=processed.trade_date
                join daily_forward_return_label label
                  on label.ts_code=processed.ts_code
                 and label.factor_trade_date=processed.trade_date
                join daily_bar bar
                  on bar.ts_code=processed.ts_code
                 and bar.trade_date=processed.trade_date
                 and bar.quality_status='valid'
                left join lateral (
                    select count(*)::integer as membership_count,
                           min(membership.l1_name) as l1_name
                    from security_industry_membership membership
                    where membership.classification_source='SW2021'
                      and membership.ts_code=processed.ts_code
                      and membership.valid_from<=processed.trade_date
                      and (
                          membership.valid_to_exclusive is null
                          or processed.trade_date<membership.valid_to_exclusive
                      )
                ) industry on true
                where processed.trade_date=any(%s)
                  and processed.signal_available_date<=label.entry_date
                  and snapshot.signal_available_date<=label.entry_date
                  and label.label_5_available_date<=%s
                  and label.label_20_available_date<=%s
                  and label.label_60_available_date<=%s
                  and label.forward_return_5 is not null
                  and label.forward_return_20 is not null
                  and label.forward_return_60 is not null
                  and bar.amount>=%s
                  and snapshot.size_log_mv is not null
                  and snapshot.liquidity_20 is not null
                  and {completeness}
                order by processed.trade_date, processed.ts_code
                """,
                (
                    dates,
                    parameters["data_cutoff"],
                    parameters["data_cutoff"],
                    parameters["data_cutoff"],
                    int(parameters["minimum_amount_cny"]),
                ),
            ).fetchall()
        )

    @staticmethod
    def _portfolio_attribution(
        connection: Any, source: dict[str, Any]
    ) -> dict[str, Any]:
        row = connection.execute(
            """
            select batch.id as batch_id, batch.evaluation_start,
                   batch.evaluation_end, snapshot.diagnostic
            from backtest_model_comparison_batch batch
            join backtest_model_portfolio_attribution_snapshot snapshot
              on snapshot.batch_id=batch.id
             and snapshot.diagnostic_version=%s
             and snapshot.status='evidence_ready'
            where batch.status='succeeded'
              and batch.source_research_model_run_id=%s
            order by batch.completed_at desc limit 1
            """,
            (ATTRIBUTION_VERSION, source["model_run_id"]),
        ).fetchone()
        if not row:
            raise ModelV14AttributionError("V1.4缺少同成本组合传导归因")
        diagnostic = dict(row["diagnostic"])
        item = next(
            (
                value
                for value in diagnostic.get("items", [])
                if value.get("signal_source") == PRIMARY_ALGORITHM
            ),
            None,
        )
        if not item:
            raise ModelV14AttributionError("公平回测归因缺少LightGBM项目")
        run = connection.execute(
            "select configuration from backtest_run where id=%s",
            (item["backtest_run_id"],),
        ).fetchone()
        if not run:
            raise ModelV14AttributionError("公平回测缺少组合配置")
        return {
            "batch_id": row["batch_id"],
            "evaluation_start": row["evaluation_start"],
            "evaluation_end": row["evaluation_end"],
            "item": item,
            "configuration": dict(run["configuration"]),
        }

    @staticmethod
    def _diagnosis(
        source: dict[str, Any],
        periods: dict[str, dict[str, Any]],
        portfolio: dict[str, Any],
    ) -> dict[str, Any]:
        validation = periods["validation"]
        replay = periods["historical_replay"]
        item = portfolio["item"]
        transmission = dict(item["return_transmission"])
        construction = dict(item["portfolio_construction"])
        cost = dict(item["turnover_and_cost"])
        beta = dict(item["market_beta"])
        industry = dict(construction["industry_concentration"])
        configuration = dict(portfolio["configuration"])
        net_active = float(transmission["active_return"])
        gross_active = float(transmission["gross_active_static_proxy"])
        cost_share = float(cost["cost_share_of_initial_capital"])
        rule_evaluations = {
            "middle_monotonic_top_failed": bool(
                any(
                    value["pattern_code"] == "top_tail_failure"
                    for value in periods.values()
                )
            ),
            "all_deciles_unstable": bool(
                all(
                    value["pattern_code"] == "broad_ranking_instability"
                    for value in periods.values()
                )
            ),
            "cross_period_ranking_instability": bool(
                validation["pattern_code"] == "broad_ranking_instability"
                or replay["pattern_code"] == "broad_ranking_instability"
            ),
            "deciles_strictly_monotonic": bool(
                validation["pattern_code"] == "ranking_effective"
                and replay["pattern_code"] == "ranking_effective"
            ),
            "model_signal_valid_portfolio_negative": bool(
                validation["pattern_code"] != "broad_ranking_instability"
                and replay["pattern_code"] != "broad_ranking_instability"
                and validation["mean_top20_active_return"] > 0
                and replay["mean_top20_active_return"] > 0
                and gross_active < 0
            ),
            "rank21_30_dilutes_top20": bool(
                validation["top20_minus_rank21_30"] > 0
                and replay["top20_minus_rank21_30"] > 0
                and validation["mean_rank21_30_active_return"]
                < validation["mean_top20_active_return"]
                and replay["mean_rank21_30_active_return"]
                < replay["mean_top20_active_return"]
            ),
        }
        if rule_evaluations["all_deciles_unstable"]:
            conclusion_code = "label_or_feature_problem"
            conclusion = "验证与历史重放的整体分层均不稳定，应优先检查标签和特征，不修改组合。"
        elif rule_evaluations["cross_period_ranking_instability"]:
            conclusion_code = "cross_period_signal_instability"
            conclusion = "模型分层未能跨时期保持稳定，先定位标签或特征的阶段失效，再讨论组合。"
        elif rule_evaluations["middle_monotonic_top_failed"]:
            conclusion_code = "top_tail_exposure_problem"
            conclusion = "中间分层仍有效但顶部识别失效，应处理Top20极端暴露，不做全局调参。"
        elif rule_evaluations["model_signal_valid_portfolio_negative"]:
            if rule_evaluations["deciles_strictly_monotonic"]:
                conclusion_code = "portfolio_transmission_problem"
                conclusion = (
                    "模型分层和Top20均有效，但同成本组合仍为负，问题主要在组合传导。"
                )
            else:
                conclusion_code = "portfolio_transmission_with_decile_irregularity"
                conclusion = (
                    "Top20和D1对D10方向有效，但十分位内部并不严格单调；"
                    + (
                        "第21—30名持续稀释Top20，当前主要断点在Top30组合构造。"
                        if rule_evaluations["rank21_30_dilutes_top20"]
                        else "当前主要断点是组合传导，模型层继续监测而不立即改标签。"
                    )
                )
        else:
            conclusion_code = "mixed_signal_and_portfolio_problem"
            conclusion = "模型信号与组合传导均有缺口，禁止用单一归因解释全部经济损失。"

        cost_gap_share = cost_share / abs(net_active) if net_active else None
        drivers = [
            {
                "code": "portfolio_or_style_residual",
                "label": "组合/风格残差",
                "status": "primary" if gross_active < 0 else "not_dominant",
                "evidence": f"静态加回成本后主动收益{gross_active:.4%}",
            },
            {
                "code": "transaction_cost",
                "label": "交易成本",
                "status": "secondary" if cost_share > 0.005 else "not_dominant",
                "evidence": (
                    f"成本占初始资金{cost_share:.4%}，静态约占净主动缺口"
                    f"{cost_gap_share:.1%}" if cost_gap_share is not None else "缺口不可计算"
                ),
            },
            {
                "code": "beta",
                "label": "Beta暴露",
                "status": (
                    "watch"
                    if beta.get("beta") is not None and float(beta["beta"]) < 0.9
                    else "not_dominant"
                ),
                "evidence": (
                    f"内部基准Beta {float(beta['beta']):.4f}"
                    if beta.get("beta") is not None
                    else "Beta不可用"
                ),
            },
            {
                "code": "industry",
                "label": "行业集中",
                "status": (
                    "watch"
                    if float(industry["average_top_industry_weight"]) > 0.25
                    else "not_dominant"
                ),
                "evidence": (
                    f"平均第一行业{float(industry['average_top_industry_weight']):.2%}，"
                    f"有效行业数{float(industry['effective_industry_count']):.2f}"
                ),
            },
            {
                "code": "cash",
                "label": "现金拖累",
                "status": (
                    "watch"
                    if float(construction["average_cash_weight"]) > 0.05
                    else "not_dominant"
                ),
                "evidence": f"平均现金{float(construction['average_cash_weight']):.2%}",
            },
            {
                "code": "execution",
                "label": "未成交/受阻",
                "status": (
                    "watch"
                    if float(cost["unexecuted_order_ratio"]) > 0.05
                    else "not_dominant"
                ),
                "evidence": f"未执行订单比例{float(cost['unexecuted_order_ratio']):.2%}",
            },
        ]
        return {
            "diagnostic_version": DIAGNOSTIC_VERSION,
            "model": {
                "model_run_id": source["model_run_id"],
                "model_version": source["model_version"],
                "artifact_checksum": source["artifact_checksum"],
                "algorithm_code": PRIMARY_ALGORITHM,
            },
            "periods": periods,
            "portfolio_transmission": {
                "batch_id": portfolio["batch_id"],
                "evaluation_start": portfolio["evaluation_start"],
                "evaluation_end": portfolio["evaluation_end"],
                "net_active_return": net_active,
                "gross_active_static_proxy": gross_active,
                "transaction_cost_share": cost_share,
                "cost_gap_share_static_proxy": cost_gap_share,
                "internal_benchmark_beta": (
                    float(beta["beta"]) if beta.get("beta") is not None else None
                ),
                "average_cash_weight": float(construction["average_cash_weight"]),
                "unexecuted_order_ratio": float(cost["unexecuted_order_ratio"]),
                "average_top_industry_weight": float(industry["average_top_industry_weight"]),
                "effective_industry_count": float(industry["effective_industry_count"]),
                "target_size": int(configuration.get("target_size") or 0),
                "holding_trade_days": int(
                    configuration.get("holding_trade_days") or 0
                ),
                "rebalance_trade_days": int(
                    configuration.get("rebalance_trade_days") or 0
                ),
            },
            "loss_drivers": drivers,
            "rule_evaluations": rule_evaluations,
            "conclusion_code": conclusion_code,
            "conclusion": conclusion,
            "next_action": (
                "保持V1.4和参数不变；预注册仅把组合目标数30改为20的PORT-TOP20-R1。"
                if rule_evaluations["rank21_30_dilutes_top20"]
                else (
                    "保持V1.4和Top30不变；预注册仅把调仓周期10日改为20日的"
                    "PORT-HORIZON-R1。"
                )
            ),
            "evidence_boundaries": {
                "inference_only": True,
                "training_performed": False,
                "model_changed": False,
                "portfolio_rule_changed": False,
                "historical_replay_already_observed": True,
                "causal_claimed": False,
                "promotion_authorized": False,
                "automatic_execution_allowed": False,
            },
        }
