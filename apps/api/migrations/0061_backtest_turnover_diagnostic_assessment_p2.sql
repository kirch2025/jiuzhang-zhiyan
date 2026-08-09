ALTER TABLE backtest_turnover_diagnostic_snapshot
    DROP CONSTRAINT IF EXISTS backtest_turnover_diagnostic_snapshot_assessment_check;

ALTER TABLE backtest_turnover_diagnostic_snapshot
    ADD CONSTRAINT backtest_turnover_diagnostic_snapshot_assessment_check CHECK (
        assessment IN (
            'replacement_limit_lag_dominant',
            'retention_drag_dominant',
            'state_dependent_retention_drag',
            'execution_or_cost_dominant',
            'insufficient_evidence'
        )
    );

COMMENT ON CONSTRAINT backtest_turnover_diagnostic_snapshot_assessment_check
    ON backtest_turnover_diagnostic_snapshot IS
    'P2.2 separates max-replacement lag from valid Top40 retention.';
