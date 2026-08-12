CREATE OR REPLACE FUNCTION register_extended_research_asset_row(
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
    normalized_fingerprint text;
    asset_id uuid;
    previous_status text;
BEGIN
    source_key := coalesce(
        payload->>'id', payload->>'run_id', payload->>'factor_code'
    );
    IF source_key IS NULL THEN
        RAISE EXCEPTION 'Extended research source % has no stable identifier', source_name;
    END IF;

    source_status := payload->>'status';
    source_assessment := coalesce(
        payload->>'assessment', payload->>'readiness_status',
        payload->'summary'->>'assessment',
        payload->'result'->>'assessment'
    );
    source_lifecycle := payload->>'lifecycle_status';
    normalized_status := CASE
        WHEN source_name='fundamental_factor_candidate_definition'
             AND source_lifecycle='cost_evaluated' THEN 'observing'
        WHEN source_name='fundamental_factor_candidate_definition'
             AND source_lifecycle='standardized_candidate' THEN 'pending_review'
        ELSE research_asset_status_from_source(
            source_status, source_assessment, source_lifecycle
        )
    END;
    source_version := coalesce(
        payload->>'research_version', payload->>'backtest_version',
        payload->>'candidate_version', payload->>'observation_version',
        payload->>'preprocessing_version', 'v1'
    );
    normalized_cutoff := coalesce(
        (payload->>'evaluation_end')::date,
        (payload->>'requested_end')::date,
        (payload->>'as_of_date')::date
    );
    normalized_fingerprint := coalesce(
        payload->>'evidence_fingerprint',
        md5(payload::text)
    );

    normalized_type := CASE source_name
        WHEN 'fundamental_factor_research_run' THEN 'factor_candidate'
        WHEN 'fundamental_factor_candidate_definition' THEN 'factor_candidate'
        WHEN 'fundamental_factor_cost_backtest_run' THEN 'backtest_evidence'
        WHEN 'fundamental_factor_current_run' THEN 'factor_candidate'
        WHEN 'growth_breakout_research_run' THEN 'strategy_candidate'
        WHEN 'industry_leader_observation_run' THEN 'strategy_candidate'
        ELSE 'diagnostic'
    END;
    normalized_name := CASE source_name
        WHEN 'fundamental_factor_research_run' THEN '基本面候选因子研究'
        WHEN 'fundamental_factor_candidate_definition' THEN coalesce(
            payload->>'factor_code', '基本面候选因子'
        )
        WHEN 'fundamental_factor_cost_backtest_run' THEN '基本面候选因子成本后检验'
        WHEN 'fundamental_factor_current_run' THEN '基本面候选因子当前截面'
        WHEN 'growth_breakout_research_run' THEN '成长突破候选研究'
        WHEN 'industry_leader_observation_run' THEN '行业龙头Top6观察研究'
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
            normalized_cutoff, normalized_fingerprint, false, false,
            '{"mode":"manual_or_new_evidence","automatic_rerun":false}'::jsonb,
            source_name, source_key,
            jsonb_build_object(
                'source_status', source_status,
                'assessment', source_assessment,
                'source_lifecycle', source_lifecycle,
                'reference_only', true
            )
        );
        INSERT INTO research_asset_event(
            asset_id, event_type, current_status, reason, actor
        ) VALUES (
            asset_id, 'registered', normalized_status,
            '既有基本面、成长或行业研究资产登记', 'registry_trigger'
        );
    ELSE
        UPDATE research_asset
        SET lifecycle_status=normalized_status,
            conclusion_summary=coalesce(
                source_assessment, source_lifecycle, source_status,
                conclusion_summary
            ),
            data_cutoff=coalesce(normalized_cutoff, data_cutoff),
            evidence_fingerprint=normalized_fingerprint,
            automatic_schedule_allowed=false,
            metadata=jsonb_build_object(
                'source_status', source_status,
                'assessment', source_assessment,
                'source_lifecycle', source_lifecycle,
                'reference_only', true
            ),
            updated_at=clock_timestamp()
        WHERE id=asset_id;
        IF previous_status IS DISTINCT FROM normalized_status THEN
            INSERT INTO research_asset_event(
                asset_id, event_type, previous_status, current_status,
                reason, actor
            ) VALUES (
                asset_id, 'status_changed', previous_status, normalized_status,
                '权威研究来源状态变化', 'registry_trigger'
            );
        END IF;
    END IF;
    RETURN asset_id;
END
$$;

CREATE OR REPLACE FUNCTION register_extended_research_asset_trigger()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM register_extended_research_asset_row(TG_TABLE_NAME, to_jsonb(NEW));
    RETURN NEW;
END
$$;

DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'fundamental_factor_research_run',
        'fundamental_factor_candidate_definition',
        'fundamental_factor_cost_backtest_run',
        'fundamental_factor_current_run',
        'growth_breakout_research_run',
        'industry_leader_observation_run'
    ] LOOP
        EXECUTE format(
            'DROP TRIGGER IF EXISTS extended_research_asset_registry_trigger ON %I',
            table_name
        );
        EXECUTE format(
            'CREATE TRIGGER extended_research_asset_registry_trigger '
            'AFTER INSERT OR UPDATE ON %I '
            'FOR EACH ROW EXECUTE FUNCTION register_extended_research_asset_trigger()',
            table_name
        );
        EXECUTE format(
            'SELECT register_extended_research_asset_row(%L, to_jsonb(source_row)) '
            'FROM %I source_row', table_name, table_name
        );
    END LOOP;
END
$$;

INSERT INTO research_asset_lineage(
    parent_asset_id, child_asset_id, relation_type
)
SELECT parent.id, child.id, 'validated_by'
FROM fundamental_factor_cost_backtest_run cost_run
JOIN research_asset parent
  ON parent.source_table='fundamental_factor_research_run'
 AND parent.source_id=cost_run.source_research_run_id::text
JOIN research_asset child
  ON child.source_table='fundamental_factor_cost_backtest_run'
 AND child.source_id=cost_run.id::text
ON CONFLICT DO NOTHING;

INSERT INTO research_asset_lineage(
    parent_asset_id, child_asset_id, relation_type
)
SELECT parent.id, child.id, 'derived_from'
FROM fundamental_factor_candidate_definition definition
JOIN research_asset parent
  ON parent.source_table='fundamental_factor_research_run'
 AND parent.source_id=definition.source_research_run_id::text
JOIN research_asset child
  ON child.source_table='fundamental_factor_candidate_definition'
 AND child.source_id=definition.factor_code
ON CONFLICT DO NOTHING;

COMMENT ON FUNCTION register_extended_research_asset_row(text, jsonb) IS
    'Registers reference-only fundamental, growth-breakout and industry-leader research assets without copying evidence rows.';
