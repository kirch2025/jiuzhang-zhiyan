ALTER TABLE manual_position_lot
    ADD COLUMN IF NOT EXISTS position_cycle_id uuid;

UPDATE manual_position_lot
SET position_cycle_id=id
WHERE position_cycle_id IS NULL;

ALTER TABLE manual_position_lot
    ALTER COLUMN position_cycle_id SET NOT NULL;

CREATE INDEX IF NOT EXISTS manual_position_lot_cycle_idx
    ON manual_position_lot(position_cycle_id, acquired_trade_date);

COMMENT ON COLUMN manual_position_lot.position_cycle_id IS
    'Groups all buy lots and partial sells belonging to one flat-to-flat position episode.';
