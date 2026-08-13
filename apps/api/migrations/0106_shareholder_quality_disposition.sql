-- Preserve supplier-null shareholder evidence while removing false global blockers.
UPDATE data_quality_issue
SET disposition = 'review_required',
    disposition_reason = 'SUPPLIER_SHAREHOLDER_COUNT_MISSING',
    disposition_at = clock_timestamp()
WHERE status = 'open'
  AND dataset = 'security_shareholder_number'
  AND rule_code = 'REQUIRED_FIELD_MISSING'
  AND details ->> 'field' = 'end_date_or_holder_num'
  AND disposition = 'action_required';
