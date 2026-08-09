CREATE INDEX IF NOT EXISTS data_batch_dividend_resume_idx
    ON data_batch(
        requested_start,
        requested_end,
        (metadata ->> 'ts_code')
    )
    WHERE dataset = 'dividend_event'
      AND status IN ('succeeded', 'partial');
