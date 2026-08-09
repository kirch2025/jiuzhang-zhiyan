import hashlib
import json
import re
from typing import Any
from uuid import UUID, uuid4

import httpx

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .schemas import (
    StrategyAnalysisPayload,
    StrategyAnalysisScope,
    StrategyAnalysisState,
    StrategyEvidenceReference,
)

PROMPT_VERSION = "jz-strategy-analysis-v1.0.0"
FORBIDDEN_RECOMMENDATION = re.compile(
    r"(买入|卖出|加仓|减仓|目标价|下单|自动调参|升级\s*LightGBM)",
    re.IGNORECASE,
)

RUN_TABLES = {
    "executable_run": "executable_portfolio_model_run",
    "terminal_run": "terminal_position_resolution_run",
    "nav_run": "portfolio_nav_run",
    "broker_run": "broker_execution_run",
    "advancement_run": "forward_advancement_run",
    "shadow_run": "forward_shadow_run",
    "risk_run": "risk_monitor_run",
    "stability_run": "forward_stability_run",
}

SCOPE_RUN_KEYS: dict[StrategyAnalysisScope, tuple[str, ...]] = {
    "overview": (
        "executable_run",
        "advancement_run",
        "risk_run",
        "stability_run",
    ),
    "execution": ("terminal_run", "nav_run", "broker_run"),
    "forward": ("advancement_run", "shadow_run", "broker_run"),
    "risk": ("risk_run",),
    "stability": ("stability_run",),
    "audit": ("executable_run",),
}

SOURCE_NAMES = {key: f"PostgreSQL · {table}" for key, table in RUN_TABLES.items()}
SOURCE_NAMES.update(
    {
        "broker_daily_recent": "PostgreSQL · broker_execution_daily",
        "advancement_daily": "PostgreSQL · forward_advancement_daily_gate",
        "risk_daily_recent": "PostgreSQL · risk_monitor_daily",
        "risk_alert_summary": "PostgreSQL · risk_monitor_alert",
        "stability_periods": "PostgreSQL · forward_stability_period",
        "stability_drifts": "PostgreSQL · forward_stability_drift",
        "executable_metrics": "PostgreSQL · executable_portfolio_period_metric",
        "executable_rebalances_recent": ("PostgreSQL · executable_portfolio_rebalance_evaluation"),
    }
)


class StrategyAiError(RuntimeError):
    """Raised when evidence collection or MiMo analysis cannot complete safely."""


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _evidence_hash(evidence: dict[str, Any]) -> str:
    canonical = json.dumps(
        evidence,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _latest_payload(connection: Any, key: str) -> dict[str, Any]:
    table = RUN_TABLES[key]
    row = connection.execute(
        f"""
        select to_jsonb(run) as payload
        from {table} run
        order by started_at desc
        limit 1
        """
    ).fetchone()
    if row is None:
        return {}
    payload = _json_safe(row["payload"])
    return payload if isinstance(payload, dict) else {}


def _payload_rows(connection: Any, query: str) -> list[dict[str, Any]]:
    rows = connection.execute(query).fetchall()
    payloads = [_json_safe(row["payload"]) for row in rows]
    return [payload for payload in payloads if isinstance(payload, dict)]


class StrategyAiService:
    def __init__(
        self,
        store: EncryptedBootstrapStore,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.store = store
        self.transport = transport

    def collect_evidence(self, scope: StrategyAnalysisScope) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            datasets: dict[str, Any] = {
                key: _latest_payload(connection, key) for key in SCOPE_RUN_KEYS[scope]
            }
            if scope == "execution":
                datasets["broker_daily_recent"] = _payload_rows(
                    connection,
                    """
                    with latest as (
                        select id from broker_execution_run
                        where status='succeeded'
                        order by completed_at desc limit 1
                    )
                    select jsonb_build_object(
                        'trade_date', daily.trade_date,
                        'closing_cash', daily.closing_cash,
                        'observable_nav', daily.observable_nav,
                        'zero_recovery_stress_nav',
                            daily.zero_recovery_stress_nav,
                        'governed_nav', daily.governed_nav,
                        'position_count', daily.position_count,
                        'executed_order_count', daily.executed_order_count,
                        'rejected_order_count', daily.rejected_order_count,
                        'valuation_status', daily.valuation_status
                    ) as payload
                    from broker_execution_daily daily
                    join latest on latest.id=daily.run_id
                    order by daily.trade_date desc
                    limit 40
                    """,
                )
            elif scope == "forward":
                datasets["advancement_daily"] = _payload_rows(
                    connection,
                    """
                    with latest as (
                        select id from forward_advancement_run
                        where status='succeeded'
                        order by completed_at desc limit 1
                    )
                    select jsonb_build_object(
                        'trade_date', gate.trade_date,
                        'daily_bar_ready', gate.daily_bar_ready,
                        'factor_ready', gate.factor_ready,
                        'frozen_score_ready', gate.frozen_score_ready,
                        'price_limit_ready', gate.price_limit_ready,
                        'st_status_ready', gate.st_status_ready,
                        'tradeability_ready', gate.tradeability_ready,
                        'full_input_ready', gate.full_input_ready,
                        'is_rebalance_signal', gate.is_rebalance_signal,
                        'blocking_reasons', gate.blocking_reasons
                    ) as payload
                    from forward_advancement_daily_gate gate
                    join latest on latest.id=gate.run_id
                    order by gate.trade_date
                    limit 120
                    """,
                )
            elif scope == "risk":
                datasets["risk_daily_recent"] = _payload_rows(
                    connection,
                    """
                    with latest as (
                        select id from risk_monitor_run
                        where status='succeeded'
                        order by completed_at desc limit 1
                    )
                    select jsonb_build_object(
                        'trade_date', daily.trade_date,
                        'observation_regime', daily.observation_regime,
                        'observable_return', daily.observable_return,
                        'universe_equal_weight_return',
                            daily.universe_equal_weight_return,
                        'active_return', daily.active_return,
                        'volatility_20_annualized',
                            daily.volatility_20_annualized,
                        'tracking_error_60_annualized',
                            daily.tracking_error_60_annualized,
                        'beta_60', daily.beta_60,
                        'drawdown', daily.drawdown,
                        'cash_weight', daily.cash_weight,
                        'maximum_security_weight',
                            daily.maximum_security_weight,
                        'top10_weight', daily.top10_weight,
                        'factor_coverage_weight',
                            daily.factor_coverage_weight,
                        'alert_count', daily.alert_count
                    ) as payload
                    from risk_monitor_daily daily
                    join latest on latest.id=daily.run_id
                    order by daily.trade_date desc
                    limit 60
                    """,
                )
                datasets["risk_alert_summary"] = _payload_rows(
                    connection,
                    """
                    with latest as (
                        select id from risk_monitor_run
                        where status='succeeded'
                        order by completed_at desc limit 1
                    )
                    select jsonb_build_object(
                        'alert_code', alert.alert_code,
                        'severity', alert.severity,
                        'alert_count', count(*),
                        'first_trade_date', min(alert.trade_date),
                        'latest_trade_date', max(alert.trade_date)
                    ) as payload
                    from risk_monitor_alert alert
                    join latest on latest.id=alert.run_id
                    group by alert.alert_code, alert.severity
                    order by alert.severity, alert.alert_code
                    """,
                )
            elif scope == "stability":
                datasets["stability_periods"] = _payload_rows(
                    connection,
                    """
                    with latest as (
                        select id from forward_stability_run
                        where status='succeeded'
                        order by completed_at desc limit 1
                    )
                    select to_jsonb(period) - 'run_id' as payload
                    from forward_stability_period period
                    join latest on latest.id=period.run_id
                    order by period.frequency, period.period_index
                    """,
                )
                datasets["stability_drifts"] = _payload_rows(
                    connection,
                    """
                    with latest as (
                        select id from forward_stability_run
                        where status='succeeded'
                        order by completed_at desc limit 1
                    )
                    select to_jsonb(drift) - 'run_id' as payload
                    from forward_stability_drift drift
                    join latest on latest.id=drift.run_id
                    order by drift.breach desc,
                        abs(drift.normalized_shift) desc nulls last
                    """,
                )
            elif scope == "audit":
                datasets["executable_metrics"] = _payload_rows(
                    connection,
                    """
                    with latest as (
                        select id from executable_portfolio_model_run
                        where status='succeeded'
                        order by completed_at desc limit 1
                    )
                    select to_jsonb(metric) - 'run_id' as payload
                    from executable_portfolio_period_metric metric
                    join latest on latest.id=metric.run_id
                    order by metric.fold_start
                    """,
                )
                datasets["executable_rebalances_recent"] = _payload_rows(
                    connection,
                    """
                    with latest as (
                        select id from executable_portfolio_model_run
                        where status='succeeded'
                        order by completed_at desc limit 1
                    )
                    select jsonb_build_object(
                        'signal_trade_date', item.signal_trade_date,
                        'execution_trade_date', item.execution_trade_date,
                        'selected_count', item.selected_count,
                        'executed_sell_count', item.executed_sell_count,
                        'blocked_sell_count', item.blocked_sell_count,
                        'executed_buy_count', item.executed_buy_count,
                        'blocked_buy_count', item.blocked_buy_count,
                        'one_way_turnover', item.one_way_turnover,
                        'net_return', item.net_return,
                        'evaluable', item.evaluable
                    ) as payload
                    from executable_portfolio_rebalance_evaluation item
                    join latest on latest.id=item.run_id
                    order by item.signal_trade_date desc
                    limit 24
                    """,
                )

        cutoff = self._data_cutoff(datasets)
        references = self._references(datasets, cutoff)
        return {
            "scope": scope,
            "data_cutoff": cutoff,
            "datasets": datasets,
            "references": [item.model_dump(mode="json") for item in references],
            "guardrails": [
                "不得修改任何模型治理状态或门禁结论",
                "不得自动调参、重训或升级LightGBM",
                "不得创建买卖指令、目标价或仓位建议",
                "事实、研究假设和建议必须分开",
                "每项判断必须引用当前证据键",
            ],
        }

    def latest(self, scope: StrategyAnalysisScope) -> StrategyAnalysisState | None:
        evidence = self.collect_evidence(scope)
        current_hash = _evidence_hash(evidence)
        with open_database(self.store) as connection:
            apply_migrations(connection)
            row = connection.execute(
                """
                select *
                from strategy_ai_analysis
                where scope=%s and status='succeeded'
                order by requested_at desc
                limit 1
                """,
                (scope,),
            ).fetchone()
        if row is None:
            return None
        return self._state(row, stale=str(row["evidence_hash"]) != current_hash)

    def generate(
        self,
        scope: StrategyAnalysisScope,
        *,
        regenerate: bool,
    ) -> StrategyAnalysisState:
        evidence = self.collect_evidence(scope)
        evidence_hash = _evidence_hash(evidence)
        config = self.store.raw_ai_model()
        if config is None:
            raise StrategyAiError("小米MiMo尚未配置")

        with open_database(self.store) as connection:
            apply_migrations(connection)
            if not regenerate:
                existing = connection.execute(
                    """
                    select *
                    from strategy_ai_analysis
                    where scope=%s and evidence_hash=%s
                      and status='succeeded'
                    order by requested_at desc
                    limit 1
                    """,
                    (scope, evidence_hash),
                ).fetchone()
                if existing is not None:
                    return self._state(existing, stale=False)

            analysis_id = uuid4()
            connection.execute(
                """
                insert into strategy_ai_analysis(
                    id, scope, status, evidence_hash, evidence_snapshot,
                    provider, model_id, prompt_version
                )
                values (%s, %s, 'running', %s, %s::jsonb, 'mimo', %s, %s)
                """,
                (
                    analysis_id,
                    scope,
                    evidence_hash,
                    json.dumps(evidence, ensure_ascii=False),
                    config["model"],
                    PROMPT_VERSION,
                ),
            )
            connection.commit()

        try:
            analysis = self._call_mimo(config, evidence)
        except Exception as exc:
            self._mark_failed(analysis_id, exc)
            if isinstance(exc, StrategyAiError):
                raise
            raise StrategyAiError("MiMo研究解读生成失败") from exc

        with open_database(self.store) as connection:
            row = connection.execute(
                """
                update strategy_ai_analysis
                set status='succeeded', analysis_result=%s::jsonb,
                    completed_at=clock_timestamp()
                where id=%s
                returning *
                """,
                (
                    json.dumps(analysis.model_dump(mode="json"), ensure_ascii=False),
                    analysis_id,
                ),
            ).fetchone()
            connection.commit()
        if row is None:
            raise StrategyAiError("AI解读审计记录保存失败")
        return self._state(row, stale=False)

    def _call_mimo(
        self,
        config: dict[str, Any],
        evidence: dict[str, Any],
    ) -> StrategyAnalysisPayload:
        allowed_keys = set(evidence["datasets"])
        payload = {
            "model": config["model"],
            "temperature": 0.2,
            "max_tokens": 2800,
            "messages": [
                {
                    "role": "system",
                    "content": self._system_prompt(),
                },
                {
                    "role": "user",
                    "content": (
                        "请解析以下九章智研冻结证据快照。只输出JSON对象。\n"
                        + json.dumps(evidence, ensure_ascii=False)
                    ),
                },
            ],
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {config['api_key']}",
            "api-key": config["api_key"],
            "Content-Type": "application/json",
        }
        endpoint = f"{str(config['base_url']).rstrip('/')}/chat/completions"
        with httpx.Client(
            transport=self.transport,
            timeout=httpx.Timeout(50.0, connect=10.0),
        ) as client:
            response = client.post(endpoint, headers=headers, json=payload)
            if response.status_code == 400:
                payload.pop("response_format")
                response = client.post(endpoint, headers=headers, json=payload)
            response.raise_for_status()
            body = response.json()
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise StrategyAiError("MiMo响应缺少有效正文") from exc
        if not isinstance(content, str):
            raise StrategyAiError("MiMo响应正文格式无效")
        return self._parse_analysis(content, allowed_keys)

    @staticmethod
    def _parse_analysis(
        content: str,
        allowed_keys: set[str],
    ) -> StrategyAnalysisPayload:
        clean = content.strip()
        if clean.startswith("```"):
            clean = re.sub(r"^```(?:json)?\s*", "", clean)
            clean = re.sub(r"\s*```$", "", clean)
        try:
            parsed = StrategyAnalysisPayload.model_validate_json(clean)
        except ValueError as exc:
            raise StrategyAiError("MiMo未返回符合契约的结构化解读") from exc

        for field in (
            "facts",
            "anomalies",
            "hypotheses",
            "risks",
            "recommendations",
            "limitations",
        ):
            items = getattr(parsed, field)
            verified = []
            for item in items:
                item.evidence_keys = [key for key in item.evidence_keys if key in allowed_keys]
                if not item.evidence_keys:
                    continue
                if field == "recommendations" and FORBIDDEN_RECOMMENDATION.search(item.text):
                    continue
                verified.append(item)
            setattr(parsed, field, verified)
        return parsed

    @staticmethod
    def _system_prompt() -> str:
        return (
            "你是九章智研的受控量化研究解释器。"
            "你只能依据输入的PostgreSQL证据，不得补充未提供的数据。"
            "事实、异常、研究假设、风险和建议必须分开；"
            "每个条目必须在evidence_keys中引用输入datasets的键。"
            "不得给出买卖、目标价、仓位、自动调参、模型升级或收益承诺。"
            "内部等权代理不得称为官方指数，主动观察差不得称为Alpha。"
            "输出严格为JSON，字段为summary、facts、anomalies、hypotheses、"
            "risks、recommendations、limitations。除summary外每个字段是对象数组，"
            "对象只含text和evidence_keys。使用简洁、审慎的中文。"
        )

    @staticmethod
    def _data_cutoff(datasets: dict[str, Any]) -> str | None:
        candidates = [
            datasets.get("stability_run", {}).get("forward_end"),
            datasets.get("risk_run", {}).get("evaluation_end"),
            datasets.get("advancement_run", {}).get("requested_end"),
            datasets.get("broker_run", {}).get("evaluation_end"),
            datasets.get("nav_run", {}).get("evaluation_end"),
            datasets.get("executable_run", {}).get("evaluation_end"),
        ]
        values = [str(value) for value in candidates if value]
        return max(values) if values else None

    @staticmethod
    def _references(
        datasets: dict[str, Any],
        cutoff: str | None,
    ) -> list[StrategyEvidenceReference]:
        references = []
        for key in datasets:
            payload = datasets[key]
            run_id = None
            if isinstance(payload, dict):
                run_id = payload.get("id") or payload.get("run_id")
            references.append(
                StrategyEvidenceReference(
                    key=key,
                    source=SOURCE_NAMES[key],
                    run_id=str(run_id) if run_id else None,
                    data_cutoff=cutoff,
                )
            )
        return references

    def _state(self, row: dict[str, Any], *, stale: bool) -> StrategyAnalysisState:
        evidence = _json_safe(row["evidence_snapshot"])
        return StrategyAnalysisState(
            id=row["id"],
            scope=row["scope"],
            status="succeeded",
            evidence_hash=str(row["evidence_hash"]),
            provider="mimo",
            model_id=row["model_id"],
            prompt_version=row["prompt_version"],
            data_cutoff=evidence.get("data_cutoff"),
            generated_at=row["completed_at"] or row["requested_at"],
            stale=stale,
            analysis=StrategyAnalysisPayload.model_validate(_json_safe(row["analysis_result"])),
            references=[
                StrategyEvidenceReference.model_validate(item)
                for item in evidence.get("references", [])
            ],
        )

    def _mark_failed(self, analysis_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update strategy_ai_analysis
                    set status='failed', error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (str(exc)[:2000], analysis_id),
                )
                connection.commit()
        except Exception:
            return
