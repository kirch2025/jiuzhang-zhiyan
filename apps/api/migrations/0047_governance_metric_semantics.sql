-- Supplier-returned anomalies remain quarantined and auditable, but they do not
-- represent a platform-wide failure. No raw evidence or issue row is deleted.
UPDATE data_quality_issue
SET disposition = 'review_required',
    disposition_reason = 'SOURCE_NEGATIVE_MARGIN_SEMANTICS_REVIEW',
    disposition_at = clock_timestamp()
WHERE status = 'open'
  AND dataset = 'security_margin_daily'
  AND rule_code = 'NEGATIVE_MARGIN_VALUE';

UPDATE data_quality_issue
SET disposition = 'review_required',
    disposition_reason = 'SUPPLIER_MEMBERSHIP_ANOMALY_QUARANTINED',
    disposition_at = clock_timestamp()
WHERE status = 'open'
  AND dataset = 'market_concept_membership'
  AND rule_code = 'INVALID_CONCEPT_MEMBERSHIP';

UPDATE data_quality_issue
SET disposition = 'review_required',
    disposition_reason = 'SUPPLIER_IDENTIFIER_ANOMALY_QUARANTINED',
    disposition_at = clock_timestamp()
WHERE status = 'open'
  AND dataset = 'security_master'
  AND rule_code = 'INVALID_TS_CODE'
  AND COALESCE(details ->> 'ts_code', split_part(natural_key, '|', 1)) LIKE 'T%';
