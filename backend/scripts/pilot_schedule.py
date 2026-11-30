"""Подготавливает проверяемый снимок пилота Sportradar без записи в базу."""

import argparse
from datetime import date
import json
import os
from pathlib import Path

from services.sportradar_schedule import ScheduleError, fetch_schedule, normalize_schedule


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--fixture", type=Path, help="Проверить локальную копию ответа API")
    parser.add_argument("--output", type=Path, required=True, help="Новый JSON-файл в приватной папке")
    args = parser.parse_args()
    try:
        raw = (
            json.loads(args.fixture.read_text(encoding="utf-8"))
            if args.fixture
            else fetch_schedule(args.day, os.getenv("SPORTRADAR_API_KEY", ""), os.getenv("SPORTRADAR_ACCESS", "trial"))
        )
        result = normalize_schedule(raw, args.day)
        result["mode"] = "fixture" if args.fixture else "provider"
        with args.output.open("x", encoding="utf-8") as out:
            json.dump({"report": result, "raw": raw}, out, ensure_ascii=False, indent=2)
    except (OSError, ValueError, ScheduleError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Games: {len(result['matches'])}. Rejected: {len(result['rejected'])}.")


if __name__ == "__main__":
    main()
