ALTER TABLE dividend_event
    ALTER COLUMN ann_date DROP NOT NULL;

UPDATE data_quality_issue issue
SET status = 'resolved'
FROM raw_data_record raw
WHERE issue.batch_id = raw.batch_id
  AND issue.dataset = 'dividend_event'
  AND issue.rule_code = 'REQUIRED_FIELD_MISSING'
  AND issue.details ->> 'field' = 'ann_date'
  AND nullif(raw.payload ->> 'imp_ann_date', '') IS NOT NULL
  AND issue.status = 'open';
