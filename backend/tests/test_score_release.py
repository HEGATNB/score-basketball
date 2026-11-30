import hashlib
import hmac
import json
import os
import secrets
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from tempfile import TemporaryDirectory

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

os.environ.setdefault("JWT_SECRET", secrets.token_urlsafe(32))

from services.espn_boxscore import parse_boxscore
from services.form_service import player_form, team_form
from services.import_alerts import send_import_alert
from services.model_artifacts import active_model_directory, publish_model_directory
from services.operations_report import build_report
from services.redis_service import RedisService
from services.sportradar_schedule import normalize_schedule
from services.statistical_prediction import statistical_probability
from services.user_stats_service import UserStatsService, probability_metrics
from config import jwt_ttl_minutes
from scheduler import daily_trigger


class ReleaseTests(unittest.TestCase):
    def test_jwt_maximum_duration_and_schedule(self):
        self.assertEqual(jwt_ttl_minutes("1d"), 1440)
        self.assertEqual(jwt_ttl_minutes("1h"), 60)
        with self.assertRaises(ValueError):
            jwt_ttl_minutes("7d")
        with self.assertRaises(ValueError):
            jwt_ttl_minutes("25h")
        now = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)
        self.assertEqual(daily_trigger().get_next_fire_time(None, now), now.replace(hour=10))

    def test_model_release_pointer_preserves_legacy_location(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            self.assertEqual(active_model_directory(root), root)
            release = root / ("release-" + "a" * 32)
            release.mkdir()
            publish_model_directory(root, release)
            self.assertEqual(active_model_directory(root), release)

    def test_boxscore_preserves_measured_zero_and_excludes_dnp(self):
        details = {
            "teams": [{"team": {"id": "13"}, "homeAway": "away", "statistics": [
                {"name": "totalRebounds", "displayValue": "40"},
                {"name": "fieldGoalsMade-fieldGoalsAttempted", "displayValue": "35-75"},
            ]}],
            "players": [{"team": {"id": "13"}, "statistics": [{
                "labels": ["AST", "PTS", "REB"],
                "athletes": [
                    {"athlete": {"id": "1", "displayName": "Test Player"}, "stats": ["0", "9", "3"]},
                    {"athlete": {"id": "2", "displayName": "Bench Player"}, "didNotPlay": True, "stats": []},
                ],
            }]}],
        }
        result = parse_boxscore(details)
        self.assertEqual(result["away"]["rebounds"], 40)
        self.assertEqual(result["away"]["fieldGoalsAttempted"], 75)
        self.assertEqual(result["players"], [("1", "Test Player", "away", 9, 3, 0)])

    def test_sportradar_fixture_normalizes_ids_and_rejects_invalid_time(self):
        fixture_game = {
            "id": "fixture", "status": "closed", "scheduled": "2026-11-30T20:00:00-05:00", "reference": "00001",
            "home": {"id": "home-id", "alias": "BOS", "reference": "1610612738"},
            "away": {"id": "away-id", "alias": "NYK"},
            "home_points": 112, "away_points": 110,
        }
        report = normalize_schedule({
            "date": "2026-11-30",
            "games": [fixture_game, {**fixture_game, "id": "bad", "scheduled": "invalid"}],
        }, date(2026, 11, 30))
        self.assertEqual(report["matches"][0]["scheduledAt"], "2026-12-01T01:00:00+00:00")
        self.assertTrue(report["matches"][0]["confirmedFinal"])
        self.assertEqual(report["matches"][0]["home"]["nbaId"], "1610612738")
        self.assertEqual(len(report["rejected"]), 1)

    def test_webhook_signs_body_and_retries_with_same_event_id(self):
        env = {"SCORE_ALERT_WEBHOOK_URL": "https://alerts.example.test/score", "SCORE_ALERT_WEBHOOK_SECRET": "fixture-secret"}
        with (
            patch.dict(os.environ, env),
            patch("services.import_alerts.requests.post", side_effect=[Mock(status_code=503), Mock(status_code=204)]) as post,
            patch("services.import_alerts.sleep"),
        ):
            self.assertTrue(send_import_alert("import_failed", "failure-1", {"source": "ESPN"}))
            first, second = [call.kwargs for call in post.call_args_list]
            self.assertEqual(first["data"], second["data"])
            self.assertEqual(first["headers"]["X-Idempotency-Key"], "failure-1")
            digest = hmac.new(b"fixture-secret", first["data"], hashlib.sha256).hexdigest()
            self.assertEqual(first["headers"]["X-SCORE-Signature"], f"sha256={digest}")
            self.assertEqual(json.loads(first["data"])["data"], {"source": "ESPN"})

    def test_login_limit_remains_active_when_redis_is_offline(self):
        with patch.object(RedisService, "_connect"):
            service = RedisService()
        self.assertTrue(service.check_rate_limit("test", limit=2)[0])
        self.assertTrue(service.check_rate_limit("test", limit=2)[0])
        self.assertFalse(service.check_rate_limit("test", limit=2)[0])
        service.reset_rate_limit("test")
        self.assertTrue(service.check_rate_limit("test", limit=2)[0])

    def test_probability_metrics_require_finished_games_and_show_sample_size(self):
        sample = {"probability_team1": 75.0, "team1_id": 1, "actual_winner_id": "1"}
        self.assertIsNone(probability_metrics([sample] * 4)["brierScore"])
        metrics = probability_metrics([sample] * 5)
        self.assertEqual(metrics["sampleSize"], 5)
        self.assertEqual(metrics["brierScore"], 0.0625)
        self.assertEqual(statistical_probability("a", "b", [], [], []), 0.51)


TEST_DATABASE = os.getenv("SCORE_TEST_DATABASE_URL")


@unittest.skipUnless(TEST_DATABASE, "requires the isolated SCORE test database")
class DatabaseTests(unittest.TestCase):
    def test_migrations_and_match_bound_analytics(self):
        engine = create_engine(TEST_DATABASE)
        self.addCleanup(engine.dispose)
        schema = "score_fixture_" + secrets.token_hex(8)
        with engine.connect() as connection:
            connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
            try:
                connection.exec_driver_sql(f"SET search_path TO {schema}")
                connection.exec_driver_sql("""
                    CREATE TABLE users (id INTEGER PRIMARY KEY);
                    CREATE TABLE predictions (
                        id INTEGER PRIMARY KEY, user_id INTEGER, team1_id INTEGER, team2_id INTEGER,
                        probability_team1 FLOAT, probability_team2 FLOAT, confidence FLOAT,
                        expected_score_team1 INTEGER, expected_score_team2 INTEGER, model_version TEXT,
                        created_at TIMESTAMP DEFAULT now()
                    );
                    CREATE TABLE game (
                        game_id TEXT, season_id TEXT, game_date TEXT,
                        team_id_home TEXT, team_id_away TEXT, pts_home INTEGER, pts_away INTEGER,
                        reb_home INTEGER, reb_away INTEGER, ast_home INTEGER, ast_away INTEGER,
                        team_abbreviation_home TEXT, team_abbreviation_away TEXT,
                        team_name_home TEXT, team_name_away TEXT, wl_home TEXT, wl_away TEXT
                    );
                    CREATE TABLE team (id TEXT, full_name TEXT, abbreviation TEXT);
                    CREATE TABLE team_info_common (team_id TEXT, w INTEGER, l INTEGER, season_id TEXT);
                    CREATE TABLE players (
                        id INTEGER, player_name TEXT, team_abbreviation TEXT, season TEXT,
                        gp INTEGER, pts FLOAT, reb FLOAT, ast FLOAT, net_rating FLOAT, ts_pct FLOAT, usg_pct FLOAT
                    );
                    INSERT INTO game (
                        game_id, season_id, game_date, team_id_home, team_id_away,
                        pts_home, pts_away, reb_home, reb_away, ast_home, ast_away
                    ) VALUES
                        ('final', '22026', CAST(current_date AS text), '1', '2', 110, 101, 41, 40, 23, 20),
                        ('other', '22026', CAST(current_date - 1 AS text), '1', '2', 80, 101, 30, 39, 19, 23);
                    INSERT INTO game SELECT * FROM game WHERE game_id = 'final';
                """)
                connection.commit()
                config = AlembicConfig(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
                config.attributes["connection"] = connection
                command.upgrade(config, "score003")
                connection.exec_driver_sql("GRANT SELECT ON v_game_team_sides TO PUBLIC")
                connection.commit()
                command.upgrade(config, "head")
                command.upgrade(config, "head")
                self.assertEqual(connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar(), "score004")
                self.assertEqual(connection.exec_driver_sql("SELECT pg_typeof(game_date)::text FROM game LIMIT 1").scalar(),
                                 "timestamp with time zone")
                self.assertEqual(connection.exec_driver_sql("""
                    INSERT INTO game (game_id) VALUES ('final') ON CONFLICT (game_id) DO NOTHING
                """).rowcount, 0)
                self.assertEqual(connection.exec_driver_sql("SELECT count(*) FROM v_game_team_sides").scalar(), 4)
                self.assertTrue(connection.exec_driver_sql("""
                    SELECT EXISTS (
                        SELECT 1 FROM pg_class relation CROSS JOIN LATERAL aclexplode(relation.relacl) acl
                        WHERE relation.oid = 'v_game_team_sides'::regclass
                          AND acl.grantee = 0 AND acl.privilege_type = 'SELECT'
                    )
                """).scalar())
                connection.exec_driver_sql("""
                    INSERT INTO team VALUES ('1', 'Home', 'H'), ('2', 'Away', 'A');
                    INSERT INTO players (id, player_name) VALUES (42, 'Test Player');
                    INSERT INTO player_game_stats (game_id, provider_player_id, player_name, side, pts, reb, ast)
                        VALUES ('final', 'abc', 'Test Player', 'home', 20, 5, 0);
                    INSERT INTO predictions (id, user_id, team1_id, team2_id, probability_team1, probability_team2, game_id)
                        VALUES (1, 7, 1, 2, 85, 15, NULL), (2, 7, 1, 2, 75, 25, 'final'),
                            (3, 8, 1, 2, 40, 60, 'other');
                """)
                with Session(bind=connection) as db:
                    rows = UserStatsService(db).get_prediction_history(7)
                    self.assertEqual([row["id"] for row in rows], [2, 1])
                    self.assertIs(rows[0]["correct"], True)
                    self.assertIsNone(rows[1]["correct"])
                    self.assertEqual(team_form(db, 1)["periods"][0]["games"], 2)
                    self.assertEqual(player_form(db, 42)["periods"][0]["ast"], 0)
                    report = build_report(db, {"import_state": "fresh", "last_successful_import": None, "latest_game_date": None})
                    self.assertEqual(report["finishedGames"], 2)
            finally:
                connection.rollback()
                connection.exec_driver_sql("RESET search_path")
                connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
                connection.commit()
