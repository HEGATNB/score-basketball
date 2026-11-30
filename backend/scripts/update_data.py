import psycopg2
from psycopg2.extras import RealDictCursor, execute_values
from contextlib import closing
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import time
import sys
import os
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))
from config import config
from services.espn_provider import ESPN_SCOREBOARD, ESPN_SUMMARY, ESPNFeedError, fetch_json
from services.espn_boxscore import parse_boxscore

DB_NAME = config.DB_NAME
DB_USER = config.DB_USER
DB_PASSWORD = config.DB_PASSWORD
DB_HOST = config.DB_HOST
DB_PORT = config.DB_PORT
NBA_TIMEZONE = ZoneInfo("America/New_York")

# Расширенный маппинг названий команд из ESPN в аббревиатуры БД
TEAM_NAME_MAP = {
    # Полные названия
    'Atlanta Hawks': 'ATL',
    'Boston Celtics': 'BOS',
    'Brooklyn Nets': 'BKN',
    'Charlotte Hornets': 'CHA',
    'Chicago Bulls': 'CHI',
    'Cleveland Cavaliers': 'CLE',
    'Dallas Mavericks': 'DAL',
    'Denver Nuggets': 'DEN',
    'Detroit Pistons': 'DET',
    'Golden State Warriors': 'GSW',
    'Houston Rockets': 'HOU',
    'Indiana Pacers': 'IND',
    'LA Clippers': 'LAC',
    'Los Angeles Clippers': 'LAC',
    'Los Angeles Lakers': 'LAL',
    'Memphis Grizzlies': 'MEM',
    'Miami Heat': 'MIA',
    'Milwaukee Bucks': 'MIL',
    'Minnesota Timberwolves': 'MIN',
    'New Orleans Pelicans': 'NOP',
    'New York Knicks': 'NYK',
    'Oklahoma City Thunder': 'OKC',
    'Orlando Magic': 'ORL',
    'Philadelphia 76ers': 'PHI',
    'Phoenix Suns': 'PHX',
    'Portland Trail Blazers': 'POR',
    'Sacramento Kings': 'SAC',
    'San Antonio Spurs': 'SAS',
    'Toronto Raptors': 'TOR',
    'Utah Jazz': 'UTA',
    'Washington Wizards': 'WAS',

    # Сокращенные названия из ESPN
    'Atlanta': 'ATL',
    'Boston': 'BOS',
    'Brooklyn': 'BKN',
    'Charlotte': 'CHA',
    'Chicago': 'CHI',
    'Cleveland': 'CLE',
    'Dallas': 'DAL',
    'Denver': 'DEN',
    'Detroit': 'DET',
    'Golden State': 'GSW',
    'Houston': 'HOU',
    'Indiana': 'IND',
    'LA Clippers': 'LAC',
    'LA Lakers': 'LAL',
    'Memphis': 'MEM',
    'Miami': 'MIA',
    'Milwaukee': 'MIL',
    'Minnesota': 'MIN',
    'New Orleans': 'NOP',
    'New York': 'NYK',
    'Oklahoma City': 'OKC',
    'Orlando': 'ORL',
    'Philadelphia': 'PHI',
    'Phoenix': 'PHX',
    'Portland': 'POR',
    'Sacramento': 'SAC',
    'San Antonio': 'SAS',
    'Toronto': 'TOR',
    'Utah': 'UTA',
    'Washington': 'WAS',

    # Варианты с точкой
    'L.A. Clippers': 'LAC',
    'L.A. Lakers': 'LAL',

    # Специальные
    'Team Stars': 'ALL',
    'Team Stripes': 'ALL',
    'World': 'ALL',
    'USA': 'ALL',
}

SPECIAL_GAME_KEYWORDS = ['Team', 'World', 'USA', 'All-Star', 'All Star', 'Rising Stars', 'Celebrity']


def get_db_connection():
    conn = psycopg2.connect(
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        host=DB_HOST,
        port=DB_PORT,
        cursor_factory=RealDictCursor
    )
    return conn

# Найти аббривеатуру
def find_team_abbrev(team_name: str) -> str:
    if not team_name:
        return None

    team_name_lower = team_name.lower()

    # 1. Точное совпадение
    for name, abbrev in TEAM_NAME_MAP.items():
        if name.lower() == team_name_lower:
            return abbrev

    # 2. Частичное совпадение (город или название)
    for name, abbrev in TEAM_NAME_MAP.items():
        name_parts = name.lower().split()
        for part in name_parts:
            if part in team_name_lower and len(part) > 3:
                return abbrev

    # 3. Поиск по аббревиатуре
    team_name_upper = team_name.upper()
    if team_name_upper in TEAM_NAME_MAP.values():
        return team_name_upper

    return None


def get_team_id_map(conn):
    #Создание словаря {team_abbreviation: team_id} из таблицы game""".
    cursor = conn.cursor()
    cursor.execute("""
        SELECT DISTINCT team_abbreviation_home as abbrev, team_id_home as team_id 
        FROM game 
        WHERE team_id_home IS NOT NULL
        UNION
        SELECT DISTINCT team_abbreviation_away as abbrev, team_id_away as team_id 
        FROM game 
        WHERE team_id_away IS NOT NULL
    """)
    rows = cursor.fetchall()
    team_map = {row['abbrev']: row['team_id'] for row in rows}
    cursor.close()
    team_map['ALL'] = 0
    print(f"  Found {len(team_map)} teams in database")
    return team_map


def get_update_window_days(conn, minimum_days=2, max_days=120):
    """Возвращает окно догрузки от последней даты в game до текущего дня."""
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT MAX(game_date) AS last_game_date
            FROM game
            WHERE game_date IS NOT NULL
        """)
        row = cursor.fetchone()
        raw_last_date = row.get('last_game_date') if row else None
        if not raw_last_date:
            return minimum_days

        if isinstance(raw_last_date, datetime):
            last_date = raw_last_date.astimezone(NBA_TIMEZONE).date() if raw_last_date.tzinfo else raw_last_date.date()
        else:
            raw_text = str(raw_last_date).strip()
            try:
                last_date = datetime.fromisoformat(raw_text.replace('Z', '+00:00')).date()
            except ValueError:
                last_date = datetime.strptime(raw_text[:19], "%Y-%m-%d %H:%M:%S").date()

        gap_days = (datetime.now(NBA_TIMEZONE).date() - last_date).days + 1
        return max(minimum_days, min(gap_days, max_days))
    except Exception as e:
        print(f"Could not calculate update window, fallback to {minimum_days} days: {e}")
        return minimum_days
    finally:
        cursor.close()


def is_special_game(away_name, home_name):
    combined = f"{away_name} {home_name}".lower()
    for keyword in SPECIAL_GAME_KEYWORDS:
        if keyword.lower() in combined:
            return True
    return False


def fetch_espn_games(date):
    """Получение списка игр с ESPN API"""
    date_str = date.strftime("%Y%m%d")
    params = {"dates": date_str, "limit": 100}
    data = fetch_json(ESPN_SCOREBOARD, params=params, timeout=15, collection="events", attempts=3)
    print(f"Fetched {len(data['events'])} events from ESPN for {date}")
    return data["events"]


def fetch_detailed_stats(game_id):
    """Получение детальной статистики игры"""
    params = {"event": game_id}

    try:
        data = fetch_json(ESPN_SUMMARY, params=params, timeout=10)
        return parse_boxscore(data.get("boxscore") or {})
    except ESPNFeedError:
        return None


def is_completed_game(event, competition):
    status = event.get("status") or competition.get("status") or {}
    status_type = status.get("type") or {}
    return status_type.get("state") == "post" and status_type.get("completed") is True


def _store_player_stats(cursor, game_id, boxscore):
    if not boxscore or not boxscore["players"]:
        return
    execute_values(cursor, """
        INSERT INTO player_game_stats (game_id, provider_player_id, player_name, side, pts, reb, ast)
        VALUES %s
        ON CONFLICT (game_id, provider_player_id) DO UPDATE SET
            player_name = EXCLUDED.player_name, side = EXCLUDED.side, pts = EXCLUDED.pts,
            reb = EXCLUDED.reb, ast = EXCLUDED.ast, fetched_at = now()
    """, [(game_id, *player) for player in boxscore["players"]])


def parse_espn_game(event, team_id_map, boxscores):
    """Парсит данные с API и приводит их к структуре как в базе"""
    try:
        game_id = event['id']
        game_date = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
        if game_date.tzinfo is None:
            return None

        competitions = event.get('competitions', [{}])[0]
        competitors = competitions.get('competitors', [])
        if len(competitors) < 2:
            return None

        # Определяем домашнюю и гостевую команды
        away_competitor = None
        home_competitor = None
        for comp in competitors:
            if comp.get('homeAway') == 'home':
                home_competitor = comp
            else:
                away_competitor = comp

        if not home_competitor or not away_competitor:
            return None

        away_team_name = away_competitor.get('team', {}).get('displayName', '')
        home_team_name = home_competitor.get('team', {}).get('displayName', '')

        # Также пробуем получить короткие названия
        away_team_short = away_competitor.get('team', {}).get('shortDisplayName', '')
        home_team_short = home_competitor.get('team', {}).get('shortDisplayName', '')

        # Проверка на специальные игры
        if is_special_game(away_team_name, home_team_name):
            print(f"Skipping special game: {away_team_name} vs {home_team_name}")
            return None

        # Находим аббревиатуры
        away_abbrev = find_team_abbrev(away_team_name) or find_team_abbrev(away_team_short)
        home_abbrev = find_team_abbrev(home_team_name) or find_team_abbrev(home_team_short)

        if not away_abbrev or not home_abbrev:
            print(f"Could not map teams: '{away_team_name}' -> {away_abbrev}, '{home_team_name}' -> {home_abbrev}")
            return None

        away_id = team_id_map.get(away_abbrev)
        home_id = team_id_map.get(home_abbrev)

        if not away_id or not home_id:
            print(f"Team ID not found: {away_abbrev}={away_id}, {home_abbrev}={home_id}")
            return None

        completed = is_completed_game(event, competitions)
        away_score = int(away_competitor.get('score', 0) or 0) if completed else 0
        home_score = int(home_competitor.get('score', 0) or 0) if completed else 0
        if completed and (min(home_score, away_score) <= 0 or home_score == away_score):
            return None
        home_win = home_score > away_score

        if completed and game_id not in boxscores:
            boxscores[game_id] = fetch_detailed_stats(game_id)
        detailed_stats = boxscores.get(game_id)
        home_stats = detailed_stats.get('home', {}) if detailed_stats else {}
        away_stats = detailed_stats.get('away', {}) if detailed_stats else {}

        def safe_pct(made, att):
            return round(made / att, 3) if att and att > 0 else 0

        # Определяем season_id
        year = game_date.year
        season_id = f"2{year - 1 if game_date.month < 10 else year}"

        return {
            'game_id': f"ESPN_{game_id}",
            'game_date': game_date.astimezone(timezone.utc),
            'season_id': season_id,
            'season_type': 'Regular Season',
            'team_id_home': home_id,
            'team_abbreviation_home': home_abbrev,
            'team_name_home': home_team_name,
            'matchup_home': f"{home_abbrev} vs. {away_abbrev}",
            'wl_home': 'W' if home_win else 'L' if home_score > 0 else None,
            'pts_home': home_score if home_score > 0 else None,
            'team_id_away': away_id,
            'team_abbreviation_away': away_abbrev,
            'team_name_away': away_team_name,
            'matchup_away': f"{away_abbrev} @ {home_abbrev}",
            'wl_away': 'L' if home_win else 'W' if away_score > 0 else None,
            'pts_away': away_score if away_score > 0 else None,
            'fgm_home': home_stats.get('fieldGoalsMade', 0),
            'fga_home': home_stats.get('fieldGoalsAttempted', 0),
            'fg_pct_home': safe_pct(home_stats.get('fieldGoalsMade', 0), home_stats.get('fieldGoalsAttempted', 0)),
            'fg3m_home': home_stats.get('threePointFieldGoalsMade', 0),
            'fg3a_home': home_stats.get('threePointFieldGoalsAttempted', 0),
            'fg3_pct_home': safe_pct(home_stats.get('threePointFieldGoalsMade', 0),
                                     home_stats.get('threePointFieldGoalsAttempted', 0)),
            'ftm_home': home_stats.get('freeThrowsMade', 0),
            'fta_home': home_stats.get('freeThrowsAttempted', 0),
            'ft_pct_home': safe_pct(home_stats.get('freeThrowsMade', 0), home_stats.get('freeThrowsAttempted', 0)),
            'oreb_home': home_stats.get('offensiveRebounds', 0),
            'dreb_home': home_stats.get('defensiveRebounds', 0),
            'reb_home': home_stats.get('rebounds', 0),
            'ast_home': home_stats.get('assists', 0),
            'stl_home': home_stats.get('steals', 0),
            'blk_home': home_stats.get('blocks', 0),
            'tov_home': home_stats.get('turnovers', 0),
            'pf_home': home_stats.get('fouls', 0),
            'fgm_away': away_stats.get('fieldGoalsMade', 0),
            'fga_away': away_stats.get('fieldGoalsAttempted', 0),
            'fg_pct_away': safe_pct(away_stats.get('fieldGoalsMade', 0), away_stats.get('fieldGoalsAttempted', 0)),
            'fg3m_away': away_stats.get('threePointFieldGoalsMade', 0),
            'fg3a_away': away_stats.get('threePointFieldGoalsAttempted', 0),
            'fg3_pct_away': safe_pct(away_stats.get('threePointFieldGoalsMade', 0),
                                     away_stats.get('threePointFieldGoalsAttempted', 0)),
            'ftm_away': away_stats.get('freeThrowsMade', 0),
            'fta_away': away_stats.get('freeThrowsAttempted', 0),
            'ft_pct_away': safe_pct(away_stats.get('freeThrowsMade', 0), away_stats.get('freeThrowsAttempted', 0)),
            'oreb_away': away_stats.get('offensiveRebounds', 0),
            'dreb_away': away_stats.get('defensiveRebounds', 0),
            'reb_away': away_stats.get('rebounds', 0),
            'ast_away': away_stats.get('assists', 0),
            'stl_away': away_stats.get('steals', 0),
            'blk_away': away_stats.get('blocks', 0),
            'tov_away': away_stats.get('turnovers', 0),
            'pf_away': away_stats.get('fouls', 0),
            'min': 240,
            'plus_minus_home': 0,
            'plus_minus_away': 0,
            'video_available_home': 0,
            'video_available_away': 0
        }
    except Exception as e:
        print(f"Error parsing game: {e}")
        return None


def insert_game(conn, game, boxscore):
    """Идемпотентная вставка матча.

    Использует UNIQUE(game_id) + ON CONFLICT DO NOTHING вместо SELECT-перед-INSERT,
    что устраняет гонку и лишний запрос. Требует уникальное ограничение по game_id
    (создаётся миграцией backend/migrations/001_reference_catalog_analytics.sql).
    """
    cursor = conn.cursor()

    columns = ', '.join(game.keys())
    placeholders = ', '.join(['%s'] * len(game))
    query = f"INSERT INTO game ({columns}) VALUES ({placeholders}) ON CONFLICT (game_id) DO NOTHING"

    try:
        cursor.execute(query, list(game.values()))
        inserted = cursor.rowcount > 0
        _store_player_stats(cursor, game["game_id"], boxscore)
        conn.commit()
        return inserted
    except Exception as e:
        print(f" Error inserting game: {e}")
        conn.rollback()
        raise
    finally:
        cursor.close()

# Обновляет результаты существующих матчей за последние дни
def update_existing_games(conn, events_by_date, boxscores, updated_espn_ids):
    print(f"\n{'=' * 60}")
    print(" UPDATING EXISTING GAMES")
    print(f"Checking games from last {len(events_by_date)} days")
    print(f"{'=' * 60}")

    cursor = conn.cursor()
    updated_count = 0

    for date, events in events_by_date.items():
        print(f"\n Checking games for {date}")

        day_start = datetime.combine(date, datetime.min.time(), tzinfo=NBA_TIMEZONE)
        next_start = datetime.combine(date + timedelta(days=1), datetime.min.time(), tzinfo=NBA_TIMEZONE)
        cursor.execute("""
            SELECT game_id, team_id_home, team_id_away, team_abbreviation_home, team_abbreviation_away,
                   team_name_home, team_name_away, pts_home, pts_away, wl_home, wl_away
            FROM game
            WHERE game_date >= %s AND game_date < %s
              AND (pts_home IS NULL OR pts_away IS NULL)
        """, (day_start, next_start))

        pending_games = cursor.fetchall()

        if not pending_games:
            print(f"No pending games for {date}")
            continue

        print(f"Found {len(pending_games)} pending games")

        if not events:
            continue

        espn_games = {}
        for event in events:
            try:
                competitions = event.get('competitions', [{}])[0]
                if not is_completed_game(event, competitions):
                    continue
                competitors = competitions.get('competitors', [])
                if len(competitors) >= 2:
                    home_name = ''
                    away_name = ''
                    for competitor in competitors:
                        team_name = competitor.get('team', {}).get('displayName', '')
                        if competitor.get('homeAway') == 'home':
                            home_name = team_name
                        else:
                            away_name = team_name
                    if home_name and away_name:
                        espn_games[f"{home_name}_{away_name}"] = event
                    espn_games[event.get('id')] = event
            except Exception:
                continue

        for game in pending_games:
            game_data = dict(game)
            home_name = game_data.get("team_name_home")
            away_name = game_data.get("team_name_away")
            game_id = game_data.get("game_id")

            espn_game = espn_games.get(f"{home_name}_{away_name}")
            if not espn_game:
                clean_id = game_id.replace("ESPN_", "")
                espn_game = espn_games.get(clean_id)

            if not espn_game:
                continue

            espn_id = espn_game["id"]
            if espn_id not in boxscores:
                boxscores[espn_id] = fetch_detailed_stats(espn_id)
            detailed_stats = boxscores[espn_id]

            competitions = espn_game.get('competitions', [{}])[0]
            competitors = competitions.get('competitors', [])
            home_score = 0
            away_score = 0

            for comp in competitors:
                if comp.get('homeAway') == 'home':
                    home_score = int(comp.get('score', 0) or 0)
                else:
                    away_score = int(comp.get('score', 0) or 0)

            if min(home_score, away_score) <= 0 or home_score == away_score:
                continue

            home_win = home_score > away_score
            home_stats = detailed_stats["home"] if detailed_stats else {}
            away_stats = detailed_stats["away"] if detailed_stats else {}

            def safe_pct(made, att):
                return round(made / att, 3) if att and att > 0 else 0

            try:
                cursor.execute("""
                    UPDATE game SET
                        pts_home = %s, pts_away = %s,
                        wl_home = %s, wl_away = %s,
                        fgm_home = %s, fga_home = %s, fg_pct_home = %s,
                        fg3m_home = %s, fg3a_home = %s, fg3_pct_home = %s,
                        ftm_home = %s, fta_home = %s, ft_pct_home = %s,
                        oreb_home = %s, dreb_home = %s, reb_home = %s,
                        ast_home = %s, stl_home = %s, blk_home = %s,
                        tov_home = %s, pf_home = %s,
                        fgm_away = %s, fga_away = %s, fg_pct_away = %s,
                        fg3m_away = %s, fg3a_away = %s, fg3_pct_away = %s,
                        ftm_away = %s, fta_away = %s, ft_pct_away = %s,
                        oreb_away = %s, dreb_away = %s, reb_away = %s,
                        ast_away = %s, stl_away = %s, blk_away = %s,
                        tov_away = %s, pf_away = %s
                    WHERE game_id = %s
                """, (
                    home_score, away_score,
                    'W' if home_win else 'L', 'L' if home_win else 'W',
                    home_stats.get('fieldGoalsMade', 0), home_stats.get('fieldGoalsAttempted', 0),
                    safe_pct(home_stats.get('fieldGoalsMade', 0), home_stats.get('fieldGoalsAttempted', 0)),
                    home_stats.get('threePointFieldGoalsMade', 0), home_stats.get('threePointFieldGoalsAttempted', 0),
                    safe_pct(home_stats.get('threePointFieldGoalsMade', 0),
                             home_stats.get('threePointFieldGoalsAttempted', 0)),
                    home_stats.get('freeThrowsMade', 0), home_stats.get('freeThrowsAttempted', 0),
                    safe_pct(home_stats.get('freeThrowsMade', 0), home_stats.get('freeThrowsAttempted', 0)),
                    home_stats.get('offensiveRebounds', 0), home_stats.get('defensiveRebounds', 0),
                    home_stats.get('rebounds', 0),
                    home_stats.get('assists', 0), home_stats.get('steals', 0), home_stats.get('blocks', 0),
                    home_stats.get('turnovers', 0), home_stats.get('fouls', 0),
                    away_stats.get('fieldGoalsMade', 0), away_stats.get('fieldGoalsAttempted', 0),
                    safe_pct(away_stats.get('fieldGoalsMade', 0), away_stats.get('fieldGoalsAttempted', 0)),
                    away_stats.get('threePointFieldGoalsMade', 0), away_stats.get('threePointFieldGoalsAttempted', 0),
                    safe_pct(away_stats.get('threePointFieldGoalsMade', 0),
                             away_stats.get('threePointFieldGoalsAttempted', 0)),
                    away_stats.get('freeThrowsMade', 0), away_stats.get('freeThrowsAttempted', 0),
                    safe_pct(away_stats.get('freeThrowsMade', 0), away_stats.get('freeThrowsAttempted', 0)),
                    away_stats.get('offensiveRebounds', 0), away_stats.get('defensiveRebounds', 0),
                    away_stats.get('rebounds', 0),
                    away_stats.get('assists', 0), away_stats.get('steals', 0), away_stats.get('blocks', 0),
                    away_stats.get('turnovers', 0), away_stats.get('fouls', 0),
                    game_data["game_id"]
                ))

                if cursor.rowcount > 0:
                    _store_player_stats(cursor, game_id, detailed_stats)
                    updated_espn_ids.add(espn_id)
                    updated_count += 1
                    print(f" Updated: {home_name} {home_score} - {away_score} {away_name}")
            except Exception:
                conn.rollback()
                raise

        conn.commit()

    cursor.close()
    print(f"\n UPDATE STATS: {updated_count} games updated")
    return updated_count

# Обновляет данные для scheduled матчей и добавляет новые матчи"""
def update_db_with_new_games(db_path=None, days_back=2):
    with closing(get_db_connection()) as conn:
        updated_results, new_count, failed_count, skipped_count = _import_games(conn, days_back)

    # Ошибки обновления представлений не делают импорт неудачным.
    views_refresh = {}
    try:
        from scripts.refresh_analytics_views import refresh_analytics_views
        views_refresh = refresh_analytics_views()
    except Exception as e:
        print(f"  Refresh analytics views skipped/failed: {e}")

    return {
        "updated_results": updated_results,
        "new_games": new_count,
        "failed": failed_count,
        "skipped": skipped_count,
        "analytics_views": views_refresh,
    }


def _import_games(conn, days_back):
    days_back = get_update_window_days(conn, minimum_days=days_back)
    print(f"\n{'=' * 60}")
    print(f"DATABASE UPDATE")
    print(f"Last {days_back} days")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'=' * 60}")

    print(f"Connected to database")

    # Обе фазы получают один снимок ленты. Сбой источника отличается от дня без игр.
    today = datetime.now(NBA_TIMEZONE).date()
    events_by_date = {}
    for offset in range(days_back):
        date = today - timedelta(days=offset)
        events_by_date[date] = fetch_espn_games(date)
        if offset < days_back - 1:
            time.sleep(1)

    boxscores = {}
    updated_espn_ids = set()
    updated_results = update_existing_games(conn, events_by_date, boxscores, updated_espn_ids)

    # Добавляем новые матчи
    print(f"\n{'=' * 60}")
    print("➕ ADDING NEW GAMES")
    print(f"{'=' * 60}")

    team_id_map = get_team_id_map(conn)
    new_count = 0
    failed_count = 0
    skipped_count = 0

    for date, events in events_by_date.items():
        print(f"\n Processing {date}")

        for event in events:
            event_id = event.get("id") if isinstance(event, dict) else None
            if event_id in updated_espn_ids:
                skipped_count += 1
                continue
            game_record = parse_espn_game(event, team_id_map, boxscores)
            if game_record is None:
                failed_count += 1
            elif insert_game(conn, game_record, boxscores.get(event_id)):
                new_count += 1
                print(f" Added: {game_record['team_abbreviation_away']} @ {game_record['team_abbreviation_home']}")
            else:
                skipped_count += 1
            time.sleep(0.3)

    print(f"\n{'=' * 60}")
    print(f"FINAL STATISTICS:")
    print(f"   • Updated results: {updated_results}")
    print(f"   • New games added: {new_count}")
    print(f"   • Failed to add: {failed_count}")
    print(f"   • Skipped (already exist): {skipped_count}")
    print(f"{'=' * 60}")

    return updated_results, new_count, failed_count, skipped_count


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    update_db_with_new_games(days_back=2)
