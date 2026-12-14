"""One real NBA v8 Russian schedule request. Loads secrets from backend/env."""
from datetime import datetime
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from services.reserve_board import _events
from services.sportradar_schedule import fetch_schedule, ScheduleError


def main():
    load_dotenv(Path(__file__).resolve().parents[1] / "env")
    day = datetime.now(ZoneInfo("America/New_York")).date()
    try:
        raw = fetch_schedule(day, os.getenv("SPORTRADAR_API_KEY", "").strip(),
                             os.getenv("SPORTRADAR_ACCESS", "trial"), language="ru", attempts=1)
        events = _events(raw, day)
    except ScheduleError as exc:
        raise SystemExit(str(exc)) from None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise SystemExit("Unexpected NBA Daily Schedule response") from None
    print(f"NBA v8 ru {day}: received={len(raw['games'])}, usable={len(events)}")


if __name__ == "__main__":
    main()
