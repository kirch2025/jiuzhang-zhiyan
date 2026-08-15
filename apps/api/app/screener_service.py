from __future__ import annotations

import hashlib
import json
import logging
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from statistics import median
from typing import Any, cast
from uuid import uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .observability import request_id_context
from .research_snapshot_service import ResearchSnapshotService
from .schemas import ScreenerEvaluationRequest

FACTOR_COLUMNS: dict[str, tuple[str, str]] = {
    "momentum_20": ("momentum_20_standardized", "momentum_20_neutralized"),
    "reversal_5": ("reversal_5_standardized", "reversal_5_neutralized"),
    "volatility_20": (
        "volatility_20_standardized",
        "volatility_20_neutralized",
    ),
    "liquidity_20": ("liquidity_20_standardized", "liquidity_20_neutralized"),
    "size_log_mv": ("size_log_mv_standardized", "size_log_mv_neutralized"),
}

FACTOR_NAMES = {
    "momentum_20": "20日动量",
    "reversal_5": "5日反转",
    "volatility_20": "20日波动率",
    "liquidity_20": "20日平均换手率",
    "size_log_mv": "对数总市值",
}

RESULT_BOUNDARY = (
    "结果是绑定研究快照的模型候选排序，不是买入建议、回测收益或可成交订单；"
    "20日LightGBM仅负责研究排名，5日/60日LightGBM、XGBoost和线性因子只作辅助证据；"
    "龙虎榜与券商月度名单只作时点证据，不参与排序或入池；"
    "行业来自当前证券主数据分类，下一交易日订单仍须重新执行方向性门禁。"
)

FINANCIAL_EVIDENCE_BOUNDARY = (
    "财报页只读取研究截止日当时已经公开且已入库的报表版本；"
    "报告期不等于可用日期，缺失值不会按零填充。PE、PB与股息率来自候选因子日的"
    "每日估值快照，不属于三大财务报表。财报质量标签仅用于风险核验，不改变当前模型排名。"
)

PRIMARY_RANKING_MODEL = "lightgbm_lambdarank"
AUXILIARY_MODELS = (
    "lightgbm_lambdarank_5d",
    "lightgbm_lambdarank_60d",
    "xgboost_ranker",
    "linear_factor",
)
RANKING_POLICY_VERSION = "jz-selection-ranking-v2.0"
EARNINGS_OBSERVATION_TARGET = 50

logger = logging.getLogger("uvicorn.error")


class ScreenerError(RuntimeError):
    """Raised when a governed screener evaluation cannot be produced."""


class ScreenerService:
    def __init__(self, *, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def configuration(self) -> dict[str, Any]:
        snapshot = ResearchSnapshotService(store=self.store).current()
        if snapshot["as_of_date"] is None:
            raise ScreenerError("统一研究快照尚无可用截止日")
        with open_database(self.store) as connection:
            apply_migrations(connection)
            watermark = self._factor_watermark(connection, snapshot["as_of_date"])
            definitions = connection.execute(
                """
                select factor_code, factor_name, category, formula,
                       direction, version
                from factor_definition
                where status='active' and factor_code = any(%s)
                order by array_position(
                    array['momentum_20','reversal_5','volatility_20',
                          'liquidity_20','size_log_mv'], factor_code
                )
                """,
                (list(FACTOR_COLUMNS),),
            ).fetchall()
            growth_breakout_evidence = self._growth_breakout_evidence(connection)
            growth_pattern_evidence = self._growth_pattern_evidence(connection)
            growth_condition_evidence = self._growth_condition_evidence(connection)
            growth_industry_balance_evidence = (
                self._growth_industry_balance_evidence(connection)
            )
            growth_market_regime_evidence = self._growth_market_regime_evidence(
                connection
            )
            fundamental_evidence = self._fundamental_evidence(connection)
            fundamental_candidate_evidence = (
                self._fundamental_candidate_evidence(connection)
            )
            fundamental_current_evidence = self._fundamental_current_evidence(
                connection,
                snapshot["as_of_date"],
                str(snapshot["snapshot_id"]),
            )
            industry_history_ready = self._industry_history_ready(connection)
            industry_leader_evidence = self._industry_leader_evidence(
                connection,
                snapshot["as_of_date"],
            )
            primary_model_state = self._primary_model_state(connection)
        notes = {
            "momentum_20": "历史检验方向不稳定，默认仅作研究观察。",
            "reversal_5": "历史全样本方向获得支持，仍需绑定具体样本外区间。",
            "volatility_20": "以低暴露方向使用；不等同未来风险预测。",
            "liquidity_20": "原正向假设未稳定获支持，使用时必须显式选择方向。",
            "size_log_mv": "可用于大小盘风格表达，不代表独立Alpha。",
        }
        factor_items = [
            {
                "factor_code": row["factor_code"],
                "factor_name": row["factor_name"],
                "category": row["category"],
                "formula": row["formula"],
                "version": row["version"],
                "research_direction": row["direction"],
                "governance_note": notes[str(row["factor_code"])],
            }
            for row in definitions
        ]
        return {
            "snapshot_id": snapshot["snapshot_id"],
            "as_of_date": snapshot["as_of_date"],
            "factor_version": watermark["source_factor_version"],
            "preprocessing_version": watermark["preprocessing_version"],
            "factors": factor_items,
            "templates": self._templates(
                growth_breakout_evidence,
                growth_pattern_evidence,
                growth_condition_evidence,
                growth_industry_balance_evidence,
                growth_market_regime_evidence,
                fundamental_evidence,
                industry_history_ready,
                fundamental_candidate_evidence,
                fundamental_current_evidence,
                industry_leader_evidence,
            ),
            "mandatory_gates": [
                "ST状态必须已知且非ST",
                "涨跌停状态必须已知",
                "停牌与非正成交量剔除",
                "上市交易日龄不少于用户阈值",
                "行情、每日指标与因子使用同一交易日",
            ],
            "scoring_boundary": (
                "LightGBM完整覆盖时负责候选池主排序；综合因子分用于解释与显式降级兜底。"
                "综合因子分使用已完成MAD去极值和Z-Score标准化的暴露；"
                "开启市值中性化时读取neutralized列，权重自动归一化；"
                "SW2021历史行业成员契约已完成；当前生产因子仍只提供市值中性化，"
                "行业内复合评分须经独立研究后才能启用。"
            ),
            "primary_model": PRIMARY_RANKING_MODEL,
            "primary_model_state": primary_model_state,
            "auxiliary_models": list(AUXILIARY_MODELS),
            "ranking_policy_version": RANKING_POLICY_VERSION,
        }

    @staticmethod
    def _primary_model_state(connection: Any) -> dict[str, Any]:
        row = connection.execute(
            """
            select track.role as registry_role, track.research_status,
                   candidate.run_id as candidate_model_run_id,
                   candidate.model_version as candidate_model_version,
                   candidate.lifecycle_status as candidate_artifact_status,
                   release.release_version,
                   release.model_run_id as released_model_run_id,
                   release.artifact_checksum as released_artifact_checksum,
                   release.effective_from
            from model_research_track track
            left join lateral (
                select artifact.run_id, artifact.model_version,
                       artifact.lifecycle_status, artifact.created_at
                from model_research_artifact artifact
                where artifact.algorithm_code=track.algorithm_code
                order by artifact.created_at desc
                limit 1
            ) candidate on true
            left join production_release_pointer release
              on release.release_slot='primary_selection_model'
             and release.algorithm_code=track.algorithm_code
            where track.algorithm_code=%s
            """,
            (PRIMARY_RANKING_MODEL,),
        ).fetchone()
        active = bool(row and row.get("released_model_run_id"))
        return {
            "algorithm_code": PRIMARY_RANKING_MODEL,
            "designated_role": "primary_ranking",
            "registry_role": row.get("registry_role") if row else None,
            "research_status": row.get("research_status") if row else None,
            "candidate_model_run_id": row.get("candidate_model_run_id") if row else None,
            "candidate_model_version": row.get("candidate_model_version") if row else None,
            "candidate_artifact_status": (
                row.get("candidate_artifact_status") if row else None
            ),
            "release_status": "released" if active else "not_released",
            "active_for_ranking": active,
            "release_version": row.get("release_version") if row else None,
            "released_model_run_id": row.get("released_model_run_id") if row else None,
            "released_artifact_checksum": (
                row.get("released_artifact_checksum") if row else None
            ),
            "effective_from": row.get("effective_from") if row else None,
            "usage_scope": "research_candidate_ranking",
            "automatic_execution_allowed": False,
        }

    def evaluate(self, request: ScreenerEvaluationRequest) -> dict[str, Any]:
        try:
            return self._evaluate(request)
        except ScreenerError as exc:
            self._record_failed_attempt(
                request,
                status="rejected",
                error_code="governed_rejection",
                error_message=str(exc),
            )
            raise
        except Exception as exc:
            self._record_failed_attempt(
                request,
                status="failed",
                error_code="screener_internal_error",
                error_message=type(exc).__name__,
            )
            logger.exception(
                "智能选股执行异常 request_id=%s error_type=%s",
                request_id_context.get(),
                type(exc).__name__,
            )
            raise

    def _evaluate(self, request: ScreenerEvaluationRequest) -> dict[str, Any]:
        snapshot = ResearchSnapshotService(store=self.store).current()
        snapshot_date = cast(date | None, snapshot["as_of_date"])
        if snapshot_date is None:
            raise ScreenerError("统一研究快照尚无可用截止日")
        as_of_date = request.as_of_date or snapshot_date
        if as_of_date != snapshot_date:
            raise ScreenerError("当前版本只允许使用统一研究快照截止日，历史选股应进入回测中心")

        normalized_weights = self._normalized_weights(request)
        with open_database(self.store) as connection:
            apply_migrations(connection)
            watermark = self._factor_watermark(connection, as_of_date)
            factor_date = cast(date, watermark["trade_date"])
            tradeability_run = connection.execute(
                """
                select id
                from tradeability_calculation_run
                where status='succeeded'
                  and requested_start<=%s and requested_end>=%s
                order by completed_at desc nulls last, started_at desc
                limit 1
                """,
                (factor_date, factor_date),
            ).fetchone()
            if tradeability_run is None:
                raise ScreenerError("目标因子日没有成功的历史时点可交易性快照")

            listed_row = connection.execute(
                """
                select count(*)::integer as row_count
                from security_master
                where right(ts_code, 2) = any(%s)
                  and (list_date is null or list_date<=%s)
                  and (delist_date is null or delist_date>=%s)
                """,
                (request.filters.exchanges, factor_date, factor_date),
            ).fetchone()
            listed_count = int(listed_row["row_count"] or 0) if listed_row else 0
            rows = connection.execute(
                """
                select security.ts_code, security.name, security.industry,
                       right(security.ts_code, 2) as exchange,
                       bar.close, bar.pct_change, bar.amount,
                       metric.total_market_value, metric.pe_ttm, metric.pb,
                       metric.dividend_yield_ttm,
                       processed.preprocessing_version,
                       processed.signal_available_date,
                       processed.momentum_20_standardized,
                       processed.momentum_20_neutralized,
                       processed.reversal_5_standardized,
                       processed.reversal_5_neutralized,
                       processed.volatility_20_standardized,
                       processed.volatility_20_neutralized,
                       processed.liquidity_20_standardized,
                       processed.liquidity_20_neutralized,
                       processed.size_log_mv_standardized,
                       processed.size_log_mv_neutralized,
                       tradeability.listing_trade_day_number,
                       tradeability.listing_age_known,
                       tradeability.st_status_known,
                       tradeability.is_st,
                       tradeability.is_suspended,
                       tradeability.price_limit_known,
                       tradeability.eligible_for_research,
                       tradeability.restriction_reasons
                from daily_factor_processed processed
                join daily_factor_snapshot factor
                  on factor.ts_code=processed.ts_code
                 and factor.trade_date=processed.trade_date
                 and factor.quality_status='valid'
                join security_master security on security.ts_code=processed.ts_code
                join daily_bar bar
                  on bar.ts_code=processed.ts_code
                 and bar.trade_date=processed.trade_date
                 and bar.quality_status='valid'
                join daily_basic_metric metric
                  on metric.ts_code=processed.ts_code
                 and metric.trade_date=processed.trade_date
                 and metric.quality_status='valid'
                left join daily_tradeability_snapshot tradeability
                  on tradeability.calculation_run_id=%s
                 and tradeability.ts_code=processed.ts_code
                 and tradeability.trade_date=processed.trade_date
                where processed.trade_date=%s
                  and right(security.ts_code, 2) = any(%s)
                  and (security.list_date is null or security.list_date<=%s)
                  and (security.delist_date is null or security.delist_date>=%s)
                order by security.ts_code
                """,
                (
                    tradeability_run["id"],
                    factor_date,
                    request.filters.exchanges,
                    factor_date,
                    factor_date,
                ),
            ).fetchall()

            factor_ready = [row for row in rows if self._factor_values(row, request) is not None]
            tradeability_ready = [
                row for row in factor_ready if self._passes_mandatory_gates(row, request)
            ]
            base_filter_ready = [
                row for row in tradeability_ready if self._passes_filters(row, request)
            ]
            observation_signals: dict[str, list[str]] = {}
            if request.template_code == "growth_breakout":
                observation_signals = self._growth_observation_signals(
                    connection,
                    factor_date,
                    [str(row["ts_code"]) for row in base_filter_ready],
                )
                filter_ready = [
                    row
                    for row in base_filter_ready
                    if str(row["ts_code"]) in observation_signals
                ]
            elif request.template_code == "earnings_improvement":
                observation_signals = self._earnings_observation_signals(
                    connection,
                    factor_date,
                    [str(row["ts_code"]) for row in base_filter_ready],
                )
                filter_ready = [
                    row
                    for row in base_filter_ready
                    if str(row["ts_code"]) in observation_signals
                ]
            else:
                filter_ready = base_filter_ready
            scored = [self._score_row(row, request, normalized_weights) for row in filter_ready]
            for item in scored:
                item["observation_signals"] = observation_signals.get(
                    str(item["ts_code"]), []
                )
            ranking = self._apply_primary_ranking(connection, factor_date, scored)
            selected = scored[: request.result_limit]
            for rank, item in enumerate(selected, start=1):
                item["rank"] = rank
            self._attach_model_scores(
                connection,
                factor_date,
                selected,
                inference_run_id=ranking["inference_run_id"],
                primary_affects_ranking=ranking["mode"] == "lightgbm_primary",
            )
            self._attach_market_evidence(
                connection,
                factor_date,
                cast(date | None, watermark["signal_available_date"]),
                selected,
            )

            attribution = self._attribution(
                connection,
                request,
                normalized_weights,
                as_of_date,
            )
            profile = self._profile(selected)
            venn_factors, venn_segments = self._venn(
                filter_ready,
                request,
                normalized_weights,
            )
            run_id = uuid4()
            digest = self._result_digest(selected)
            funnel = self._funnel(
                listed_count,
                len(factor_ready),
                len(tradeability_ready),
                len(filter_ready),
                len(selected),
                request.template_code,
            )
            market_regime = self._market_regime(connection, factor_date)
            operational_stage = self._operational_stage(request.template_code)
            connection.execute(
                """
                insert into screener_evaluation_run(
                    id, status, snapshot_id, as_of_date, factor_trade_date,
                    signal_available_date, preprocessing_version, request,
                    listed_universe_count, factor_complete_count,
                    tradeability_pass_count, filter_pass_count, result_count,
                    result_digest, ranking_model, ranking_policy_version,
                    ranking_inference_run_id, primary_model_coverage,
                    ranking_fallback_reason
                ) values (
                    %s, 'succeeded', %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    run_id,
                    snapshot["snapshot_id"],
                    as_of_date,
                    factor_date,
                    watermark["signal_available_date"],
                    watermark["preprocessing_version"],
                    Jsonb(request.model_dump(mode="json")),
                    listed_count,
                    len(factor_ready),
                    len(tradeability_ready),
                    len(filter_ready),
                    len(selected),
                    digest,
                    ranking["ranking_model"],
                    RANKING_POLICY_VERSION,
                    ranking["inference_run_id"],
                    ranking["coverage_ratio"],
                    ranking["fallback_reason"],
                ),
            )
            if selected:
                with connection.cursor() as cursor:
                    cursor.executemany(
                        """
                        insert into screener_evaluation_result(
                            run_id, rank, ts_code, composite_score,
                            primary_model_score, auxiliary_factor_score,
                            factor_values, factor_contributions, evidence
                        ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        [
                            (
                                run_id,
                                item["rank"],
                                item["ts_code"],
                                item["composite_score"],
                                item["primary_model_score"],
                                item["auxiliary_factor_score"],
                                Jsonb(item["factor_values"]),
                                Jsonb(item["factor_contributions"]),
                                Jsonb(
                                    {
                                        "factor_trade_date": factor_date.isoformat(),
                                        "signal_available_date": (
                                            watermark["signal_available_date"].isoformat()
                                            if watermark["signal_available_date"]
                                            else None
                                        ),
                                        "restriction_reasons": item["restriction_reasons"],
                                        "observation_signals": item["observation_signals"],
                                        "template_code": request.template_code,
                                        "operational_stage": operational_stage,
                                        "market_regime": market_regime,
                                        "model_scores": item["challenger_scores"],
                                        "market_evidence": {
                                            "affects_ranking": False,
                                            "dragon_tiger_status": item["dragon_tiger_status"],
                                            "dragon_tiger_days_20": item["dragon_tiger_days_20"],
                                            "dragon_tiger_latest_date": (
                                                item["dragon_tiger_latest_date"].isoformat()
                                                if item["dragon_tiger_latest_date"]
                                                else None
                                            ),
                                            "broker_recommendation_status": item[
                                                "broker_recommendation_status"
                                            ],
                                            "broker_recommendation_month": (
                                                item["broker_recommendation_month"].isoformat()
                                                if item["broker_recommendation_month"]
                                                else None
                                            ),
                                            "broker_recommendation_count": item[
                                                "broker_recommendation_count"
                                            ],
                                            "broker_recommendation_brokers": item[
                                                "broker_recommendation_brokers"
                                            ],
                                            "shareholder_count_status": item[
                                                "shareholder_count_status"
                                            ],
                                            "shareholder_count_latest": item[
                                                "shareholder_count_latest"
                                            ],
                                            "shareholder_count_previous": item[
                                                "shareholder_count_previous"
                                            ],
                                            "shareholder_count_change_ratio": item[
                                                "shareholder_count_change_ratio"
                                            ].to_eng_string()
                                            if item["shareholder_count_change_ratio"] is not None
                                            else None,
                                            "shareholder_count_announcement_date": (
                                                item[
                                                    "shareholder_count_announcement_date"
                                                ].isoformat()
                                                if item["shareholder_count_announcement_date"]
                                                else None
                                            ),
                                            "shareholder_count_report_period": (
                                                item["shareholder_count_report_period"].isoformat()
                                                if item["shareholder_count_report_period"]
                                                else None
                                            ),
                                        },
                                        "ranking_model": ranking["ranking_model"],
                                        "ranking_policy_version": RANKING_POLICY_VERSION,
                                    }
                                ),
                            )
                            for item in selected
                        ],
                    )
            connection.commit()

        return {
            "run_id": run_id,
            "snapshot_id": snapshot["snapshot_id"],
            "as_of_date": as_of_date,
            "factor_trade_date": factor_date,
            "signal_available_date": watermark["signal_available_date"],
            "preprocessing_version": watermark["preprocessing_version"],
            "factor_version": watermark["source_factor_version"],
            "scoring_method": (
                (
                    "LightGBM全市场分位主排序；"
                    if ranking["mode"] == "lightgbm_primary"
                    else "LightGBM覆盖不足，显式降级为因子综合分排序；"
                )
                + "MAD去极值 → Z-Score标准化 → "
                + ("市值中性化暴露" if request.use_size_neutralized else "标准化暴露")
                + " → 归一化加权合成"
            ),
            "ranking_model": ranking["ranking_model"],
            "ranking_policy_version": RANKING_POLICY_VERSION,
            "ranking_mode": ranking["mode"],
            "primary_model_coverage": ranking["coverage_ratio"],
            "ranking_fallback_reason": ranking["fallback_reason"],
            "template_code": request.template_code,
            "operational_stage": operational_stage,
            "market_regime": market_regime,
            "live_observation_policy": {
                "profitability_required_for_manual_release": False,
                "minimum_wait_trade_days": 0,
                "monitoring_mode": "continuous_real_fill_observation",
                "stage_checkpoints_trade_days": [1, 3, 5, 10],
                "day_20_role": "research_comparison_only",
                "automatic_order_allowed": False,
            },
            "funnel": funnel,
            "items": selected,
            "venn_factors": venn_factors,
            "venn_segments": venn_segments,
            "profile": profile,
            "attribution": attribution,
            "result_boundary": RESULT_BOUNDARY,
        }

    def _record_failed_attempt(
        self,
        request: ScreenerEvaluationRequest,
        *,
        status: str,
        error_code: str,
        error_message: str,
    ) -> None:
        """Persist a sanitized failed/rejected receipt without masking the root error."""

        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    insert into screener_evaluation_attempt(
                        id, status, requested_as_of_date, template_code, request,
                        error_code, error_message, request_id
                    ) values (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        uuid4(),
                        status,
                        request.as_of_date,
                        request.template_code,
                        Jsonb(request.model_dump(mode="json")),
                        error_code,
                        error_message[:500],
                        request_id_context.get(),
                    ),
                )
                connection.commit()
        except Exception as audit_exc:
            logger.warning(
                "智能选股失败审计未写入 request_id=%s audit_error_type=%s",
                request_id_context.get(),
                type(audit_exc).__name__,
            )

    def financial_quality(self, run_id: Any) -> dict[str, Any]:
        """Return point-in-time financial evidence for one persisted screener run."""
        with open_database(self.store) as connection:
            apply_migrations(connection)
            run = connection.execute(
                """
                select id, as_of_date, factor_trade_date
                from screener_evaluation_run
                where id=%s and status='succeeded'
                """,
                (run_id,),
            ).fetchone()
            if run is None:
                raise ScreenerError("候选池运行不存在或尚未成功完成")
            rows = connection.execute(
                """
                select result.rank, result.ts_code, security.name, security.industry,
                       metric.pe_ttm, metric.pb, metric.dividend_yield_ttm,
                       report.report_period, report.announcement_date, report.known_at,
                       report.report_type, report.source, report.source_version,
                       report.quality_status, report.revenue, report.revenue_yoy,
                       report.net_profit_parent, report.net_profit_parent_yoy,
                       report.deducted_net_profit, report.deducted_net_profit_yoy,
                       report.roe, report.gross_margin, report.net_margin,
                       report.operating_cash_flow,
                       report.operating_cash_flow_to_net_profit,
                       report.debt_to_assets, report.current_ratio, report.eps
                from screener_evaluation_result result
                join security_master security on security.ts_code=result.ts_code
                left join daily_basic_metric metric
                  on metric.ts_code=result.ts_code
                 and metric.trade_date=%s
                 and metric.quality_status='valid'
                left join lateral (
                    select financial.*
                    from financial_report_metric financial
                    where financial.ts_code=result.ts_code
                      and financial.known_at<=%s
                      and financial.quality_status in ('valid', 'partial')
                    order by financial.report_period desc,
                             financial.known_at desc,
                             financial.updated_at desc
                    limit 1
                ) report on true
                where result.run_id=%s
                order by result.rank
                """,
                (run["factor_trade_date"], run["as_of_date"], run_id),
            ).fetchall()

        items = [self._financial_item(dict(row), run["as_of_date"]) for row in rows]
        return {
            "run_id": run["id"],
            "as_of_date": run["as_of_date"],
            "factor_trade_date": run["factor_trade_date"],
            "total_count": len(items),
            "accounting_coverage_count": sum(
                item["data_status"] != "unavailable" for item in items
            ),
            "valuation_coverage_count": sum(
                item["pe_ttm"] is not None
                or item["pb"] is not None
                or item["dividend_yield_ttm"] is not None
                for item in items
            ),
            "items": items,
            "evidence_boundary": FINANCIAL_EVIDENCE_BOUNDARY,
        }

    @classmethod
    def _financial_item(cls, row: dict[str, Any], as_of_date: date) -> dict[str, Any]:
        report_period = cast(date | None, row.get("report_period"))
        status = cls._financial_status(row, as_of_date)
        return {
            "rank": int(row["rank"]),
            "ts_code": row["ts_code"],
            "name": row["name"],
            "industry": row["industry"],
            "report_period": report_period,
            "announcement_date": row.get("announcement_date"),
            "known_at": row.get("known_at"),
            "source": row.get("source"),
            "source_version": row.get("source_version"),
            "report_type": row.get("report_type"),
            "data_status": status,
            "revenue": row.get("revenue"),
            "revenue_yoy": row.get("revenue_yoy"),
            "net_profit_parent": row.get("net_profit_parent"),
            "net_profit_parent_yoy": row.get("net_profit_parent_yoy"),
            "deducted_net_profit": row.get("deducted_net_profit"),
            "deducted_net_profit_yoy": row.get("deducted_net_profit_yoy"),
            "roe": row.get("roe"),
            "gross_margin": row.get("gross_margin"),
            "net_margin": row.get("net_margin"),
            "operating_cash_flow": row.get("operating_cash_flow"),
            "operating_cash_flow_to_net_profit": row.get("operating_cash_flow_to_net_profit"),
            "debt_to_assets": row.get("debt_to_assets"),
            "current_ratio": row.get("current_ratio"),
            "eps": row.get("eps"),
            "pe_ttm": row.get("pe_ttm"),
            "pb": row.get("pb"),
            "dividend_yield_ttm": row.get("dividend_yield_ttm"),
            "risk_flags": cls._financial_risk_flags(row, status),
        }

    @staticmethod
    def _financial_status(row: dict[str, Any], as_of_date: date) -> str:
        report_period = row.get("report_period")
        if report_period is None:
            return "unavailable"
        if (as_of_date - report_period).days > 200:
            return "stale"
        required = (
            row.get("revenue"),
            row.get("net_profit_parent"),
            row.get("operating_cash_flow"),
        )
        if row.get("quality_status") == "partial" or any(value is None for value in required):
            return "partial"
        return "verified"

    @staticmethod
    def _financial_risk_flags(row: dict[str, Any], status: str) -> list[str]:
        if status == "unavailable":
            return ["财务报表尚未接入，不能执行基本面核验"]
        flags: list[str] = []
        net_profit = row.get("net_profit_parent")
        operating_cash_flow = row.get("operating_cash_flow")
        if (
            net_profit is not None
            and operating_cash_flow is not None
            and net_profit > 0
            and operating_cash_flow < 0
        ):
            flags.append("归母净利润为正但经营现金流为负")
        revenue_yoy = row.get("revenue_yoy")
        net_profit_yoy = row.get("net_profit_parent_yoy")
        if (
            revenue_yoy is not None
            and net_profit_yoy is not None
            and revenue_yoy > 0
            and net_profit_yoy < 0
        ):
            flags.append("营收增长但归母净利润下降")
        industry = str(row.get("industry") or "")
        financial_industry = any(
            keyword in industry for keyword in ("银行", "证券", "保险", "多元金融")
        )
        debt_to_assets = row.get("debt_to_assets")
        if not financial_industry and debt_to_assets is not None and debt_to_assets > Decimal("80"):
            flags.append("非金融企业资产负债率高于80%")
        if status == "stale":
            flags.append("最新可用财报距研究截止日超过200天")
        if status == "partial":
            flags.append("核心财报字段不完整")
        return flags

    @staticmethod
    def _factor_watermark(connection: Any, as_of_date: date) -> dict[str, Any]:
        row = connection.execute(
            """
            select trade_date, max(signal_available_date) as signal_available_date,
                   max(preprocessing_version) as preprocessing_version,
                   max(source_factor_version) as source_factor_version
            from daily_factor_processed
            where trade_date=(
                select max(trade_date)
                from daily_factor_processed
                where trade_date<=%s
            )
            group by trade_date
            """,
            (as_of_date,),
        ).fetchone()
        if row is None:
            raise ScreenerError("截止日之前没有已处理因子横截面")
        return dict(row)

    @staticmethod
    def _normalized_weights(request: ScreenerEvaluationRequest) -> dict[str, float]:
        total = float(sum((item.weight for item in request.factors), Decimal("0")))
        return {item.factor_code: float(item.weight) / total for item in request.factors}

    @staticmethod
    def _factor_values(
        row: dict[str, Any], request: ScreenerEvaluationRequest
    ) -> dict[str, float] | None:
        variant_index = 1 if request.use_size_neutralized else 0
        result: dict[str, float] = {}
        for config in request.factors:
            column = FACTOR_COLUMNS[config.factor_code][variant_index]
            value = row[column]
            if value is None:
                return None
            result[config.factor_code] = float(value)
        return result

    @staticmethod
    def _passes_mandatory_gates(row: dict[str, Any], request: ScreenerEvaluationRequest) -> bool:
        return bool(
            row["listing_age_known"]
            and row["listing_trade_day_number"] is not None
            and int(row["listing_trade_day_number"]) >= request.filters.minimum_listing_trade_days
            and row["st_status_known"]
            and row["is_st"] is False
            and row["is_suspended"] is False
            and row["price_limit_known"]
            and row["eligible_for_research"]
        )

    @staticmethod
    def _passes_filters(row: dict[str, Any], request: ScreenerEvaluationRequest) -> bool:
        filters = request.filters
        market_value = row["total_market_value"]
        if filters.minimum_market_value_yi is not None and (
            market_value is None
            or market_value < filters.minimum_market_value_yi * Decimal("100000000")
        ):
            return False
        if filters.maximum_market_value_yi is not None and (
            market_value is None
            or market_value > filters.maximum_market_value_yi * Decimal("100000000")
        ):
            return False
        if filters.maximum_pe_ttm is not None and (
            row["pe_ttm"] is None or row["pe_ttm"] <= 0 or row["pe_ttm"] > filters.maximum_pe_ttm
        ):
            return False
        if filters.minimum_dividend_yield_ttm is not None and (
            row["dividend_yield_ttm"] is None
            or row["dividend_yield_ttm"] < filters.minimum_dividend_yield_ttm
        ):
            return False
        return not (
            filters.minimum_amount_yi is not None
            and row["amount"] < filters.minimum_amount_yi * Decimal("100000000")
        )

    @staticmethod
    def _operational_stage(template_code: str | None) -> str:
        if template_code in {
            "growth_breakout",
            "small_low_vol",
            "low_vol_dividend_watch",
            "trend_momentum",
            "earnings_improvement",
        }:
            return "live_observation"
        return "manual_ready"

    @staticmethod
    def _earnings_observation_signals(
        connection: Any,
        factor_date: date,
        ts_codes: list[str],
    ) -> dict[str, list[str]]:
        """Narrow the pool with current PIT evidence; never alter model scores."""
        readiness = connection.execute(
            """
            select run.id, run.signal_available_date,
                   count(*) filter (
                       where summary.readiness_status='ready'
                   )::integer as ready_factor_count
            from fundamental_factor_current_run run
            join fundamental_factor_current_summary summary
              on summary.run_id=run.id
            where run.status='succeeded' and run.as_of_date=%s
            group by run.id, run.signal_available_date, run.completed_at
            order by run.completed_at desc nulls last
            limit 1
            """,
            (factor_date,),
        ).fetchone()
        if readiness is None or int(readiness["ready_factor_count"] or 0) < 2:
            raise ScreenerError("盈利改善当前截面尚未通过PIT、覆盖率与血缘核验")
        if not ts_codes:
            return {}
        rows = connection.execute(
            """
            select composite.ts_code, composite.universe_rank,
                   composite.standardized_value as composite_score,
                   profit.standardized_value as profit_score,
                   composite.report_period, composite.report_known_at,
                   composite.signal_available_date
            from fundamental_factor_current_snapshot composite
            left join fundamental_factor_current_snapshot profit
              on profit.run_id=composite.run_id
             and profit.ts_code=composite.ts_code
             and profit.factor_code='profit_growth_acceleration_pit'
            where composite.run_id=%s
              and composite.factor_code='earnings_improvement_composite_pit'
              and composite.observation_selected=true
              and composite.ts_code=any(%s)
            order by composite.universe_rank, composite.ts_code
            """,
            (readiness["id"], ts_codes),
        ).fetchall()
        signals: dict[str, list[str]] = {}
        for row in rows:
            evidence = [
                f"盈利改善复合候选第{int(row['universe_rank'])}名",
                f"复合标准分{float(row['composite_score']):+.3f}",
                f"财报期{row['report_period'].isoformat()}·公告可用{row['report_known_at'].isoformat()}",
            ]
            if row["profit_score"] is not None:
                evidence.append(f"利润加速度标准分{float(row['profit_score']):+.3f}")
            signals[str(row["ts_code"])] = evidence
        return signals

    @staticmethod
    def _growth_observation_signals(
        connection: Any,
        factor_date: date,
        ts_codes: list[str],
    ) -> dict[str, list[str]]:
        """Evaluate frozen, point-in-time growth patterns without future labels."""
        if not ts_codes:
            return {}
        rows = connection.execute(
            """
            with base as materialized (
                select snapshot.ts_code, snapshot.trade_date,
                       snapshot.hfq_close::double precision as hfq_close,
                       snapshot.return_1d::double precision as return_1d,
                       metric.volume_ratio::double precision as relative_volume
                from daily_factor_snapshot snapshot
                join daily_basic_metric metric
                  on metric.ts_code=snapshot.ts_code
                 and metric.trade_date=snapshot.trade_date
                where snapshot.trade_date between %s and %s
                  and snapshot.ts_code=any(%s)
                  and snapshot.signal_available_date is not null
                  and snapshot.quality_status='valid'
                  and snapshot.observed_tradeable=true
                  and metric.quality_status='valid'
                  and metric.volume_ratio>0
            ), rolling as materialized (
                select base.*,
                       count(*) over window_60 as observations_60,
                       avg(hfq_close) over window_20 as ma20,
                       avg(hfq_close) over window_60 as ma60,
                       max(hfq_close) over previous_20 as prior_high_20,
                       lag(hfq_close, 1) over history as previous_close,
                       lag(hfq_close, 5) over history as close_5_days_ago,
                       lag(relative_volume, 1) over history as previous_relative_volume
                from base
                window
                    history as (partition by ts_code order by trade_date),
                    window_20 as (
                        partition by ts_code order by trade_date
                        rows between 19 preceding and current row
                    ),
                    window_60 as (
                        partition by ts_code order by trade_date
                        rows between 59 preceding and current row
                    ),
                    previous_20 as (
                        partition by ts_code order by trade_date
                        rows between 20 preceding and 1 preceding
                    )
            ), features as materialized (
                select rolling.*,
                       lag(ma20, 1) over (
                           partition by ts_code order by trade_date
                       ) as previous_ma20,
                       hfq_close/nullif(prior_high_20, 0)-1 as breakout_strength
                from rolling
            ), signals as (
                select ts_code, 'volume_confirmed_breakout'::text as signal_code
                from features
                where trade_date=%s and observations_60=60
                  and hfq_close>prior_high_20
                  and relative_volume>=1.5
                  and ma20>ma60
                  and breakout_strength<=0.10
                union all
                select ts_code, 'pullback_reacceleration'::text as signal_code
                from features
                where trade_date=%s and observations_60=60
                  and hfq_close>ma20 and ma20>ma60
                  and previous_close<=previous_ma20
                  and previous_close<close_5_days_ago
                  and previous_relative_volume<=0.8
                  and relative_volume>=1.2
                  and return_1d>0
            )
            select ts_code, array_agg(signal_code order by signal_code) as signal_codes
            from signals
            group by ts_code
            """,
            (
                factor_date - timedelta(days=240),
                factor_date,
                ts_codes,
                factor_date,
                factor_date,
            ),
        ).fetchall()
        return {
            str(row["ts_code"]): [str(code) for code in row["signal_codes"]]
            for row in rows
        }

    @staticmethod
    def _market_regime(connection: Any, factor_date: date) -> dict[str, Any]:
        row = connection.execute(
            """
            select count(*)::integer as sample_count,
                   avg(case when return_1d>0 then 1.0 else 0.0 end)
                       as advancing_share,
                   percentile_cont(0.5) within group (order by momentum_20)
                       as median_momentum_20
            from daily_factor_snapshot
            where trade_date=%s
              and quality_status='valid'
              and observed_tradeable=true
              and return_1d is not null
              and momentum_20 is not null
            """,
            (factor_date,),
        ).fetchone() or {}
        sample_count = int(row.get("sample_count") or 0)
        breadth = (
            Decimal(str(row["advancing_share"]))
            if row.get("advancing_share") is not None
            else None
        )
        momentum = (
            Decimal(str(row["median_momentum_20"]))
            if row.get("median_momentum_20") is not None
            else None
        )
        if sample_count == 0 or breadth is None or momentum is None:
            return {
                "status": "unavailable",
                "trade_date": factor_date.isoformat(),
                "affects_ranking": False,
            }
        if breadth >= Decimal("0.5") and momentum > 0:
            code, label = "broad_risk_on", "广谱顺风"
        elif breadth < Decimal("0.5") and momentum > 0:
            code, label = "trend_pullback", "趋势内回撤"
        elif breadth >= Decimal("0.5") and momentum <= 0:
            code, label = "breadth_rebound", "弱势反弹"
        else:
            code, label = "risk_off", "风险收缩"
        return {
            "status": "ready",
            "trade_date": factor_date.isoformat(),
            "regime_code": code,
            "regime_label": label,
            "sample_count": sample_count,
            "advancing_share": breadth.to_eng_string(),
            "median_momentum_20": momentum.to_eng_string(),
            "affects_ranking": False,
            "boundary": "市场状态只作实战观察标签，不作为收益保证或自动交易门禁。",
        }

    def _score_row(
        self,
        row: dict[str, Any],
        request: ScreenerEvaluationRequest,
        weights: dict[str, float],
    ) -> dict[str, Any]:
        values = self._factor_values(row, request)
        if values is None:
            raise ScreenerError("评分阶段出现因子缺失")
        orientations: dict[str, float] = {
            item.factor_code: 1.0 if item.orientation == "high" else -1.0
            for item in request.factors
        }
        contributions = {code: values[code] * weights[code] * orientations[code] for code in values}
        auxiliary_factor_score = sum(contributions.values())
        return {
            "rank": 0,
            "ts_code": row["ts_code"],
            "name": row["name"],
            "industry": row["industry"],
            "exchange": row["exchange"],
            "close": row["close"],
            "pct_change": row["pct_change"],
            "amount_yi": row["amount"] / Decimal("100000000"),
            "total_market_value_yi": (
                row["total_market_value"] / Decimal("100000000")
                if row["total_market_value"] is not None
                else None
            ),
            "pe_ttm": row["pe_ttm"],
            "pb": row["pb"],
            "dividend_yield_ttm": row["dividend_yield_ttm"],
            "listing_trade_day_number": int(row["listing_trade_day_number"]),
            "composite_score": auxiliary_factor_score,
            "primary_model_score": None,
            "auxiliary_factor_score": auxiliary_factor_score,
            "factor_values": values,
            "factor_contributions": contributions,
            "challenger_scores": {},
            "restriction_reasons": list(row["restriction_reasons"] or []),
        }

    @staticmethod
    def _apply_primary_ranking(
        connection: Any,
        factor_date: date,
        items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if not items:
            return {
                "mode": "explicit_factor_fallback",
                "ranking_model": "linear_factor_fallback",
                "inference_run_id": None,
                "coverage_ratio": Decimal("0"),
                "fallback_reason": "过滤后候选全集为空",
            }
        inference = connection.execute(
            """
            select inference.id, release.model_run_id,
                   release.algorithm_code, release.artifact_checksum
            from production_release_pointer release
            join research_asset asset
              on asset.id=release.target_asset_id
             and asset.lifecycle_status='released'
             and asset.production_impact=true
            join model_research_artifact artifact
              on artifact.run_id=release.model_run_id
             and artifact.algorithm_code=release.algorithm_code
             and artifact.artifact_checksum=release.artifact_checksum
             and artifact.lifecycle_status='released'
            join model_research_inference_run inference
              on inference.status='succeeded'
             and inference.model_run_id=release.model_run_id
             and inference.factor_trade_date=%s
            where release.release_slot='primary_selection_model'
              and asset.asset_key='model-track:' || %s
              and release.automatic_promotion=false
              and release.automatic_execution_allowed=false
              and release.algorithm_code=%s
            order by inference.completed_at desc nulls last,
                     inference.requested_at desc
            limit 1
            """,
            (factor_date, PRIMARY_RANKING_MODEL, PRIMARY_RANKING_MODEL),
        ).fetchone()
        if inference is None:
            items.sort(key=lambda item: (-item["composite_score"], item["ts_code"]))
            return {
                "mode": "explicit_factor_fallback",
                "ranking_model": "linear_factor_fallback",
                "inference_run_id": None,
                "coverage_ratio": Decimal("0"),
                "fallback_reason": "未配置制品级发布或目标因子日没有对应的LightGBM推理批次",
            }
        rows = connection.execute(
            """
            select ts_code, universe_percentile
            from daily_challenger_model_score
            where inference_run_id=%s
              and model_run_id=%s
              and algorithm_code=%s
              and artifact_checksum=%s
              and ts_code=any(%s)
            """,
            (
                inference["id"],
                inference["model_run_id"],
                inference["algorithm_code"],
                inference["artifact_checksum"],
                [item["ts_code"] for item in items],
            ),
        ).fetchall()
        scores = {str(row["ts_code"]): float(row["universe_percentile"]) for row in rows}
        coverage = Decimal(len(scores)) / Decimal(len(items))
        if len(scores) != len(items):
            items.sort(key=lambda item: (-item["composite_score"], item["ts_code"]))
            return {
                "mode": "explicit_factor_fallback",
                "ranking_model": "linear_factor_fallback",
                "inference_run_id": inference["id"],
                "coverage_ratio": coverage,
                "fallback_reason": "LightGBM未完整覆盖过滤后候选全集，禁止部分覆盖混排",
            }
        for item in items:
            item["primary_model_score"] = scores[item["ts_code"]]
        items.sort(
            key=lambda item: (
                -item["primary_model_score"],
                -item["composite_score"],
                item["ts_code"],
            )
        )
        return {
            "mode": "lightgbm_primary",
            "ranking_model": PRIMARY_RANKING_MODEL,
            "inference_run_id": inference["id"],
            "coverage_ratio": Decimal("1"),
            "fallback_reason": None,
        }

    @staticmethod
    def _attach_model_scores(
        connection: Any,
        factor_date: date,
        items: list[dict[str, Any]],
        *,
        inference_run_id: Any,
        primary_affects_ranking: bool,
    ) -> None:
        if not items:
            return
        inference = connection.execute(
            """
            select id, model_run_id, factor_trade_date, signal_available_date
            from model_research_inference_run
            where status='succeeded' and factor_trade_date=%s
            order by completed_at desc nulls last, requested_at desc
            limit 1
            """,
            (factor_date,),
        ).fetchone()
        if inference_run_id is not None:
            inference = connection.execute(
                """
                select id, model_run_id, factor_trade_date, signal_available_date
                from model_research_inference_run
                where id=%s and status='succeeded'
                """,
                (inference_run_id,),
            ).fetchone()
        if inference is None:
            return
        rows = connection.execute(
            """
            select ts_code, algorithm_code, model_version, universe_rank,
                   universe_percentile, universe_count, artifact_checksum
            from daily_challenger_model_score
            where inference_run_id=%s and ts_code=any(%s)
            order by ts_code, algorithm_code
            """,
            (inference["id"], [item["ts_code"] for item in items]),
        ).fetchall()
        by_security: dict[str, dict[str, Any]] = {}
        for row in rows:
            by_security.setdefault(str(row["ts_code"]), {})[str(row["algorithm_code"])] = {
                "model_version": row["model_version"],
                "universe_rank": int(row["universe_rank"]),
                "universe_percentile": float(row["universe_percentile"]),
                "universe_count": int(row["universe_count"]),
                "artifact_checksum": row["artifact_checksum"],
            }
        for item in items:
            algorithms = by_security.get(str(item["ts_code"]), {})
            if not algorithms:
                continue
            percentiles = [float(value["universe_percentile"]) for value in algorithms.values()]
            if len(percentiles) < 2:
                consensus = "single_model"
            elif all(value >= 80 for value in percentiles):
                consensus = "both_high"
            elif all(value <= 20 for value in percentiles):
                consensus = "both_low"
            elif max(percentiles) - min(percentiles) >= 40:
                consensus = "divergent"
            else:
                consensus = "neutral"
            item["challenger_scores"] = {
                "inference_run_id": str(inference["id"]),
                "model_run_id": str(inference["model_run_id"]),
                "factor_trade_date": inference["factor_trade_date"].isoformat(),
                "signal_available_date": inference["signal_available_date"].isoformat(),
                "consensus": consensus,
                "multi_horizon": ScreenerService._multi_horizon_evidence(algorithms),
                "algorithms": algorithms,
                "research_only": True,
                "primary_model": PRIMARY_RANKING_MODEL,
                "auxiliary_models": list(AUXILIARY_MODELS),
                "affects_ranking": primary_affects_ranking,
            }

    @staticmethod
    def _multi_horizon_evidence(algorithms: dict[str, dict[str, Any]]) -> dict[str, Any]:
        codes = {
            "5d": "lightgbm_lambdarank_5d",
            "20d": "lightgbm_lambdarank",
            "60d": "lightgbm_lambdarank_60d",
        }
        percentiles = {
            horizon: float(algorithms[code]["universe_percentile"])
            for horizon, code in codes.items()
            if code in algorithms
        }
        missing = [horizon for horizon in codes if horizon not in percentiles]
        if missing:
            return {
                "code": "incomplete",
                "label": "周期证据不完整",
                "explanation": f"缺少{'/'.join(missing)}冻结模型分位，保持20日主排序。",
                "percentiles": percentiles,
                "missing_horizons": missing,
                "affects_ranking": False,
            }
        short = percentiles["5d"]
        medium = percentiles["20d"]
        long = percentiles["60d"]
        if min(short, medium, long) >= 80:
            code, label = "multi_horizon_consistent", "多周期一致偏强"
            explanation = "5日、20日、60日冻结模型均位于全市场前20%，方向一致。"
        elif medium >= 80 and long >= 80 and short < 60:
            code, label = "medium_long_strong_wait_short", "中长偏强·短期等待"
            explanation = "20日与60日证据偏强，5日尚未同步，避免把等待确认写成买点。"
        elif short >= 80 and (medium < 60 or long < 60):
            code, label = "short_term_spike", "短线异动·中长未确认"
            explanation = "5日分位突出，但20日或60日未确认，按短线异动观察。"
        elif max(percentiles.values()) - min(percentiles.values()) >= 35:
            code, label = "horizon_divergence", "周期明显分歧"
            explanation = "三周期分位差超过35个百分点，暂不合并为单一方向。"
        elif max(short, medium, long) <= 20:
            code, label = "multi_horizon_weak", "多周期一致偏弱"
            explanation = "5日、20日、60日冻结模型均位于全市场后20%。"
        else:
            code, label = "neutral", "多周期中性"
            explanation = "三周期尚未形成显著同向或冲突，仅保留结构化证据。"
        return {
            "code": code,
            "label": label,
            "explanation": explanation,
            "percentiles": percentiles,
            "missing_horizons": [],
            "affects_ranking": False,
        }

    @staticmethod
    def _attach_market_evidence(
        connection: Any,
        factor_date: date,
        signal_available_date: date | None,
        items: list[dict[str, Any]],
    ) -> None:
        """Attach point-in-time event evidence without changing order or membership."""
        if not items:
            return
        available_on = signal_available_date or factor_date
        recommendation_month = available_on.replace(day=1)
        rows = connection.execute(
            """
            with window_dates as (
                select cal_date
                from trade_calendar
                where exchange='SSE'
                  and is_open=true
                  and cal_date<=%s
                order by cal_date desc
                limit 20
            ),
            window_state as (
                select count(*)::integer as expected_days
                from window_dates
            ),
            dragon_coverage as (
                select count(distinct event.trade_date)::integer as covered_days
                from security_dragon_tiger_daily event
                where event.quality_status='valid'
                  and event.trade_date=any(select cal_date from window_dates)
                  and event.observed_at::date<=%s
            ),
            dragon_hits as (
                select event.ts_code,
                       count(distinct event.trade_date)::integer as listed_days,
                       max(event.trade_date) as latest_date
                from security_dragon_tiger_daily event
                where event.quality_status='valid'
                  and event.trade_date=any(select cal_date from window_dates)
                  and event.observed_at::date<=%s
                  and event.ts_code=any(%s)
                group by event.ts_code
            ),
            broker_state as (
                select (count(*)>0) as covered
                from broker_monthly_recommendation recommendation
                where recommendation.quality_status='valid'
                  and recommendation.recommendation_month=%s
                  and recommendation.first_observed_on<=%s
            ),
            broker_hits as (
                select recommendation.ts_code,
                       count(distinct recommendation.broker)::integer as broker_count,
                       array_agg(distinct recommendation.broker order by recommendation.broker)
                           as brokers
                from broker_monthly_recommendation recommendation
                where recommendation.quality_status='valid'
                  and recommendation.recommendation_month=%s
                  and recommendation.first_observed_on<=%s
                  and recommendation.ts_code=any(%s)
                group by recommendation.ts_code
            ),
            shareholder_ranked as (
                select number.ts_code,
                       number.announcement_date,
                       number.report_period,
                       number.holder_count,
                       row_number() over (
                           partition by number.ts_code
                           order by number.announcement_date desc,
                                    number.report_period desc
                       ) as sequence
                from security_shareholder_number number
                where number.quality_status='valid'
                  and number.announcement_date<=%s
                  and number.ts_code=any(%s)
            ),
            shareholder_evidence as (
                select latest.ts_code,
                       latest.announcement_date,
                       latest.report_period,
                       latest.holder_count as latest_count,
                       previous.holder_count as previous_count,
                       case
                           when previous.holder_count>0 then
                               latest.holder_count::numeric
                               / previous.holder_count::numeric - 1
                           else null
                       end as change_ratio
                from shareholder_ranked latest
                left join shareholder_ranked previous
                  on previous.ts_code=latest.ts_code
                 and previous.sequence=2
                where latest.sequence=1
            )
            select candidate.ts_code,
                   case
                       when coalesce(dragon.listed_days, 0)>0 then 'listed'
                       when window_summary.expected_days=20
                        and coverage.covered_days=window_summary.expected_days then 'not_listed'
                       else 'uncovered'
                   end as dragon_tiger_status,
                   case
                       when coalesce(dragon.listed_days, 0)>0 then dragon.listed_days
                       when window_summary.expected_days=20
                        and coverage.covered_days=window_summary.expected_days then 0
                       else null
                   end as dragon_tiger_days_20,
                   dragon.latest_date as dragon_tiger_latest_date,
                   case
                       when coalesce(broker.broker_count, 0)>0 then 'recommended'
                       when broker_coverage.covered then 'not_recommended'
                       else 'uncovered'
                   end as broker_recommendation_status,
                   %s::date as broker_recommendation_month,
                   case
                       when coalesce(broker.broker_count, 0)>0 then broker.broker_count
                       when broker_coverage.covered then 0
                       else null
                   end as broker_recommendation_count,
                   coalesce(broker.brokers, array[]::text[]) as brokers,
                   case
                       when shareholder.latest_count is null then 'uncovered'
                       when shareholder.previous_count is null then 'insufficient'
                       else 'available'
                   end as shareholder_count_status,
                   shareholder.latest_count as shareholder_count_latest,
                   shareholder.previous_count as shareholder_count_previous,
                   shareholder.change_ratio as shareholder_count_change_ratio,
                   shareholder.announcement_date
                       as shareholder_count_announcement_date,
                   shareholder.report_period as shareholder_count_report_period
            from unnest(%s::text[]) as candidate(ts_code)
            cross join window_state window_summary
            cross join dragon_coverage coverage
            cross join broker_state broker_coverage
            left join dragon_hits dragon on dragon.ts_code=candidate.ts_code
            left join broker_hits broker on broker.ts_code=candidate.ts_code
            left join shareholder_evidence shareholder
              on shareholder.ts_code=candidate.ts_code
            """,
            (
                factor_date,
                available_on,
                available_on,
                [item["ts_code"] for item in items],
                recommendation_month,
                available_on,
                recommendation_month,
                available_on,
                [item["ts_code"] for item in items],
                available_on,
                [item["ts_code"] for item in items],
                recommendation_month,
                [item["ts_code"] for item in items],
            ),
        ).fetchall()
        by_security = {str(row["ts_code"]): row for row in rows}
        for item in items:
            evidence = by_security.get(str(item["ts_code"]))
            if evidence is None:
                item.update(
                    {
                        "dragon_tiger_status": "uncovered",
                        "dragon_tiger_days_20": None,
                        "dragon_tiger_latest_date": None,
                        "broker_recommendation_status": "uncovered",
                        "broker_recommendation_month": recommendation_month,
                        "broker_recommendation_count": None,
                        "broker_recommendation_brokers": [],
                        "shareholder_count_status": "uncovered",
                        "shareholder_count_latest": None,
                        "shareholder_count_previous": None,
                        "shareholder_count_change_ratio": None,
                        "shareholder_count_announcement_date": None,
                        "shareholder_count_report_period": None,
                    }
                )
                continue
            item.update(
                {
                    "dragon_tiger_status": evidence["dragon_tiger_status"],
                    "dragon_tiger_days_20": evidence["dragon_tiger_days_20"],
                    "dragon_tiger_latest_date": evidence["dragon_tiger_latest_date"],
                    "broker_recommendation_status": evidence["broker_recommendation_status"],
                    "broker_recommendation_month": evidence["broker_recommendation_month"],
                    "broker_recommendation_count": evidence["broker_recommendation_count"],
                    "broker_recommendation_brokers": list(evidence["brokers"] or []),
                    "shareholder_count_status": evidence["shareholder_count_status"],
                    "shareholder_count_latest": evidence["shareholder_count_latest"],
                    "shareholder_count_previous": evidence["shareholder_count_previous"],
                    "shareholder_count_change_ratio": evidence["shareholder_count_change_ratio"],
                    "shareholder_count_announcement_date": evidence[
                        "shareholder_count_announcement_date"
                    ],
                    "shareholder_count_report_period": evidence["shareholder_count_report_period"],
                }
            )

    @staticmethod
    def _funnel(
        listed: int,
        factor_ready: int,
        gate_ready: int,
        filter_ready: int,
        selected: int,
        template_code: str | None = None,
    ) -> list[dict[str, Any]]:
        values = [listed, factor_ready, gate_ready, filter_ready, selected]
        filter_label = (
            {
                "growth_breakout": "冻结量价形态与用户过滤",
                "earnings_improvement": "盈利改善Top50与用户过滤",
            }.get(template_code, "风格与估值过滤")
            if template_code is not None
            else "风格与估值过滤"
        )
        labels = [
            ("listed", "历史时点上市范围"),
            ("factor", "因子数据完整"),
            ("tradeability", "研究门禁通过"),
            ("filters", filter_label),
            ("selected", "最终候选"),
        ]
        return [
            {
                "stage": stage,
                "label": label,
                "count": count,
                "removed_count": 0 if index == 0 else max(0, values[index - 1] - count),
            }
            for index, ((stage, label), count) in enumerate(zip(labels, values, strict=True))
        ]

    @staticmethod
    def _profile(items: list[dict[str, Any]]) -> dict[str, Any]:
        industries = Counter(str(item["industry"] or "未分类") for item in items)
        market_values = [
            item["total_market_value_yi"]
            for item in items
            if item["total_market_value_yi"] is not None
        ]
        pe_values = [item["pe_ttm"] for item in items if item["pe_ttm"] is not None]
        pct_values = [item["pct_change"] for item in items if item["pct_change"] is not None]
        factor_codes = list(items[0]["factor_values"]) if items else []
        averages = (
            {
                code: sum(float(item["factor_values"][code]) for item in items) / len(items)
                for code in factor_codes
            }
            if items
            else {}
        )
        top_industry, top_count = industries.most_common(1)[0] if industries else (None, 0)
        styles: list[str] = []
        if averages.get("size_log_mv", 0) <= -0.3:
            styles.append("小盘偏好")
        elif averages.get("size_log_mv", 0) >= 0.3:
            styles.append("大盘偏好")
        if averages.get("volatility_20", 0) <= -0.3:
            styles.append("低波特征")
        elif averages.get("volatility_20", 0) >= 0.3:
            styles.append("高波特征")
        if averages.get("momentum_20", 0) >= 0.3:
            styles.append("动量偏强")
        if averages.get("reversal_5", 0) >= 0.3:
            styles.append("短期反转")
        if items and top_count / len(items) >= 0.25:
            styles.append("行业集中")
        elif items:
            styles.append("行业分散")
        return {
            "selected_count": len(items),
            "industry_count": len(industries),
            "top_industry": top_industry,
            "top_industry_share": top_count / len(items) if items else None,
            "median_market_value_yi": median(market_values) if market_values else None,
            "median_pe_ttm": median(pe_values) if pe_values else None,
            "average_pct_change": (
                sum(pct_values, Decimal("0")) / len(pct_values) if pct_values else None
            ),
            "average_factor_exposures": averages,
            "style_labels": styles,
        }

    def _venn(
        self,
        rows: list[dict[str, Any]],
        request: ScreenerEvaluationRequest,
        weights: dict[str, float],
    ) -> tuple[list[str], list[dict[str, Any]]]:
        top_codes = sorted(weights, key=lambda code: (-weights[code], code))[:3]
        orientations: dict[str, float] = {
            item.factor_code: 1.0 if item.orientation == "high" else -1.0
            for item in request.factors
        }
        memberships: Counter[str] = Counter()
        for row in rows:
            values = self._factor_values(row, request)
            if values is None:
                continue
            passed = [code for code in top_codes if values[code] * orientations[code] >= 0]
            memberships["&".join(passed) if passed else "none"] += 1
        return top_codes, [
            {"membership": key, "count": value} for key, value in sorted(memberships.items())
        ]

    def _attribution(
        self,
        connection: Any,
        request: ScreenerEvaluationRequest,
        weights: dict[str, float],
        as_of_date: date,
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            select factor_code, count(*)::integer as observation_count,
                   avg(rank_ic) as mean_rank_ic,
                   avg(long_short_return) as mean_long_short_return
            from factor_daily_evaluation
            where factor_code = any(%s)
              and horizon_days=20
              and evaluation_available_date<=%s
              and trade_date>=%s
            group by factor_code
            """,
            (
                [item.factor_code for item in request.factors],
                as_of_date,
                as_of_date - timedelta(days=365),
            ),
        ).fetchall()
        by_code = {str(row["factor_code"]): row for row in rows}
        result: list[dict[str, Any]] = []
        for config in request.factors:
            row = by_code.get(config.factor_code)
            mean_rank_ic = (
                float(row["mean_rank_ic"]) if row and row["mean_rank_ic"] is not None else None
            )
            orientation = 1.0 if config.orientation == "high" else -1.0
            result.append(
                {
                    "factor_code": config.factor_code,
                    "factor_name": FACTOR_NAMES[config.factor_code],
                    "observation_count": int(row["observation_count"]) if row else 0,
                    "mean_rank_ic": mean_rank_ic,
                    "mean_long_short_return": (
                        float(row["mean_long_short_return"])
                        if row and row["mean_long_short_return"] is not None
                        else None
                    ),
                    "weighted_rank_ic_proxy": (
                        mean_rank_ic * weights[config.factor_code] * orientation
                        if mean_rank_ic is not None
                        else None
                    ),
                }
            )
        return result

    @staticmethod
    def _result_digest(items: list[dict[str, Any]]) -> str:
        payload = [
            [item["rank"], item["ts_code"], round(item["composite_score"], 12)] for item in items
        ]
        canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _growth_breakout_evidence(connection: Any) -> dict[str, dict[str, Any]]:
        rows = connection.execute(
            """
            select summary.factor_code, summary.readiness_status, summary.reasons,
                   run.id as run_id, run.completed_at, run.research_version
            from growth_breakout_research_summary summary
            join growth_breakout_research_run run on run.id=summary.run_id
            where run.id=(
                select id from growth_breakout_research_run
                where status='succeeded'
                  and research_version like 'jz-growth-breakout-candidates-%'
                order by completed_at desc nulls last, started_at desc
                limit 1
            )
            order by summary.factor_code
            """
        ).fetchall()
        return {str(row["factor_code"]): dict(row) for row in rows}

    @staticmethod
    def _growth_pattern_evidence(connection: Any) -> dict[str, dict[str, Any]]:
        rows = connection.execute(
            """
            select summary.pattern_code, summary.readiness_status, summary.reasons,
                   run.id as run_id, run.completed_at, run.research_version
            from growth_breakout_pattern_research_summary summary
            join growth_breakout_research_run run on run.id=summary.run_id
            where run.id=(
                select id from growth_breakout_research_run
                where status='succeeded'
                  and research_version like 'jz-growth-breakout-patterns-%'
                order by completed_at desc nulls last, started_at desc
                limit 1
            )
            order by summary.pattern_code
            """
        ).fetchall()
        return {str(row["pattern_code"]): dict(row) for row in rows}

    @staticmethod
    def _growth_condition_evidence(connection: Any) -> dict[str, dict[str, Any]]:
        rows = connection.execute(
            """
            select summary.condition_code, summary.pattern_code,
                   summary.readiness_status, summary.reasons,
                   summary.validation_evidence, summary.test_evidence,
                   run.id as run_id, run.completed_at, run.research_version
            from growth_breakout_condition_research_summary summary
            join growth_breakout_research_run run on run.id=summary.run_id
            where run.id=(
                select id from growth_breakout_research_run
                where status='succeeded'
                  and research_version like 'jz-growth-breakout-conditioned-%'
                order by completed_at desc nulls last, started_at desc
                limit 1
            )
            order by summary.condition_code, summary.pattern_code
            """
        ).fetchall()
        return {
            f"{row['condition_code']}:{row['pattern_code']}": dict(row)
            for row in rows
        }

    @staticmethod
    def _growth_industry_balance_evidence(
        connection: Any,
    ) -> dict[str, dict[str, Any]]:
        rows = connection.execute(
            """
            select summary.condition_code, summary.pattern_code,
                   summary.readiness_status, summary.reasons,
                   summary.validation_evidence, summary.test_evidence,
                   run.id as run_id, run.completed_at, run.research_version
            from growth_breakout_industry_balance_summary summary
            join growth_breakout_research_run run on run.id=summary.run_id
            where run.id=(
                select id from growth_breakout_research_run
                where status='succeeded'
                  and research_version like
                      'jz-growth-breakout-industry-balanced-%'
                order by completed_at desc nulls last, started_at desc
                limit 1
            )
            order by summary.condition_code, summary.pattern_code
            """
        ).fetchall()
        return {
            f"{row['condition_code']}:{row['pattern_code']}": dict(row)
            for row in rows
        }

    @staticmethod
    def _growth_market_regime_evidence(
        connection: Any,
    ) -> dict[str, dict[str, Any]]:
        rows = connection.execute(
            """
            select summary.regime_code, summary.regime_name,
                   summary.pattern_code, summary.readiness_status,
                   summary.reasons, summary.validation_evidence,
                   summary.test_evidence, run.id as run_id,
                   run.completed_at, run.research_version
            from growth_breakout_market_regime_summary summary
            join growth_breakout_research_run run on run.id=summary.run_id
            where run.id=(
                select id from growth_breakout_research_run
                where status='succeeded'
                  and research_version like
                      'jz-growth-breakout-market-regimes-%'
                order by completed_at desc nulls last, started_at desc
                limit 1
            )
            order by summary.regime_code, summary.pattern_code
            """
        ).fetchall()
        return {
            f"{row['regime_code']}:{row['pattern_code']}": dict(row)
            for row in rows
        }

    @staticmethod
    def _fundamental_evidence(connection: Any) -> dict[str, dict[str, Any]]:
        rows = connection.execute(
            """
            select summary.factor_code, summary.factor_name,
                   summary.readiness_status, summary.reasons,
                   summary.average_coverage,
                   summary.mean_industry_neutral_rank_ic,
                   run.id as run_id, run.completed_at, run.research_version
            from fundamental_factor_research_summary summary
            join fundamental_factor_research_run run on run.id=summary.run_id
            where run.id=(
                select id from fundamental_factor_research_run
                where status='succeeded'
                  and research_version like
                      'jz-fundamental-candidate-v1.2-earnings-improvement%'
                order by completed_at desc nulls last, started_at desc
                limit 1
            )
            order by summary.factor_code
            """
        ).fetchall()
        return {str(row["factor_code"]): dict(row) for row in rows}

    @staticmethod
    def _industry_history_ready(connection: Any) -> bool:
        row = connection.execute(
            """
            select
                count(*) filter (
                    where classification.level='L1'
                      and classification.is_published=true
                )::integer as classification_count,
                (
                    select count(*)::integer
                    from security_industry_membership membership
                    where membership.classification_source='SW2021'
                ) as membership_count
            from industry_classification classification
            where classification.classification_source='SW2021'
            """
        ).fetchone()
        return bool(
            row
            and int(row["classification_count"] or 0) >= 31
            and int(row["membership_count"] or 0) > 0
        )

    @staticmethod
    def _fundamental_candidate_evidence(
        connection: Any,
    ) -> dict[str, dict[str, Any]]:
        rows = connection.execute(
            """
            select summary.factor_code, summary.observation_periods,
                   summary.net_compound_return, summary.maximum_drawdown,
                   summary.average_turnover,
                   summary.point_in_time_violation_count,
                   summary.lineage_gap_count, summary.evidence_status,
                   summary.reasons, run.id as backtest_run_id,
                   run.completed_at, run.backtest_version
            from fundamental_factor_cost_backtest_summary summary
            join fundamental_factor_cost_backtest_run run
              on run.id=summary.backtest_run_id
            where run.id=(
                select id from fundamental_factor_cost_backtest_run
                where status='succeeded'
                order by completed_at desc nulls last, started_at desc
                limit 1
            )
            order by summary.factor_code
            """
        ).fetchall()
        return {str(row["factor_code"]): dict(row) for row in rows}

    @staticmethod
    def _fundamental_current_evidence(
        connection: Any,
        as_of_date: date,
        snapshot_id: str,
    ) -> dict[str, dict[str, Any]]:
        rows = connection.execute(
            """
            select summary.factor_code, summary.universe_count,
                   summary.sample_count, summary.coverage_ratio,
                   summary.selected_count, summary.readiness_status,
                   summary.point_in_time_violation_count,
                   summary.lineage_gap_count, summary.reasons,
                   run.id as current_run_id, run.snapshot_id,
                   run.as_of_date, run.signal_available_date,
                   run.completed_at
            from fundamental_factor_current_summary summary
            join fundamental_factor_current_run run on run.id=summary.run_id
            where run.id=(
                select id from fundamental_factor_current_run
                where status='succeeded' and as_of_date=%s and snapshot_id=%s
                order by completed_at desc nulls last, started_at desc
                limit 1
            )
            order by summary.factor_code
            """,
            (as_of_date, snapshot_id),
        ).fetchall()
        return {str(row["factor_code"]): dict(row) for row in rows}

    @staticmethod
    def _industry_leader_evidence(
        connection: Any,
        as_of_date: date,
    ) -> dict[str, Any]:
        row = connection.execute(
            """
            select id, observation_version, as_of_date, signal_available_date,
                   universe_count, scored_count, industry_count, coverage_ratio,
                   readiness_status, summary, evidence_fingerprint, completed_at
            from industry_leader_observation_run
            where status='succeeded' and lifecycle_status='active'
            order by completed_at desc nulls last, started_at desc
            limit 1
            """,
        ).fetchone()
        return dict(row) if row else {}

    @staticmethod
    def _templates(
        growth_breakout_evidence: dict[str, dict[str, Any]] | None = None,
        growth_pattern_evidence: dict[str, dict[str, Any]] | None = None,
        growth_condition_evidence: dict[str, dict[str, Any]] | None = None,
        growth_industry_balance_evidence: dict[str, dict[str, Any]] | None = None,
        growth_market_regime_evidence: dict[str, dict[str, Any]] | None = None,
        fundamental_evidence: dict[str, dict[str, Any]] | None = None,
        industry_history_ready: bool = False,
        fundamental_candidate_evidence: dict[str, dict[str, Any]] | None = None,
        fundamental_current_evidence: dict[str, dict[str, Any]] | None = None,
        industry_leader_evidence: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        base_filters = {
            "minimum_listing_trade_days": 60,
            "exchanges": ["SH", "SZ"],
            "minimum_market_value_yi": None,
            "maximum_market_value_yi": None,
            "maximum_pe_ttm": None,
            "minimum_dividend_yield_ttm": None,
            "minimum_amount_yi": 0.5,
        }
        growth_breakout_evidence = growth_breakout_evidence or {}
        growth_pattern_evidence = growth_pattern_evidence or {}
        growth_condition_evidence = growth_condition_evidence or {}
        growth_industry_balance_evidence = growth_industry_balance_evidence or {}
        growth_market_regime_evidence = growth_market_regime_evidence or {}
        fundamental_evidence = fundamental_evidence or {}
        fundamental_candidate_evidence = fundamental_candidate_evidence or {}
        fundamental_current_evidence = fundamental_current_evidence or {}
        industry_leader_evidence = industry_leader_evidence or {}
        earnings_factor_codes = {
            "revenue_growth_acceleration",
            "profit_growth_acceleration",
            "earnings_improvement_composite",
            "cash_conversion_acceleration",
        }
        earnings_study_completed = earnings_factor_codes.issubset(
            fundamental_evidence
        )
        earnings_cost_factor_codes = {
            "profit_growth_acceleration_pit",
            "earnings_improvement_composite_pit",
        }
        earnings_cost_evidence_ready = earnings_cost_factor_codes.issubset(
            fundamental_candidate_evidence
        ) and all(
            fundamental_candidate_evidence[code].get("evidence_status")
            == "evidence_ready"
            for code in earnings_cost_factor_codes
        )
        earnings_current_evidence_ready = earnings_cost_factor_codes.issubset(
            fundamental_current_evidence
        ) and all(
            fundamental_current_evidence[code].get("readiness_status") == "ready"
            for code in earnings_cost_factor_codes
        ) and int(
            fundamental_current_evidence[
                "earnings_improvement_composite_pit"
            ].get("selected_count")
            or 0
        ) == EARNINGS_OBSERVATION_TARGET
        if earnings_cost_evidence_ready and earnings_current_evidence_ready:
            earnings_description = (
                "当前统一截止的PIT盈利改善Top50先缩小观察池，LightGBM继续负责池内主排序。"
            )
            earnings_gate_summary = (
                "当前截面、报告血缘与历史成本证据均已就绪；仅开放人工实战观察。"
            )
            earnings_boundary = (
                "人工实战观察：盈利改善候选只作为只读过滤条件，不写入LightGBM特征、"
                "不改变模型分数或其他模板；历史回测盈利不是收益承诺，系统不生成或提交订单。"
            )
            earnings_availability = "research_only"
            earnings_stage = "live_observation"
        elif earnings_cost_evidence_ready:
            earnings_description = (
                "利润与复合盈利改善已形成PIT标准化候选，并完成独立Top50成本回测。"
            )
            earnings_gate_summary = (
                "标准化与成本证据已完成；等待当前截面的受控计算和只读筛选契约。"
            )
            earnings_boundary = (
                "研究未放行：两项候选的MAD去极值、Z-Score、SW2021行业中性化、"
                "51期成本回测与血缘核验均已完成；历史回测盈利不作为放行条件。"
                "当前尚未建立随统一研究截止更新的候选快照，禁止接入LightGBM、"
                "改变候选排名或生成交易指令。"
            )
            earnings_availability = "blocked"
            earnings_stage = "evidence_accumulated"
        elif earnings_study_completed:
            earnings_description = (
                "连续报告期增长加速度与现金转换改善已完成历史时点隔离研究。"
            )
            earnings_gate_summary = (
                "隔离研究已完成；等待标准化生产因子、智能选股过滤契约和成本回测。"
            )
            earnings_boundary = (
                "研究未放行：盈利改善V1已保存公告日PIT、前序报告血缘、行业中性RankIC"
                "和分期稳定性，但尚未写入生产因子或LightGBM输入，不改变候选排名。"
            )
            earnings_availability = "blocked"
            earnings_stage = "evidence_accumulated"
        else:
            earnings_description = (
                "围绕营收、归母净利润与经营现金流改善识别基本面拐点。"
            )
            earnings_gate_summary = (
                "连续报告期改善因子和公告日PIT检验尚未形成完整研究证据。"
            )
            earnings_boundary = (
                "研究未放行：财报字段已有权威来源，但连续报告期改善、公告可用日、"
                "现金流交叉验证和样本外表现尚未形成标准因子证据。"
            )
            earnings_availability = "blocked"
            earnings_stage = "evidence_accumulated"
        industry_availability = "blocked"
        industry_stage = "evidence_accumulated"
        industry_release_plan = "next"
        if industry_leader_evidence.get("readiness_status") == "research_only":
            industry_summary = dict(industry_leader_evidence.get("summary") or {})
            selected_per_industry = int(
                industry_summary.get("selected_per_industry") or 0
            )
            industry_gate_summary = (
                f"PIT观察池已覆盖{industry_leader_evidence.get('scored_count', 0)}/"
                f"{industry_leader_evidence.get('universe_count', 0)}只、"
                f"{industry_leader_evidence.get('industry_count', 0)}个一级行业；"
                f"每行业保留前{selected_per_industry}名，已接入人工绩效血缘。"
            )
            industry_boundary = (
                "第二顺位人工实操观察已放行：SW2021历史有效成员内，"
                "规模35%、公告日PIT ROE 35%、20日平均成交额30%进行行业内排序，"
                f"每行业只保留前{selected_per_industry}名。"
                "独立观察结果和人工成交绩效按批次留痕；不改变通用候选池或"
                "20日LightGBM排序，不以收益为正作为人工放行条件，永不自动交易。"
            )
            if selected_per_industry in {6, 10}:
                industry_availability = "available"
                industry_stage = "manual_ready"
                industry_release_plan = "released"
        elif industry_history_ready:
            industry_availability = "available"
            industry_stage = "refresh_required"
            industry_release_plan = "released"
            industry_gate_summary = (
                "行业龙头策略已放行；当前可沿用已启用周度批次，并生成Top10草稿人工换周。"
            )
            industry_boundary = (
                "策略已放行但当日证据待刷新：只允许按当前统一研究截止重建SW2021"
                "行业内规模、公告日PIT ROE与20日平均成交额Top10周度草稿；"
                "未经人工确认不得替换当前批次，不改变LightGBM排序，永不自动交易。"
            )
        else:
            industry_gate_summary = (
                "历史行业成员契约不可用，行业内龙头评分不得启动。"
            )
            industry_boundary = (
                "研究未放行：需先完成可审计的历史行业成员有效期契约，再研究行业内"
                "规模、盈利、流动性复合排名和集中度约束。"
            )
        bollinger_status = growth_breakout_evidence.get("bollinger_compression", {}).get(
            "readiness_status"
        )
        volume_status = growth_breakout_evidence.get("volume_expansion", {}).get("readiness_status")
        pattern_study_completed = bool(growth_pattern_evidence) and all(
            item.get("readiness_status") in {"research_only", "candidate"}
            for item in growth_pattern_evidence.values()
        )
        condition_study_completed = bool(growth_condition_evidence) and all(
            item.get("readiness_status") in {"research_only", "candidate"}
            for item in growth_condition_evidence.values()
        )
        industry_balance_study_completed = (
            len(growth_industry_balance_evidence) == 8
            and all(
                item.get("readiness_status")
                in {"not_ready", "research_only", "candidate"}
                for item in growth_industry_balance_evidence.values()
            )
        )
        market_regime_study_completed = (
            len(growth_market_regime_evidence) == 8
            and all(
                item.get("readiness_status")
                in {"not_ready", "research_only", "candidate"}
                for item in growth_market_regime_evidence.values()
            )
        )
        growth_availability = "blocked"
        growth_factors: list[dict[str, Any]] = []
        if (
            bollinger_status == "candidate"
            and volume_status != "candidate"
            and pattern_study_completed
            and condition_study_completed
            and industry_balance_study_completed
            and market_regime_study_completed
        ):
            growth_availability = "research_only"
            growth_factors = [
                {"factor_code": "momentum_20", "weight": 60, "orientation": "high"},
                {"factor_code": "volatility_20", "weight": 40, "orientation": "low"},
            ]
            growth_description = (
                "冻结量价形态先筛选，LightGBM再排序；市场四象限只作实战观察标签。"
            )
            growth_boundary = (
                "历史研究没有证明稳定盈利，但盈利不是人工实操放行条件。"
                "当前仅开放人工实战观察：不等待20日、不启用动态市场门禁、"
                "不改变LightGBM主排序、不生成或提交订单；真实成交绩效持续记录。"
            )
        elif (
            bollinger_status == "candidate"
            and volume_status != "candidate"
            and pattern_study_completed
            and condition_study_completed
            and industry_balance_study_completed
        ):
            growth_description = (
                "布林带压缩已通过候选研究；事件、条件与行业等权复核均已完成，"
                "但尚未形成跨验证期和测试期的稳定增益。"
            )
            growth_boundary = (
                "历史财务PIT回补后，训练期财务覆盖门禁已解除。行业内等权、行业间等权"
                "将单行业权重约束在20%以内，但样本外未同时通过增量超额、月度稳定性、"
                "胜率与成本后收益门禁；模板继续锁定，且本轮未改变LightGBM生产排序。"
            )
        elif (
            bollinger_status == "candidate"
            and volume_status != "candidate"
            and pattern_study_completed
            and condition_study_completed
        ):
            growth_description = (
                "布林带压缩已通过候选研究；市场、行业与财务条件可改善部分窗口，"
                "但尚未形成跨验证期和测试期的稳定超额。"
            )
            growth_boundary = (
                "条件化复核已完成：市场顺风、行业相对强势、财务质量保护及三者全确认"
                "均未同时通过样本外超额、月度稳定性、胜率、成本后收益与行业集中度门禁。"
                "财务质量条件虽已具备门禁所需覆盖，仍未形成跨窗口稳定增益；"
                "模板仍锁定，且本轮未改变LightGBM生产排序。"
            )
        elif (
            bollinger_status == "candidate"
            and volume_status != "candidate"
            and pattern_study_completed
        ):
            growth_description = (
                "布林带压缩已通过候选研究；放量突破与缩量回调再启动均未形成稳定超额。"
            )
            growth_boundary = (
                "研究结论：布林带压缩通过候选门禁；简单量比、放量突破确认和缩量回调后再启动"
                "在样本外市场超额、月度稳定性或胜率上未通过。利润增长历史方向仍较弱，"
                "模板继续锁定，且所有事件研究均未改变LightGBM生产排序。"
            )
        elif bollinger_status == "candidate" and volume_status != "candidate":
            growth_description = "布林带压缩已通过隔离候选研究；成交量放大仍未通过，模板继续锁定。"
            growth_boundary = (
                "研究结论：布林带压缩通过覆盖、样本外RankIC、行业中性、成本后收益与共线性门禁；"
                "成交量放大在验证与测试窗口的RankIC、行业中性及分层单调性未通过。"
                "利润增长历史方向仍较弱，禁止运行本模板，且本轮未改变LightGBM生产排序。"
            )
        else:
            growth_description = "原始利润、日线与量比已有覆盖，等待成长与突破候选因子完成验收。"
            growth_boundary = (
                "研究未放行：利润增长历史方向较弱且分期不稳定；"
                "布林压缩与成交量放大尚未进入标准化因子、IC与成本后回测，禁止运行。"
            )

        templates: list[dict[str, Any]] = [
            {
                "template_code": "reversal_low_vol",
                "name": "反转低波研究",
                "description": "5日反转与低波动的双因子候选排序。",
                "style": "balanced",
                "holding_period": "5—20日",
                "core_evidence": ["5日反转", "20日低波"],
                "gate_summary": "趋势风险、可交易性与单票集中度须人工复核。",
                "availability": "available",
                "operational_stage": "manual_ready",
                "factors": [
                    {"factor_code": "reversal_5", "weight": 60, "orientation": "high"},
                    {"factor_code": "volatility_20", "weight": 40, "orientation": "low"},
                ],
                "filters": base_filters,
                "boundary": "两项方向有历史研究支持，但当前组合仍须独立样本外验证。",
            },
            {
                "template_code": "small_low_vol",
                "name": "小盘低波观察",
                "description": "小市值风格与低波动暴露的研究组合。",
                "style": "offensive",
                "holding_period": "10—30日",
                "core_evidence": ["小市值", "20日低波"],
                "gate_summary": "最低成交额、涨跌停和行业集中度不得放宽。",
                "availability": "research_only",
                "operational_stage": "live_observation",
                "factors": [
                    {"factor_code": "size_log_mv", "weight": 50, "orientation": "low"},
                    {"factor_code": "volatility_20", "weight": 50, "orientation": "low"},
                ],
                "filters": base_filters,
                "boundary": "规模是风格暴露，不得把本模板直接解释为Alpha策略。",
            },
            {
                "template_code": "low_vol_dividend_watch",
                "name": "低波红利观察",
                "description": "低波动评分叠加真实TTM股息率硬过滤。",
                "style": "defensive",
                "holding_period": "60—250日",
                "core_evidence": ["20日低波", "股息率TTM"],
                "gate_summary": "经营现金流和分红连续性尚未进入标准因子。",
                "availability": "research_only",
                "operational_stage": "live_observation",
                "factors": [{"factor_code": "volatility_20", "weight": 100, "orientation": "low"}],
                "filters": {**base_filters, "minimum_dividend_yield_ttm": 2},
                "boundary": "股息率尚未纳入标准化因子与IC检验，只作为过滤条件。",
            },
            {
                "template_code": "growth_breakout",
                "name": "成长突破策略",
                "description": growth_description,
                "style": "offensive",
                "holding_period": "20—60日",
                "core_evidence": ["冻结量价形态", "20日动量", "LightGBM"],
                "gate_summary": "形态只缩小观察池，市场状态不自动改变排名。",
                "availability": growth_availability,
                "operational_stage": "live_observation",
                "factors": growth_factors,
                "filters": base_filters,
                "boundary": growth_boundary,
            },
            {
                "template_code": "quality_value",
                "name": "质量价值策略",
                "description": "以财务质量和行业估值为核心的中长期研究框架。",
                "style": "core",
                "holding_period": "60—250日",
                "core_evidence": ["财务质量", "行业估值", "现金流"],
                "gate_summary": "ROE、经营现金流与行业估值尚未完成标准化和IC验收。",
                "availability": "blocked",
                "operational_stage": "evidence_accumulated",
                "factors": [],
                "filters": {**base_filters, "maximum_pe_ttm": 35},
                "boundary": (
                    "研究未放行：权威财务数据可读取，但ROE稳定性、现金流质量和行业内估值"
                    "尚未形成同一历史时点的标准化因子、样本外检验与成本后回测。"
                ),
            },
            {
                "template_code": "trend_momentum",
                "name": "趋势动量策略",
                "description": "20日动量与低波约束组合，LightGBM负责池内主排序。",
                "style": "offensive",
                "holding_period": "10—60日",
                "core_evidence": ["20日动量", "20日低波", "LightGBM"],
                "gate_summary": "仅作人工实战观察，不启用动态市场门禁或自动交易。",
                "availability": "research_only",
                "operational_stage": "live_observation",
                "factors": [
                    {"factor_code": "momentum_20", "weight": 70, "orientation": "high"},
                    {"factor_code": "volatility_20", "weight": 30, "orientation": "low"},
                ],
                "filters": base_filters,
                "boundary": (
                    "20日动量已有横截面数据与预处理口径，但历史方向存在阶段性；"
                    "当前只允许人工实战观察，LightGBM继续主排序，不生成或提交订单。"
                ),
            },
            {
                "template_code": "industry_leader",
                "name": "行业龙头策略",
                "description": "在行业内部比较规模、质量与流动性的核心持仓框架。",
                "style": "core",
                "holding_period": "60—250日",
                "core_evidence": ["行业内排序", "规模质量", "流动性"],
                "gate_summary": industry_gate_summary,
                "availability": industry_availability,
                "operational_stage": industry_stage,
                "factors": [],
                "filters": {**base_filters, "minimum_amount_yi": 1},
                "boundary": industry_boundary,
            },
            {
                "template_code": "earnings_improvement",
                "name": "盈利改善策略",
                "description": earnings_description,
                "style": "balanced",
                "holding_period": "20—120日",
                "core_evidence": ["利润改善", "营收改善", "现金流"],
                "gate_summary": earnings_gate_summary,
                "availability": earnings_availability,
                "operational_stage": earnings_stage,
                "factors": [],
                "filters": base_filters,
                "boundary": earnings_boundary,
            },
        ]
        release_plan: dict[str, tuple[int, str]] = {
            "reversal_low_vol": (1, "released"),
            "industry_leader": (2, industry_release_plan),
            "small_low_vol": (10, "queued"),
            "low_vol_dividend_watch": (20, "queued"),
            "growth_breakout": (30, "queued"),
            "trend_momentum": (40, "queued"),
            "earnings_improvement": (50, "queued"),
            "quality_value": (99, "final"),
        }
        governed_templates: list[dict[str, Any]] = []
        for template in templates:
            sequence, plan = release_plan[str(template["template_code"])]
            governed_templates.append(
                {
                    **template,
                    "release_sequence": sequence,
                    "release_plan": plan,
                }
            )
        return sorted(
            governed_templates,
            key=lambda item: (int(item["release_sequence"]), str(item["template_code"])),
        )
