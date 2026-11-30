"""Эндпоинты оперативных данных — тонкий слой над live_service.

Отдельный контроллер выделен потому, что оперативные данные поступают от ESPN,
используют собственное кеширование и не обращаются к базе SQL. Так проще
различать сетевые эндпоинты и локальные.
"""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status

from middleware.auth import require_admin_or_operator
from services import live_service
from services.csv_export import csv_attachment

router = APIRouter()
logger = logging.getLogger(__name__)
scoreboard_date = Query(None, pattern=r"^[0-9]{8}$", description="YYYYMMDD; defaults to today")


@router.get("/scoreboard")
def get_scoreboard(date: str | None = scoreboard_date):
    """Счёт NBA за выбранный день с группами текущих, предстоящих и завершённых матчей."""
    if date is not None:
        try:
            datetime.strptime(date, "%Y%m%d")
        except ValueError:
            raise HTTPException(status_code=422, detail="Expected a valid date in YYYYMMDD format") from None
    try:
        data = live_service.get_scoreboard(date)
        return data
    except Exception as e:
        logger.error(f"Scoreboard endpoint failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Live scoreboard temporarily unavailable",
        )


@router.get("/scoreboard.csv", dependencies=[Depends(require_admin_or_operator)])
def export_scoreboard(date: str | None = scoreboard_date):
    """Снимок ленты SCORE для оператора или аналитика."""
    data = get_scoreboard(date)
    if data["fetchedAt"] is None:
        raise HTTPException(status_code=502, detail="Live scoreboard temporarily unavailable")

    columns = (
        "event_id", "game_time", "season", "state", "home_team", "away_team",
        "home_score", "away_score", "source", "fetched_at_utc", "freshness",
    )
    fetched_at = datetime.fromtimestamp(data["fetchedAt"], timezone.utc).isoformat()
    rows = (
        (
            event["id"], event["date"], data.get("season"), event["state"],
            event["home"]["abbrev"], event["away"]["abbrev"],
            event["home"]["score"], event["away"]["score"],
            data["source"], fetched_at, data["freshness"],
        )
        for event in data["events"]
    )
    return csv_attachment("score-nba-scoreboard.csv", columns, rows)


@router.get("/match/{event_id}")
def get_match_details(event_id: str = Path(pattern=r"^[0-9]{1,20}$")):
    """Статистика матча ESPN, счёт по четвертям и лидеры команд."""
    try:
        data = live_service.get_match_details(event_id)
        if data is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Match {event_id} not found on live feed",
            )
        return data
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Match details endpoint failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Live match details temporarily unavailable",
        )


@router.get("/news")
def get_top_news(limit: int = Query(16, ge=1, le=40)):
    """Заголовки новостей NBA от ESPN."""
    try:
        return live_service.get_top_news(limit=limit)
    except Exception as e:
        logger.error(f"News endpoint failed: {e}")
        # Новости не критичны: при сбое возвращаем пустой список вместо ошибки 5xx
        return []


@router.get("/news/{article_id}")
def get_article(article_id: str = Path(pattern=r"^[0-9]{1,20}$")):
    """Полный текст статьи ESPN: абзацы, изображения и связанные материалы."""
    try:
        data = live_service.get_article(article_id)
        if data is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Article {article_id} not found",
            )
        return data
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Article endpoint failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Article temporarily unavailable",
        )


@router.get("/highlights")
def get_highlights(limit: int = Query(12, ge=1, le=24)):
    """Воспроизводимые видеообзоры недавно завершившихся матчей.

    Собирает массив `videos` из сводок ESPN за последние дни и добавляет к каждому
    ролику данные соответствующего матча. Результат кешируется на 5 минут,
    чтобы снизить нагрузку при частых запросах интерфейса.
    """
    try:
        return live_service.get_recent_highlights(limit=limit)
    except Exception as e:
        logger.error(f"Highlights endpoint failed: {e}")
        return []
