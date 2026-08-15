-- Close the reviewed queue without deleting supplier evidence or promoting
-- quarantined values into authoritative tables. Future anomalies remain open.
ALTER TABLE data_quality_issue
    ADD COLUMN IF NOT EXISTS reviewed_at timestamptz,
    ADD COLUMN IF NOT EXISTS reviewed_by text,
    ADD COLUMN IF NOT EXISTS review_note text;

UPDATE data_quality_issue issue
SET status = 'acknowledged',
    reviewed_at = clock_timestamp(),
    reviewed_by = 'system:data-governance-audit-2026-08-14',
    review_note = '供应商股东户数为空；证券代码、公告日和截止日完整。原始记录保留，空值不补零，记录不进入股东户数标准层。'
WHERE issue.status = 'open'
  AND issue.disposition = 'review_required'
  AND issue.disposition_reason = 'SUPPLIER_SHAREHOLDER_COUNT_MISSING'
  AND issue.dataset = 'security_shareholder_number'
  AND issue.rule_code = 'REQUIRED_FIELD_MISSING'
  AND issue.created_at < timestamptz '2026-08-15 00:00:00+08'
  AND EXISTS (
      SELECT 1
      FROM raw_data_record raw
      WHERE raw.batch_id = issue.batch_id
        AND raw.dataset = issue.dataset
        AND raw.natural_key = issue.natural_key
        AND NULLIF(btrim(raw.payload ->> 'holder_num'), '') IS NULL
        AND NULLIF(btrim(raw.payload ->> 'ts_code'), '') IS NOT NULL
        AND NULLIF(btrim(raw.payload ->> 'ann_date'), '') IS NOT NULL
        AND NULLIF(btrim(raw.payload ->> 'end_date'), '') IS NOT NULL
  );

UPDATE data_quality_issue issue
SET status = 'acknowledged',
    reviewed_at = clock_timestamp(),
    reviewed_by = 'system:data-governance-audit-2026-08-14',
    review_note = '原公告日为空但实施公告日完整；标准层继续以实施公告日作为known_at，保留降级证据，不回填原公告日。'
WHERE issue.status = 'open'
  AND issue.disposition = 'review_required'
  AND issue.dataset = 'dividend_event'
  AND issue.rule_code = 'ANNOUNCEMENT_DATE_FALLBACK'
  AND issue.created_at < timestamptz '2026-08-15 00:00:00+08'
  AND EXISTS (
      SELECT 1
      FROM raw_data_record raw
      WHERE raw.batch_id = issue.batch_id
        AND raw.dataset = issue.dataset
        AND raw.natural_key = issue.natural_key
        AND NULLIF(btrim(raw.payload ->> 'ann_date'), '') IS NULL
        AND NULLIF(btrim(raw.payload ->> 'imp_ann_date'), '') IS NOT NULL
  )
  AND EXISTS (
      SELECT 1
      FROM dividend_event standard
      WHERE standard.source_batch_id = issue.batch_id
        AND standard.ts_code = split_part(issue.natural_key, '|', 1)
        AND standard.quality_status = 'valid'
  );

UPDATE data_quality_issue issue
SET status = 'acknowledged',
    reviewed_at = clock_timestamp(),
    reviewed_by = 'system:data-governance-audit-2026-08-14',
    review_note = '供应商事件字段早于公告日；known_at仍锁定公告日，历史事件字段不提前可见，保留语义异常证据。'
WHERE issue.status = 'open'
  AND issue.disposition = 'review_required'
  AND issue.dataset = 'dividend_event'
  AND issue.rule_code = 'EVENT_DATE_BEFORE_ANNOUNCEMENT'
  AND issue.created_at < timestamptz '2026-08-15 00:00:00+08'
  AND EXISTS (
      SELECT 1
      FROM dividend_event standard
      WHERE standard.source_batch_id = issue.batch_id
        AND standard.ts_code = split_part(issue.natural_key, '|', 1)
        AND standard.quality_status = 'valid'
  );

UPDATE data_quality_issue issue
SET status = 'acknowledged',
    reviewed_at = clock_timestamp(),
    reviewed_by = 'system:data-governance-audit-2026-08-14',
    review_note = '供应商两融字段为负值；整条记录继续隔离，未改零、未写入两融标准层，等待新批次或第二来源证据。'
WHERE issue.status = 'open'
  AND issue.disposition = 'review_required'
  AND issue.disposition_reason = 'SOURCE_NEGATIVE_MARGIN_SEMANTICS_REVIEW'
  AND issue.dataset = 'security_margin_daily'
  AND issue.rule_code = 'NEGATIVE_MARGIN_VALUE'
  AND issue.created_at < timestamptz '2026-08-15 00:00:00+08';

UPDATE data_quality_issue issue
SET status = 'acknowledged',
    reviewed_at = clock_timestamp(),
    reviewed_by = 'system:data-governance-audit-2026-08-14',
    review_note = '概念成员包含当前标准证券代码范围外标识；成员记录继续隔离，未猜测映射。'
WHERE issue.status = 'open'
  AND issue.disposition = 'review_required'
  AND issue.disposition_reason = 'SUPPLIER_MEMBERSHIP_ANOMALY_QUARANTINED'
  AND issue.dataset = 'market_concept_membership'
  AND issue.rule_code = 'INVALID_CONCEPT_MEMBERSHIP'
  AND issue.created_at < timestamptz '2026-08-15 00:00:00+08';

UPDATE data_quality_issue issue
SET status = 'acknowledged',
    reviewed_at = clock_timestamp(),
    reviewed_by = 'system:data-governance-audit-2026-08-14',
    review_note = '供应商返回T前缀历史退市标识；记录继续隔离，未映射为当前标准证券代码。'
WHERE issue.status = 'open'
  AND issue.disposition = 'review_required'
  AND issue.disposition_reason = 'SUPPLIER_IDENTIFIER_ANOMALY_QUARANTINED'
  AND issue.dataset = 'security_master'
  AND issue.rule_code = 'INVALID_TS_CODE'
  AND issue.created_at < timestamptz '2026-08-15 00:00:00+08';

CREATE INDEX IF NOT EXISTS data_quality_issue_acknowledged_review_idx
    ON data_quality_issue(reviewed_at DESC, dataset, rule_code)
    WHERE status = 'acknowledged';
