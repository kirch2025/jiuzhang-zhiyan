from app.forward_shadow_service import ForwardShadowService


def test_assemble_candidates_intersects_all_point_in_time_gates_and_ranks() -> None:
    scores = [
        {"ts_code": "000001.SZ", "smoothed_score": 0.8},
        {"ts_code": "000002.SZ", "smoothed_score": 1.2},
        {"ts_code": "000003.SZ", "smoothed_score": 1.0},
    ]
    executions = [
        {
            "ts_code": "000001.SZ",
            "can_buy_at_open": True,
            "can_sell_at_open": True,
            "restriction_reasons": [],
        },
        {
            "ts_code": "000002.SZ",
            "can_buy_at_open": False,
            "can_sell_at_open": True,
            "restriction_reasons": ["limit_up_at_open"],
        },
        {
            "ts_code": "000003.SZ",
            "can_buy_at_open": True,
            "can_sell_at_open": True,
            "restriction_reasons": [],
        },
    ]

    candidates = ForwardShadowService._assemble_candidates(
        scores,
        {"000001.SZ", "000002.SZ"},
        executions,
        {"000001.SZ", "000002.SZ", "000003.SZ"},
    )

    assert [item["ts_code"] for item in candidates] == ["000002.SZ", "000001.SZ"]
    assert [item["smoothed_rank"] for item in candidates] == [1, 2]
    assert candidates[0]["can_buy_at_open"] is False


def test_assemble_candidates_uses_code_as_deterministic_tie_breaker() -> None:
    scores = [
        {"ts_code": "000002.SZ", "smoothed_score": 0.5},
        {"ts_code": "000001.SZ", "smoothed_score": 0.5},
    ]
    executions = [
        {
            "ts_code": code,
            "can_buy_at_open": True,
            "can_sell_at_open": True,
            "restriction_reasons": [],
        }
        for code in ("000001.SZ", "000002.SZ")
    ]

    candidates = ForwardShadowService._assemble_candidates(
        scores,
        {"000001.SZ", "000002.SZ"},
        executions,
        {"000001.SZ", "000002.SZ"},
    )

    assert [item["ts_code"] for item in candidates] == ["000001.SZ", "000002.SZ"]
