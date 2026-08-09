ALTER TABLE security_margin_daily
    ADD COLUMN IF NOT EXISTS securities_lending_balance_volume numeric(30, 4);
