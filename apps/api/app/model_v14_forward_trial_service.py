from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .persistence import governed_json_value
from .research_asset_governance_service import canonical_fingerprint

PLAN_VERSION = "jz-v14-forward-trial-v1.1"
PRIMARY_MODEL_VERSION = "jz-lightgbm_lambdarank-research-v1.4"
SHADOW_STRATEGY_CODE = "V14-TOP30-FWD-R1"
MICRO_STRATEGY_CODE = "V14-MICRO-PILOT-R1"
SHADOW_TARGET_COUNT = 30
WINDOW_TRADE_DAYS = 20
REQUIRED_WINDOWS = 3
MICRO_TOTAL_LIMIT_RATE = Decimal("0.05")
MICRO_SINGLE_LIMIT_RATE = Decimal("0.01")
CENT = Decimal("0.01")


class ModelV14ForwardTrialError(RuntimeError):
    """Raised when V1.4 forward trial lineage is not safe to freeze."""


def _json(value: Any) -> Any:
    return governed_json_value(value)


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


class ModelV14ForwardTrialService:
    """Freeze separate scientific-shadow and personal micro-pilot identities."""

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def latest(self) -> dict[str, Any] | None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            row = connection.execute(
                """
                select plan.id from model_v14_forward_trial_plan plan
                where not exists (
                    select 1 from model_v14_forward_trial_disposition disposition
                    where disposition.plan_id=plan.id
                )
                order by planned_start_date desc, created_at desc
                limit 1
                """
            ).fetchone()
            return self._state(connection, UUID(str(row["id"]))) if row else None

    def prepare(self, *, created_by: str) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            source = self._source(connection)
            existing = connection.execute(
                """
                select id from model_v14_forward_trial_plan
                where plan_version=%s
                  and (source_horizon_comparison_id=%s
                       or source_monday_freeze_id=%s)
                order by created_at desc
                limit 1
                """,
                (PLAN_VERSION, source["horizon_id"], source["monday_freeze_id"]),
            ).fetchone()
            if existing:
                return self._state(connection, UUID(str(existing["id"])))

            top30 = self._top30(connection, source)
            micro_members = self._micro_members(connection, source)
            windows = list(source.get("windows") or [])
            self._assert_windows(windows, source["signal_available_date"])

            shadow_policy = {
                "strategy_identity": SHADOW_STRATEGY_CODE,
                "evidence_role": "v14_scientific_forward_evidence",
                "initial_ranking_count": SHADOW_TARGET_COUNT,
                "portfolio_selection_rule": "top30_equal_weight_full_refresh",
                "future_window_ranking": (
                    "same_frozen_artifact_new_point_in_time_inference_at_each_window_start"
                ),
                "holding_trade_days": WINDOW_TRADE_DAYS,
                "rebalance_trade_days": WINDOW_TRADE_DAYS,
                "required_non_overlapping_windows": REQUIRED_WINDOWS,
                "same_cost_and_tradeability_required": True,
                "minimum_positive_windows": 2,
                "cumulative_after_cost_active_return_required": "greater_than_zero",
                "maximum_drawdown_floor": "-0.15",
                "point_in_time_violation_limit": 0,
                "historical_replay_counts_as_forward": False,
                "manual_fills_count_as_model_evidence": False,
            }
            micro_policy = {
                "strategy_identity": MICRO_STRATEGY_CODE,
                "evidence_role": "personal_manual_operational_learning_only",
                "candidate_count": len(micro_members),
                "candidate_count_range": [5, 8],
                "total_capital_limit_rate": str(MICRO_TOTAL_LIMIT_RATE),
                "single_security_limit_rate": str(MICRO_SINGLE_LIMIT_RATE),
                "maximum_simultaneous_holdings": 3,
                "board_lot_size": 100,
                "leverage_allowed": False,
                "automatic_order_allowed": False,
                "broker_execution": "human_only",
                "hard_gate_scope": [
                    "frozen_member",
                    "authoritative_trade_calendar",
                    "fresh_quote",
                    "cash_reconciliation",
                    "board_lot",
                    "single_security_1pct",
                    "total_pilot_5pct",
                    "no_leverage",
                ],
                "proves_v14_top30_performance": False,
            }
            payload = {
                "plan_version": PLAN_VERSION,
                "horizon_comparison_id": source["horizon_id"],
                "review_plan_id": source["review_plan_id"],
                "freeze_snapshot_id": source["freeze_snapshot_id"],
                "monday_freeze_id": source["monday_freeze_id"],
                "model_run_id": source["model_run_id"],
                "inference_run_id": source["inference_run_id"],
                "model_version": source["model_version"],
                "artifact_checksum": str(source["artifact_checksum"]).strip(),
                "factor_trade_date": source["factor_trade_date"],
                "signal_available_date": source["signal_available_date"],
                "windows": windows,
                "shadow_members": [
                    {
                        "selection_rank": item["selection_rank"],
                        "model_universe_rank": item["model_universe_rank"],
                        "ts_code": item["ts_code"],
                        "raw_score": item["raw_score"],
                    }
                    for item in top30
                ],
                "micro_members": [item["ts_code"] for item in micro_members],
                "shadow_policy": shadow_policy,
                "micro_policy": micro_policy,
            }
            fingerprint = canonical_fingerprint(payload)
            plan_id = uuid4()
            connection.execute(
                """
                insert into model_v14_forward_trial_plan(
                    id, source_horizon_comparison_id, source_review_plan_id,
                    source_freeze_snapshot_id, source_monday_freeze_id,
                    model_run_id, inference_run_id, plan_version,
                    shadow_strategy_code, micro_strategy_code, model_version,
                    artifact_checksum, factor_trade_date, signal_available_date,
                    planned_start_date, shadow_target_count,
                    holding_trade_days, rebalance_trade_days,
                    required_window_count, window_schedule, shadow_policy,
                    micro_pilot_policy, evidence_fingerprint, created_by
                ) values (
                    %s, %s, %s,
                    %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, 30,
                    20, 20,
                    3, %s, %s,
                    %s, %s, %s
                )
                """,
                (
                    plan_id,
                    source["horizon_id"],
                    source["review_plan_id"],
                    source["freeze_snapshot_id"],
                    source["monday_freeze_id"],
                    source["model_run_id"],
                    source["inference_run_id"],
                    PLAN_VERSION,
                    SHADOW_STRATEGY_CODE,
                    MICRO_STRATEGY_CODE,
                    source["model_version"],
                    source["artifact_checksum"],
                    source["factor_trade_date"],
                    source["signal_available_date"],
                    source["signal_available_date"],
                    Jsonb(_json(windows)),
                    Jsonb(_json(shadow_policy)),
                    Jsonb(_json(micro_policy)),
                    fingerprint,
                    created_by,
                ),
            )
            cursor = connection.cursor()
            cursor.executemany(
                """
                insert into model_v14_forward_trial_shadow_member(
                    plan_id, selection_rank, model_universe_rank, ts_code,
                    raw_score, universe_percentile, input_fingerprint,
                    tradeability_snapshot
                ) values (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        plan_id,
                        item["selection_rank"],
                        item["model_universe_rank"],
                        item["ts_code"],
                        item["raw_score"],
                        item["universe_percentile"],
                        item["input_fingerprint"],
                        Jsonb(_json(item["tradeability_snapshot"])),
                    )
                    for item in top30
                ],
            )
            cursor.executemany(
                """
                insert into model_v14_forward_trial_micro_member(
                    plan_id, observation_rank, ts_code, name, industry,
                    selection_reason, opposing_evidence, risk_items,
                    data_cutoff, model_evidence
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        plan_id,
                        item["observation_rank"],
                        item["ts_code"],
                        item["name"],
                        item.get("industry"),
                        item["selection_reason"],
                        Jsonb(_json(item.get("opposing_evidence") or [])),
                        Jsonb(_json(item.get("risk_items") or [])),
                        Jsonb(_json(item.get("data_cutoff") or {})),
                        Jsonb(_json(item.get("model_evidence") or {})),
                    )
                    for item in micro_members
                ],
            )
            connection.commit()
            return self._state(connection, plan_id)

    @staticmethod
    def _source(connection: Any) -> dict[str, Any]:
        row = connection.execute(
            """
            select horizon.id as horizon_id,
                   review.id as review_plan_id, review.windows,
                   frozen.id as freeze_snapshot_id,
                   frozen.model_run_id, frozen.inference_run_id,
                   frozen.model_version, frozen.artifact_checksum,
                   frozen.factor_trade_date, frozen.signal_available_date,
                   frozen.input_fingerprint,
                   monday_snapshot.id as monday_freeze_id,
                   monday_snapshot.observation_date,
                   monday_snapshot.candidate_count,
                   monday_snapshot.risk_budget
            from backtest_v14_horizon_comparison horizon
            join model_research_freeze_snapshot frozen
              on frozen.model_run_id=horizon.source_research_model_run_id
             and frozen.algorithm_code='lightgbm_lambdarank'
            join model_artifact_forward_review_plan review
              on review.source_model_run_id=frozen.model_run_id
             and review.artifact_checksum=frozen.artifact_checksum
            join model_consensus_observation_pool pool
              on pool.freeze_snapshot_id=frozen.id
            join monday_research_freeze monday_snapshot
              on monday_snapshot.source_pool_id=pool.id
            where horizon.status='succeeded'
              and horizon.assessment='promising'
              and frozen.model_version=%s
              and review.window_trade_days=20
              and review.required_window_count=3
              and monday_snapshot.candidate_count between 5 and 8
            order by frozen.factor_trade_date desc,
                     horizon.completed_at desc,
                     monday_snapshot.created_at desc
            limit 1
            """,
            (PRIMARY_MODEL_VERSION,),
        ).fetchone()
        if row is None:
            raise ModelV14ForwardTrialError(
                "缺少同一V1.4制品的周期改善、3x20前向计划或周一冻结池"
            )
        source = dict(row)
        if source["observation_date"] != source["signal_available_date"]:
            raise ModelV14ForwardTrialError("周一观察日期与V1.4信号可用日不一致")
        calendar = connection.execute(
            """
            select exchange, is_open from trade_calendar
            where exchange in ('SSE', 'SZSE') and cal_date=%s
            """,
            (source["signal_available_date"],),
        ).fetchall()
        if {str(item["exchange"]) for item in calendar if item["is_open"]} != {
            "SSE",
            "SZSE",
        }:
            raise ModelV14ForwardTrialError("沪深权威交易日历未确认计划起始日开市")
        return source

    @staticmethod
    def _top30(connection: Any, source: dict[str, Any]) -> list[dict[str, Any]]:
        rows = [
            dict(item)
            for item in connection.execute(
                """
                with latest_tradeability as (
                    select id from tradeability_calculation_run
                    where status='succeeded'
                      and governance_status='ready'
                      and readiness_passed=true
                      and requested_start<=%s
                      and requested_end>=%s
                    order by completed_at desc nulls last, started_at desc
                    limit 1
                ), eligible as (
                    select score.universe_rank as model_universe_rank,
                           score.ts_code, score.raw_score,
                           score.universe_percentile, score.input_fingerprint,
                           score.model_version, score.artifact_checksum,
                           score.factor_trade_date, score.signal_available_date,
                           tradeability.calculation_run_id,
                           tradeability.trade_date as tradeability_trade_date,
                           tradeability.restriction_reasons,
                           row_number() over (
                               order by score.universe_rank, score.ts_code
                           )::integer as selection_rank
                    from daily_challenger_model_score score
                    join latest_tradeability latest on true
                    join daily_tradeability_snapshot tradeability
                      on tradeability.calculation_run_id=latest.id
                     and tradeability.trade_date=score.factor_trade_date
                     and tradeability.ts_code=score.ts_code
                    where score.inference_run_id=%s
                      and score.algorithm_code='lightgbm_lambdarank'
                      and tradeability.eligible_for_research=true
                      and tradeability.st_status_known=true
                      and tradeability.price_limit_known=true
                      and tradeability.is_st=false
                      and tradeability.is_suspended=false
                )
                select * from eligible
                where selection_rank<=30
                order by selection_rank
                """,
                (
                    source["factor_trade_date"],
                    source["factor_trade_date"],
                    source["inference_run_id"],
                ),
            ).fetchall()
        ]
        if len(rows) != SHADOW_TARGET_COUNT or [
            int(item["selection_rank"]) for item in rows
        ] != list(range(1, SHADOW_TARGET_COUNT + 1)):
            raise ModelV14ForwardTrialError("V1.4初始Top30排名不完整或不连续")
        for item in rows:
            item["tradeability_snapshot"] = {
                "calculation_run_id": item["calculation_run_id"],
                "trade_date": item["tradeability_trade_date"],
                "eligible_for_research": True,
                "is_st": False,
                "is_suspended": False,
                "restriction_reasons": item["restriction_reasons"],
            }
            if (
                item["model_version"] != source["model_version"]
                or str(item["artifact_checksum"]).strip()
                != str(source["artifact_checksum"]).strip()
                or str(item["input_fingerprint"]).strip()
                != str(source["input_fingerprint"]).strip()
                or item["factor_trade_date"] != source["factor_trade_date"]
                or item["signal_available_date"] != source["signal_available_date"]
            ):
                raise ModelV14ForwardTrialError("V1.4 Top30与冻结制品或数据时钟不一致")
        return rows

    @staticmethod
    def _micro_members(
        connection: Any, source: dict[str, Any]
    ) -> list[dict[str, Any]]:
        rows = [
            dict(item)
            for item in connection.execute(
                """
                select observation_rank, ts_code, name, industry,
                       selection_reason, opposing_evidence, risk_items,
                       data_cutoff, model_evidence
                from monday_research_freeze_item
                where freeze_id=%s
                order by observation_rank
                """,
                (source["monday_freeze_id"],),
            ).fetchall()
        ]
        if not 5 <= len(rows) <= 8:
            raise ModelV14ForwardTrialError("人工微型观察池必须真实包含5至8只证券")
        return rows

    @staticmethod
    def _assert_windows(windows: list[dict[str, Any]], start_date: date) -> None:
        if len(windows) != REQUIRED_WINDOWS:
            raise ModelV14ForwardTrialError("V1.4前向计划不是三个非重叠窗口")
        positions: list[tuple[int, int]] = []
        for sequence, window in enumerate(windows, start=1):
            if int(window.get("sequence_number") or 0) != sequence:
                raise ModelV14ForwardTrialError("V1.4前向窗口序号不连续")
            position = list(window.get("observation_positions") or [])
            if len(position) != 2:
                raise ModelV14ForwardTrialError("V1.4前向窗口交易日位置缺失")
            positions.append((int(position[0]), int(position[1])))
        if positions != [(1, 20), (21, 40), (41, 60)]:
            raise ModelV14ForwardTrialError("V1.4前向窗口发生重叠或长度漂移")
        first_start = windows[0].get("resolved_start")
        if first_start is not None and str(first_start) != start_date.isoformat():
            raise ModelV14ForwardTrialError("V1.4首个前向窗口未从信号可用日开始")

    @staticmethod
    def _state(connection: Any, plan_id: UUID) -> dict[str, Any]:
        row = connection.execute(
            "select * from model_v14_forward_trial_plan where id=%s",
            (plan_id,),
        ).fetchone()
        if row is None:
            raise ModelV14ForwardTrialError("V1.4前向试用计划不存在")
        shadow = [
            dict(item)
            for item in connection.execute(
                """
                select member.*, security.name, security.industry
                from model_v14_forward_trial_shadow_member member
                join security_master security on security.ts_code=member.ts_code
                where member.plan_id=%s order by member.selection_rank
                """,
                (plan_id,),
            ).fetchall()
        ]
        micro = [
            dict(item)
            for item in connection.execute(
                """
                select * from model_v14_forward_trial_micro_member
                where plan_id=%s order by observation_rank
                """,
                (plan_id,),
            ).fetchall()
        ]
        windows = list(row["window_schedule"] or [])
        today = date.today()
        last_end = windows[-1].get("resolved_end") if windows else None
        last_end_date = date.fromisoformat(last_end) if isinstance(last_end, str) else last_end
        lifecycle = (
            "scheduled"
            if today < row["planned_start_date"]
            else "active"
            if last_end_date is None or today <= last_end_date
            else "awaiting_evaluation"
        )
        risk_budget = connection.execute(
            "select risk_budget from monday_research_freeze where id=%s",
            (row["source_monday_freeze_id"],),
        ).fetchone()
        reference_nav_raw = (
            (risk_budget["risk_budget"] or {}).get("observable_nav_cny")
            if risk_budget
            else None
        )
        reference_nav = Decimal(str(reference_nav_raw)) if reference_nav_raw else None
        budget = {
            "reference_nav_cny": reference_nav,
            "total_limit_rate": MICRO_TOTAL_LIMIT_RATE,
            "single_limit_rate": MICRO_SINGLE_LIMIT_RATE,
            "reference_total_limit_cny": (
                _money(reference_nav * MICRO_TOTAL_LIMIT_RATE)
                if reference_nav is not None
                else None
            ),
            "reference_single_limit_cny": (
                _money(reference_nav * MICRO_SINGLE_LIMIT_RATE)
                if reference_nav is not None
                else None
            ),
            "maximum_simultaneous_holdings": 3,
        }
        return {
            "plan": {
                **dict(row),
                "artifact_checksum": str(row["artifact_checksum"]).strip(),
                "evidence_fingerprint": str(row["evidence_fingerprint"]).strip(),
                "lifecycle": lifecycle,
            },
            "shadow": {
                "strategy_code": SHADOW_STRATEGY_CODE,
                "members": shadow,
                "member_count": len(shadow),
                "proves_model_performance": True,
            },
            "micro_pilot": {
                "strategy_code": MICRO_STRATEGY_CODE,
                "members": micro,
                "member_count": len(micro),
                "budget": budget,
                "proves_model_performance": False,
            },
            "automatic_execution_allowed": False,
            "boundary": (
                "Top30前向影子与5至8只人工微型试用是两套独立策略。"
                "只有同制品Top30的三个非重叠20日窗口可补充V1.4模型证据；"
                "微型试用只验证人工操作、风险纪律和真实成交记录，不能证明模型已晋级。"
            ),
        }
