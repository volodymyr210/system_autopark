from __future__ import annotations

import json
import re
import ssl
from math import asin, atan2, cos, radians, sin, sqrt
from time import time
from urllib.parse import quote
from urllib.error import URLError
from urllib.request import Request, urlopen

from flask import current_app, has_app_context
from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select

from ..extensions import db
from ..models import Route, RouteStatus


OSRM_BASE_URL = "https://router.project-osrm.org/route/v1/driving"
NOMINATIM_BASE_URL = "https://nominatim.openstreetmap.org/search"
GOOGLE_GEOCODE_URL = "https://geocode.googleapis.com/v4beta/geocode/address"
GOOGLE_ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
GOOGLE_PLACES_TEXT_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
HTTP_HEADERS = {
    "User-Agent": "FleetControlHub/1.0 (route-preview)",
    "Accept-Language": "uk,en",
}
KNOWN_LOCATIONS = {
    "майдан незалежності": {
        "longitude": 30.5226,
        "latitude": 50.4506,
        "display_name": "Майдан Незалежності, Київ, Україна",
    },
    "maidan nezalezhnosti": {
        "longitude": 30.5226,
        "latitude": 50.4506,
        "display_name": "Maidan Nezalezhnosti, Kyiv, Ukraine",
    },
    "хрещатик": {
        "longitude": 30.5234,
        "latitude": 50.4501,
        "display_name": "Хрещатик, Київ, Україна",
    },
    "khreshchatyk": {
        "longitude": 30.5234,
        "latitude": 50.4501,
        "display_name": "Khreshchatyk, Kyiv, Ukraine",
    },
    "лівобережна": {
        "longitude": 30.5987,
        "latitude": 50.4517,
        "display_name": "Лівобережна, Київ, Україна",
    },
    "livoberezhna": {
        "longitude": 30.5987,
        "latitude": 50.4517,
        "display_name": "Livoberezhna, Kyiv, Ukraine",
    },
    "київ": {
        "longitude": 30.5234,
        "latitude": 50.4501,
        "display_name": "Київ, Україна",
    },
    "kyiv": {
        "longitude": 30.5234,
        "latitude": 50.4501,
        "display_name": "Kyiv, Ukraine",
    },
    "львів": {
        "longitude": 24.0316,
        "latitude": 49.8420,
        "display_name": "Львів, Україна",
    },
    "lviv": {
        "longitude": 24.0316,
        "latitude": 49.8420,
        "display_name": "Lviv, Ukraine",
    },
}
ADDRESS_ALIASES = {
    "\u0456\u0444": "\u0406\u0432\u0430\u043d\u043e-\u0424\u0440\u0430\u043d\u043a\u0456\u0432\u0441\u044c\u043a",
    "\u0438\u0444": "\u0406\u0432\u0430\u043d\u043e-\u0424\u0440\u0430\u043d\u043a\u0456\u0432\u0441\u044c\u043a",
    "if": "Івано-Франківськ",
    "ivano-frankivsk": "\u0406\u0432\u0430\u043d\u043e-\u0424\u0440\u0430\u043d\u043a\u0456\u0432\u0441\u044c\u043a",
    "lviv": "\u041b\u044c\u0432\u0456\u0432",
    "kyiv": "\u041a\u0438\u0457\u0432",
}
ADDRESS_ALIASES.update(
    {
        "if": "\u0406\u0432\u0430\u043d\u043e-\u0424\u0440\u0430\u043d\u043a\u0456\u0432\u0441\u044c\u043a",
        "if.": "\u0406\u0432\u0430\u043d\u043e-\u0424\u0440\u0430\u043d\u043a\u0456\u0432\u0441\u044c\u043a",
        "ivano frankivsk": "\u0406\u0432\u0430\u043d\u043e-\u0424\u0440\u0430\u043d\u043a\u0456\u0432\u0441\u044c\u043a",
    }
)
STREET_TOKENS = [
    "\u0432\u0443\u043b",
    "\u0432\u0443\u043b\u0438\u0446",
    "\u043f\u0440\u043e\u0441\u043f",
    "\u043f\u0440-\u0442",
    "\u043f\u0440\u043e\u0441\u043f\u0435\u043a\u0442",
    "\u043f\u043b\u043e\u0449",
    "\u043c\u0430\u0439\u0434\u0430\u043d",
    "\u0431\u0443\u043b\u044c\u0432\u0430\u0440",
    "\u043f\u0440\u043e\u0432\u0443\u043b",
    "\u0448\u043e\u0441\u0435",
    "street",
    "st",
    "avenue",
    "ave",
    "boulevard",
]
STREET_PREFIX_REPLACEMENTS = (
    (r"^вул\.?\s+", "\u0432\u0443\u043b\u0438\u0446\u044f "),
    (r"^ul\.?\s+", "\u0432\u0443\u043b\u0438\u0446\u044f "),
    (r"^st\.?\s+", "street "),
    (r"^пр\.?\s*", "\u043f\u0440\u043e\u0441\u043f\u0435\u043a\u0442 "),
    (r"^пр-т\s*", "\u043f\u0440\u043e\u0441\u043f\u0435\u043a\u0442 "),
)
HOUSE_NUMBER_RE = re.compile(r"^(?P<street>.+?)\s+(?P<number>\d+[0-9A-Za-zА-Яа-я/-]*)$", re.IGNORECASE)
_GEOCODE_CACHE: dict[str, tuple[float, dict | None]] = {}
_ROUTE_CACHE: dict[str, tuple[float, dict | None]] = {}


class ExternalLookupError(RuntimeError):
    pass


def _cache_get(cache: dict[str, tuple[float, dict | None]], key: str) -> dict | None | object:
    cached = cache.get(key)
    if not cached:
        return ...
    expires_at, value = cached
    if expires_at < time():
        cache.pop(key, None)
        return ...
    return value


def _cache_set(
    cache: dict[str, tuple[float, dict | None]],
    key: str,
    value: dict | None,
    ttl_seconds: int,
) -> None:
    cache[key] = (time() + max(ttl_seconds, 1), value)


def _normalize_query(query: str) -> str:
    value = " ".join((query or "").strip().split())
    if not value:
        return value

    lowered = value.lower()
    for alias, canonical in ADDRESS_ALIASES.items():
        if lowered == alias:
            return canonical
        if lowered.startswith(f"{alias},"):
            return f"{canonical},{value[len(alias) + 1:]}"
        if lowered.startswith(f"{alias} "):
            return f"{canonical} {value[len(alias) + 1:]}"
    return value


def _has_street_token(value: str) -> bool:
    lowered = value.lower()
    return any(token in lowered for token in STREET_TOKENS)


def _append_unique(target: list[str], candidate: str) -> None:
    cleaned = " ".join((candidate or "").strip().split())
    if cleaned and cleaned not in target:
        target.append(cleaned)


def _verify_external_ssl() -> bool:
    if has_app_context():
        return bool(current_app.config.get("EXTERNAL_REQUESTS_VERIFY_SSL", False))
    return False


def _open_external_url(request: Request, timeout: float):
    if request.full_url.startswith("https://") and not _verify_external_ssl():
        return urlopen(request, timeout=timeout, context=ssl._create_unverified_context())
    return urlopen(request, timeout=timeout)


def _google_server_key() -> str:
    if not has_app_context():
        return ""
    return (
        current_app.config.get("GOOGLE_MAPS_SERVER_KEY")
        or current_app.config.get("GOOGLE_GEOCODING_API_KEY")
        or current_app.config.get("GOOGLE_ROUTES_API_KEY")
        or ""
    )


def _parse_duration_seconds(value: str | None) -> int | None:
    if not value:
        return None
    normalized = str(value).strip()
    if normalized.endswith("s"):
        normalized = normalized[:-1]
    try:
        return max(0, round(float(normalized)))
    except (TypeError, ValueError):
        return None


def _google_geocode_location(query: str) -> dict | None:
    api_key = current_app.config.get("GOOGLE_GEOCODING_API_KEY") or _google_server_key()
    if not api_key:
        return None

    url = (
        f"{GOOGLE_GEOCODE_URL}"
        f"?addressQuery={quote(query)}"
        f"&languageCode=uk&regionCode=UA&key={quote(api_key)}"
    )
    request = Request(url, headers=HTTP_HEADERS)
    try:
        with _open_external_url(request, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, URLError, TimeoutError, ssl.SSLError, json.JSONDecodeError) as error:
        raise ExternalLookupError(f"Google Geocoding service is unavailable: {error}") from error

    results = payload.get("results") or []
    if not results:
        return None

    match = results[0]
    location = match.get("location") or {}
    latitude = location.get("latitude")
    longitude = location.get("longitude")
    if latitude is None or longitude is None:
        return None

    return {
        "longitude": float(longitude),
        "latitude": float(latitude),
        "display_name": match.get("formattedAddress") or query,
    }


def _google_fetch_road_route(
    start_longitude: float,
    start_latitude: float,
    end_longitude: float,
    end_latitude: float,
    *,
    alternatives: bool = False,
) -> dict | None:
    api_key = current_app.config.get("GOOGLE_ROUTES_API_KEY") or _google_server_key()
    if not api_key:
        return None

    payload = {
        "origin": {
            "location": {
                "latLng": {
                    "latitude": start_latitude,
                    "longitude": start_longitude,
                }
            }
        },
        "destination": {
            "location": {
                "latLng": {
                    "latitude": end_latitude,
                    "longitude": end_longitude,
                }
            }
        },
        "travelMode": "DRIVE",
        "languageCode": "uk",
        "units": "METRIC",
        "polylineEncoding": "GEO_JSON_LINESTRING",
        "polylineQuality": "HIGH_QUALITY",
        "computeAlternativeRoutes": bool(alternatives),
    }
    request = Request(
        GOOGLE_ROUTES_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            **HTTP_HEADERS,
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": "routes.distanceMeters,routes.duration,routes.polyline,routes.routeLabels",
        },
        method="POST",
    )
    try:
        with _open_external_url(request, timeout=10) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (OSError, URLError, TimeoutError, ssl.SSLError, json.JSONDecodeError):
        return None

    routes = body.get("routes") or []
    parsed_routes: list[dict] = []
    for route in routes:
        polyline = route.get("polyline") or {}
        geojson = polyline.get("geoJsonLinestring") or {}
        coordinates = geojson.get("coordinates") or []
        if len(coordinates) < 2:
            continue
        parsed_routes.append(
            {
                "coordinates": [[float(lon), float(lat)] for lon, lat in coordinates],
                "distance_km": round(float(route.get("distanceMeters", 0.0)) / 1000.0, 2),
                "duration_seconds": _parse_duration_seconds(route.get("duration")),
                "labels": route.get("routeLabels") or [],
            }
        )

    if not parsed_routes:
        return None
    return {"routes": parsed_routes}


def _google_search_place(query: str) -> dict | None:
    api_key = current_app.config.get("GOOGLE_PLACES_API_KEY") or _google_server_key()
    if not api_key:
        return None

    payload = {
        "textQuery": query,
        "languageCode": "uk",
        "regionCode": "UA",
    }
    request = Request(
        GOOGLE_PLACES_TEXT_SEARCH_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            **HTTP_HEADERS,
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": "places.displayName,places.formattedAddress,places.location",
        },
        method="POST",
    )
    try:
        with _open_external_url(request, timeout=8) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (OSError, URLError, TimeoutError, ssl.SSLError, json.JSONDecodeError):
        return None

    places = body.get("places") or []
    if not places:
        return None

    place = places[0]
    location = place.get("location") or {}
    latitude = location.get("latitude")
    longitude = location.get("longitude")
    if latitude is None or longitude is None:
        return None

    display_name = (
        (place.get("displayName") or {}).get("text")
        or place.get("formattedAddress")
        or query
    )
    return {
        "longitude": float(longitude),
        "latitude": float(latitude),
        "display_name": display_name,
    }


def _detail_candidates(detail: str) -> list[str]:
    variants: list[str] = []
    cleaned = " ".join(detail.strip().split())
    if not cleaned:
        return variants

    _append_unique(variants, cleaned)

    normalized_prefix = cleaned
    for pattern, replacement in STREET_PREFIX_REPLACEMENTS:
        normalized_prefix = re.sub(pattern, replacement, normalized_prefix, count=1, flags=re.IGNORECASE)
    _append_unique(variants, normalized_prefix)

    number_match = HOUSE_NUMBER_RE.match(normalized_prefix)
    if number_match:
        street_name = number_match.group("street").strip(", ")
        house_number = number_match.group("number").strip()
        _append_unique(variants, f"{street_name}, {house_number}")
        _append_unique(variants, f"\u0432\u0443\u043b\u0438\u0446\u044f {street_name}, {house_number}")
        _append_unique(variants, f"\u0432\u0443\u043b\u0438\u0446\u044f {street_name} {house_number}")

    if not _has_street_token(normalized_prefix):
        _append_unique(variants, f"\u0432\u0443\u043b\u0438\u0446\u044f {normalized_prefix}")
        words = normalized_prefix.split()
        if len(words) >= 2:
            street_name = words[0]
            place_name = " ".join(words[1:])
            _append_unique(variants, f"{place_name}, \u0432\u0443\u043b\u0438\u0446\u044f {street_name}")
            _append_unique(variants, f"\u0432\u0443\u043b\u0438\u0446\u044f {street_name}")

    return variants


def geocode_location(query: str) -> dict | None:
    normalized = _normalize_query(query)
    if not normalized:
        return None

    cache_key = normalized.lower()
    cached = _cache_get(_GEOCODE_CACHE, cache_key)
    if cached is not ...:
        return cached

    known = KNOWN_LOCATIONS.get(normalized.lower())
    if known:
        result = dict(known)
        _cache_set(_GEOCODE_CACHE, cache_key, result, 86400)
        return result

    if _google_server_key():
        try:
            google_match = _google_geocode_location(normalized)
        except ExternalLookupError:
            google_match = None
        if google_match:
            _cache_set(_GEOCODE_CACHE, cache_key, google_match, 86400)
            return google_match
        google_place = _google_search_place(normalized)
        if google_place:
            _cache_set(_GEOCODE_CACHE, cache_key, google_place, 86400)
            return google_place

    attempts: list[str] = [normalized]
    parts = [part.strip() for part in normalized.split(",") if part.strip()]
    if len(parts) >= 2:
        city_part = parts[0]
        detail_part = ", ".join(parts[1:])
        for detail_variant in _detail_candidates(detail_part):
            _append_unique(attempts, f"{detail_variant}, {city_part}")
            _append_unique(attempts, f"{city_part}, {detail_variant}")
            if "\u0443\u043a\u0440\u0430\u0457" not in city_part.lower() and "ukraine" not in city_part.lower():
                _append_unique(attempts, f"{detail_variant}, {city_part}, \u0423\u043a\u0440\u0430\u0457\u043d\u0430")
                _append_unique(attempts, f"{detail_variant}, {city_part}, Ukraine")

    if "\u0443\u043a\u0440\u0430\u0457" not in normalized.lower() and "ukraine" not in normalized.lower():
        attempts.extend([f"{candidate}, \u0423\u043a\u0440\u0430\u0457\u043d\u0430" for candidate in list(attempts)])
        attempts.extend([f"{candidate}, Ukraine" for candidate in list(attempts)])

    seen_queries: set[str] = set()
    last_transport_error: Exception | None = None
    received_response = False
    for candidate in attempts:
        if candidate in seen_queries:
            continue
        seen_queries.add(candidate)
        url = (
            f"{NOMINATIM_BASE_URL}?"
            f"format=jsonv2&limit=5&addressdetails=1&accept-language=uk,en&q={quote(candidate)}"
        )
        request = Request(url, headers=HTTP_HEADERS)
        try:
            with _open_external_url(request, timeout=8) as response:
                payload = json.loads(response.read().decode("utf-8"))
            received_response = True
        except (OSError, URLError, TimeoutError, ssl.SSLError, json.JSONDecodeError) as error:
            last_transport_error = error
            continue

        if not payload:
            continue

        ukrainian_hits = [
            item
            for item in payload
            if "ukraine" in (item.get("display_name", "") or "").lower()
            or "\u0443\u043a\u0440\u0430\u0457\u043d\u0430" in (item.get("display_name", "") or "").lower()
        ]
        match = (ukrainian_hits or payload)[0]
        result = {
            "longitude": float(match["lon"]),
            "latitude": float(match["lat"]),
            "display_name": match.get("display_name"),
        }
        _cache_set(_GEOCODE_CACHE, cache_key, result, 86400)
        return result

    if last_transport_error is not None and not received_response:
        raise ExternalLookupError(f"Geocoding service is unavailable: {last_transport_error}")

    _cache_set(_GEOCODE_CACHE, cache_key, None, 600)
    return None


def haversine_km(point_a: tuple[float, float], point_b: tuple[float, float]) -> float:
    lon1, lat1 = point_a
    lon2, lat2 = point_b
    radius_km = 6371.0

    dlon = radians(lon2 - lon1)
    dlat = radians(lat2 - lat1)
    lat1 = radians(lat1)
    lat2 = radians(lat2)

    a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    c = 2 * asin(sqrt(a))
    return radius_km * c


def build_linestring_wkt(coordinates: list[list[float]] | list[tuple[float, float]]) -> str:
    pairs = ", ".join(f"{lon} {lat}" for lon, lat in coordinates)
    return f"LINESTRING({pairs})"


def has_detailed_route_geometry(coordinates: list[list[float]] | list[tuple[float, float]] | None) -> bool:
    return bool(coordinates and len(coordinates) >= 3)


def fetch_road_route(
    start_longitude: float,
    start_latitude: float,
    end_longitude: float,
    end_latitude: float,
    *,
    alternatives: bool = False,
    route_index: int = 0,
    provider: str = "auto",
) -> dict | None:
    cache_key = (
        f"{round(start_longitude, 6)}:{round(start_latitude, 6)}:"
        f"{round(end_longitude, 6)}:{round(end_latitude, 6)}:"
        f"{1 if alternatives else 0}:{int(route_index)}"
        f":{provider}"
    )
    cached = _cache_get(_ROUTE_CACHE, cache_key)
    if cached is not ...:
        return cached

    if provider != "osrm" and _google_server_key():
        google_payload = _google_fetch_road_route(
            start_longitude,
            start_latitude,
            end_longitude,
            end_latitude,
            alternatives=alternatives,
        )
        if google_payload:
            routes = google_payload.get("routes") or []
            if routes:
                selected_index = min(max(int(route_index), 0), len(routes) - 1)
                result = routes[selected_index]
                _cache_set(_ROUTE_CACHE, cache_key, result, 900)
                return result

    url = (
        f"{OSRM_BASE_URL}/"
        f"{start_longitude},{start_latitude};{end_longitude},{end_latitude}"
        f"?overview=full&geometries=geojson&alternatives={'true' if alternatives else 'false'}"
    )
    try:
        with _open_external_url(Request(url, headers=HTTP_HEADERS), timeout=6) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, URLError, TimeoutError, ssl.SSLError, json.JSONDecodeError):
        return None

    routes = payload.get("routes") or []
    if not routes:
        return None
    selected_index = min(max(int(route_index), 0), len(routes) - 1)
    route = routes[selected_index]
    geometry = route.get("geometry", {}).get("coordinates") or []
    if len(geometry) < 2:
        _cache_set(_ROUTE_CACHE, cache_key, None, 180)
        return None

    result = {
        "coordinates": [[float(lon), float(lat)] for lon, lat in geometry],
        "distance_km": round(float(route.get("distance", 0.0)) / 1000.0, 2),
    }
    _cache_set(_ROUTE_CACHE, cache_key, result, 900)
    return result


def sync_route_geometry(route: Route) -> bool:
    existing_coordinates = route_coordinates(route)
    road_route = fetch_road_route(
        route.start_longitude,
        route.start_latitude,
        route.end_longitude,
        route.end_latitude,
    )
    if road_route:
        route.geometry = WKTElement(build_linestring_wkt(road_route["coordinates"]), srid=4326)
        if road_route["distance_km"] > 0:
            route.planned_distance_km = road_route["distance_km"]
        return True
    if has_detailed_route_geometry(existing_coordinates):
        return False
    route.update_geometry()
    return False


def repair_incomplete_route_geometries(*, only_active: bool = False) -> int:
    query = Route.query
    if only_active:
        query = query.filter(Route.status.in_([RouteStatus.PLANNED, RouteStatus.IN_PROGRESS]))

    repaired = 0
    touched = False
    for route in query.all():
        if has_detailed_route_geometry(route_coordinates(route)):
            continue
        if sync_route_geometry(route):
            repaired += 1
        touched = True

    if touched:
        db.session.commit()
    return repaired


def route_coordinates(route: Route) -> list[list[float]]:
    if not route.id:
        return [
            [route.start_longitude, route.start_latitude],
            [route.end_longitude, route.end_latitude],
        ]

    geojson = db.session.execute(
        select(func.ST_AsGeoJSON(Route.geometry)).where(Route.id == route.id)
    ).scalar_one_or_none()
    if geojson:
        payload = json.loads(geojson)
        coordinates = payload.get("coordinates") or []
        if len(coordinates) >= 2:
            return [[float(lon), float(lat)] for lon, lat in coordinates]

    return [
        [route.start_longitude, route.start_latitude],
        [route.end_longitude, route.end_latitude],
    ]


def cumulative_distances(coordinates: list[list[float]]) -> tuple[list[float], float]:
    if len(coordinates) < 2:
        return [0.0], 0.0

    cumulative = [0.0]
    total = 0.0
    for index in range(1, len(coordinates)):
        total += haversine_km(tuple(coordinates[index - 1]), tuple(coordinates[index]))
        cumulative.append(total)
    return cumulative, total


def interpolate_along_route(
    coordinates: list[list[float]],
    cumulative: list[float],
    progress: float,
) -> tuple[float, float]:
    if not coordinates:
        return 0.0, 0.0
    if len(coordinates) == 1 or cumulative[-1] <= 0:
        lon, lat = coordinates[0]
        return lat, lon

    target_distance = cumulative[-1] * min(max(progress, 0.0), 1.0)
    for index in range(1, len(cumulative)):
        if cumulative[index] < target_distance:
            continue
        start_distance = cumulative[index - 1]
        end_distance = cumulative[index]
        segment_ratio = 0.0 if end_distance == start_distance else (target_distance - start_distance) / (end_distance - start_distance)
        start_lon, start_lat = coordinates[index - 1]
        end_lon, end_lat = coordinates[index]
        lon = start_lon + (end_lon - start_lon) * segment_ratio
        lat = start_lat + (end_lat - start_lat) * segment_ratio
        return lat, lon

    lon, lat = coordinates[-1]
    return lat, lon


def heading_between_points(point_a: tuple[float, float], point_b: tuple[float, float]) -> float:
    lon1, lat1 = map(radians, point_a)
    lon2, lat2 = map(radians, point_b)

    delta_lon = lon2 - lon1
    x = sin(delta_lon) * cos(lat2)
    y = cos(lat1) * sin(lat2) - sin(lat1) * cos(lat2) * cos(delta_lon)
    heading = atan2(x, y)
    return (heading * 180.0 / 3.141592653589793 + 360.0) % 360.0


def _project_to_local_meters(longitude: float, latitude: float, reference_latitude: float) -> tuple[float, float]:
    earth_radius = 6371000.0
    x = radians(longitude) * earth_radius * cos(radians(reference_latitude))
    y = radians(latitude) * earth_radius
    return x, y


def _point_segment_distance_meters(
    point: tuple[float, float],
    segment_start: tuple[float, float],
    segment_end: tuple[float, float],
    reference_latitude: float,
) -> float:
    px, py = _project_to_local_meters(point[0], point[1], reference_latitude)
    ax, ay = _project_to_local_meters(segment_start[0], segment_start[1], reference_latitude)
    bx, by = _project_to_local_meters(segment_end[0], segment_end[1], reference_latitude)

    abx = bx - ax
    aby = by - ay
    length_squared = abx * abx + aby * aby
    if length_squared <= 0:
        return sqrt((px - ax) ** 2 + (py - ay) ** 2)

    projection = ((px - ax) * abx + (py - ay) * aby) / length_squared
    projection = min(1.0, max(0.0, projection))
    closest_x = ax + projection * abx
    closest_y = ay + projection * aby
    return sqrt((px - closest_x) ** 2 + (py - closest_y) ** 2)


def route_deviation_meters(route: Route, latitude: float | None, longitude: float | None) -> float | None:
    if latitude is None or longitude is None:
        return None

    coordinates = route_coordinates(route)
    if len(coordinates) < 2:
        return None

    reference_latitude = latitude
    point = (longitude, latitude)
    best_distance: float | None = None
    for index in range(1, len(coordinates)):
        segment_start = tuple(coordinates[index - 1])
        segment_end = tuple(coordinates[index])
        distance = _point_segment_distance_meters(point, segment_start, segment_end, reference_latitude)
        best_distance = distance if best_distance is None else min(best_distance, distance)
    return round(best_distance or 0.0, 1)


def adapt_route_from_position(
    route: Route,
    latitude: float,
    longitude: float,
    *,
    prefer_alternative: bool = False,
    provider: str = "auto",
) -> dict:
    route.start_latitude = latitude
    route.start_longitude = longitude

    road_route = fetch_road_route(
        longitude,
        latitude,
        route.end_longitude,
        route.end_latitude,
        alternatives=prefer_alternative,
        route_index=1 if prefer_alternative else 0,
        provider=provider,
    )
    if road_route:
        route.geometry = WKTElement(build_linestring_wkt(road_route["coordinates"]), srid=4326)
        route.planned_distance_km = max(road_route["distance_km"], 0.1)
        return {
            "fallback": False,
            "used_alternative": prefer_alternative,
            "geometry": road_route["coordinates"],
            "distance_km": route.planned_distance_km,
            "start_point": [longitude, latitude],
            "end_point": [route.end_longitude, route.end_latitude],
        }

    route.update_geometry()
    route.planned_distance_km = round(
        haversine_km((longitude, latitude), (route.end_longitude, route.end_latitude)),
        2,
    )
    return {
        "fallback": True,
        "used_alternative": False,
        "geometry": [
            [longitude, latitude],
            [route.end_longitude, route.end_latitude],
        ],
        "distance_km": route.planned_distance_km,
        "start_point": [longitude, latitude],
        "end_point": [route.end_longitude, route.end_latitude],
    }
