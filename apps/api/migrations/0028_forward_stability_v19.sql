CREATE TABLE IF NOT EXISTS forward_stability_run (
    id uuid PRIMARY KEY,
    base_risk_run_id uuid NOT NULL REFERENCES risk_monitor_run(id),
    model_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    governance_status text NOT NULL CHECK (
        governance_status IN (
            'draft', 'accumulating', 'stable_observation',
            'review_required', 'incomplete'
        )
    ),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    forward_start date NOT NULL,
    forward_end date NOT NULL,
    forward_observation_day_count integer NOT NULL DEFAULT 0
        CHECK (forward_observation_day_count >= 0),
    minimum_gate_day_count integer NOT NULL DEFAULT 60
        CHECK (minimum_gate_day_count = 60),
    promotion_review_day_count integer NOT NULL DEFAULT 120
        CHECK (promotion_review_day_count = 120),
    complete_weekly_period_count integer NOT NULL DEFAULT 0
        CHECK (complete_weekly_period_count >= 0),
    complete_monthly_period_count integer NOT NULL DEFAULT 0
        CHECK (complete_monthly_period_count >= 0),
    partial_period_count integer NOT NULL DEFAULT 0
        CHECK (partial_period_count >= 0),
    drift_metric_count integer NOT NULL DEFAULT 0
        CHECK (drift_metric_count >= 0),
    drift_breach_count integer NOT NULL DEFAULT 0
        CHECK (drift_breach_count >= 0),
    critical_alert_count integer NOT NULL DEFAULT 0
        CHECK (critical_alert_count >= 0),
    warning_alert_count integer NOT NULL DEFAULT 0
        CHECK (warning_alert_count >= 0),
    hard_integrity_violation_count integer NOT NULL DEFAULT 0
        CHECK (hard_integrity_violation_count >= 0),
    evidence_ready boolean,
    stability_gate_eligible boolean NOT NULL DEFAULT false,
    stability_gate_passed boolean,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS forward_stability_run_started_idx
    ON forward_stability_run(started_at DESC);

CREATE TABLE IF NOT EXISTS forward_stability_period (
    run_id uuid NOT NULL REFERENCES forward_stability_run(id),
    frequency text NOT NULL CHECK (
        frequency IN ('weekly_5d', 'monthly_20d')
    ),
    period_index integer NOT NULL CHECK (period_index >= 1),
    period_start date NOT NULL,
    period_end date NOT NULL,
    observation_day_count integer NOT NULL
        CHECK (observation_day_count >= 1),
    expected_day_count integer NOT NULL
        CHECK (expected_day_count IN (5, 20)),
    complete boolean NOT NULL,
    account_compounded_return numeric(30, 12),
    benchmark_compounded_return numeric(30, 12),
    observed_return_spread numeric(30, 12),
    average_one_way_turnover numeric(30, 12) NOT NULL,
    worst_drawdown numeric(30, 12) NOT NULL,
    average_cash_weight numeric(30, 12) NOT NULL,
    maximum_security_weight numeric(30, 12) NOT NULL,
    maximum_top10_weight numeric(30, 12) NOT NULL,
    minimum_factor_coverage numeric(30, 12) NOT NULL,
    critical_alert_count integer NOT NULL DEFAULT 0
        CHECK (critical_alert_count >= 0),
    warning_alert_count integer NOT NULL DEFAULT 0
        CHECK (warning_alert_count >= 0),
    terminal_unresolved_day_count integer NOT NULL DEFAULT 0
        CHECK (terminal_unresolved_day_count >= 0),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, frequency, period_index)
);

CREATE INDEX IF NOT EXISTS forward_stability_period_lookup_idx
    ON forward_stability_period(run_id, frequency, period_index);

CREATE TABLE IF NOT EXISTS forward_stability_drift (
    run_id uuid NOT NULL REFERENCES forward_stability_run(id),
    metric_code text NOT NULL,
    baseline_observation_count integer NOT NULL
        CHECK (baseline_observation_count >= 0),
    forward_observation_count integer NOT NULL
        CHECK (forward_observation_count >= 0),
    baseline_mean numeric(30, 12),
    baseline_sample_std numeric(30, 12),
    forward_mean numeric(30, 12),
    normalized_shift numeric(30, 12),
    absolute_shift_threshold numeric(30, 12) NOT NULL
        CHECK (absolute_shift_threshold = 1),
    insufficient_reference boolean NOT NULL,
    breach boolean NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, metric_code)
);

CREATE INDEX IF NOT EXISTS forward_stability_drift_lookup_idx
    ON forward_stability_drift(run_id, breach DESC, metric_code);
