BEGIN;

CREATE TABLE IF NOT EXISTS player_game_stats (
    game_id TEXT NOT NULL,
    provider_player_id TEXT NOT NULL,
    player_name TEXT NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('home', 'away')),
    pts INTEGER NOT NULL CHECK (pts >= 0),
    reb INTEGER NOT NULL CHECK (reb >= 0),
    ast INTEGER NOT NULL CHECK (ast >= 0),
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (game_id, provider_player_id)
);
CREATE INDEX IF NOT EXISTS idx_player_game_stats_name ON player_game_stats (LOWER(player_name));

COMMIT;
