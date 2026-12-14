import json
import os
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from services import live_service as live, reserve_board as reserve
from services.espn_provider import ESPNFeedError
from services.sportradar_schedule import ScheduleError, fetch_schedule


class ReserveTests(unittest.TestCase):
    def setUp(self):
        live._feed_cache.clear()
        reserve._local.clear()
        self.addCleanup(live._feed_cache.clear)
        self.addCleanup(reserve._local.clear)
        self.env = self.enterContext(patch.dict(os.environ, {
            "SPORTRADAR_FALLBACK": "1", "SPORTRADAR_ACCESS": "trial",
            "SPORTRADAR_API_KEY": "test-only",
        }))
        self.day = datetime.now(ZoneInfo("America/New_York")).date()
        self.raw = json.loads((Path(__file__).parent / "fixtures" / "sportradar_schedule.json").read_text())
        self.raw["date"] = self.day.isoformat()
        self.espn = self.enterContext(patch.object(live, "fetch_json", side_effect=ESPNFeedError("offline")))
        self.sr = self.enterContext(patch.object(reserve, "fetch_schedule", return_value=self.raw))
        self.cache = Mock()
        self.cache.get.return_value = None
        self.cache.check_rate_limit.return_value = (True, 0, 3600)
        self.enterContext(patch.object(reserve, "_cache", return_value=self.cache))

    def test_primary_recovers(self):
        first = live.get_scoreboard()
        self.assertEqual(first["source"], "Sportradar")
        self.assertEqual(first["finished"][0]["home"]["shortName"], "Бостон")
        self.assertEqual(first["finished"][0]["away"]["score"], 110)
        self.assertEqual(first["finished"][0]["date"], "2026-12-01T01:00:00+00:00")
        self.assertEqual(first["finished"][0]["id"], "sr:example-game-1")
        self.espn.side_effect = None
        self.espn.return_value = {"events": []}
        self.assertEqual(live.get_scoreboard()["source"], "ESPN")
        self.sr.assert_called_once()

    def test_no_key(self):
        self.env["SPORTRADAR_API_KEY"] = ""
        self.assertEqual(live.get_scoreboard()["freshness"], "unavailable")
        self.sr.assert_not_called()

    def test_bad_schedule(self):
        self.raw["games"][0]["scheduled"] = "2026-11-30T12:00:00"
        self.assertEqual(live.get_scoreboard()["freshness"], "unavailable")
        self.cache.set.assert_not_called()

    def test_cache_and_limit(self):
        self.cache.set.return_value = False
        with patch.object(reserve.time, "time", return_value=1000) as clock:
            live.get_scoreboard()
            clock.return_value = 1010
            self.assertEqual(live.get_scoreboard()["fetchedAt"], 1000)
            self.cache.check_rate_limit.return_value = (False, 0, 3200)
            clock.return_value = 1100
            self.assertEqual(live.get_scoreboard()["freshness"], "stale")
            clock.return_value = 5600
            self.assertEqual(live.get_scoreboard()["freshness"], "unavailable")
        self.sr.assert_called_once()

    def test_stale_primary_when_both_fail(self):
        self.sr.side_effect = ScheduleError("offline")
        with patch.object(live, "_fetch_snapshot", return_value=(1000, {"events": []})):
            board = live.get_scoreboard()
        self.assertEqual((board["source"], board["freshness"]), ("ESPN", "stale"))

    def test_no_highlight_or_archive_calls(self):
        live.get_scoreboard(allow_reserve=False)
        live.get_scoreboard("20000101")
        self.sr.assert_not_called()

    def test_states_and_duplicates(self):
        game = self.raw["games"][0]
        self.raw["games"].append(game.copy())
        self.assertEqual(len(live.get_scoreboard()["finished"]), 1)
        self.raw["games"] = [game]
        for status, group in [("scheduled", "upcoming"), ("inprogress", "live"), ("closed", "finished")]:
            game["status"] = status
            self.assertEqual(len(live.get_scoreboard()[group]), 1)
        self.assertEqual(reserve.russian_name("NY"), reserve.russian_name("NYK"))

    def test_dns_diagnostic_does_not_log_credentials(self):
        import socket
        import requests
        error = requests.exceptions.ConnectionError("private proxy details")
        error.__cause__ = socket.gaierror()
        with patch("services.sportradar_schedule.requests.get", side_effect=error):
            with self.assertRaises(ScheduleError) as caught:
                fetch_schedule(self.day, "test-only", language="ru", attempts=1)
        self.assertEqual(str(caught.exception), "Sportradar: DNS lookup failed for api.sportradar.com")

    def test_ru_request(self):
        with patch("services.sportradar_schedule.requests.get") as get:
            get.return_value.status_code = 429
            with self.assertRaisesRegex(ScheduleError, "HTTP 429"):
                fetch_schedule(self.day, "test-only", language="ru", attempts=1)
            get.assert_called_once()
            self.assertIn("/v8/ru/", get.call_args.args[0])
            self.assertNotIn("test-only", get.call_args.args[0])
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
