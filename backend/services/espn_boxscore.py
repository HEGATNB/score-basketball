"""Извлекает измеренные показатели из сводки матча ESPN."""

PAIR_STATS = {
    "fieldGoalsMade-fieldGoalsAttempted": ("fieldGoalsMade", "fieldGoalsAttempted"),
    "threePointFieldGoalsMade-threePointFieldGoalsAttempted": ("threePointFieldGoalsMade", "threePointFieldGoalsAttempted"),
    "freeThrowsMade-freeThrowsAttempted": ("freeThrowsMade", "freeThrowsAttempted"),
}


def _nonnegative_int(value):
    label = str(value).strip()
    return int(label) if label.isascii() and label.isdecimal() else None


def parse_boxscore(boxscore):
    result = {"home": {}, "away": {}, "players": []}
    for team in boxscore.get("teams") or []:
        side = team.get("homeAway")
        if side not in ("home", "away"):
            continue
        target = result[side]
        for stat in team.get("statistics") or []:
            name = stat.get("name")
            value = stat.get("displayValue")
            if name in PAIR_STATS:
                for field, part in zip(PAIR_STATS[name], str(value).split("-")):
                    number = _nonnegative_int(part)
                    if number is not None:
                        target[field] = number
                continue
            number = _nonnegative_int(value)
            if number is not None and name:
                target["rebounds" if name == "totalRebounds" else name] = number

    side_by_id = {
        str(team["team"]["id"]): team["homeAway"]
        for team in boxscore.get("teams") or []
        if (team.get("team") or {}).get("id") and team.get("homeAway") in ("home", "away")
    }
    athletes_seen = set()
    for team in boxscore.get("players") or []:
        side = side_by_id.get(str((team.get("team") or {}).get("id")))
        if not side:
            continue
        for group in team.get("statistics") or []:
            labels = group.get("labels") or []
            for row in group.get("athletes") or []:
                athlete = row.get("athlete") or {}
                athlete_id, name = athlete.get("id"), athlete.get("displayName")
                if not athlete_id or not name or row.get("didNotPlay") or athlete_id in athletes_seen:
                    continue
                stats = dict(zip(labels, row.get("stats") or []))
                values = [_nonnegative_int(stats.get(key)) for key in ("PTS", "REB", "AST")]
                if any(value is None for value in values):
                    continue
                result["players"].append((str(athlete_id), name, side, *values))
                athletes_seen.add(athlete_id)
    return result
