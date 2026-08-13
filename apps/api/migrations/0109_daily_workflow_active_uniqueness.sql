CREATE UNIQUE INDEX IF NOT EXISTS sync_job_daily_workflow_active_unique_idx
    ON sync_job(
        (parameters->>'workflow_type'),
        (parameters->>'target_trade_date')
    )
    WHERE job_type='daily_workflow'
      AND status IN ('queued', 'running');

COMMENT ON INDEX sync_job_daily_workflow_active_unique_idx IS
    'Database-level idempotency guard: only one queued/running daily workflow may exist for one workflow type and target trade date.';
