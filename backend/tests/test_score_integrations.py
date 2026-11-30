import csv
import io
import os
import secrets
import unittest
from datetime import date
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI

os.environ.setdefault("JWT_SECRET", secrets.token_urlsafe(32))

from controllers import admin, live
from scripts import update_data
from scripts.auth import TokenPayload, generate_token
from services import espn_provider, live_service
from services.redis_service import redis_service


class FeedTests(unittest.TestCase):
    def setUp(self):
        live_service._feed_cache.clear()
        self.addCleanup(live_service._feed_cache.clear)

    def test_keeps_original_timestamp_until_stale_cache_expires(self):
        with (
            patch.object(live_service.time, "time") as clock,
            patch.object(live_service, "fetch_json") as fetch,
        ):
            fetch.side_effect = [
                {"events": []},
                espn_provider.ESPNFeedError("unavailable"),
                espn_provider.ESPNFeedError("unavailable"),
            ]
            clock.return_value = 1000
            fresh = live_service.get_scoreboard("20261130")
            self.assertEqual((fresh["freshness"], fresh["fetchedAt"]), ("fresh", 1000))

            clock.return_value = 1015
            self.assertEqual(live_service.get_scoreboard("20261130")["fetchedAt"], 1000)
            self.assertEqual(fetch.call_count, 1)

            clock.return_value = 1035
            stale = live_service.get_scoreboard("20261130")
            self.assertEqual((stale["freshness"], stale["fetchedAt"]), ("stale", 1000))

            clock.return_value = 1000 + live_service.MAX_STALE_SECONDS + 31
            unavailable = live_service.get_scoreboard("20261130")
            self.assertEqual((unavailable["freshness"], unavailable["fetchedAt"]), ("unavailable", None))

    def test_import_distinguishes_no_games_from_invalid_feed(self):
        response = Mock(status_code=200)
        with patch.object(espn_provider.requests, "get", return_value=response):
            response.json.return_value = {"events": []}
            self.assertEqual(update_data.fetch_espn_games(date(2026, 11, 30)), [])
            response.json.return_value = {"events": None}
            with self.assertRaises(espn_provider.ESPNFeedError):
                update_data.fetch_espn_games(date(2026, 11, 30))

    def test_import_distinguishes_live_and_completed_results(self):
        live_status = {"status": {"type": {"state": "in", "completed": False}}}
        final_status = {"status": {"type": {"state": "post", "completed": True}}}
        self.assertFalse(update_data.is_completed_game(live_status, {}))
        self.assertTrue(update_data.is_completed_game({}, final_status))


class RouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(live.router, prefix="/api/live")
        app.include_router(admin.router, prefix="/api/admin")
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://score.test")
        self.addAsyncCleanup(self.client.aclose)
        redis = patch.object(redis_service, "is_available", return_value=False)
        redis.start()
        self.addCleanup(redis.stop)

    def authorization(self, role):
        token = generate_token(TokenPayload(42, "player@example.test", role))
        return {"Authorization": f"Bearer {token}"}

    async def test_csv_requires_operator_or_admin_and_exports_metadata(self):
        path = "/api/live/scoreboard.csv"
        with patch.object(live_service, "get_scoreboard") as scoreboard:
            self.assertEqual((await self.client.get(path)).status_code, 401)
            self.assertEqual((await self.client.get(path, headers=self.authorization("user"))).status_code, 403)
            scoreboard.assert_not_called()

            scoreboard.return_value = {
                "fetchedAt": 1000, "source": "ESPN", "freshness": "stale",
                "season": 2027, "events": [{
                    "id": "100", "date": "2026-11-30T00:00:00Z", "state": "in",
                    "home": {"abbrev": "BOS", "score": 70},
                    "away": {"abbrev": "=test", "score": 65},
                }],
            }
            for role in ("operator", "admin"):
                response = await self.client.get(path, headers=self.authorization(role))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.headers["content-type"].startswith("text/csv"))
                rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
                self.assertEqual(rows[0]["freshness"], "stale")
                self.assertEqual(rows[0]["season"], "2027")
                self.assertEqual(rows[0]["away_team"], "'=test")
                self.assertEqual(rows[0]["fetched_at_utc"], "1970-01-01T00:16:40+00:00")

            scoreboard.return_value = {"fetchedAt": None}
            response = await self.client.get(path, headers=self.authorization("operator"))
            self.assertEqual(response.status_code, 502)

    async def test_restore_endpoint_cannot_restore_a_partial_snapshot(self):
        path = "/api/admin/restore/1"
        self.assertEqual((await self.client.post(path, headers=self.authorization("operator"))).status_code, 403)
        self.assertEqual((await self.client.post(path, headers=self.authorization("admin"))).status_code, 501)

    async def test_invalid_scoreboard_date_is_rejected_before_fetch(self):
        with patch.object(live_service, "get_scoreboard") as fetch:
            for date_string in ("invalid", "20260230"):
                response = await self.client.get(f"/api/live/scoreboard?date={date_string}")
                self.assertEqual(response.status_code, 422)
            fetch.assert_not_called()
