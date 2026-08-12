CREATE TABLE IF NOT EXISTS research_asset (
    id uuid PRIMARY KEY,
    asset_key text NOT NULL,
    asset_type text NOT NULL CHECK (
        asset_type IN (
            'research_program', 'factor_candidate', 'model_candidate',
            'strategy_candidate', 'portfolio_rule', 'backtest_evidence',
            'diagnostic', 'research_proposal'
        )
    ),
    asset_name text NOT NULL,
    asset_version text NOT NULL,
    lifecycle_status text NOT NULL CHECK (
        lifecycle_status IN (
            'draft', 'running', 'pending_review', 'observing', 'mixed',
            'rejected', 'released', 'superseded', 'archived', 'stale'
        )
    ),
    conclusion_summary text NOT NULL,
    data_cutoff date,
    evidence_fingerprint text,
    production_impact boolean NOT NULL DEFAULT false,
    automatic_schedule_allowed boolean NOT NULL DEFAULT false,
    reevaluation_condition jsonb NOT NULL DEFAULT '{}'::jsonb,
    source_table text,
    source_id text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    registered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (asset_key, asset_version),
    UNIQUE (source_table, source_id),
    CHECK (
        lifecycle_status NOT IN (
            'mixed', 'rejected', 'superseded', 'archived', 'stale'
        ) OR automatic_schedule_allowed = false
    ),
    CHECK (production_impact = false OR lifecycle_status = 'released')
);

CREATE INDEX IF NOT EXISTS research_asset_status_updated_idx
    ON research_asset(lifecycle_status, updated_at DESC);
CREATE INDEX IF NOT EXISTS research_asset_type_updated_idx
    ON research_asset(asset_type, updated_at DESC);
CREATE INDEX IF NOT EXISTS research_asset_fingerprint_idx
    ON research_asset(evidence_fingerprint)
    WHERE evidence_fingerprint IS NOT NULL;

CREATE TABLE IF NOT EXISTS research_asset_lineage (
    parent_asset_id uuid NOT NULL REFERENCES research_asset(id),
    child_asset_id uuid NOT NULL REFERENCES research_asset(id),
    relation_type text NOT NULL CHECK (
        relation_type IN (
            'derived_from', 'validated_by', 'compared_with',
            'diagnoses', 'replaces', 'implements'
        )
    ),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (parent_asset_id, child_asset_id, relation_type),
    CHECK (parent_asset_id <> child_asset_id)
);

CREATE INDEX IF NOT EXISTS research_asset_lineage_child_idx
    ON research_asset_lineage(child_asset_id, created_at DESC);

CREATE TABLE IF NOT EXISTS research_asset_event (
    id bigserial PRIMARY KEY,
    asset_id uuid NOT NULL REFERENCES research_asset(id),
    event_type text NOT NULL CHECK (
        event_type IN (
            'registered', 'status_changed', 'schedule_frozen',
            'schedule_reopened', 'released', 'superseded', 'marked_stale'
        )
    ),
    previous_status text,
    current_status text NOT NULL,
    reason text NOT NULL,
    actor text NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS research_asset_event_asset_idx
    ON research_asset_event(asset_id, occurred_at DESC);

CREATE TABLE IF NOT EXISTS production_release_pointer (
    release_slot text PRIMARY KEY,
    target_asset_id uuid NOT NULL REFERENCES research_asset(id),
    release_version text NOT NULL,
    effective_from timestamptz NOT NULL,
    release_configuration jsonb NOT NULL,
    approved_by text NOT NULL,
    approval_reason text NOT NULL,
    automatic_promotion boolean NOT NULL DEFAULT false
        CHECK (automatic_promotion = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE IF NOT EXISTS research_execution_claim (
    id uuid PRIMARY KEY,
    asset_id uuid NOT NULL REFERENCES research_asset(id),
    execution_kind text NOT NULL,
    evidence_fingerprint text NOT NULL,
    claim_status text NOT NULL CHECK (
        claim_status IN ('claimed', 'queued', 'running', 'succeeded', 'failed')
    ),
    source_execution_id text,
    requested_by text NOT NULL,
    claimed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    UNIQUE (asset_id, execution_kind, evidence_fingerprint)
);

CREATE INDEX IF NOT EXISTS research_execution_claim_latest_idx
    ON research_execution_claim(asset_id, claimed_at DESC);

CREATE OR REPLACE FUNCTION research_asset_status_from_source(
    source_status text,
    assessment text,
    source_lifecycle text
) RETURNS text
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT CASE
        WHEN lower(coalesce(source_lifecycle, '')) IN ('retired', 'superseded')
            THEN 'superseded'
        WHEN lower(coalesce(source_lifecycle, '')) IN ('rejected', 'invalid')
            THEN 'rejected'
        WHEN lower(coalesce(source_status, '')) IN ('queued', 'running')
            THEN 'running'
        WHEN lower(coalesce(source_status, '')) IN ('failed', 'invalid')
            THEN 'rejected'
        WHEN lower(coalesce(assessment, '')) IN ('mixed', 'inconclusive')
            THEN 'mixed'
        WHEN lower(coalesce(assessment, '')) IN (
            'rejected', 'invalid', 'weak', 'not_promoted'
        ) THEN 'rejected'
        WHEN lower(coalesce(source_lifecycle, '')) IN ('draft', 'draft_review')
            THEN 'draft'
        WHEN lower(coalesce(source_lifecycle, '')) IN ('approved', 'observing')
            THEN 'observing'
        WHEN lower(coalesce(source_status, '')) = 'succeeded'
            THEN 'pending_review'
        ELSE 'draft'
    END
$$;

CREATE OR REPLACE FUNCTION register_research_asset_row(
    source_name text,
    payload jsonb
) RETURNS uuid
LANGUAGE plpgsql
AS $$
DECLARE
    source_key text;
    source_version text;
    source_status text;
    source_assessment text;
    source_lifecycle text;
    normalized_status text;
    normalized_type text;
    normalized_name text;
    normalized_cutoff date;
    asset_id uuid;
    previous_status text;
BEGIN
    source_key := coalesce(
        payload->>'id', payload->>'run_id', payload->>'comparison_batch_id'
    );
    IF source_key IS NULL THEN
        RAISE EXCEPTION 'Research source % has no stable identifier', source_name;
    END IF;

    source_status := payload->>'status';
    source_assessment := coalesce(
        payload->>'assessment', payload->>'readiness_status',
        payload->>'research_evaluation_status',
        payload->'summary'->>'assessment'
    );
    source_lifecycle := payload->>'lifecycle_status';
    normalized_status := research_asset_status_from_source(
        source_status, source_assessment, source_lifecycle
    );
    source_version := coalesce(
        payload->>'comparison_version', payload->>'stability_version',
        payload->>'protocol_version', payload->>'diagnostic_version',
        payload->>'attribution_version', payload->>'proposal_version',
        payload->>'research_version', payload->>'model_version', 'v1'
    );
    normalized_cutoff := coalesce(
        (payload->>'evaluation_end')::date,
        (payload->>'training_end')::date,
        (payload->>'data_cutoff')::date,
        (payload->>'as_of_date')::date
    );

    normalized_type := CASE source_name
        WHEN 'model_research_run' THEN 'model_candidate'
        WHEN 'backtest_research_proposal' THEN 'research_proposal'
        WHEN 'backtest_port_beta_comparison_batch' THEN 'portfolio_rule'
        WHEN 'backtest_port_beta_soft_comparison_batch' THEN 'portfolio_rule'
        WHEN 'backtest_turnover_comparison_batch' THEN 'strategy_candidate'
        WHEN 'model_lightgbm_ablation_batch' THEN 'diagnostic'
        WHEN 'backtest_port_beta_exposure_diagnostic_snapshot' THEN 'diagnostic'
        WHEN 'backtest_port_beta_factor_attribution_snapshot' THEN 'diagnostic'
        ELSE 'backtest_evidence'
    END;
    normalized_name := CASE source_name
        WHEN 'model_research_run' THEN '多周期模型研究运行'
        WHEN 'backtest_research_proposal' THEN coalesce(
            payload->>'proposal_title', '回测研究提案'
        )
        WHEN 'backtest_model_comparison_batch' THEN '三模型公平回测'
        WHEN 'backtest_model_stability_batch' THEN '模型跨窗口稳定性复核'
        WHEN 'model_horizon_stability_batch' THEN '5日/20日/60日稳定性复核'
        WHEN 'backtest_turnover_comparison_batch' THEN '组合换手候选对照'
        WHEN 'backtest_port_beta_comparison_batch' THEN '组合Beta约束研究'
        WHEN 'backtest_port_beta_exposure_diagnostic_snapshot' THEN '组合Beta暴露诊断'
        WHEN 'backtest_port_beta_factor_attribution_snapshot' THEN 'Beta因子归因'
        WHEN 'model_lightgbm_ablation_batch' THEN 'LightGBM单特征消融'
        WHEN 'backtest_port_beta_soft_comparison_batch' THEN '温和Beta软校正'
        ELSE source_name
    END;

    SELECT id, lifecycle_status
    INTO asset_id, previous_status
    FROM research_asset
    WHERE source_table=source_name AND source_id=source_key;

    IF asset_id IS NULL THEN
        asset_id := gen_random_uuid();
        INSERT INTO research_asset(
            id, asset_key, asset_type, asset_name, asset_version,
            lifecycle_status, conclusion_summary, data_cutoff,
            evidence_fingerprint, production_impact,
            automatic_schedule_allowed, reevaluation_condition,
            source_table, source_id, metadata
        ) VALUES (
            asset_id, source_name || ':' || source_key, normalized_type,
            normalized_name, source_version, normalized_status,
            coalesce(source_assessment, source_lifecycle, source_status, '已登记'),
            normalized_cutoff, payload->>'evidence_fingerprint', false, false,
            '{"mode":"manual_or_new_evidence","automatic_rerun":false}'::jsonb,
            source_name, source_key,
            jsonb_build_object(
                'source_status', source_status,
                'assessment', source_assessment,
                'source_lifecycle', source_lifecycle
            )
        );
        INSERT INTO research_asset_event(
            asset_id, event_type, current_status, reason, actor
        ) VALUES (
            asset_id, 'registered', normalized_status,
            '由现有权威研究批次登记', 'registry_trigger'
        );
    ELSE
        UPDATE research_asset
        SET lifecycle_status=normalized_status,
            conclusion_summary=coalesce(
                source_assessment, source_lifecycle, source_status,
                conclusion_summary
            ),
            data_cutoff=coalesce(normalized_cutoff, data_cutoff),
            evidence_fingerprint=coalesce(
                payload->>'evidence_fingerprint', evidence_fingerprint
            ),
            automatic_schedule_allowed=false,
            metadata=jsonb_build_object(
                'source_status', source_status,
                'assessment', source_assessment,
                'source_lifecycle', source_lifecycle
            ),
            updated_at=clock_timestamp()
        WHERE id=asset_id;
        IF previous_status IS DISTINCT FROM normalized_status THEN
            INSERT INTO research_asset_event(
                asset_id, event_type, previous_status, current_status,
                reason, actor
            ) VALUES (
                asset_id, 'status_changed', previous_status, normalized_status,
                '源研究批次状态变化', 'registry_trigger'
            );
        END IF;
    END IF;
    RETURN asset_id;
END
$$;

CREATE OR REPLACE FUNCTION register_research_asset_trigger()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM register_research_asset_row(TG_TABLE_NAME, to_jsonb(NEW));
    RETURN NEW;
END
$$;

DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'model_research_run',
        'backtest_research_proposal',
        'backtest_model_comparison_batch',
        'backtest_model_stability_batch',
        'model_horizon_stability_batch',
        'backtest_turnover_comparison_batch',
        'backtest_port_beta_comparison_batch',
        'backtest_port_beta_exposure_diagnostic_snapshot',
        'backtest_port_beta_factor_attribution_snapshot',
        'model_lightgbm_ablation_batch',
        'backtest_port_beta_soft_comparison_batch'
    ] LOOP
        EXECUTE format(
            'DROP TRIGGER IF EXISTS research_asset_registry_trigger ON %I',
            table_name
        );
        EXECUTE format(
            'CREATE TRIGGER research_asset_registry_trigger '
            'AFTER INSERT OR UPDATE ON %I '
            'FOR EACH ROW EXECUTE FUNCTION register_research_asset_trigger()',
            table_name
        );
    END LOOP;
END
$$;

INSERT INTO research_asset(
    id, asset_key, asset_type, asset_name, asset_version,
    lifecycle_status, conclusion_summary, production_impact,
    automatic_schedule_allowed, reevaluation_condition, metadata
)
VALUES (
    gen_random_uuid(), 'program:model-research-challenge', 'research_program',
    '多周期LightGBM/XGBoost定期研究', 'jz-model-research-program-v2.0',
    'observing', '允许有界训练与公平验证，不授权自动晋级或交易', false, true,
    '{"mode":"new_data_cutoff_or_manual_review","automatic_rerun":true}'::jsonb,
    '{"scope":"research_only","automatic_execution":false}'::jsonb
)
ON CONFLICT (asset_key, asset_version) DO NOTHING;

INSERT INTO research_asset(
    id, asset_key, asset_type, asset_name, asset_version,
    lifecycle_status, conclusion_summary, production_impact,
    automatic_schedule_allowed, reevaluation_condition,
    source_table, source_id, metadata
)
SELECT gen_random_uuid(), 'model-track:' || track.algorithm_code,
       'model_candidate', track.algorithm_name, 'model-track-v1',
       CASE WHEN track.selection_ranking_enabled THEN 'released' ELSE 'observing' END,
       CASE WHEN track.selection_ranking_enabled
            THEN '当前智能选股主排序政策'
            ELSE '仅作辅助验证，不改变主排序' END,
       track.selection_ranking_enabled, false,
       '{"mode":"manual_release_review","automatic_promotion":false}'::jsonb,
       'model_research_track', track.algorithm_code,
       jsonb_build_object(
           'decision_role', track.decision_role,
           'selection_ranking_enabled', track.selection_ranking_enabled,
           'automatic_execution_allowed', track.automatic_execution_allowed
       )
FROM model_research_track track
ON CONFLICT (source_table, source_id) DO NOTHING;

DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'model_research_run',
        'backtest_research_proposal',
        'backtest_model_comparison_batch',
        'backtest_model_stability_batch',
        'model_horizon_stability_batch',
        'backtest_turnover_comparison_batch',
        'backtest_port_beta_comparison_batch',
        'backtest_port_beta_exposure_diagnostic_snapshot',
        'backtest_port_beta_factor_attribution_snapshot',
        'model_lightgbm_ablation_batch',
        'backtest_port_beta_soft_comparison_batch'
    ] LOOP
        EXECUTE format(
            'SELECT register_research_asset_row(%L, to_jsonb(source_row)) '
            'FROM %I source_row', table_name, table_name
        );
    END LOOP;
END
$$;

INSERT INTO production_release_pointer(
    release_slot, target_asset_id, release_version, effective_from,
    release_configuration, approved_by, approval_reason,
    automatic_promotion, automatic_execution_allowed
)
SELECT 'primary_selection_model', asset.id, 'jz-selection-ranking-v2.0',
       clock_timestamp(),
       '{"primary":"lightgbm_lambdarank","auxiliary":["xgboost_ranker","linear_factor"],"automatic_execution":false}'::jsonb,
       'existing_approved_policy',
       '登记既有LightGBM主排序政策，不构成新模型自动晋级', false, false
FROM research_asset asset
WHERE asset.asset_key='model-track:lightgbm_lambdarank'
ON CONFLICT (release_slot) DO NOTHING;

COMMENT ON TABLE research_asset IS
    'Unified, reference-only research asset registry. Large evidence remains in authoritative source tables.';
COMMENT ON TABLE production_release_pointer IS
    'The only production release pointer. Historical candidates never become production by recency.';
COMMENT ON TABLE research_execution_claim IS
    'Evidence-fingerprint idempotency claims for governed research programs.';
