ALTER TABLE data_quality_issue
    ADD COLUMN IF NOT EXISTS disposition text NOT NULL DEFAULT 'action_required',
    ADD COLUMN IF NOT EXISTS disposition_reason text,
    ADD COLUMN IF NOT EXISTS disposition_at timestamptz;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'data_quality_issue_disposition_check'
    ) THEN
        ALTER TABLE data_quality_issue
            ADD CONSTRAINT data_quality_issue_disposition_check
            CHECK (disposition IN ('action_required', 'review_required', 'out_of_scope'));
    END IF;
END $$;

UPDATE data_quality_issue
SET disposition = 'review_required',
    disposition_reason = '质量警告需要验证来源语义，不作为当前范围错误静默关闭',
    disposition_at = clock_timestamp()
WHERE status = 'open'
  AND severity = 'warning'
  AND disposition = 'action_required';

UPDATE data_quality_issue
SET disposition = 'out_of_scope',
    disposition_reason = '一期正式范围为沪深A股；历史新三板/北交所代码保留原始记录与审计，不进入当前验收分母',
    disposition_at = clock_timestamp()
WHERE status = 'open'
  AND COALESCE(details ->> 'ts_code', split_part(natural_key, '|', 1)) ~ '^[0-9]{6}\.BJ$';

UPDATE data_quality_issue
SET disposition = 'out_of_scope',
    disposition_reason = '一期正式范围为沪深A股；B股证券保留原始记录与审计，不进入当前验收分母',
    disposition_at = clock_timestamp()
WHERE status = 'open'
  AND rule_code = 'SECURITY_NOT_FOUND'
  AND COALESCE(details ->> 'ts_code', split_part(natural_key, '|', 1)) ~ '^(900[0-9]{3}\.SH|200[0-9]{3}\.SZ)$';

CREATE INDEX IF NOT EXISTS data_quality_issue_scope_open_idx
    ON data_quality_issue(disposition, severity, created_at DESC)
    WHERE status = 'open';
