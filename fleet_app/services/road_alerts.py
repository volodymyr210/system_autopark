from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from html import unescape
from urllib.error import URLError
from urllib.request import Request, urlopen

from .routing import geocode_location, haversine_km, route_coordinates


OFFICIAL_SITE_URL = "https://restoration.gov.ua"
OFFICIAL_BLOG_URL = f"{OFFICIAL_SITE_URL}/blog/"
OFFICIAL_POSTS_API = (
    f"{OFFICIAL_SITE_URL}/wp-json/wp/v2/posts"
    "?per_page={per_page}&_fields=date,link,title,excerpt,content"
)
HTTP_HEADERS = {
    "User-Agent": "FleetControlHub/1.0 (road-alerts)",
    "Accept-Language": "uk,en",
}
ALERT_KEYWORDS = (
    "перекрит",
    "обмежен",
    "закрит",
    "рух",
    "проїзд",
    "об'їзд",
    "обїзд",
    "detour",
    "restriction",
    "closure",
    "traffic",
)
RECENT_ALERT_LOOKBACK_DAYS = 60
ROAD_PATTERN = re.compile(r"\b([MНHPРТOЕE]-\d{1,3})\b", re.IGNORECASE)
HTML_TAG_PATTERN = re.compile(r"<[^>]+>")
WHITESPACE_PATTERN = re.compile(r"\s+")
DATE_PATTERN = re.compile(r"(\d{2}\.\d{2}\.\d{4})")
_CACHE: dict[str, object] = {
    "expires_at": 0.0,
    "items": [],
}

REGION_NAMES = [
    "Вінницька область",
    "Волинська область",
    "Дніпропетровська область",
    "Донецька область",
    "Житомирська область",
    "Закарпатська область",
    "Запорізька область",
    "Івано-Франківська область",
    "Київська область",
    "Кіровоградська область",
    "Львівська область",
    "Миколаївська область",
    "Одеська область",
    "Полтавська область",
    "Рівненська область",
    "Сумська область",
    "Тернопільська область",
    "Харківська область",
    "Херсонська область",
    "Хмельницька область",
    "Черкаська область",
    "Чернівецька область",
    "Чернігівська область",
]


def _fetch_json(url: str) -> list[dict]:
    request = Request(url, headers=HTTP_HEADERS)
    with urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def _fetch_text(url: str) -> str:
    request = Request(url, headers=HTTP_HEADERS)
    with urlopen(request, timeout=10) as response:
        return response.read().decode("utf-8", errors="ignore")


def _strip_html(value: str | None) -> str:
    if not value:
        return ""
    text = unescape(HTML_TAG_PATTERN.sub(" ", value))
    return WHITESPACE_PATTERN.sub(" ", text).strip()


def _matches_alert_keywords(text: str) -> bool:
    lowered = (text or "").lower()
    return any(keyword in lowered for keyword in ALERT_KEYWORDS)


def _parse_post_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except ValueError:
        return value


def _is_recent(published_at: str | None) -> bool:
    if not published_at:
        return True
    try:
        published = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
    except ValueError:
        return True
    cutoff = datetime.now(timezone.utc) - timedelta(days=RECENT_ALERT_LOOKBACK_DAYS)
    return published >= cutoff


def _extract_region(*parts: str) -> str | None:
    haystack = " ".join(part for part in parts if part)
    lowered = haystack.lower()
    for region in REGION_NAMES:
        if region.lower() in lowered:
            return region
    return None


def _extract_status(text: str) -> str:
    lowered = text.lower()
    if "перекрит" in lowered or "закрит" in lowered or "closure" in lowered:
        return "closed"
    if "обмежен" in lowered or "restriction" in lowered:
        return "restricted"
    return "warning"


def _extract_roads(*parts: str) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for match in ROAD_PATTERN.findall(" ".join(part for part in parts if part)):
        normalized = match.upper().replace("Н", "H").replace("Р", "P").replace("Т", "T").replace("О", "O")
        if normalized in seen:
            continue
        seen.add(normalized)
        values.append(normalized)
    return values


def _extract_detour(text: str) -> str | None:
    sentences = re.split(r"(?<=[.!?])\s+", text)
    for sentence in sentences:
        lowered = sentence.lower()
        if "об'їзд" in lowered or "обїзд" in lowered or "detour" in lowered:
            return sentence.strip()
    return None


def _extract_location_hint(title: str, body: str, region: str | None) -> str | None:
    candidates = [
        r"у селі\s+([A-ZА-ЯІЇЄҐ][A-ZА-ЯІЇЄҐa-zа-яіїєґ'`\-\s]{1,80})",
        r"в селі\s+([A-ZА-ЯІЇЄҐ][A-ZА-ЯІЇЄҐa-zа-яіїєґ'`\-\s]{1,80})",
        r"у місті\s+([A-ZА-ЯІЇЄҐ][A-ZА-ЯІЇЄҐa-zа-яіїєґ'`\-\s]{1,80})",
        r"в місті\s+([A-ZА-ЯІЇЄҐ][A-ZА-ЯІЇЄҐa-zа-яіїєґ'`\-\s]{1,80})",
        r"поблизу\s+([A-ZА-ЯІЇЄҐ][A-ZА-ЯІЇЄҐa-zа-яіїєґ'`\-\s]{1,80})",
        r"біля\s+([A-ZА-ЯІЇЄҐ][A-ZА-ЯІЇЄҐa-zа-яіїєґ'`\-\s]{1,80})",
    ]
    text = f"{title}. {body}"
    for pattern in candidates:
        match = re.search(pattern, text, re.IGNORECASE)
        if not match:
            continue
        hint = WHITESPACE_PATTERN.sub(" ", match.group(1)).strip(" .,:;")
        if region and region.lower() not in hint.lower():
            return f"{hint}, {region}"
        return hint
    if region:
        return region
    return None


def _geocode_hint(location_hint: str | None) -> tuple[float | None, float | None]:
    if not location_hint:
        return None, None
    location = geocode_location(location_hint)
    if not location:
        return None, None
    return location.get("latitude"), location.get("longitude")


def _normalize_post(post: dict) -> dict | None:
    title = _strip_html(post.get("title", {}).get("rendered") if isinstance(post.get("title"), dict) else post.get("title"))
    excerpt = _strip_html(post.get("excerpt", {}).get("rendered") if isinstance(post.get("excerpt"), dict) else post.get("excerpt"))
    body = _strip_html(post.get("content", {}).get("rendered") if isinstance(post.get("content"), dict) else post.get("content"))
    combined = " ".join(part for part in [title, excerpt, body] if part)
    if not title or not _matches_alert_keywords(combined):
        return None

    published_at = _parse_post_date(post.get("date"))
    if not _is_recent(published_at):
        return None

    region = _extract_region(title, excerpt, body)
    location_hint = _extract_location_hint(title, body, region)
    latitude, longitude = _geocode_hint(location_hint)
    summary = excerpt or body[:280]
    if summary and len(summary) > 280:
        summary = f"{summary[:277]}..."

    return {
        "title": title,
        "summary": summary,
        "published_at": published_at,
        "source": "Agency for Restoration",
        "url": post.get("link"),
        "status": _extract_status(combined),
        "region": region,
        "roads": _extract_roads(title, excerpt, body),
        "detour": _extract_detour(body),
        "location_hint": location_hint,
        "latitude": latitude,
        "longitude": longitude,
    }


def _scrape_html_posts(limit: int) -> list[dict]:
    html = _fetch_text(OFFICIAL_BLOG_URL)
    links = []
    seen: set[str] = set()
    for match in re.findall(r'href="([^"]+/blog/[^"]+/?)"', html):
        if match in seen:
            continue
        seen.add(match)
        links.append(match)
        if len(links) >= limit:
            break

    items = []
    for link in links:
        try:
            article_html = _fetch_text(link)
        except Exception:
            continue
        title_match = re.search(r"<title>(.*?)</title>", article_html, re.IGNORECASE | re.DOTALL)
        title = _strip_html(title_match.group(1) if title_match else "")
        body = _strip_html(article_html)
        date_match = DATE_PATTERN.search(body)
        items.append(
            {
                "date": date_match.group(1) if date_match else None,
                "link": link,
                "title": title,
                "excerpt": body[:320],
                "content": body,
            }
        )
    return items


def official_road_alerts(*, force_refresh: bool = False, limit: int = 12, cache_seconds: int = 900) -> list[dict]:
    now = time.time()
    if not force_refresh and now < float(_CACHE["expires_at"]):
        return list(_CACHE["items"])[:limit]

    raw_posts: list[dict]
    try:
        raw_posts = _fetch_json(OFFICIAL_POSTS_API.format(per_page=max(limit * 2, 20)))
    except (OSError, URLError, TimeoutError, json.JSONDecodeError, ValueError):
        try:
            raw_posts = _scrape_html_posts(max(limit * 2, 20))
        except Exception:
            raw_posts = list(_CACHE["items"]) if _CACHE["items"] else []
            _CACHE["expires_at"] = now + min(cache_seconds, 300)
            return raw_posts[:limit]
    except Exception:
        raw_posts = list(_CACHE["items"]) if _CACHE["items"] else []
        _CACHE["expires_at"] = now + min(cache_seconds, 300)
        return raw_posts[:limit]

    normalized = [item for item in (_normalize_post(post) for post in raw_posts) if item]
    normalized.sort(key=lambda item: item.get("published_at") or "", reverse=True)

    _CACHE["items"] = normalized
    _CACHE["expires_at"] = now + cache_seconds
    return normalized[:limit]


def _route_anchor_points(route) -> list[tuple[float, float]]:
    coordinates = route_coordinates(route)
    if not coordinates:
        return []
    anchors = [tuple(coordinates[0]), tuple(coordinates[-1])]
    middle_index = len(coordinates) // 2
    anchors.append(tuple(coordinates[middle_index]))
    return anchors


def _route_token_matches(route, alert: dict) -> int:
    text = " ".join(
        str(value or "")
        for value in [
            alert.get("title"),
            alert.get("summary"),
            alert.get("region"),
            " ".join(alert.get("roads") or []),
            alert.get("location_hint"),
        ]
    ).lower()
    score = 0
    for token in [route.origin_name, route.destination_name, route.name]:
        for piece in WHITESPACE_PATTERN.split((token or "").lower()):
            if len(piece) < 4:
                continue
            if piece in text:
                score += 2
    return score


def _route_geo_score(route, alert: dict) -> int:
    latitude = alert.get("latitude")
    longitude = alert.get("longitude")
    if latitude is None or longitude is None:
        return 0

    best_km: float | None = None
    for lon, lat in _route_anchor_points(route):
        distance = haversine_km((lon, lat), (longitude, latitude))
        best_km = distance if best_km is None else min(best_km, distance)

    if best_km is None:
        return 0
    if best_km <= 3:
        return 6
    if best_km <= 10:
        return 4
    if best_km <= 25:
        return 2
    return 0


def relevant_alerts_for_route(route, *, alerts: list[dict] | None = None, limit: int = 5) -> list[dict]:
    catalog = alerts or official_road_alerts(limit=20)
    scored: list[tuple[int, dict]] = []
    for alert in catalog:
        score = _route_token_matches(route, alert) + _route_geo_score(route, alert)
        if score <= 0:
            continue
        scored.append((score, alert))

    scored.sort(key=lambda item: (item[0], item[1].get("published_at") or ""), reverse=True)
    return [alert for _, alert in scored[:limit]]
