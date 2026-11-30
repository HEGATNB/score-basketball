"""HTTP-контракт источника ESPN для live-ленты и импорта NBA."""

import requests
from time import sleep

NBA_API = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
ESPN_SCOREBOARD = f"{NBA_API}/scoreboard"
ESPN_SUMMARY = f"{NBA_API}/summary"
ESPN_NEWS = f"{NBA_API}/news"
ESPN_ARTICLE = "https://content.core.api.espn.com/v1/sports/news/{id}"


class ESPNFeedError(RuntimeError):
    """Источник не вернул данные ожидаемого формата."""


def fetch_json(url, *, params=None, timeout=6, collection=None, attempts=1):
    for attempt in range(attempts):
        try:
            response = requests.get(
                url, params=params, timeout=timeout, headers={"User-Agent": "SCORE/1.0"}, allow_redirects=False,
            )
        except requests.RequestException:
            response = None
        if response is not None and response.status_code == 200:
            try:
                data = response.json()
            except ValueError as exc:
                raise ESPNFeedError("ESPN feed is not valid JSON") from exc
            if not isinstance(data, dict):
                raise ESPNFeedError("ESPN feed is not a JSON object")
            if collection is not None and not isinstance(data.get(collection), list):
                raise ESPNFeedError(f"ESPN feed is missing {collection}")
            return data
        if response is not None and response.status_code != 429 and response.status_code < 500:
            raise ESPNFeedError(f"ESPN HTTP {response.status_code}")
        if attempt < attempts - 1:
            sleep(2 ** attempt)
    raise ESPNFeedError("ESPN feed could not be read")
