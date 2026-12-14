"""Сервис оперативных данных: получает публичные сводки и счёт ESPN,
используя небольшой кеш в памяти с ограниченным сроком хранения."""

from __future__ import annotations

import time
import logging
from collections import OrderedDict
from threading import Lock
from typing import Any, Dict, List, Optional, Tuple

import requests

from services.reserve_board import reserve_board, russian_name
from services.espn_provider import (
    ESPN_ARTICLE, ESPN_NEWS, ESPN_SCOREBOARD, ESPN_SUMMARY, ESPNFeedError, fetch_json,
)

logger = logging.getLogger(__name__)

_cache: Dict[str, Tuple[float, Any]] = {}
_feed_cache: OrderedDict[tuple, tuple[float, Dict[str, Any]]] = OrderedDict()
_feed_cache_lock = Lock()
MAX_FEED_CACHE_ENTRIES = 256
MAX_STALE_SECONDS = 15 * 60


def _fetch_snapshot(url, params=None, ttl=30, collection=None):
    key = (url, tuple(sorted((params or {}).items())))
    with _feed_cache_lock:
        cached = _feed_cache.get(key)
        if cached and time.time() - cached[0] < ttl:
            _feed_cache.move_to_end(key)
            return cached
    try:
        data = fetch_json(url, params=params, collection=collection)
    except ESPNFeedError as exc:
        logger.warning("ESPN fetch failed: %s", exc)
        with _feed_cache_lock:
            cached = _feed_cache.get(key)
        if cached and time.time() - cached[0] <= ttl + MAX_STALE_SECONDS:
            return cached
        return None, None

    with _feed_cache_lock:
        snapshot = (time.time(), data)
        _feed_cache[key] = snapshot
        _feed_cache.move_to_end(key)
        if len(_feed_cache) > MAX_FEED_CACHE_ENTRIES:
            _feed_cache.popitem(last=False)
    return snapshot


def _freshness(fetched_at, ttl):
    if fetched_at is None:
        status = "unavailable"
    elif time.time() - fetched_at >= ttl:
        status = "stale"
    else:
        status = "fresh"
    return {"source": "ESPN", "fetchedAt": fetched_at, "freshness": status, "ttlSeconds": ttl}


def _team_short_name(team_obj: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": team_obj.get("id"),
        "abbrev": team_obj.get("abbreviation"),
        "name": team_obj.get("displayName") or team_obj.get("name"),
        "shortName": team_obj.get("shortDisplayName"),
        "color": ("#" + team_obj.get("color")) if team_obj.get("color") else None,
        "altColor": ("#" + team_obj.get("alternateColor")) if team_obj.get("alternateColor") else None,
        "logo": team_obj.get("logo"),
    }


def _parse_event(event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Преобразует событие ESPN в плоскую запись для интерфейса сайта."""
    try:
        comp = (event.get("competitions") or [{}])[0]
        comps = comp.get("competitors", [])
        if len(comps) < 2:
            return None

        # ESPN размещает хозяев перед гостями, но мы дополнительно проверяем поле homeAway
        home = next((c for c in comps if c.get("homeAway") == "home"), comps[0])
        away = next((c for c in comps if c.get("homeAway") == "away"), comps[1])

        status = event.get("status", {}) or comp.get("status", {})
        state = (status.get("type") or {}).get("state")  # "pre" / "in" / "post"
        completed = (status.get("type") or {}).get("completed", False)
        detail = (status.get("type") or {}).get("detail")  # "Q4 7:42" / "Final" / "Final/OT"
        short_detail = (status.get("type") or {}).get("shortDetail")
        clock = status.get("displayClock")
        period = status.get("period")

        return {
            "id": event.get("id"),
            "date": event.get("date"),
            "state": state,  # 'pre' | 'in' | 'post'
            "completed": completed,
            "detail": detail,
            "shortDetail": short_detail,
            "clock": clock,
            "period": period,
            "venue": (comp.get("venue") or {}).get("fullName"),
            "broadcast": ", ".join(
                b.get("names", [""])[0] for b in (comp.get("broadcasts") or []) if b.get("names")
            ),
            "home": {
                **_team_short_name(home.get("team") or {}),
                "score": int(home.get("score")) if (home.get("score") or "").isdigit() else None,
                "record": next(
                    (r.get("summary") for r in (home.get("records") or []) if r.get("type") == "total"),
                    None,
                ),
                "winner": home.get("winner"),
            },
            "away": {
                **_team_short_name(away.get("team") or {}),
                "score": int(away.get("score")) if (away.get("score") or "").isdigit() else None,
                "record": next(
                    (r.get("summary") for r in (away.get("records") or []) if r.get("type") == "total"),
                    None,
                ),
                "winner": away.get("winner"),
            },
        }
    except Exception as e:
        logger.warning(f"Skip event parse: {e}")
        return None


def get_scoreboard(date: Optional[str] = None, *, allow_reserve=True) -> Dict[str, Any]:
    """Возвращает счёт за сегодня (или дату YYYYMMDD) с группировкой матчей по статусу."""
    params = {"dates": date} if date else None
    ttl = 30
    fetched_at, data = _fetch_snapshot(ESPN_SCOREBOARD, params, ttl, collection="events")
    freshness = _freshness(fetched_at, ttl)
    # A legitimate empty ESPN day is not an outage. Never merge provider IDs.
    if allow_reserve and freshness["freshness"] != "fresh":
        backup = reserve_board(date)
        if backup and (backup["freshness"] == "fresh" or fetched_at is None
                       or backup["fetchedAt"] > fetched_at):
            return backup
    if data is None:
        return {"events": [], "live": [], "upcoming": [], "finished": [], **freshness, "error": "ESPN unavailable"}

    events = []
    for e in data.get("events", []):
        parsed = _parse_event(e)
        if parsed:
            for side in ("home", "away"):
                team = parsed[side]
                team["shortName"] = russian_name(team.get("abbrev")) or team["shortName"]
            events.append(parsed)

    live = [e for e in events if e["state"] == "in"]
    upcoming = [e for e in events if e["state"] == "pre"]
    finished = [e for e in events if e["state"] == "post"]

    return {
        "events": events,
        "live": live,
        "upcoming": upcoming,
        "finished": finished,
        **freshness,
        "season": (data.get("season") or {}).get("year"),
        "week": (data.get("week") or {}).get("number"),
    }


def _extract_video_url(video: Dict[str, Any]) -> Optional[str]:
    """ESPN предоставляет данные в нескольких форматах; проверяем их по очереди."""
    # 1. links.source.href (HLS или mp4)
    links = video.get("links") or {}
    src = (links.get("source") or {}).get("href")
    if src:
        return src
    # 2. links.mobile.source.href
    mobile = links.get("mobile") or {}
    msrc = (mobile.get("source") or {}).get("href")
    if msrc:
        return msrc
    # 3. links.api.self.href (ссылка на JSON)
    # 4. Объект потоковой трансляции непосредственно в описании видео
    stream = video.get("streaming") or {}
    if stream.get("src"):
        return stream["src"]
    # 5. videoSourceID
    return None


def _parse_video(video: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Преобразует описание видео ESPN в плоскую структуру."""
    try:
        url = _extract_video_url(video)
        if not url:
            return None
        thumb = video.get("thumbnail") or (video.get("posterImages") or {}).get("default", {}).get("href")
        return {
            "id": str(video.get("id") or ""),
            "title": video.get("headline") or video.get("title") or "Highlight",
            "caption": video.get("caption") or video.get("description"),
            "thumbnail": thumb,
            "duration": video.get("duration"),
            "url": url,
            "webUrl": (video.get("links") or {}).get("web", {}).get("href"),
            "published": video.get("originalPublishDate") or video.get("lastModified"),
        }
    except Exception:
        return None


def get_match_details(espn_event_id: str) -> Optional[Dict[str, Any]]:
    """Подробная статистика и лидеры матча по идентификатору события ESPN."""
    ttl = 60
    fetched_at, data = _fetch_snapshot(ESPN_SUMMARY, {"event": espn_event_id}, ttl)
    if not data:
        return None

    header = data.get("header") or {}
    comp = ((header.get("competitions") or [{}])[0]) or {}
    comps = comp.get("competitors", []) or []
    if not comps:
        return None

    teams_summary: List[Dict[str, Any]] = []
    for c in comps:
        team = c.get("team", {}) or {}
        linescores = c.get("linescores") or []
        teams_summary.append({
            **_team_short_name(team),
            "homeAway": c.get("homeAway"),
            "score": int(c.get("score")) if (c.get("score") or "").isdigit() else None,
            "winner": c.get("winner"),
            "linescores": [int(q.get("value", 0)) for q in linescores],
            "record": next(
                (r.get("summary") for r in (c.get("record") or []) if r.get("type") == "total"),
                None,
            ),
        })

    # Статистика матча по каждой команде
    boxscore = data.get("boxscore") or {}
    team_stats = []
    for t in boxscore.get("teams", []):
        stats = {s.get("name") or s.get("label"): s.get("displayValue") for s in (t.get("statistics") or [])}
        team_stats.append({
            **_team_short_name(t.get("team") or {}),
            "stats": stats,
        })

    # Лидеры команд
    leaders = []
    for l in data.get("leaders") or []:
        for cat in l.get("leaders") or []:
            leaders.append({
                "team": _team_short_name(l.get("team") or {}),
                "name": cat.get("displayName") or cat.get("name"),
                "value": cat.get("displayValue"),
                "athlete": (cat.get("athlete") or {}).get("displayName") if cat.get("athlete") else None,
            })

    status = (comp.get("status") or {})

    # Видео: обзоры и повторы
    videos: List[Dict[str, Any]] = []
    for v in (data.get("videos") or []):
        parsed = _parse_video(v)
        if parsed:
            videos.append(parsed)

    return {
        "id": espn_event_id,
        "date": comp.get("date"),
        "season": (header.get("season") or {}).get("year"),
        **_freshness(fetched_at, ttl),
        "venue": (comp.get("venue") or {}).get("fullName"),
        "broadcast": ", ".join(
            b.get("names", [""])[0] for b in (comp.get("broadcasts") or []) if b.get("names")
        ),
        "state": (status.get("type") or {}).get("state"),
        "detail": (status.get("type") or {}).get("detail"),
        "completed": (status.get("type") or {}).get("completed"),
        "teams": teams_summary,
        "teamStats": team_stats,
        "leaders": leaders,
        "videos": videos,
    }


def get_recent_highlights(limit: int = 12) -> List[Dict[str, Any]]:
    """Собирает видеообзоры недавно завершившихся матчей.

    Возвращает список видео с контекстом матча (логотипы команд, счёт и дата),
    чтобы интерфейс мог показать подборку доступных для просмотра роликов.
    """
    cache_key = f"__highlights_aggregate_{limit}"
    now = time.time()
    cached = _cache.get(cache_key)
    # Кеш на 5 минут: сбор данных из нескольких сводок требует ресурсов
    if cached and now - cached[0] < 300:
        return cached[1]

    out: List[Dict[str, Any]] = []
    try:
        # Загружаем завершённые матчи за сегодня и три предыдущих дня
        from datetime import datetime, timedelta
        today = datetime.utcnow()
        seen_event_ids = set()

        for offset in range(0, 4):
            d = today - timedelta(days=offset)
            date_str = d.strftime("%Y%m%d")
            sb = get_scoreboard(date=date_str, allow_reserve=False)
            for event in sb.get("finished", []) + sb.get("live", []):
                if event["id"] in seen_event_ids:
                    continue
                seen_event_ids.add(event["id"])
                details = get_match_details(event["id"])
                if not details or not details.get("videos"):
                    continue
                home_name = event["home"].get("name") or event["home"].get("abbrev") or ""
                away_name = event["away"].get("name") or event["away"].get("abbrev") or ""
                event_date = event.get("date")
                try:
                    from datetime import datetime as _dt
                    if event_date:
                        dt = _dt.fromisoformat(event_date.replace("Z", "+00:00"))
                        date_str = dt.strftime("%b %d %Y")
                    else:
                        date_str = ""
                except Exception:
                    date_str = ""
                # Один раз получаем идентификатор YouTube для матча: ролик общий,
                # поэтому не нужно выполнять поиск отдельно для каждого элемента.
                yt_query = f"NBA {away_name} vs {home_name} highlights {date_str}".strip()
                youtube_id = _resolve_youtube_id(yt_query)

                for v in details["videos"]:
                    out.append({
                        **v,
                        "youtubeId": youtube_id,
                        "youtubeQuery": yt_query,
                        "matchup": {
                            "eventId": event["id"],
                            "date": event_date,
                            "home": {
                                "abbrev": event["home"].get("abbrev"),
                                "name": event["home"].get("name"),
                                "logo": event["home"].get("logo"),
                                "score": event["home"].get("score"),
                            },
                            "away": {
                                "abbrev": event["away"].get("abbrev"),
                                "name": event["away"].get("name"),
                                "logo": event["away"].get("logo"),
                                "score": event["away"].get("score"),
                            },
                        },
                    })
                    if len(out) >= limit:
                        break
                if len(out) >= limit:
                    break
            if len(out) >= limit:
                break
    except Exception as e:
        logger.warning(f"highlights aggregation failed: {e}")

    _cache[cache_key] = (now, out)
    return out


def _resolve_youtube_id(query: str) -> Optional[str]:
    """Ищет `query` на YouTube и возвращает идентификатор первого найденного видео.

    Встраиваемые ролики с конкретным video_id (`https://youtube.com/embed/ID`)
    воспроизводятся без геоблокировки. Идентификатор извлекается из открытой
    страницы результатов поиска. Результат кешируется на 24 часа.
    """
    if not query:
        return None
    cache_key = f"__yt_id__{query.lower()}"
    now = time.time()
    cached = _cache.get(cache_key)
    if cached and now - cached[0] < 86400:
        return cached[1]

    try:
        import re
        resp = requests.get(
            "https://www.youtube.com/results",
            params={"search_query": query, "hl": "en"},
            timeout=6,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        if resp.status_code != 200:
            _cache[cache_key] = (now, None)
            return None
        html = resp.text
        # Берём первое совпадение "videoId":"XXX": YouTube сначала возвращает видео,
        # а затем каналы и плейлисты.
        m = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', html)
        vid = m.group(1) if m else None
        _cache[cache_key] = (now, vid)
        return vid
    except Exception as e:
        logger.warning(f"YouTube ID resolve failed for {query!r}: {e}")
        _cache[cache_key] = (now, None)
        return None


def _hires_thumb(url: Optional[str], width: int = 1280, height: int = 720) -> Optional[str]:
    """Безопасно формирует ссылку на изображение высокого разрешения.

    ESPN предоставляет два типа изображений:
    - **Исходные**: `r1234.jpg` (без суффикса размера). CDN ESPN может изменить
      их размер с помощью параметров `?w=&h=`.
    - **Обрезанные**: `r1234_608x342_16-9.jpg`. Исходник может быть недоступен
      (404), поэтому удалять суффикс небезопасно. Увеличение уже обрезанного
      изображения не улучшит его качество.

    Размер меняется только для ссылок без суффикса обрезки. Обрезанные
    изображения возвращаются без изменений: для карточки шириной около 440 px
    исходного размера обычно достаточно.
    """
    if not url:
        return url
    import re

    # Сначала удаляем существующие параметры изменения размера, затем задаём новые
    base_url = re.sub(r"[?&](w|h|width|height|format|scale|quality)=[^&]+", "", url)
    base_url = re.sub(r"\?&", "?", base_url).rstrip("?&")

    # Определяем суффикс предварительной обрезки ESPN: `_AAxBB` (возможно, с `_X-Y`)
    has_baked_crop = bool(re.search(r"_\d{2,4}x\d{2,4}(_\d+-\d+)?(?=\.[a-zA-Z]{3,4}(?:$|\?))", base_url))

    if has_baked_crop:
        # Не увеличиваем маленький фрагмент: возвращаем исходную ссылку,
        # чтобы получить изображение в реально доступном размере.
        return base_url

    # Для исходного изображения можно безопасно запросить большой размер.
    sep = "&" if "?" in base_url else "?"
    return f"{base_url}{sep}w={width}&h={height}&format=jpg&scale=crop&quality=85"


def _byline_text(byline: Any) -> Optional[str]:
    if not byline:
        return None
    if isinstance(byline, str):
        return byline
    if isinstance(byline, list):
        names = [b.get("name") if isinstance(b, dict) else str(b) for b in byline]
        return ", ".join(filter(None, names))
    if isinstance(byline, dict):
        return byline.get("name")
    return None


def get_top_news(limit: int = 16) -> List[Dict[str, Any]]:
    """Заголовки из новостной ленты ESPN."""
    _, data = _fetch_snapshot(ESPN_NEWS, {"limit": limit}, ttl=300, collection="articles")
    if not data:
        return []

    out: List[Dict[str, Any]] = []
    for art in (data.get("articles") or [])[:limit]:
        images = art.get("images") or []
        # Выбираем самое широкое изображение: ESPN обычно сортирует их по размеру,
        # но если размеры не указаны, используем первое.
        best_img = None
        if images:
            with_w = [i for i in images if isinstance(i, dict) and i.get("width")]
            best_img = max(with_w, key=lambda i: int(i.get("width") or 0)) if with_w else images[0]
        # Для главного баннера и страницы новостей запрашиваем 1920×1080:
        # изображения шириной около 700 px сохранят чёткость на экранах Retina.
        thumb = _hires_thumb(best_img.get("url") if isinstance(best_img, dict) else None, width=1920, height=1080)
        out.append({
            "id": str(art.get("id") or art.get("dataSourceIdentifier") or ""),
            "title": art.get("headline") or art.get("title"),
            "description": art.get("description"),
            "category": (art.get("categories") or [{}])[0].get("description") if art.get("categories") else None,
            "published": art.get("published"),
            "thumb": thumb,
            "byline": _byline_text(art.get("byline")),
            "type": art.get("type"),
            "url": (art.get("links") or {}).get("web", {}).get("href"),
        })
    return out


def get_article(article_id: str) -> Optional[Dict[str, Any]]:
    """Получает полный текст статьи через API ESPN."""
    if not article_id or not article_id.isdigit():
        return None
    url = ESPN_ARTICLE.format(id=article_id)
    _, data = _fetch_snapshot(url, ttl=900)
    if not data:
        return None

    # ESPN иногда возвращает объект внутри { headlines: [{...}] }, а иногда напрямую.
    # Приводим оба варианта к единому формату.
    article = data
    if isinstance(data.get("headlines"), list) and data["headlines"]:
        article = data["headlines"][0]

    images = article.get("images") or []
    # Оставляем до четырёх иллюстраций для более информативного окна статьи.
    image_list = []
    for img in images[:6]:
        u = img.get("url") if isinstance(img, dict) else None
        if u:
            image_list.append({
                "url": _hires_thumb(u, width=1600, height=900),
                "caption": img.get("caption") if isinstance(img, dict) else None,
                "credit": img.get("credit") if isinstance(img, dict) else None,
                "width": img.get("width") if isinstance(img, dict) else None,
                "height": img.get("height") if isinstance(img, dict) else None,
            })

    # Удаляем HTML-разметку перед разделением текста на абзацы.
    raw_story = article.get("story") or ""
    paragraphs: List[str] = []
    if raw_story:
        import re
        # Выделяем блоки <p>…</p>, затем удаляем оставшиеся теги.
        for block in re.findall(r"<p[^>]*>(.*?)</p>", raw_story, flags=re.S | re.I):
            clean = re.sub(r"<[^>]+>", "", block).strip()
            # Пропускаем служебные теги ESPN, например <video1> и <alsosee>
            if not clean or clean.startswith("<"):
                continue
            paragraphs.append(clean)
        if not paragraphs:
            # Если теги абзацев отсутствуют, разделяем текст по переводам строки
            clean = re.sub(r"<[^>]+>", "", raw_story).strip()
            paragraphs = [p.strip() for p in clean.split("\n") if p.strip()]

    related = []
    for r in (article.get("related") or [])[:6]:
        if not isinstance(r, dict):
            continue
        r_images = r.get("images") or []
        r_thumb = r_images[0].get("url") if r_images and isinstance(r_images[0], dict) else None
        related.append({
            "id": str(r.get("id") or ""),
            "title": r.get("headline") or r.get("title"),
            "url": (r.get("links") or {}).get("web", {}).get("href"),
            "thumb": _hires_thumb(r_thumb, width=640, height=360),
        })

    return {
        "id": str(article.get("id") or article_id),
        "title": article.get("headline") or article.get("title"),
        "description": article.get("description"),
        "byline": _byline_text(article.get("byline")),
        "category": (article.get("categories") or [{}])[0].get("description") if article.get("categories") else None,
        "published": article.get("published") or article.get("originallyPosted"),
        "lastModified": article.get("lastModified"),
        "section": article.get("section"),
        "keywords": [k.get("name") if isinstance(k, dict) else str(k) for k in (article.get("keywords") or [])][:10],
        "paragraphs": paragraphs[:30],
        "images": image_list,
        "related": related,
        "url": (article.get("links") or {}).get("web", {}).get("href"),
    }
