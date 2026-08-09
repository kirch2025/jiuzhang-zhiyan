import json

import httpx

from app.config_store import EncryptedBootstrapStore
from app.security_ai_service import SecurityAiService
from app.strategy_ai_service import StrategyAiService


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

    assert "深度综合研判模式" in prompt
    assert "不得按六个栏目逐项复述" in prompt
    assert "内部思维链" in prompt
    assert "deep_adjudication" in prompt
    assert "至少两个不同证据键" in prompt
    assert "900至1400" in prompt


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
    }
    evidence = {
        "datasets": {key: {} for key in [*dimension_keys, "tradeability_snapshot"]},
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
