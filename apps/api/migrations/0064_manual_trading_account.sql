CREATE TABLE IF NOT EXISTS manual_trading_account (
    id uuid PRIMARY KEY,
    account_code text NOT NULL UNIQUE,
    account_name text NOT NULL,
    lifecycle_status text NOT NULL CHECK (
        lifecycle_status IN ('initialized', 'active', 'suspended', 'closed')
    ),
    start_trade_date date NOT NULL,
    currency char(3) NOT NULL DEFAULT 'CNY' CHECK (currency = 'CNY'),
    initial_capital_cny numeric(24, 2) NOT NULL CHECK (initial_capital_cny > 0),
    cash_balance_cny numeric(24, 2) NOT NULL CHECK (cash_balance_cny >= 0),
    total_position_limit_rate numeric(12, 8) NOT NULL CHECK (
        total_position_limit_rate > 0 AND total_position_limit_rate <= 1
    ),
    single_position_limit_rate numeric(12, 8) NOT NULL CHECK (
        single_position_limit_rate > 0 AND single_position_limit_rate <= 1
    ),
    maximum_holding_count integer NOT NULL CHECK (maximum_holding_count >= 1),
    board_lot_size integer NOT NULL CHECK (board_lot_size = 100),
    order_mode text NOT NULL CHECK (order_mode = 'manual_limit_only'),
    automatic_order_allowed boolean NOT NULL DEFAULT false CHECK (
        automatic_order_allowed = false
    ),
    leverage_allowed boolean NOT NULL DEFAULT false CHECK (leverage_allowed = false),
    shorting_allowed boolean NOT NULL DEFAULT false CHECK (shorting_allowed = false),
    post_exit_review_mode text NOT NULL CHECK (
        post_exit_review_mode = 'automatic_on_full_exit'
    ),
    configuration jsonb NOT NULL,
    configuration_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (single_position_limit_rate <= total_position_limit_rate),
    CHECK (cash_balance_cny <= initial_capital_cny * 2)
);

CREATE TABLE IF NOT EXISTS manual_strategy_binding (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES manual_trading_account(id),
    strategy_version_id uuid NOT NULL REFERENCES backtest_strategy_version(id),
    activation_status text NOT NULL CHECK (
        activation_status IN ('active_observation', 'initialized_disabled')
    ),
    allocation_limit_rate numeric(12, 8) NOT NULL CHECK (
        allocation_limit_rate >= 0 AND allocation_limit_rate <= 1
    ),
    frozen_configuration jsonb NOT NULL,
    frozen_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(account_id, strategy_version_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS manual_strategy_one_active_idx
    ON manual_strategy_binding(account_id)
    WHERE activation_status='active_observation';

CREATE TABLE IF NOT EXISTS manual_pretrade_check (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES manual_trading_account(id),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    side text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    trade_date date NOT NULL,
    requested_share_quantity numeric(24, 0) NOT NULL CHECK (requested_share_quantity > 0),
    reference_price numeric(20, 6) NOT NULL CHECK (reference_price > 0),
    allowed boolean NOT NULL,
    reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    account_rule_snapshot jsonb NOT NULL,
    tradeability_snapshot jsonb NOT NULL,
    quote_snapshot jsonb NOT NULL,
    expires_at timestamptz NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS manual_pretrade_check_lookup_idx
    ON manual_pretrade_check(account_id, ts_code, created_at DESC);

CREATE TABLE IF NOT EXISTS manual_trade_fill (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES manual_trading_account(id),
    pretrade_check_id uuid NOT NULL REFERENCES manual_pretrade_check(id),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    side text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    trade_date date NOT NULL,
    executed_at timestamptz NOT NULL,
    share_quantity numeric(24, 0) NOT NULL CHECK (share_quantity > 0),
    execution_price numeric(20, 6) NOT NULL CHECK (execution_price > 0),
    gross_amount_cny numeric(24, 2) NOT NULL CHECK (gross_amount_cny > 0),
    commission_cny numeric(24, 2) NOT NULL DEFAULT 0 CHECK (commission_cny >= 0),
    stamp_duty_cny numeric(24, 2) NOT NULL DEFAULT 0 CHECK (stamp_duty_cny >= 0),
    other_fee_cny numeric(24, 2) NOT NULL DEFAULT 0 CHECK (other_fee_cny >= 0),
    cash_delta_cny numeric(24, 2) NOT NULL,
    broker_reference text,
    input_source text NOT NULL DEFAULT 'manual_broker_fill' CHECK (
        input_source = 'manual_broker_fill'
    ),
    automatic_order boolean NOT NULL DEFAULT false CHECK (automatic_order = false),
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(account_id, broker_reference)
);

CREATE INDEX IF NOT EXISTS manual_trade_fill_account_idx
    ON manual_trade_fill(account_id, trade_date DESC, executed_at DESC);

CREATE TABLE IF NOT EXISTS manual_position_lot (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES manual_trading_account(id),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    buy_fill_id uuid NOT NULL UNIQUE REFERENCES manual_trade_fill(id),
    acquired_trade_date date NOT NULL,
    original_share_quantity numeric(24, 0) NOT NULL CHECK (original_share_quantity > 0),
    remaining_share_quantity numeric(24, 0) NOT NULL CHECK (remaining_share_quantity >= 0),
    cost_basis_cny numeric(24, 2) NOT NULL CHECK (cost_basis_cny > 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (remaining_share_quantity <= original_share_quantity)
);

CREATE INDEX IF NOT EXISTS manual_position_lot_open_idx
    ON manual_position_lot(account_id, ts_code, acquired_trade_date)
    WHERE remaining_share_quantity > 0;

CREATE TABLE IF NOT EXISTS manual_trade_lot_allocation (
    sell_fill_id uuid NOT NULL REFERENCES manual_trade_fill(id),
    position_lot_id uuid NOT NULL REFERENCES manual_position_lot(id),
    allocated_share_quantity numeric(24, 0) NOT NULL CHECK (allocated_share_quantity > 0),
    allocated_cost_basis_cny numeric(24, 2) NOT NULL CHECK (allocated_cost_basis_cny > 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (sell_fill_id, position_lot_id)
);

CREATE TABLE IF NOT EXISTS manual_closed_episode (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES manual_trading_account(id),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    opened_trade_date date NOT NULL,
    closed_trade_date date NOT NULL,
    total_share_quantity numeric(24, 0) NOT NULL CHECK (total_share_quantity > 0),
    cost_basis_cny numeric(24, 2) NOT NULL CHECK (cost_basis_cny > 0),
    net_proceeds_cny numeric(24, 2) NOT NULL CHECK (net_proceeds_cny >= 0),
    realized_pnl_cny numeric(24, 2) NOT NULL,
    realized_return numeric(30, 12) NOT NULL,
    close_fill_id uuid NOT NULL UNIQUE REFERENCES manual_trade_fill(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (closed_trade_date >= opened_trade_date)
);

CREATE TABLE IF NOT EXISTS manual_post_exit_review (
    id uuid PRIMARY KEY,
    episode_id uuid NOT NULL UNIQUE REFERENCES manual_closed_episode(id),
    trigger_mode text NOT NULL CHECK (trigger_mode = 'automatic'),
    status text NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    review_version text NOT NULL,
    frozen_strategy_binding_id uuid NOT NULL REFERENCES manual_strategy_binding(id),
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    lineage jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz
);

CREATE OR REPLACE FUNCTION prevent_manual_evidence_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'manual trading evidence is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS manual_fill_append_only ON manual_trade_fill;
CREATE TRIGGER manual_fill_append_only
BEFORE UPDATE OR DELETE ON manual_trade_fill
FOR EACH ROW EXECUTE FUNCTION prevent_manual_evidence_mutation();

DROP TRIGGER IF EXISTS manual_allocation_append_only ON manual_trade_lot_allocation;
CREATE TRIGGER manual_allocation_append_only
BEFORE UPDATE OR DELETE ON manual_trade_lot_allocation
FOR EACH ROW EXECUTE FUNCTION prevent_manual_evidence_mutation();

DROP TRIGGER IF EXISTS manual_episode_append_only ON manual_closed_episode;
CREATE TRIGGER manual_episode_append_only
BEFORE UPDATE OR DELETE ON manual_closed_episode
FOR EACH ROW EXECUTE FUNCTION prevent_manual_evidence_mutation();

COMMENT ON TABLE manual_trading_account IS
    'Manual-only research execution account. It cannot create or submit broker orders.';
COMMENT ON TABLE manual_pretrade_check IS
    'Short-lived, auditable pre-trade decision combining account limits, point-in-time gates and quote freshness.';
COMMENT ON TABLE manual_trade_fill IS
    'Append-only broker fill evidence entered by a human after external execution.';
COMMENT ON TABLE manual_post_exit_review IS
    'Automatically generated post-exit performance review and frozen-parameter episode replay.';
