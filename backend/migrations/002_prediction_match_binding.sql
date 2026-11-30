BEGIN;

ALTER TABLE predictions ADD COLUMN IF NOT EXISTS game_id TEXT;
CREATE INDEX IF NOT EXISTS idx_predictions_game_id ON predictions (game_id) WHERE game_id IS NOT NULL;

COMMIT;
