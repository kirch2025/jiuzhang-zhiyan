from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
from psycopg.types.json import Jsonb

from .ai_model_gateway import (
    AiModelGatewayError,
    request_chat_completion,
    response_message_content,
)
from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .schemas import (
    ScreenerAiReviewAttemptState,
    ScreenerAiReviewModelPayload,
    ScreenerAiReviewRequest,
    ScreenerAiReviewState,
)

PROMPT_VERSION = "jz-screener-ai-review-v1.2.0"
SOURCE_LIMIT = 20
MAX_MODEL_ATTEMPTS = 2
RUNNING_STALE_SECONDS = 360
RELIABILITY_SAMPLE_SIZE = 20
RELIABILITY_MINIMUM_SAMPLE_SIZE = 10
RELIABILITY_TARGET_SUCCESS_RATIO = 0.90
POLICY_EVIDENCE_STATUS = "unavailable"
RESULT_BOUNDARY = "AI仅复核冻结候选证据，不改变原始模型排名，不构成买卖、仓位或收益建议。"
FORBIDDEN_ACTION = re.compile(
    r"(买入|卖出|加仓|减仓|目标价|仓位建议|下单|抄底|止盈|止损|收益承诺|"
    r"自动调参|升级\s*LightGBM)",
    re.IGNORECASE,
)


class ScreenerAiReviewError(RuntimeError):
    """Raised when a candidate review cannot complete under the evidence contract."""


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _fingerprint(value: Any) -> str:
    canonical = json.dumps(
        _json_safe(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _candidate_fingerprint(evidence: dict[str, Any]) -> str:
    semantic_evidence = _json_safe(evidence)
    semantic_evidence.pop("screener_run_id", None)
    return _fingerprint(semantic_evidence)


def _clean_error(exc: Exception) -> str:
    if isinstance(exc, ScreenerAiReviewError):
        text = str(exc)
    elif isinstance(exc, httpx.TimeoutException):
        text = "AI模型候选复核请求超时"
    elif isinstance(exc, httpx.HTTPStatusError):
        text = f"AI模型候选复核请求失败（HTTP {exc.response.status_code}）"
    elif isinstance(exc, httpx.ConnectError):
        text = "AI模型候选复核连接失败，请检查受控出站代理或服务状态"
    else:
        text = "AI模型候选复核执行失败"
    return text[:500]


class ScreenerAiReviewService:
    def __init__(
        self,
        store: EncryptedBootstrapStore,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.store = store
        self.transport = transport

    def latest(self, screener_run_id: UUID) -> ScreenerAiReviewState | None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            row = connection.execute(
                """
                select id
                from screener_ai_review_run
                where screener_run_id=%s and status='succeeded'
                order by completed_at desc
                limit 1
                """,
                (screener_run_id,),
            ).fetchone()
            if row is None:
                return None
            state = self._load_state(connection, row["id"])
        return ScreenerAiReviewState.model_validate(state)

    def status(self, screener_run_id: UUID) -> ScreenerAiReviewAttemptState:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            event = connection.execute(
                """
                select event.*,
                       (
                           select min(started.occurred_at)
                           from screener_ai_review_attempt_event started
                           where started.attempt_id=event.attempt_id
                       ) as requested_at
                from screener_ai_review_attempt_event event
                where event.screener_run_id=%s
                order by event.occurred_at desc
                limit 1
                """,
                (screener_run_id,),
            ).fetchone()
            if event is None:
                legacy = connection.execute(
                    """
                    select id, status, target_count, provider, model_id, prompt_version,
                           candidate_fingerprint, reused_from_review_id,
                           error_message, requested_at, completed_at
                    from screener_ai_review_run
                    where screener_run_id=%s
                    order by completed_at desc
                    limit 1
                    """,
                    (screener_run_id,),
                ).fetchone()
                if legacy is not None:
                    reliability = self._reliability_state(
                        connection,
                        str(legacy["model_id"]),
                        str(legacy["prompt_version"]),
                        str(legacy["provider"]),
                    )
                    elapsed = max(
                        0,
                        int(
                            (
                                legacy["completed_at"] - legacy["requested_at"]
                            ).total_seconds()
                        ),
                    )
                    return ScreenerAiReviewAttemptState.model_validate(
                        {
                            "screener_run_id": screener_run_id,
                            "status": legacy["status"],
                            "review_id": legacy["id"],
                            "target_count": legacy["target_count"],
                            "model_id": legacy["model_id"],
                            "prompt_version": legacy["prompt_version"],
                            "candidate_fingerprint": legacy["candidate_fingerprint"],
                            "requested_at": legacy["requested_at"],
                            "completed_at": legacy["completed_at"],
                            "elapsed_seconds": elapsed,
                            "error_message": legacy["error_message"],
                            "retryable": legacy["status"] == "failed",
                            "reused": legacy["reused_from_review_id"] is not None,
                            "reused_from_review_id": legacy["reused_from_review_id"],
                            "reliability": reliability,
                        }
                    )

                config = self.store.raw_ai_model()
                model_id = str(config["model"]) if config is not None else "unconfigured"
                return ScreenerAiReviewAttemptState.model_validate(
                    {
                        "screener_run_id": screener_run_id,
                        "status": "not_started",
                        "model_id": model_id,
                        "prompt_version": PROMPT_VERSION,
                        "retryable": True,
                        "reliability": self._reliability_state(
                            connection,
                            model_id,
                            PROMPT_VERSION,
                            str(config["provider"]) if config is not None else None,
                        ),
                    }
                )

            now = datetime.now(UTC)
            requested_at = event["requested_at"] or event["occurred_at"]
            elapsed = max(0, int((now - requested_at).total_seconds()))
            effective_status = str(event["status"])
            error_message = event["error_message"]
            completed_at = event["occurred_at"] if effective_status != "running" else None
            if effective_status == "running" and elapsed > RUNNING_STALE_SECONDS:
                effective_status = "failed"
                error_message = "AI复核运行已中断或服务重启，未形成完成事件"
                completed_at = event["occurred_at"]
            reliability = self._reliability_state(
                connection,
                str(event["model_id"]),
                str(event["prompt_version"]),
                str(event["provider"]),
            )
            return ScreenerAiReviewAttemptState.model_validate(
                {
                    "screener_run_id": screener_run_id,
                    "status": effective_status,
                    "attempt_id": event["attempt_id"],
                    "review_id": event["review_run_id"],
                    "target_count": event["target_count"],
                    "model_id": event["model_id"],
                    "prompt_version": event["prompt_version"],
                    "candidate_fingerprint": event["candidate_fingerprint"],
                    "requested_at": requested_at,
                    "completed_at": completed_at,
                    "elapsed_seconds": elapsed,
                    "error_message": error_message,
                    "retryable": effective_status in {"failed", "not_started"},
                    "reused": event["reused_from_review_id"] is not None,
                    "reused_from_review_id": event["reused_from_review_id"],
                    "reliability": reliability,
                }
            )

    def generate(
        self,
        screener_run_id: UUID,
        request: ScreenerAiReviewRequest,
    ) -> ScreenerAiReviewState:
        requested_at = datetime.now(UTC)
        evidence = self.collect_evidence(screener_run_id)
        evidence_hash = _fingerprint(evidence)
        candidate_fingerprint = _candidate_fingerprint(evidence)
        config = self.store.raw_ai_model()
        model_id = str(config["model"]) if config is not None else "unconfigured"
        provider = str(config["provider"]) if config is not None else "unconfigured"

        if not request.regenerate and config is not None:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                existing = connection.execute(
                    """
                    select id, screener_run_id
                    from screener_ai_review_run
                    where target_count=%s
                      and candidate_fingerprint=%s
                      and provider=%s
                      and model_id=%s
                      and prompt_version=%s
                      and status='succeeded'
                    order by case when screener_run_id=%s then 0 else 1 end,
                             completed_at desc
                    limit 1
                    """,
                    (
                        request.target_count,
                        candidate_fingerprint,
                        provider,
                        model_id,
                        PROMPT_VERSION,
                        screener_run_id,
                    ),
                ).fetchone()
                if existing is not None:
                    if existing["screener_run_id"] == screener_run_id:
                        return ScreenerAiReviewState.model_validate(
                            self._load_state(connection, existing["id"])
                        )
                    source_state = self._load_state(connection, existing["id"])
                else:
                    source_state = None
            if source_state is not None:
                review_id = uuid4()
                attempt_id = uuid4()
                self._persist_reuse(
                    review_id=review_id,
                    attempt_id=attempt_id,
                    evidence=evidence,
                    evidence_hash=evidence_hash,
                    candidate_fingerprint=candidate_fingerprint,
                    target_count=request.target_count,
                    provider=provider,
                    model_id=model_id,
                    requested_at=requested_at,
                    source_state=source_state,
                )
                with open_database(self.store) as connection:
                    apply_migrations(connection)
                    return ScreenerAiReviewState.model_validate(
                        self._load_state(connection, review_id)
                    )

        review_id = uuid4()
        attempt_id = uuid4()
        self._persist_attempt_running(
            attempt_id=attempt_id,
            screener_run_id=screener_run_id,
            target_count=request.target_count,
            candidate_fingerprint=candidate_fingerprint,
            provider=provider,
            model_id=model_id,
            requested_at=requested_at,
        )
        if config is None:
            exc = ScreenerAiReviewError("AI模型尚未配置，AI二次复核未执行")
            self._persist_failure(
                review_id,
                attempt_id,
                evidence,
                evidence_hash,
                candidate_fingerprint,
                request.target_count,
                provider,
                model_id,
                requested_at,
                exc,
            )
            raise exc

        try:
            normalized = self._review_with_bounded_repair(
                config,
                evidence,
                request.target_count,
            )
            output_hash = _fingerprint(normalized)
            self._persist_success(
                review_id,
                attempt_id,
                evidence,
                evidence_hash,
                candidate_fingerprint,
                request.target_count,
                provider,
                model_id,
                requested_at,
                normalized,
                output_hash,
            )
        except Exception as exc:
            self._persist_failure(
                review_id,
                attempt_id,
                evidence,
                evidence_hash,
                candidate_fingerprint,
                request.target_count,
                provider,
                model_id,
                requested_at,
                exc,
            )
            if isinstance(exc, ScreenerAiReviewError):
                raise
            raise ScreenerAiReviewError(_clean_error(exc)) from exc

        with open_database(self.store) as connection:
            apply_migrations(connection)
            state = self._load_state(connection, review_id)
        return ScreenerAiReviewState.model_validate(state)

    def collect_evidence(self, screener_run_id: UUID) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            run = connection.execute(
                """
                select id, status, as_of_date, factor_trade_date,
                       signal_available_date, snapshot_id, result_count,
                       ranking_model, ranking_policy_version,
                       primary_model_coverage, ranking_fallback_reason
                from screener_evaluation_run
                where id=%s
                """,
                (screener_run_id,),
            ).fetchone()
            if run is None or run["status"] != "succeeded":
                raise ScreenerAiReviewError("候选池运行不存在或尚未成功完成")

            rows = connection.execute(
                """
                select result.rank, result.ts_code, security.name, security.industry,
                       result.composite_score, result.primary_model_score,
                       result.auxiliary_factor_score, result.factor_values,
                       result.factor_contributions, result.evidence,
                       metric.pe_ttm, metric.pb, metric.dividend_yield_ttm,
                       metric.total_market_value,
                       trend.latest_trade_date, trend.return_5d,
                       trend.return_20d, trend.return_60d,
                       trend.volatility_20,
                       quote.trade_date as intraday_trade_date,
                       quote.price as intraday_price,
                       quote.pct_change as intraday_pct_change,
                       quote.amount as intraday_amount,
                       quote.source as intraday_source,
                       quote.source_event_time, quote.received_at,
                       quote.transport_latency_ms, quote.freshness_status,
                       financial.report_period, financial.announcement_date,
                       financial.known_at, financial.quality_status,
                       financial.revenue_yoy, financial.net_profit_parent_yoy,
                       financial.roe,
                       financial.operating_cash_flow_to_net_profit,
                       financial.debt_to_assets
                from screener_evaluation_result result
                join security_master security on security.ts_code=result.ts_code
                left join daily_basic_metric metric
                  on metric.ts_code=result.ts_code
                 and metric.trade_date=%s
                 and metric.quality_status='valid'
                left join intraday_market_quote_current quote
                  on quote.ts_code=result.ts_code
                 and quote.quality_status='valid'
                left join lateral (
                    select max(history.trade_date) filter (where history.rn=1)
                               as latest_trade_date,
                           case when count(*) filter (where history.rn in (1, 6))=2
                                then (max(history.close) filter (where history.rn=1)
                                      / nullif(max(history.close) filter (where history.rn=6), 0)
                                      - 1) * 100 end as return_5d,
                           case when count(*) filter (where history.rn in (1, 21))=2
                                then (max(history.close) filter (where history.rn=1)
                                      / nullif(max(history.close) filter (where history.rn=21), 0)
                                      - 1) * 100 end as return_20d,
                           case when count(*) filter (where history.rn in (1, 61))=2
                                then (max(history.close) filter (where history.rn=1)
                                      / nullif(max(history.close) filter (where history.rn=61), 0)
                                      - 1) * 100 end as return_60d,
                           stddev_samp(history.pct_change)
                               filter (where history.rn<=20) as volatility_20
                    from (
                        select bar.trade_date, bar.close, bar.pct_change,
                               row_number() over (order by bar.trade_date desc) as rn
                        from daily_bar bar
                        where bar.ts_code=result.ts_code
                          and bar.trade_date<=%s
                          and bar.quality_status='valid'
                        order by bar.trade_date desc
                        limit 61
                    ) history
                ) trend on true
                left join lateral (
                    select report_period, announcement_date, known_at,
                           quality_status, revenue_yoy,
                           net_profit_parent_yoy, roe,
                           operating_cash_flow_to_net_profit, debt_to_assets
                    from financial_report_metric report
                    where report.ts_code=result.ts_code
                      and report.known_at<=%s
                      and report.quality_status in ('valid', 'partial')
                    order by report.report_period desc, report.known_at desc,
                             report.updated_at desc
                    limit 1
                ) financial on true
                where result.run_id=%s and result.rank<=%s
                order by result.rank
                """,
                (
                    run["factor_trade_date"],
                    run["factor_trade_date"],
                    run["as_of_date"],
                    screener_run_id,
                    SOURCE_LIMIT,
                ),
            ).fetchall()

        if not rows:
            raise ScreenerAiReviewError("候选池没有可复核的证券")

        catalog: dict[str, Any] = {}
        candidate_order: list[str] = []
        candidate_names: dict[str, dict[str, Any]] = {}
        shared_market_regime: dict[str, Any] = {}
        for raw in rows:
            row = dict(raw)
            code = str(row["ts_code"])
            candidate_order.append(code)
            candidate_names[code] = {
                "name": row["name"],
                "industry": row["industry"],
                "original_rank": int(row["rank"]),
            }
            item_evidence = _json_safe(row.get("evidence") or {})
            if not shared_market_regime and isinstance(item_evidence, dict):
                shared_market_regime = item_evidence.get("market_regime") or {}
            prefix = f"candidate.{code}"
            catalog[f"{prefix}.identity"] = candidate_names[code]
            catalog[f"{prefix}.model"] = {
                "composite_score": row.get("composite_score"),
                "primary_model_score": row.get("primary_model_score"),
                "auxiliary_factor_score": row.get("auxiliary_factor_score"),
                "factor_values": row.get("factor_values") or {},
                "factor_contributions": row.get("factor_contributions") or {},
                "challenger_scores": item_evidence.get("model_scores", {}),
            }
            catalog[f"{prefix}.trend"] = {
                "latest_trade_date": row.get("latest_trade_date"),
                "return_5d_percent": row.get("return_5d"),
                "return_20d_percent": row.get("return_20d"),
                "return_60d_percent": row.get("return_60d"),
                "volatility_20_percent": row.get("volatility_20"),
            }
            catalog[f"{prefix}.intraday"] = {
                "trade_date": row.get("intraday_trade_date"),
                "price": row.get("intraday_price"),
                "pct_change": row.get("intraday_pct_change"),
                "amount": row.get("intraday_amount"),
                "source": row.get("intraday_source"),
                "source_event_time": row.get("source_event_time"),
                "received_at": row.get("received_at"),
                "transport_latency_ms": row.get("transport_latency_ms"),
                "freshness_status": row.get("freshness_status") or "unavailable",
                "affects_original_ranking": False,
            }
            catalog[f"{prefix}.fundamental"] = {
                "valuation_trade_date": run["factor_trade_date"],
                "total_market_value": row.get("total_market_value"),
                "pe_ttm": row.get("pe_ttm"),
                "pb": row.get("pb"),
                "dividend_yield_ttm": row.get("dividend_yield_ttm"),
                "report_period": row.get("report_period"),
                "announcement_date": row.get("announcement_date"),
                "known_at": row.get("known_at"),
                "quality_status": row.get("quality_status") or "unavailable",
                "revenue_yoy": row.get("revenue_yoy"),
                "net_profit_parent_yoy": row.get("net_profit_parent_yoy"),
                "roe": row.get("roe"),
                "operating_cash_flow_to_net_profit": row.get("operating_cash_flow_to_net_profit"),
                "debt_to_assets": row.get("debt_to_assets"),
            }
            catalog[f"{prefix}.market_observations"] = {
                "restriction_reasons": item_evidence.get("restriction_reasons", []),
                "observation_signals": item_evidence.get("observation_signals", []),
                "market_evidence": item_evidence.get("market_evidence", {}),
            }

        catalog["shared.market_regime"] = shared_market_regime or {"status": "unavailable"}
        catalog["shared.policy"] = {
            "status": POLICY_EVIDENCE_STATUS,
            "boundary": "尚未接入带来源、发布日期、可用日和原文引用的政策正文，不得推断政策导向。",
        }
        return cast(
            dict[str, Any],
            _json_safe(
                {
                    "contract": "screener-ai-review-evidence.v1",
                    "screener_run_id": str(run["id"]),
                    "snapshot_id": str(run["snapshot_id"]).strip(),
                    "as_of_date": run["as_of_date"],
                    "factor_trade_date": run["factor_trade_date"],
                    "signal_available_date": run["signal_available_date"],
                    "source_candidate_count": len(candidate_order),
                    "candidate_order": candidate_order,
                    "candidate_names": candidate_names,
                    "ranking": {
                        "model": run["ranking_model"],
                        "policy_version": run["ranking_policy_version"],
                        "primary_model_coverage": run["primary_model_coverage"],
                        "fallback_reason": run["ranking_fallback_reason"],
                        "original_ranking_is_immutable": True,
                    },
                    "policy_evidence_status": POLICY_EVIDENCE_STATUS,
                    "evidence_catalog": catalog,
                    "privacy_boundary": (
                        "仅含公开证券研究证据；凭据、账户、持仓、订单、成交和个人信息未包含。"
                    ),
                    "automatic_execution_allowed": False,
                },
            ),
        )

    def _call_mimo(
        self,
        config: dict[str, Any],
        evidence: dict[str, Any],
        target_count: int,
        *,
        repair_diagnostic: str | None = None,
    ) -> ScreenerAiReviewModelPayload:
        repair_instruction = (
            "\n上次响应未通过本地契约校验："
            f"{repair_diagnostic[:300]}。这是最后一次修复机会；"
            "请压缩文字并完整重写JSON，不要解释、不要引用上次输出。"
            if repair_diagnostic
            else ""
        )
        body = {
            "model": config["model"],
            "temperature": 0.1,
            "max_tokens": 16000 if repair_diagnostic else 12000,
            "messages": [
                {"role": "system", "content": self._system_prompt()},
                {
                    "role": "user",
                    "content": (
                        f"请复核以下冻结候选证据。目标保留数量为{target_count}；"
                        "只输出JSON对象。"
                        f"{repair_instruction}\n"
                        + json.dumps(evidence, ensure_ascii=False)
                    ),
                },
            ],
            "response_format": {"type": "json_object"},
        }
        response_body = request_chat_completion(
            config,
            body,
            transport=self.transport,
            timeout=httpx.Timeout(150.0, connect=10.0),
        )
        try:
            choice = response_body["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ScreenerAiReviewError("AI模型候选复核输出被长度上限截断")
            content = response_message_content(response_body)
        except (AiModelGatewayError, KeyError, IndexError, TypeError) as exc:
            raise ScreenerAiReviewError("AI候选复核响应缺少有效正文") from exc
        clean = content.strip()
        if clean.startswith("<think>") and "</think>" in clean:
            clean = clean.split("</think>", 1)[1].strip()
        if clean.startswith("```"):
            clean = re.sub(r"^```(?:json)?\s*", "", clean)
            clean = re.sub(r"\s*```$", "", clean)
        if not clean.startswith("{"):
            object_start = clean.find("{")
            object_end = clean.rfind("}")
            if object_start >= 0 and object_end > object_start:
                clean = clean[object_start : object_end + 1]
        try:
            return ScreenerAiReviewModelPayload.model_validate_json(clean)
        except ValueError as exc:
            details: list[dict[str, Any]] = getattr(exc, "errors", lambda **_: [])(
                include_input=False,
                include_url=False,
            )
            diagnostics = "; ".join(
                (
                    f"{'.'.join(str(part) for part in item.get('loc', ())) or 'payload'}:"
                    f"{item.get('type', 'invalid')}"
                )
                for item in details[:5]
            )
            suffix = f"（{diagnostics}）" if diagnostics else ""
            raise ScreenerAiReviewError(
                f"AI模型未返回符合候选复核契约的结构化结果{suffix}"
            ) from exc

    def _review_with_bounded_repair(
        self,
        config: dict[str, Any],
        evidence: dict[str, Any],
        target_count: int,
    ) -> dict[str, Any]:
        """Retry one model-contract failure without masking the final evidence."""

        repair_diagnostic: str | None = None
        for attempt in range(MAX_MODEL_ATTEMPTS):
            try:
                payload = self._call_mimo(
                    config,
                    evidence,
                    target_count,
                    repair_diagnostic=repair_diagnostic,
                )
                return self._validate_payload(payload, evidence, target_count)
            except ScreenerAiReviewError as exc:
                if attempt + 1 >= MAX_MODEL_ATTEMPTS:
                    raise
                repair_diagnostic = str(exc)
        raise ScreenerAiReviewError("AI模型候选复核未形成有效结构化结果")

    @staticmethod
    def _validate_payload(
        payload: ScreenerAiReviewModelPayload,
        evidence: dict[str, Any],
        target_count: int,
    ) -> dict[str, Any]:
        expected_codes = list(evidence["candidate_order"])
        output_codes = [item.ts_code for item in payload.items]
        if len(output_codes) != len(set(output_codes)) or set(output_codes) != set(expected_codes):
            raise ScreenerAiReviewError("AI模型候选复核证券集合与冻结候选池不一致")

        output_text = "\n".join(
            [payload.summary]
            + [
                "\n".join(
                    [
                        item.rationale,
                        *item.positive_evidence,
                        *item.negative_evidence,
                        *item.conflicts,
                        *item.missing_evidence,
                    ]
                )
                for item in payload.items
            ]
        )
        if FORBIDDEN_ACTION.search(output_text):
            raise ScreenerAiReviewError("AI模型候选复核越过研究边界并包含交易指令")

        allowed_keys = set(evidence["evidence_catalog"])
        by_code = {item.ts_code: item for item in payload.items}
        raw_retain_order = payload.retain_order or [
            item.ts_code for item in payload.items if item.decision == "retain"
        ]
        if any(code not in by_code for code in raw_retain_order):
            raise ScreenerAiReviewError("AI模型有序保留列表包含冻结候选池之外的证券")
        unique_retain_order = list(dict.fromkeys(raw_retain_order))
        selected_order = unique_retain_order[:target_count]
        selected_codes = set(selected_order)
        truncated_codes = set(unique_retain_order[target_count:])
        normalized_items: list[dict[str, Any]] = []
        for code in expected_codes:
            item = by_code[code]
            references = list(dict.fromkeys(item.evidence_keys))
            if any(key not in allowed_keys for key in references):
                raise ScreenerAiReviewError("AI模型候选复核引用了不存在的证据键")
            own_prefix = f"candidate.{code}."
            has_own_reference = any(key.startswith(own_prefix) for key in references)
            decision = "retain" if code in selected_codes else item.decision
            confidence = item.confidence
            review_rank = None
            missing = list(item.missing_evidence)
            conflicts = list(item.conflicts)
            if code in selected_codes and item.decision != "retain":
                conflicts.append("逐项结论与有序保留列表不一致；后端以有序列表为准")
                confidence = "low"
            elif code not in selected_codes and item.decision == "retain":
                decision = "watch"
                conflicts.append("未进入有序保留列表；后端未赋予复核排名")
                confidence = "low"
            if code in truncated_codes:
                decision = "watch"
                conflicts.append("有序保留列表超过目标数量；后端按顺序截断")
                confidence = "low"
            if not has_own_reference:
                decision = "insufficient"
                missing.append("模型未引用当前证券的受控证据")

            identity = evidence["candidate_names"][code]
            normalized_items.append(
                {
                    "original_rank": int(identity["original_rank"]),
                    "review_rank": review_rank,
                    "ts_code": code,
                    "name": identity["name"],
                    "industry": identity["industry"],
                    "decision": decision,
                    "confidence": confidence,
                    "positive_evidence": item.positive_evidence,
                    "negative_evidence": item.negative_evidence,
                    "conflicts": list(dict.fromkeys(conflicts)),
                    "missing_evidence": list(dict.fromkeys(missing)),
                    "rationale": item.rationale,
                    "evidence_references": references,
                    "policy_evidence_status": POLICY_EVIDENCE_STATUS,
                }
            )

        normalized_by_code = {item["ts_code"]: item for item in normalized_items}
        retained_order = [
            code
            for code in selected_order
            if normalized_by_code[code]["decision"] == "retain"
        ]
        for review_rank, code in enumerate(retained_order, start=1):
            normalized_by_code[code]["review_rank"] = review_rank
        retained = [normalized_by_code[code] for code in retained_order]
        normalized_items.sort(
            key=lambda item: (
                0 if item["decision"] == "retain" else 1,
                item["review_rank"] or item["original_rank"],
                item["original_rank"],
            )
        )
        return {
            "summary": payload.summary,
            "retained_count": len(retained),
            "items": normalized_items,
        }

    def _persist_attempt_running(
        self,
        *,
        attempt_id: UUID,
        screener_run_id: UUID,
        target_count: int,
        candidate_fingerprint: str,
        provider: str,
        model_id: str,
        requested_at: datetime,
    ) -> None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            connection.execute(
                """
                insert into screener_ai_review_attempt_event(
                    id, attempt_id, screener_run_id, status, target_count,
                    candidate_fingerprint, provider, model_id, prompt_version,
                    occurred_at
                ) values (%s, %s, %s, 'running', %s, %s, %s, %s, %s, %s)
                """,
                (
                    uuid4(),
                    attempt_id,
                    screener_run_id,
                    target_count,
                    candidate_fingerprint,
                    provider,
                    model_id,
                    PROMPT_VERSION,
                    requested_at,
                ),
            )
            connection.commit()

    def _persist_success(
        self,
        review_id: UUID,
        attempt_id: UUID,
        evidence: dict[str, Any],
        evidence_hash: str,
        candidate_fingerprint: str,
        target_count: int,
        provider: str,
        model_id: str,
        requested_at: datetime,
        output: dict[str, Any],
        output_hash: str,
        reused_from_review_id: UUID | None = None,
    ) -> None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            connection.execute(
                """
                insert into screener_ai_review_run(
                    id, screener_run_id, status, source_candidate_count,
                    target_count, retained_count, as_of_date, factor_trade_date,
                    ranking_model, ranking_policy_version, provider, model_id,
                    prompt_version, evidence_hash, candidate_fingerprint,
                    evidence_snapshot,
                    output_hash, summary, policy_evidence_status,
                    requested_at, reused_from_review_id
                ) values (
                    %s, %s, 'succeeded', %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s
                )
                """,
                (
                    review_id,
                    evidence["screener_run_id"],
                    evidence["source_candidate_count"],
                    target_count,
                    output["retained_count"],
                    evidence["as_of_date"],
                    evidence["factor_trade_date"],
                    evidence["ranking"]["model"],
                    evidence["ranking"]["policy_version"],
                    provider,
                    model_id,
                    PROMPT_VERSION,
                    evidence_hash,
                    candidate_fingerprint,
                    Jsonb(evidence),
                    output_hash,
                    output["summary"],
                    POLICY_EVIDENCE_STATUS,
                    requested_at,
                    reused_from_review_id,
                ),
            )
            with connection.cursor() as cursor:
                cursor.executemany(
                    """
                    insert into screener_ai_review_item(
                        review_run_id, ts_code, original_rank, review_rank,
                        decision, confidence, positive_evidence,
                        negative_evidence, conflicts, missing_evidence,
                        rationale, evidence_references, policy_evidence_status
                    ) values (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s
                    )
                    """,
                    [
                        (
                            review_id,
                            item["ts_code"],
                            item["original_rank"],
                            item["review_rank"],
                            item["decision"],
                            item["confidence"],
                            Jsonb(item["positive_evidence"]),
                            Jsonb(item["negative_evidence"]),
                            Jsonb(item["conflicts"]),
                            Jsonb(item["missing_evidence"]),
                            item["rationale"],
                            Jsonb(item["evidence_references"]),
                            POLICY_EVIDENCE_STATUS,
                        )
                        for item in output["items"]
                    ],
                )
            connection.execute(
                """
                insert into screener_ai_review_attempt_event(
                    id, attempt_id, screener_run_id, review_run_id, status,
                    target_count, candidate_fingerprint, provider, model_id,
                    prompt_version, reused_from_review_id
                ) values (
                    %s, %s, %s, %s, 'succeeded', %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    uuid4(),
                    attempt_id,
                    evidence["screener_run_id"],
                    review_id,
                    target_count,
                    candidate_fingerprint,
                    provider,
                    model_id,
                    PROMPT_VERSION,
                    reused_from_review_id,
                ),
            )
            connection.commit()

    def _persist_reuse(
        self,
        *,
        review_id: UUID,
        attempt_id: UUID,
        evidence: dict[str, Any],
        evidence_hash: str,
        candidate_fingerprint: str,
        target_count: int,
        provider: str,
        model_id: str,
        requested_at: datetime,
        source_state: dict[str, Any],
    ) -> None:
        source_review_id = UUID(str(source_state["id"]))
        self._persist_success(
            review_id=review_id,
            attempt_id=attempt_id,
            evidence=evidence,
            evidence_hash=evidence_hash,
            candidate_fingerprint=candidate_fingerprint,
            target_count=target_count,
            provider=provider,
            model_id=model_id,
            requested_at=requested_at,
            output={
                "summary": source_state["summary"],
                "retained_count": source_state["retained_count"],
                "items": source_state["items"],
            },
            output_hash=str(source_state["output_hash"]),
            reused_from_review_id=source_review_id,
        )

    def _persist_failure(
        self,
        review_id: UUID,
        attempt_id: UUID,
        evidence: dict[str, Any],
        evidence_hash: str,
        candidate_fingerprint: str,
        target_count: int,
        provider: str,
        model_id: str,
        requested_at: datetime,
        exc: Exception,
    ) -> None:
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    insert into screener_ai_review_run(
                        id, screener_run_id, status, source_candidate_count,
                        target_count, retained_count, as_of_date,
                        factor_trade_date, ranking_model,
                        ranking_policy_version, provider, model_id,
                        prompt_version, evidence_hash, candidate_fingerprint,
                        evidence_snapshot,
                        policy_evidence_status, error_message, requested_at
                    ) values (
                        %s, %s, 'failed', %s, %s, 0, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    """,
                    (
                        review_id,
                        evidence["screener_run_id"],
                        evidence["source_candidate_count"],
                        target_count,
                        evidence["as_of_date"],
                        evidence["factor_trade_date"],
                        evidence["ranking"]["model"],
                        evidence["ranking"]["policy_version"],
                        provider,
                        model_id,
                        PROMPT_VERSION,
                        evidence_hash,
                        candidate_fingerprint,
                        Jsonb(evidence),
                        POLICY_EVIDENCE_STATUS,
                        _clean_error(exc),
                        requested_at,
                    ),
                )
                connection.execute(
                    """
                    insert into screener_ai_review_attempt_event(
                        id, attempt_id, screener_run_id, review_run_id,
                        status, target_count, candidate_fingerprint,
                        provider, model_id, prompt_version, error_message
                    ) values (
                        %s, %s, %s, %s, 'failed', %s, %s, %s, %s, %s, %s
                    )
                    """,
                    (
                        uuid4(),
                        attempt_id,
                        evidence["screener_run_id"],
                        review_id,
                        target_count,
                        candidate_fingerprint,
                        provider,
                        model_id,
                        PROMPT_VERSION,
                        _clean_error(exc),
                    ),
                )
                connection.commit()
        except Exception:
            # The original governed error remains authoritative if audit persistence
            # itself is unavailable.
            return

    @staticmethod
    def _reliability_state(
        connection: Any,
        model_id: str,
        prompt_version: str,
        provider: str | None = None,
    ) -> dict[str, Any]:
        attempts = connection.execute(
            """
            select status, error_message, completed_at
            from screener_ai_review_run
            where (%s is null or provider=%s)
              and model_id=%s
              and prompt_version=%s
              and reused_from_review_id is null
            order by completed_at desc
            limit %s
            """,
            (provider, provider, model_id, prompt_version, RELIABILITY_SAMPLE_SIZE),
        ).fetchall()
        succeeded_count = sum(1 for item in attempts if item["status"] == "succeeded")
        failed_count = len(attempts) - succeeded_count
        consecutive_failure_count = 0
        for item in attempts:
            if item["status"] == "succeeded":
                break
            consecutive_failure_count += 1
        success_ratio = succeeded_count / len(attempts) if attempts else 0.0
        gate_passed = (
            len(attempts) >= RELIABILITY_MINIMUM_SAMPLE_SIZE
            and success_ratio >= RELIABILITY_TARGET_SUCCESS_RATIO
            and consecutive_failure_count == 0
        )
        if gate_passed:
            reliability_status = "stable"
        elif consecutive_failure_count >= 2 or (
            len(attempts) >= RELIABILITY_MINIMUM_SAMPLE_SIZE and success_ratio < 0.70
        ):
            reliability_status = "degraded"
        else:
            reliability_status = "observing"
        latest_attempt = attempts[0] if attempts else None
        return {
            "status": reliability_status,
            "sample_size": len(attempts),
            "succeeded_count": succeeded_count,
            "failed_count": failed_count,
            "consecutive_failure_count": consecutive_failure_count,
            "success_ratio": round(success_ratio, 6),
            "target_success_ratio": RELIABILITY_TARGET_SUCCESS_RATIO,
            "minimum_sample_size": RELIABILITY_MINIMUM_SAMPLE_SIZE,
            "last_attempt_status": (
                latest_attempt["status"] if latest_attempt is not None else None
            ),
            "last_attempt_at": (
                latest_attempt["completed_at"] if latest_attempt is not None else None
            ),
            "last_error": (
                latest_attempt["error_message"]
                if latest_attempt is not None and latest_attempt["status"] == "failed"
                else None
            ),
            "gate_passed": gate_passed,
            "version_scope": f"{model_id} · {prompt_version}",
        }

    @staticmethod
    def _load_state(connection: Any, review_id: UUID) -> dict[str, Any]:
        run = connection.execute(
            """
            select *
            from screener_ai_review_run
            where id=%s and status='succeeded'
            """,
            (review_id,),
        ).fetchone()
        if run is None:
            raise ScreenerAiReviewError("AI候选复核运行不存在或尚未成功完成")
        rows = connection.execute(
            """
            select item.*, security.name, security.industry
            from screener_ai_review_item item
            join security_master security on security.ts_code=item.ts_code
            where item.review_run_id=%s
            order by case item.decision when 'retain' then 0 else 1 end,
                     item.review_rank nulls last, item.original_rank
            """,
            (review_id,),
        ).fetchall()
        reliability = ScreenerAiReviewService._reliability_state(
            connection,
            str(run["model_id"]),
            str(run["prompt_version"]),
            str(run["provider"]),
        )
        return {
            "id": run["id"],
            "screener_run_id": run["screener_run_id"],
            "status": "succeeded",
            "source_candidate_count": run["source_candidate_count"],
            "target_count": run["target_count"],
            "retained_count": run["retained_count"],
            "as_of_date": run["as_of_date"],
            "factor_trade_date": run["factor_trade_date"],
            "ranking_model": run["ranking_model"],
            "ranking_policy_version": run["ranking_policy_version"],
            "provider": run["provider"],
            "model_id": run["model_id"],
            "prompt_version": run["prompt_version"],
            "evidence_hash": str(run["evidence_hash"]).strip(),
            "candidate_fingerprint": (
                str(run["candidate_fingerprint"]).strip()
                if run["candidate_fingerprint"] is not None
                else None
            ),
            "output_hash": str(run["output_hash"]).strip(),
            "summary": run["summary"],
            "policy_evidence_status": run["policy_evidence_status"],
            "requested_at": run["requested_at"],
            "completed_at": run["completed_at"],
            "reused_from_review_id": run["reused_from_review_id"],
            "items": [
                {
                    "original_rank": row["original_rank"],
                    "review_rank": row["review_rank"],
                    "ts_code": row["ts_code"],
                    "name": row["name"],
                    "industry": row["industry"],
                    "decision": row["decision"],
                    "confidence": row["confidence"],
                    "positive_evidence": row["positive_evidence"],
                    "negative_evidence": row["negative_evidence"],
                    "conflicts": row["conflicts"],
                    "missing_evidence": row["missing_evidence"],
                    "rationale": row["rationale"],
                    "evidence_references": row["evidence_references"],
                    "policy_evidence_status": row["policy_evidence_status"],
                }
                for row in rows
            ],
            "reliability": reliability,
            "manual_only": True,
            "automatic_execution_allowed": False,
            "result_boundary": RESULT_BOUNDARY,
        }

    @staticmethod
    def _system_prompt() -> str:
        return (
            "你是九章智研智能选股的受控证据复核器，不是收益预测模型。"
            "只能使用输入evidence_catalog中的证据，不得联网、不得补充新闻、政策或常识事实。"
            "必须为candidate_order中的每只证券返回且只返回一个items对象，不得新增、遗漏或重复证券。"
            "decision只能是retain、watch、drop、insufficient；confidence只能是high、medium、low。"
            "顶层retain_order必须是按人工核验优先级排列的证券代码数组，数量不得超过用户目标；"
            "不要填写review_rank，连续排名由服务端根据retain_order确定性生成。"
            "每只证券的evidence_keys至少引用一个candidate.<证券代码>.开头的真实键，可同时引用shared.market_regime或shared.policy。"
            "政策证据状态为unavailable时必须写入缺失项，不得推断政策利好或利空。"
            "不得输出买入、卖出、加减仓、目标价、仓位、下单、止盈止损、收益承诺、自动调参或模型升级建议。"
            "原始量化排名不可修改；review_rank只是本次人工核验优先级。"
            "只输出严格JSON：顶层含summary、retain_order和items；每个item仅含ts_code、decision、confidence、"
            "positive_evidence、negative_evidence、conflicts、missing_evidence、rationale、evidence_keys。"
            "其中四个evidence/conflicts字段和evidence_keys即使为空也必须使用JSON数组，不得输出字符串。"
            "summary必须是字符串；不得输出或沿用原始排名作为复核排名。"
            "summary不超过120字；每个证据数组最多2项、每项不超过30字；rationale不超过80字。"
            "使用简洁、审慎、可核查的中文。"
        )
