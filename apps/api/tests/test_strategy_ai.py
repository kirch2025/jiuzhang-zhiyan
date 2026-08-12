import json

import httpx
import pytest

from app.config_store import EncryptedBootstrapStore
from app.security_ai_service import (
    DEEP_NARRATIVE_CHAR_LIMIT,
    DEEP_REQUEST_TIMEOUT_SECONDS,
    SecurityAiService,
    _build_comprehensive_rating,
)
from app.strategy_ai_service import StrategyAiError, StrategyAiService


def test_strategy_ai_requires_cited_structured_output() -> None:
    content = json.dumps(
        {
            "summary": "当前仍处于前瞻样本累计阶段。",
            "facts": [
                {
                    "text": "前瞻样本尚未达到最低判断门槛。",
                    "evidence_keys": ["stability_run"],
                },
                {
                    "text": "没有证据的内容应被丢弃。",
                    "evidence_keys": ["unknown_source"],
                },
            ],
            "anomalies": [],
            "hypotheses": [],
            "risks": [],
            "recommendations": [
                {
                    "text": "继续冻结参数并积累样本。",
                    "evidence_keys": ["stability_run"],
                },
                {
                    "text": "建议立即买入。",
                    "evidence_keys": ["stability_run"],
                },
            ],
            "limitations": [
                {
                    "text": "当前样本量不足。",
                    "evidence_keys": ["stability_run"],
                }
            ],
        },
        ensure_ascii=False,
    )

    parsed = StrategyAiService._parse_analysis(
        f"```json\n{content}\n```",
        {"stability_run"},
    )

    assert len(parsed.facts) == 1
    assert len(parsed.recommendations) == 1
    assert parsed.recommendations[0].text == "继续冻结参数并积累样本。"
    assert parsed.facts[0].evidence_keys == ["stability_run"]


def test_strategy_ai_calls_mimo_with_structured_evidence(tmp_path) -> None:
    analysis = {
        "summary": "样本仍在累计。",
        "facts": [
            {
                "text": "证据状态为accumulating。",
                "evidence_keys": ["stability_run"],
            }
        ],
        "anomalies": [],
        "hypotheses": [],
        "risks": [],
        "recommendations": [],
        "limitations": [],
    }

    def respond(request: httpx.Request) -> httpx.Response:
        request_body = json.loads(request.content)
        assert request.url.path.endswith("/chat/completions")
        assert request_body["temperature"] == 0.2
        assert "stability_run" in request_body["messages"][1]["content"]
        assert request.headers["authorization"] == "Bearer protected-test-key"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": json.dumps(analysis, ensure_ascii=False)}}
                ]
            },
        )

    service = StrategyAiService(
        EncryptedBootstrapStore(tmp_path, "rT5h3W2sIYdlZuifVLsYMs62DKX2Jc8N-6VEs24E-YA="),
        transport=httpx.MockTransport(respond),
    )
    parsed = service._call_mimo(
        {
            "base_url": "https://token-plan-cn.xiaomimimo.com/v1",
            "model": "mimo-v2.5-pro",
            "api_key": "protected-test-key",
        },
        {
            "scope": "stability",
            "datasets": {"stability_run": {"governance_status": "accumulating"}},
        },
    )

    assert parsed.summary == "样本仍在累计。"
    assert parsed.facts[0].evidence_keys == ["stability_run"]


def test_security_ai_prompt_enforces_research_boundary() -> None:
    prompt = SecurityAiService._system_prompt()

    assert "PostgreSQL" in prompt
    assert "因子暴露" in prompt
    assert "不得给出买卖" in prompt
    assert "目标价" in prompt
    assert "每个条目必须" in prompt


def test_security_deep_prompt_requires_cross_evidence_and_bounded_output() -> None:
    prompt = SecurityAiService._system_prompt("deep")

    assert "唯一的个股综合研判模式" in prompt
    assert "不得按六个栏目逐项复述" in prompt
    assert "内部思维链" in prompt
    assert "deep_adjudication" in prompt
    assert "至少两个不同证据键" in prompt
    assert "1800至3600" in prompt
    assert "report_sections" in prompt
    assert "模型不得输出、推测、修改或覆盖星级" in prompt
    assert "即使是否定说明也不得出现" in prompt


def test_security_deep_call_reserves_full_json_budget_and_rejects_truncation(
    tmp_path,
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        request_body = json.loads(request.content)
        assert request_body["max_tokens"] == 7200
        assert request.extensions["timeout"]["read"] == DEEP_REQUEST_TIMEOUT_SECONDS
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {"content": '{"mode":"deep","summary":"被截断'},
                    }
                ]
            },
        )

    service = SecurityAiService(
        EncryptedBootstrapStore(
            tmp_path,
            "rT5h3W2sIYdlZuifVLsYMs62DKX2Jc8N-6VEs24E-YA=",
        ),
        transport=httpx.MockTransport(respond),
    )

    with pytest.raises(StrategyAiError, match="长度上限截断"):
        service._call_security_mimo(
            {
                "base_url": "https://token-plan-cn.xiaomimimo.com/v1",
                "model": "mimo-v2.5-pro",
                "api_key": "protected-test-key",
            },
            {"datasets": {}, "deep_adjudication": {}},
            "deep",
        )


def test_security_deep_call_retries_once_after_contract_failure(
    tmp_path,
    monkeypatch,
) -> None:
    requests: list[dict] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        content = "invalid-contract" if len(requests) == 1 else "valid-contract"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": content},
                    }
                ]
            },
        )

    def parse(content: str, _evidence: dict):
        if content == "invalid-contract":
            raise StrategyAiError("MiMo未返回符合深度综合研判契约的结构化结果")
        return "parsed-contract"

    monkeypatch.setattr(SecurityAiService, "_parse_deep_analysis", staticmethod(parse))
    service = SecurityAiService(
        EncryptedBootstrapStore(
            tmp_path,
            "rT5h3W2sIYdlZuifVLsYMs62DKX2Jc8N-6VEs24E-YA=",
        ),
        transport=httpx.MockTransport(respond),
    )

    result = service._call_security_mimo(
        {
            "base_url": "https://token-plan-cn.xiaomimimo.com/v1",
            "model": "mimo-v2.5-pro",
            "api_key": "protected-test-key",
        },
        {"datasets": {}, "deep_adjudication": {}},
        "deep",
    )

    assert result == "parsed-contract"
    assert len(requests) == 2
    assert requests[1]["temperature"] == 0.1
    assert "未通过结构化契约验收" in requests[1]["messages"][-1]["content"]


def test_security_deep_parser_enforces_adjudication_and_cross_evidence() -> None:
    dimension_keys = [
        "price_and_volume",
        "capital_and_orderbook",
        "peer_and_index",
        "factor_portrait",
        "technical_position",
        "events_and_data",
    ]
    content = {
        "mode": "deep",
        "summary": "走势向上但资金与同业尚未形成一致确认。",
        "overall_state": "分化观察",
        "confidence": "high",
        "consensus_label": "模型不得自行决定此字段",
        "key_conflict": "价格与资金方向相反。",
        "invalidation_condition": "价格趋势或资金方向发生改变。",
        "dimensions": [
            {
                "key": key,
                "label": "模型标签",
                "state": "模型状态",
                "strength": "strong",
                "role": "support",
                "freshness": "current",
                "summary": f"{key}维度的解释。",
                "evidence_keys": [key],
            }
            for key in dimension_keys
        ],
        "logic_chain": [
            {
                "text": "价格趋势与资金方向发生分化。",
                "evidence_keys": ["price_and_volume", "capital_and_orderbook"],
            },
            {
                "text": "同业相对表现未确认价格趋势。",
                "evidence_keys": ["price_and_volume", "peer_and_index"],
            },
        ],
        "conflicts": [
            {
                "text": "价格与资金冲突。",
                "evidence_keys": ["price_and_volume", "capital_and_orderbook"],
            }
        ],
        "scenarios": [
            {
                "name": name,
                "trigger": "价格与资金出现同向变化。",
                "confirmation": "同业相对表现同步确认。",
                "invalidation": "任一方向证据反转。",
                "evidence_keys": ["price_and_volume", "capital_and_orderbook"],
            }
            for name in ("偏强情景", "中性情景", "偏弱情景")
        ],
        "risks": [
            {"text": "资金方向尚未确认。", "evidence_keys": ["capital_and_orderbook"]}
        ],
        "next_checks": [
            {"text": "核验后续资金与价格是否同向。", "evidence_keys": ["capital_and_orderbook"]}
        ],
        "limitations": [
            {"text": "盘口快照不可用。", "evidence_keys": ["capital_and_orderbook"]}
        ],
        "report_sections": [
            {
                "key": "core_evidence",
                "title": "基础数据与图形归纳",
                "summary": "价格、成交与技术证据存在分化。",
                "evidence_keys": ["price_and_volume", "technical_position"],
            },
            {
                "key": "market_context",
                "title": "当下市场大势结合",
                "summary": "市场状态与同业表现尚未形成一致确认。",
                "evidence_keys": ["market_regime", "peer_and_index"],
            },
            {
                "key": "deep_reasoning",
                "title": "深度研判与逻辑推演",
                "summary": "核心矛盾在于价格趋势缺少资金确认。",
                "evidence_keys": ["price_and_volume", "capital_and_orderbook"],
            },
        ],
    }
    evidence = {
        "datasets": {
            key: {}
            for key in [
                *dimension_keys,
                "tradeability_snapshot",
                "market_regime",
                "quant_research_rating",
            ]
        },
        "deep_adjudication": {
            "confidence_ceiling": "medium",
            "consensus_label": "2/3个方向维度同向 · 六维完整5/6",
            "dimensions": [
                {
                    "key": key,
                    "label": f"规则-{key}",
                    "state": f"规则状态-{key}",
                    "strength": "moderate",
                    "role": "conflict" if key == "capital_and_orderbook" else "support",
                    "availability": "unavailable" if key == "events_and_data" else "available",
                }
                for key in dimension_keys
            ],
            "quantitative_rating": {
                "status": "rated",
                "stars": 4,
                "label": "偏多 / 人工关注",
                "base_label": "买入",
                "confidence": "medium",
                "data_completeness_pct": 86,
                "tradeability_status": "research_only",
                "effective_date": "2026-08-10",
                "cap_reasons": [],
                "methodology": "冻结模型评级并接受证据上限约束。",
                "boundary": "仅用于研究，不构成交易指令。",
            },
        },
    }

    parsed = SecurityAiService._parse_deep_analysis(
        json.dumps(content, ensure_ascii=False), evidence
    )

    assert parsed.confidence == "medium"
    assert parsed.consensus_label == "2/3个方向维度同向 · 六维完整5/6"
    assert parsed.dimensions[1].role == "conflict"
    assert parsed.dimensions[-1].freshness == "unavailable"
    assert all(len(item.evidence_keys) >= 2 for item in parsed.logic_chain)
    assert parsed.quantitative_rating is not None
    assert parsed.quantitative_rating.stars == 4
    assert {item.key for item in parsed.report_sections} == {
        "core_evidence",
        "market_context",
        "deep_reasoning",
    }

    boundary_drifted = json.loads(json.dumps(content, ensure_ascii=False))
    boundary_drifted["summary"] = "价格证据偏强。建议买入。资金证据仍需核验。"
    boundary_drifted["dimensions"][0]["summary"] = "趋势改善。可以加仓。成交尚待确认。"
    boundary_drifted["report_sections"][0]["summary"] = (
        "价格与成交同步改善。建议买入。技术位置仍需后续确认。"
    )
    boundary_drifted["scenarios"][0]["trigger"] = "量价同向。可以加仓。"

    boundary_safe = SecurityAiService._parse_deep_analysis(
        json.dumps(boundary_drifted, ensure_ascii=False), evidence
    )

    assert boundary_safe.summary == "价格证据偏强。资金证据仍需核验。"
    assert boundary_safe.dimensions[0].summary == "趋势改善。成交尚待确认。"
    assert boundary_safe.report_sections[0].summary == (
        "价格与成交同步改善。技术位置仍需后续确认。"
    )
    assert boundary_safe.scenarios[0].trigger == "量价同向。"
    assert all(
        forbidden not in text
        for forbidden in ("买入", "卖出", "加仓", "减仓", "目标价", "下单")
        for text in (
            boundary_safe.summary,
            *(item.summary for item in boundary_safe.dimensions),
            *(item.summary for item in boundary_safe.report_sections),
            *(scenario.trigger for scenario in boundary_safe.scenarios),
            *(scenario.confirmation for scenario in boundary_safe.scenarios),
            *(scenario.invalidation for scenario in boundary_safe.scenarios),
        )
    )

    drifted = json.loads(json.dumps(content, ensure_ascii=False))
    for dimension in drifted["dimensions"]:
        dimension["freshness"] = "当日"
    for field in ("logic_chain", "conflicts", "risks", "next_checks", "limitations"):
        drifted[field] = [
            f"{item['text']}（{'、'.join(item['evidence_keys'])}）"
            for item in drifted[field]
        ]
    drifted["report_sections"] = {
        item["key"]: item["summary"] for item in drifted["report_sections"]
    }

    repaired = SecurityAiService._parse_deep_analysis(
        json.dumps(drifted, ensure_ascii=False), evidence
    )

    assert len(repaired.logic_chain) == 2
    assert repaired.dimensions[0].freshness == "current"
    assert {item.key for item in repaired.report_sections} == {
        "core_evidence",
        "market_context",
        "deep_reasoning",
    }

    del drifted["report_sections"]
    evidence["deep_adjudication"]["market_context"] = {
        "status": "ready",
        "trade_date": "2026-08-07",
        "temperature_score": "46.9",
        "temperature_label": "均衡",
        "advancers": 2559,
        "decliners": 2794,
        "flat": 179,
        "median_pct_change": "-0.13",
        "policy_evidence_boundary": "未接入可追溯政策正文。",
    }
    fallback_sections = SecurityAiService._parse_deep_analysis(
        json.dumps(drifted, ensure_ascii=False), evidence
    ).report_sections

    assert len(fallback_sections) == 3
    assert "市场温度46.9" in fallback_sections[1].summary
    assert "核心矛盾" not in fallback_sections[0].summary
    assert "价格与资金方向相反" in fallback_sections[2].summary

    bounded = SecurityAiService._bound_deep_analysis(repaired)
    bounded_texts = [
        bounded.summary,
        bounded.overall_state,
        bounded.consensus_label,
        bounded.key_conflict,
        bounded.invalidation_condition,
        *(item.summary for item in bounded.report_sections),
        *(item.summary for item in bounded.dimensions),
        *(item.text for item in bounded.logic_chain),
        *(item.text for item in bounded.conflicts),
        *(scenario.trigger for scenario in bounded.scenarios),
        *(scenario.confirmation for scenario in bounded.scenarios),
        *(scenario.invalidation for scenario in bounded.scenarios),
        *(item.text for item in bounded.risks),
        *(item.text for item in bounded.next_checks),
        *(item.text for item in bounded.limitations),
    ]
    assert sum(len(text) for text in bounded_texts) <= DEEP_NARRATIVE_CHAR_LIMIT

    oversized = repaired.model_copy(deep=True)
    original_sections = [item.summary for item in oversized.report_sections]
    for dimension in oversized.dimensions:
        dimension.summary = dimension.summary + "这是用于验证完整句收缩优先级的扩展说明。" * 20
    for item in oversized.risks:
        item.text = item.text + "这是用于验证完整句收缩优先级的风险说明。" * 20
    bounded_oversized = SecurityAiService._bound_deep_analysis(oversized)
    assert [item.summary for item in bounded_oversized.report_sections] == original_sections
    assert all(
        item.summary.endswith(("。", "！", "？", "…"))
        for item in bounded_oversized.dimensions
    )


def test_comprehensive_rating_is_server_locked_and_capped_by_evidence() -> None:
    result = _build_comprehensive_rating(
        {
            "rating": "strong_buy",
            "display_label": "强烈买入",
            "confidence": "high",
            "signal_available_date": "2026-08-10",
        },
        [
            {"status": "available"},
            {"status": "available"},
            {"status": "partial"},
            {"status": "partial"},
            {"status": "unavailable"},
            {"status": "unavailable"},
            {"status": "unavailable"},
        ],
        [{"text": "价格与资金冲突"}],
        {"eligible_for_research": False},
    )

    assert result["stars"] == 3
    assert result["confidence"] == "low"
    assert result["tradeability_status"] == "blocked"
    assert any("低于70%" in reason for reason in result["cap_reasons"])
    assert any("当前不可交易" in reason or "门禁阻断" in reason for reason in result["cap_reasons"])
