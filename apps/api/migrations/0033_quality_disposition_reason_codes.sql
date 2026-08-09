UPDATE data_quality_issue
SET disposition_reason = CASE
        WHEN disposition = 'out_of_scope'
             AND COALESCE(details ->> 'ts_code', split_part(natural_key, '|', 1)) ~ '^[0-9]{6}\.BJ$'
            THEN 'PHASE1_EXCLUDES_BSE_NEEQ'
        WHEN disposition = 'out_of_scope'
            THEN 'PHASE1_EXCLUDES_B_SHARE'
        WHEN disposition = 'review_required'
            THEN 'SOURCE_SEMANTICS_REVIEW_REQUIRED'
        ELSE disposition_reason
    END
WHERE disposition IN ('out_of_scope', 'review_required');
