ALTER TABLE fundamental_factor_candidate_snapshot
    ADD COLUMN IF NOT EXISTS report_source_batch_id uuid
        REFERENCES data_batch(id),
    ADD COLUMN IF NOT EXISTS prior_report_source_batch_id uuid
        REFERENCES data_batch(id);

COMMENT ON COLUMN fundamental_factor_candidate_snapshot.report_source_batch_id IS
    'Authoritative batch lineage for the latest report used at the snapshot date.';

COMMENT ON COLUMN fundamental_factor_candidate_snapshot.prior_report_source_batch_id IS
    'Authoritative batch lineage for the immediately preceding PIT report.';
