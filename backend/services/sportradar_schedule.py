from datetime import date, datetime, timezone
from time import sleep

import socket
import requests

SCHEDULE_URL = "https://api.sportradar.com/nba/{access}/v8/{language}/games/{day:%Y/%m/%d}/schedule.json"


class ScheduleError(RuntimeError):
    pass


def _network_error(exc):
    # Return only fixed descriptions. Exception text may contain proxy credentials.
    if isinstance(exc, requests.exceptions.SSLError):
        return "TLS verification failed"
    if isinstance(exc, requests.exceptions.ProxyError):
        return "proxy connection failed"
    if isinstance(exc, requests.exceptions.Timeout):
        return "request timed out"
    current = exc
    for _ in range(8):
        if isinstance(current, socket.gaierror) or type(current).__name__ == "NameResolutionError":
            return "DNS lookup failed for api.sportradar.com"
        if current is None:
            break
        current = current.__cause__ or current.__context__ or getattr(current, "reason", None)
    return "connection failed"


def fetch_schedule(day: date, key: str, access: str = "trial", *, language="en", attempts=3):
    if access not in ("trial", "production") or not key:
        raise ScheduleError("Configure a Sportradar access level and API key")
    if language not in ("ru", "en"):
        raise ScheduleError("Unsupported schedule language")
    url = SCHEDULE_URL.format(access=access, day=day, language=language)
    for attempt in range(attempts):
        try:
            response = requests.get(url, headers={"x-api-key": key}, timeout=(2, 4) if attempts == 1 else (3, 10), allow_redirects=False)
        except requests.RequestException as exc:
            if attempt + 1 == attempts:
                raise ScheduleError("Sportradar: " + _network_error(exc)) from None
            response = None
        if response is not None and response.status_code == 200:
            try:
                return response.json()
            except ValueError:
                raise ScheduleError("Sportradar schedule is not valid JSON") from None
        if response is not None and (
            attempt + 1 == attempts or (response.status_code != 429 and response.status_code < 500)
        ):
            raise ScheduleError(f"Sportradar HTTP {response.status_code}")
        if attempt + 1 < attempts:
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
