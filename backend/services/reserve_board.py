"""Russian NBA Daily Schedule fallback. Read-only, no ESPN IDs or archive writes."""
from datetime import datetime
from threading import Lock
import logging
import os
import time
from zoneinfo import ZoneInfo

from services.sportradar_schedule import fetch_schedule, normalize_schedule, ScheduleError

log = logging.getLogger(__name__)
# Sportradar aliases -> display names. Keep aliases as stable team codes.
NAMES = dict(zip(
    "ATL BOS BKN CHA CHI CLE DAL DEN DET GSW HOU IND LAC LAL MEM MIA MIL MIN NOP NYK OKC ORL PHI PHX POR SAC SAS TOR UTA WAS".split(),
    ("Атланта|Бостон|Бруклин|Шарлотт|Чикаго|Кливленд|Даллас|Денвер|Детройт|Голден Стэйт|"
     "Хьюстон|Индиана|Клипперс|Лейкерс|Мемфис|Майами|Милуоки|Миннесота|Нью-Орлеан|Нью-Йорк|"
     "Оклахома-Сити|Орландо|Филадельфия|Финикс|Портленд|Сакраменто|Сан-Антонио|Торонто|Юта|Вашингтон").split("|"),
    strict=True,
))
STATES = {
    "scheduled": ("pre", "Запланирован"), "created": ("pre", "Запланирован"),
    "inprogress": ("in", "Идёт матч"), "halftime": ("in", "Большой перерыв"),
    "complete": ("post", "Матч завершён"), "closed": ("post", "Итог подтверждён"),
}
TTL = 60
_local = {}
_lock = Lock()
ALIASES = {"NY": "NYK", "GS": "GSW", "NO": "NOP", "SA": "SAS", "UTAH": "UTA", "WSH": "WAS",
           "PHO": "PHX", "BRK": "BKN"}


def russian_name(code):
    return NAMES.get(ALIASES.get(code, code))


def _team(team, points):
    code = team["abbrev"]
    if not isinstance(code, str) or not code.strip():
        raise ValueError("Invalid team")
    if points is not None and (type(points) is not int or points < 0):
        raise ValueError("Invalid score")
    name = russian_name(code) or code
    return dict(abbrev=code, shortName=name, name=name, score=points)


def _events(raw, day):
    schedule = normalize_schedule(raw, day)
    if schedule["rejected"]:
        raise ScheduleError("Incomplete reserve schedule")
    result = {}
    for match in schedule["matches"]:
        if match["status"] not in STATES:
            continue
        state, label = STATES[match["status"]]
        home = _team(match["home"], match["homePoints"])
        away = _team(match["away"], match["awayPoints"])
        if home["abbrev"] == away["abbrev"]:
            raise ValueError("Identical teams")
        if state == "post" and (None in (home["score"], away["score"]) or home["score"] == away["score"]):
            raise ValueError("Invalid final")
        event_id = "sr:" + match["externalId"]
        result[event_id] = dict(
            id=event_id, date=match["scheduledAt"], home=home, away=away,
            state=state, completed=state == "post", detail=label, shortDetail=label,
            period=None, clock=None, venue=None, broadcast=None,
            nbaGameId=match["nbaGameId"], confirmedFinal=match["confirmedFinal"],
        )
    return list(result.values())


def _cache():
    from services.redis_service import redis_service
    return redis_service


def reserve_board(date_text=None):
    key = os.getenv("SPORTRADAR_API_KEY", "").strip()
    if not key or os.getenv("SPORTRADAR_FALLBACK") != "1":
        return None
    access = os.getenv("SPORTRADAR_ACCESS", "trial")
    today = datetime.now(ZoneInfo("America/New_York")).date()
    day = datetime.strptime(date_text, "%Y%m%d").date() if date_text else today
    if access not in ("trial", "production") or abs((day - today).days) > 1:
        return None
    cache = _cache()
    name = f"score:sr:v1:ru:{access}:{day}"
    interval = 3600 if access == "trial" else TTL
    snapshot = cache.get(name)
    if not snapshot:
        with _lock:
            snapshot = _local.get(name)
        if snapshot and time.time() - snapshot["fetchedAt"] >= interval + 900:
            snapshot = None
    if not snapshot or time.time() - snapshot["fetchedAt"] >= TTL:
        # One shared quota across workers, including failed attempts.
        allowed, _, _ = cache.check_rate_limit(f"sr:board:{access}", limit=1, period=interval)
        if allowed:
            try:
                raw = fetch_schedule(day, key, access, language="ru", attempts=1)
                events = _events(raw, day)
                if events:
                    snapshot = {"events": events, "fetchedAt": time.time()}
                    if not cache.set(name, snapshot, expire=interval + 900):
                        with _lock:
                            if len(_local) >= 6:
                                _local.clear()
                            _local[name] = snapshot
            except (ScheduleError, ValueError, TypeError, KeyError, AttributeError):
                log.warning("Sportradar schedule unavailable or invalid")
    if not snapshot:
        return None
    events = snapshot["events"]
    return dict(
        source="Sportradar", fetchedAt=snapshot["fetchedAt"], ttlSeconds=TTL,
        freshness="fresh" if time.time() - snapshot["fetchedAt"] < TTL else "stale",
        events=events, live=[e for e in events if e["state"] == "in"],
        upcoming=[e for e in events if e["state"] == "pre"],
        finished=[e for e in events if e["state"] == "post"],
    )
