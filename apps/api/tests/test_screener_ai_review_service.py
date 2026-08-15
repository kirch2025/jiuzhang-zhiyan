import json

import httpx
import pytest

from app.config_store import EncryptedBootstrapStore
from app.outbound_http import governed_http_client_options
from app.schemas import ScreenerAiReviewModelPayload
from app.screener_ai_review_service import (
    ScreenerAiReviewError,
    ScreenerAiReviewService,
    _candidate_fingerprint,
)


def _evidence() -> dict:
    return {
        "candidate_order": ["000001.SZ", "600000.SH"],
        "candidate_names": {
            "000001.SZ": {
                "name": "平安银行",
                "industry": "银行",
                "original_rank": 1,
            },
            "600000.SH": {
                "name": "浦发银行",
                "industry": "银行",
                "original_rank": 2,
            },
        },
        "evidence_catalog": {
            "candidate.000001.SZ.model": {"primary_model_score": 91.2},
            "candidate.000001.SZ.trend": {"return_20d_percent": 3.2},
            "candidate.600000.SH.model": {"primary_model_score": 88.1},
            "candidate.600000.SH.fundamental": {"roe": 10.5},
            "shared.market_regime": {"status": "ready"},
            "shared.policy": {"status": "unavailable"},
        },
    }


def _payload() -> ScreenerAiReviewModelPayload:
    return ScreenerAiReviewModelPayload.model_validate(
        {
            "summary": "两只证券均有可引用证据，政策证据尚未接入。",
            "retain_order": ["000001.SZ", "600000.SH"],
            "items": [
                {
                    "ts_code": "000001.SZ",
                    "decision": "retain",
                    "confidence": "medium",
                    "positive_evidence": ["主模型分位较高"],
                    "negative_evidence": [],
                    "conflicts": [],
                    "missing_evidence": ["政策证据不可用"],
                    "rationale": "模型与趋势证据方向一致，仍需人工核验。",
                    "evidence_keys": [
                        "candidate.000001.SZ.model",
                        "candidate.000001.SZ.trend",
                        "shared.policy",
                    ],
                },
                {
                    "ts_code": "600000.SH",
                    "decision": "retain",
                    "confidence": "low",
                    "positive_evidence": ["存在可用财务证据"],
                    "negative_evidence": [],
                    "conflicts": ["模型与基本面需要人工交叉核验"],
                    "missing_evidence": ["政策证据不可用"],
                    "rationale": "证据可追溯，但一致性有限。",
                    "evidence_keys": [
                        "candidate.600000.SH.model",
                        "candidate.600000.SH.fundamental",
                        "shared.policy",
                    ],
                },
            ],
        }
    )


def test_candidate_fingerprint_ignores_ephemeral_screener_run_id() -> None:
    first = {**_evidence(), "screener_run_id": "run-a", "snapshot_id": "snapshot-a"}
    second = {**_evidence(), "screener_run_id": "run-b", "snapshot_id": "snapshot-a"}

    assert _candidate_fingerprint(first) == _candidate_fingerprint(second)


def test_reliability_counts_real_model_calls_only() -> None:
    class Connection:
        def execute(self, sql: str, _params: tuple):
            assert "reused_from_review_id is null" in sql

            class Result:
                @staticmethod
                def fetchall() -> list[dict]:
                    return [
                        {
                            "status": "succeeded",
                            "error_message": None,
                            "completed_at": None,
                        }
                    ]

            return Result()

    state = ScreenerAiReviewService._reliability_state(
        Connection(), "mimo-v2.5-pro", "jz-screener-ai-review-v1.2.0"
    )

    assert state["sample_size"] == 1
    assert state["gate_passed"] is False


def test_review_validation_preserves_original_ranking_and_policy_boundary() -> None:
    normalized = ScreenerAiReviewService._validate_payload(_payload(), _evidence(), 5)

    assert normalized["retained_count"] == 2
    assert [item["original_rank"] for item in normalized["items"]] == [1, 2]
    assert [item["review_rank"] for item in normalized["items"]] == [1, 2]
    assert all(item["policy_evidence_status"] == "unavailable" for item in normalized["items"])


def test_model_payload_normalizes_single_text_evidence_fields() -> None:
    raw = _payload().model_dump(mode="json")
    raw["summary"] = {"结论": "仅用于人工复核"}
    raw["items"][0]["conflicts"] = "模型与趋势方向不一致"
    raw["items"][0]["negative_evidence"] = None
    raw["items"][1]["decision"] = "watch"
    raw["items"][1]["review_rank"] = 12

    payload = ScreenerAiReviewModelPayload.model_validate(raw)

    assert payload.summary == '{"结论":"仅用于人工复核"}'
    assert payload.items[0].conflicts == ["模型与趋势方向不一致"]
    assert payload.items[0].negative_evidence == []
    assert not hasattr(payload.items[1], "review_rank")


def test_review_validation_rejects_security_set_changes() -> None:
    payload = _payload()
    payload.items[1].ts_code = "000002.SZ"

    with pytest.raises(ScreenerAiReviewError, match="证券集合"):
        ScreenerAiReviewService._validate_payload(payload, _evidence(), 5)


def test_review_validation_rejects_trading_instructions() -> None:
    payload = _payload()
    payload.items[0].rationale = "建议立即买入并设置目标价。"

    with pytest.raises(ScreenerAiReviewError, match="交易指令"):
        ScreenerAiReviewService._validate_payload(payload, _evidence(), 5)


def test_review_validation_rejects_invented_evidence_keys() -> None:
    payload = _payload()
    payload.items[0].evidence_keys.append("candidate.000001.SZ.policy_news")

    with pytest.raises(ScreenerAiReviewError, match="不存在的证据键"):
        ScreenerAiReviewService._validate_payload(payload, _evidence(), 5)


def test_review_validation_assigns_deterministic_continuous_rank() -> None:
    payload = _payload()
    payload.retain_order = ["600000.SH", "600000.SH", "000001.SZ"]

    normalized = ScreenerAiReviewService._validate_payload(payload, _evidence(), 5)

    by_code = {item["ts_code"]: item for item in normalized["items"]}
    assert by_code["600000.SH"]["review_rank"] == 1
    assert by_code["000001.SZ"]["review_rank"] == 2
    assert sorted(
        item["review_rank"] for item in normalized["items"] if item["review_rank"]
    ) == [1, 2]


def test_review_mimo_call_is_structured_and_contains_no_private_account_data(
    tmp_path,
) -> None:
    response_payload = _payload().model_dump(mode="json")

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        user_content = body["messages"][1]["content"]
        system_content = body["messages"][0]["content"]
        assert body["temperature"] == 0.1
        assert body["max_tokens"] == 12000
        assert "candidate.000001.SZ.model" in user_content
        assert "api_key" not in user_content
        assert "account_id" not in user_content
        assert "retain_order" in system_content
        assert "不要填写review_rank" in system_content
        assert request.headers["authorization"] == "Bearer protected-test-key"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(response_payload, ensure_ascii=False)},
                    }
                ]
            },
        )

    service = ScreenerAiReviewService(
        EncryptedBootstrapStore(
            tmp_path,
            "rT5h3W2sIYdlZuifVLsYMs62DKX2Jc8N-6VEs24E-YA=",
        ),
        transport=httpx.MockTransport(respond),
    )
    result = service._call_mimo(
        {
            "base_url": "https://token-plan-cn.xiaomimimo.com/v1",
            "model": "mimo-v2.5-pro",
            "api_key": "protected-test-key",
        },
        _evidence(),
        5,
    )

    assert len(result.items) == 2
    assert result.items[0].decision == "retain"


def test_review_mimo_call_accepts_reasoning_envelope_but_still_validates_json(
    tmp_path,
) -> None:
    response_payload = json.dumps(_payload().model_dump(mode="json"), ensure_ascii=False)

    def respond(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": (
                                "<think>private chain omitted</think>\n```json\n"
                                f"{response_payload}\n```"
                            )
                        },
                    }
                ]
            },
        )

    service = ScreenerAiReviewService(
        EncryptedBootstrapStore(
            tmp_path,
            "rT5h3W2sIYdlZuifVLsYMs62DKX2Jc8N-6VEs24E-YA=",
        ),
        transport=httpx.MockTransport(respond),
    )

    result = service._call_mimo(
        {
            "base_url": "https://token-plan-cn.xiaomimimo.com/v1",
            "model": "mimo-v2.5-pro",
            "api_key": "protected-test-key",
        },
        _evidence(),
        5,
    )

    assert [item.ts_code for item in result.items] == ["000001.SZ", "600000.SH"]


def test_review_contract_failure_gets_one_bounded_repair_attempt(tmp_path) -> None:
    calls: list[dict] = []
    invalid = _payload().model_dump(mode="json")
    invalid["items"][1]["ts_code"] = "000001.SZ"
    valid = _payload().model_dump(mode="json")

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        payload = invalid if len(calls) == 1 else valid
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                    }
                ]
            },
        )

    service = ScreenerAiReviewService(
        EncryptedBootstrapStore(
            tmp_path,
            "rT5h3W2sIYdlZuifVLsYMs62DKX2Jc8N-6VEs24E-YA=",
        ),
        transport=httpx.MockTransport(respond),
    )
    result = service._review_with_bounded_repair(
        {
            "base_url": "https://token-plan-cn.xiaomimimo.com/v1",
            "model": "mimo-v2.5-pro",
            "api_key": "protected-test-key",
        },
        _evidence(),
        5,
    )

    assert result["retained_count"] == 2
    assert len(calls) == 2
    assert calls[0]["max_tokens"] == 12000
    assert calls[1]["max_tokens"] == 16000
    assert "最后一次修复机会" in calls[1]["messages"][1]["content"]


def test_review_contract_repair_never_exceeds_two_model_attempts(tmp_path) -> None:
    call_count = 0
    invalid = _payload().model_dump(mode="json")
    invalid["items"][1]["ts_code"] = "000001.SZ"

    def respond(_request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(invalid, ensure_ascii=False)},
                    }
                ]
            },
        )

    service = ScreenerAiReviewService(
        EncryptedBootstrapStore(
            tmp_path,
            "rT5h3W2sIYdlZuifVLsYMs62DKX2Jc8N-6VEs24E-YA=",
        ),
        transport=httpx.MockTransport(respond),
    )

    with pytest.raises(ScreenerAiReviewError, match="证券集合"):
        service._review_with_bounded_repair(
            {
                "base_url": "https://token-plan-cn.xiaomimimo.com/v1",
                "model": "mimo-v2.5-pro",
                "api_key": "protected-test-key",
            },
            _evidence(),
            5,
        )
    assert call_count == 2


def test_governed_http_client_uses_managed_proxy_only_for_real_transport(
    monkeypatch,
) -> None:
    monkeypatch.setenv("JIUZHANG_OUTBOUND_PROXY", "http://127.0.0.1:10090")
    transport = httpx.MockTransport(lambda _request: httpx.Response(200))

    assert governed_http_client_options(None) == {"proxy": "http://127.0.0.1:10090"}
    assert governed_http_client_options(transport) == {"transport": transport}
