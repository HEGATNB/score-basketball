from datetime import date, datetime, timezone
from time import sleep

import requests

SCHEDULE_URL = "https://api.sportradar.com/nba/{access}/v8/en/games/{day:%Y/%m/%d}/schedule.json"


class ScheduleError(RuntimeError):
    pass


def fetch_schedule(day: date, key: str, access: str = "trial"):
    if access not in ("trial", "production") or not key:
        raise ScheduleError("Configure a Sportradar access level and API key")
    url = SCHEDULE_URL.format(access=access, day=day)
    for attempt in range(3):
        try:
            response = requests.get(url, headers={"x-api-key": key}, timeout=(3, 10), allow_redirects=False)
        except requests.RequestException:
            response = None
        if response is not None and response.status_code == 200:
            try:
                return response.json()
            except ValueError:
                raise ScheduleError("Sportradar schedule is not valid JSON") from None
        if response is not None and response.status_code != 429 and response.status_code < 500:
            raise ScheduleError(f"Sportradar HTTP {response.status_code}")
        if attempt < 2:
            sleep(2 ** attempt)
    raise ScheduleError("Sportradar is temporarily unavailable")


def normalize_schedule(raw, day: date):
    if not isinstance(raw, dict) or raw.get("date") != day.isoformat() or not isinstance(raw.get("games"), list):
        raise ScheduleError("Unexpected Sportradar schedule or date")
    matches, rejected = [], []
    for index, game in enumerate(raw["games"]):
        try:
            if game.get("deleted") or game.get("status") == "cancelled":
                continue
            start = datetime.fromisoformat(game["scheduled"])
            if start.tzinfo is None or not game["id"]:
                raise ValueError("missing game identity or time zone")
            home, away = game["home"], game["away"]
            if not home.get("alias") or not away.get("alias"):
                raise ValueError("missing team aliases")
            matches.append({
                "externalId": game["id"],
                "nbaGameId": game.get("reference"),
                "scheduledAt": start.astimezone(timezone.utc).isoformat(),
                "status": game["status"],
                "confirmedFinal": game["status"] == "closed",
                "home": {"abbrev": home["alias"], "externalId": home["id"], "nbaId": home.get("reference")},
                "away": {"abbrev": away["alias"], "externalId": away["id"], "nbaId": away.get("reference")},
                "homePoints": game.get("home_points"),
                "awayPoints": game.get("away_points"),
            })
        except (AttributeError, KeyError, TypeError, ValueError):
            rejected.append({"row": index + 1, "reason": "Invalid game identity, teams or scheduled time"})
    return {
        "schemaVersion": 1, "source": "Sportradar", "date": day.isoformat(),
        "receivedAt": datetime.now(timezone.utc).isoformat(),
        "matches": matches, "rejected": rejected,
    }
