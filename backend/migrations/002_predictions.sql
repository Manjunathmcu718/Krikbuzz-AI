-- Existing picks predate per-cycle tracking. Keep their scores and associate
-- them with the match's cycle at migration time.
ALTER TABLE predictions ADD COLUMN IF NOT EXISTS cycle_id INT CHECK (cycle_id > 0);
UPDATE predictions AS p SET cycle_id = m.cycle_id
FROM matches AS m WHERE p.match_id = m.id AND p.cycle_id IS NULL;
ALTER TABLE predictions ALTER COLUMN cycle_id SET NOT NULL;

ALTER TABLE predictions
    DROP CONSTRAINT IF EXISTS predictions_user_id_match_id_innings_over_num_key;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'predictions'::regclass
          AND conname = 'predictions_user_cycle_over_key'
    ) THEN
        ALTER TABLE predictions ADD CONSTRAINT predictions_user_cycle_over_key
            UNIQUE (user_id, match_id, cycle_id, innings, over_num);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS predictions_match_over_idx
    ON predictions (match_id, cycle_id, innings, over_num);
