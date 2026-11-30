from sqlalchemy import text


def comparison(rows, source, season=None):
    if not rows:
        return {"source": source, "season": season, "latestGameAt": None, "periods": []}
    season = season or rows[0]["season_id"]
    season_games = [row for row in rows if row["season_id"] == season]
    groups = {
        "last5": season_games[:5],
        "last10": season_games[:10],
        "season": season_games,
        "home": [row for row in season_games if row["side"] == "home"],
        "away": [row for row in season_games if row["side"] == "away"],
    }
    periods = []
    for name, group in groups.items():
        metrics = {}
        for field in ("pts", "reb", "ast"):
            values = [float(row[field]) for row in group if row[field] is not None]
            metrics[field] = round(sum(values) / len(values), 1) if values else None
        periods.append({"key": name, "games": len(group), **metrics})
    latest = season_games[0]["game_date"] if season_games else None
    return {
        "source": source, "season": season, "latestGameAt": str(latest) if latest is not None else None,
        "periods": periods,
    }


def team_form(db, team_id, season=None):
    rows = db.execute(text("""
        SELECT season_id, game_date, 'home' AS side, pts_home AS pts,
               NULLIF(reb_home, 0) AS reb, NULLIF(ast_home, 0) AS ast
        FROM game
        WHERE team_id_home = :team AND pts_home > 0 AND pts_away > 0 AND pts_home <> pts_away
          AND season_id IS NOT NULL AND game_date IS NOT NULL
        UNION ALL
        SELECT season_id, game_date, 'away' AS side, pts_away AS pts,
               NULLIF(reb_away, 0) AS reb, NULLIF(ast_away, 0) AS ast
        FROM game
        WHERE team_id_away = :team AND pts_home > 0 AND pts_away > 0 AND pts_home <> pts_away
          AND season_id IS NOT NULL AND game_date IS NOT NULL
        ORDER BY game_date DESC
    """), {"team": str(team_id)}).mappings().all()
    return comparison(rows, "SCORE", season)


def player_form(db, player_id, season=None):
    rows = db.execute(text("""
        SELECT g.season_id, g.game_date, s.side, s.pts, s.reb, s.ast, s.provider_player_id
        FROM player_game_stats s
        JOIN game g ON g.game_id = s.game_id
        WHERE LOWER(s.player_name) = (SELECT LOWER(player_name) FROM players WHERE id = :player)
          AND g.season_id IS NOT NULL AND g.game_date IS NOT NULL
          AND g.pts_home > 0 AND g.pts_away > 0 AND g.pts_home <> g.pts_away
        ORDER BY g.game_date DESC, g.game_id DESC
    """), {"player": player_id}).mappings().all()
    if len({row["provider_player_id"] for row in rows}) > 1:
        rows = []
    return comparison(rows, "ESPN", season)
