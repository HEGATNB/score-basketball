BEGIN;

SET LOCAL TIME ZONE 'UTC';

-- Preserve the existing analytical views. RESTRICT rejects unexpected dependencies.
DO $$
DECLARE
    sides_id REGCLASS := to_regclass('v_game_team_sides');
    summary_id REGCLASS := to_regclass('mv_team_season_summary');
    sides_sql TEXT := pg_get_viewdef(sides_id, true);
    summary_sql TEXT := pg_get_viewdef(summary_id, true);
    sides_owner TEXT := (SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = sides_id);
    summary_owner TEXT := (SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = summary_id);
    view_grants TEXT[];
    statement TEXT;
BEGIN
    SELECT ARRAY_AGG(format(
        'GRANT %s ON TABLE %I TO %s%s',
        acl.privilege_type, relation.relname,
        CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(acl.grantee)) END,
        CASE WHEN acl.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END
    ))
    INTO view_grants
    FROM pg_class relation CROSS JOIN LATERAL aclexplode(relation.relacl) acl
    WHERE relation.oid IN (sides_id, summary_id) AND acl.grantee <> relation.relowner;

    DROP MATERIALIZED VIEW IF EXISTS mv_team_season_summary;
    DROP VIEW IF EXISTS v_game_team_sides;

    ALTER TABLE game
        ALTER COLUMN game_date TYPE TIMESTAMPTZ
        USING NULLIF(BTRIM(CAST(game_date AS TEXT)), '')::timestamptz;

    IF sides_sql IS NOT NULL THEN
        EXECUTE 'CREATE VIEW v_game_team_sides AS ' || sides_sql;
    END IF;
    IF summary_sql IS NOT NULL THEN
        EXECUTE 'CREATE MATERIALIZED VIEW mv_team_season_summary AS ' || summary_sql;
        CREATE UNIQUE INDEX mv_team_season_summary_pk ON mv_team_season_summary (team_id, season_id);
    END IF;
    FOREACH statement IN ARRAY COALESCE(view_grants, ARRAY[]::TEXT[]) LOOP
        EXECUTE statement;
    END LOOP;
    IF sides_owner IS NOT NULL THEN
        EXECUTE format('ALTER VIEW v_game_team_sides OWNER TO %I', sides_owner);
    END IF;
    IF summary_owner IS NOT NULL THEN
        EXECUTE format('ALTER MATERIALIZED VIEW mv_team_season_summary OWNER TO %I', summary_owner);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_game_home_date ON game (team_id_home, game_date DESC);
CREATE INDEX IF NOT EXISTS idx_game_away_date ON game (team_id_away, game_date DESC);
CREATE INDEX IF NOT EXISTS idx_game_pending_date ON game (game_date)
    WHERE pts_home IS NULL OR pts_away IS NULL;

COMMIT;
