from datetime import date
from pathlib import Path
from uuid import uuid4

from app.model_friday_action_service import ModelFridayActionService

ROOT = Path(__file__).resolve().parents[1]


class _Result:
    def __init__(self, row: dict[str, object]) -> None:
        self.row = row

    def fetchone(self) -> dict[str, object]:
        return self.row


class _SourceConnection:
    def execute(self, query: str, params=None) -> _Result:
        assert "artifact.hyperparameters" in query
        assert params == ("lightgbm_lambdarank",)
        return _Result(
            {
                "model_run_id": uuid4(),
                "data_cutoff": date(2026, 8, 11),
                "run_parameters": {"historical_test_role": "historical_replay_not_sealed"},
                "train_start": date(2020, 8, 3),
                "train_end": date(2023, 9, 26),
                "validation_start": date(2023, 12, 28),
                "validation_end": date(2025, 1, 17),
                "test_start": date(2025, 4, 23),
                "test_end": date(2026, 5, 15),
                "purge_trade_days": 60,
                "inference_run_id": uuid4(),
                "factor_trade_date": date(2026, 8, 14),
                "signal_available_date": date(2026, 8, 17),
                "input_fingerprint": "a" * 64,
                "model_version": "jz-lightgbm-lambdarank-research-v1.4",
                "artifact_checksum": "b" * 64,
                "hyperparameters": {
                    "num_leaves": 15,
                    "_training": {
                        "split_fingerprints": {"train": "c" * 64},
                        "sampling_evidence": {"protocol_version": "sample-v1"},
                    },
                },
                "feature_schema": {"features": ["momentum_20"]},
            }
        )


def test_friday_freeze_captures_exact_model_and_split_lineage() -> None:
    state = ModelFridayActionService._source_state(_SourceConnection())

    assert state["parameters"]["lightgbm"]["num_leaves"] == 15
    assert state["parameters"]["feature_schema"]["features"] == ["momentum_20"]
    assert state["split_contract"]["split_fingerprints"]["train"] == "c" * 64
    assert state["split_contract"]["sampling_protocol"]["protocol_version"] == "sample-v1"
    assert state["split_contract"]["historical_test_role"] == "historical_replay_not_sealed"


def test_friday_action_snapshots_are_append_only_and_manual_only() -> None:
    migration = (ROOT / "migrations" / "0121_model_friday_action_snapshot.sql").read_text(
        "utf-8"
    )
    source = (ROOT / "app" / "model_friday_action_service.py").read_text("utf-8")
    router = (ROOT / "app" / "model_evidence_router.py").read_text("utf-8")
    worker = (ROOT / "app" / "sync_worker.py").read_text("utf-8")

    for table in (
        "model_research_freeze_snapshot",
        "model_promotion_gate_snapshot",
        "model_consensus_observation_pool",
        "model_consensus_observation_item",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in migration
    assert migration.count("deny_model_action_snapshot_mutation") >= 5
    assert "CHECK (automatic_execution_allowed = false)" in migration
    assert "CHECK (automatic_release_allowed = false)" in migration
    assert "STRICT_TOP_N = 30" in source
    assert "EXTENDED_TOP_N = 100" in source
    assert '"fallback_is_explicit": True' in source
    assert '"automatic_execution_allowed": False' in source
    assert "ScreenerAiReviewRequest(target_count=state[\"pool\"][\"target_count\"])" in source
    assert "/api/v1/research/model-friday-action/prepare" in router
    assert "/api/v1/research/model-friday-action/ai-review" in router
    assert "status.HTTP_202_ACCEPTED" in router
    assert "enqueue_review_latest" in source
    assert "current_principal(request)" in router
    assert '"model_friday_ai_review"' in worker
    assert "ModelFridayActionService(store=EncryptedBootstrapStore()).review_latest()" in worker
