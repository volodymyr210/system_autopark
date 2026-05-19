from __future__ import annotations

import json
import ssl
import time
from datetime import datetime
from statistics import mean
from urllib.error import URLError
from urllib.request import Request, urlopen

from flask import current_app, has_app_context

from .ev_planning import build_ev_route_plan
from .routing import ExternalLookupError


WEATHER_API_URL = "https://api.open-meteo.com/v1/forecast"
HTTP_HEADERS = {
    "User-Agent": "FleetControlHub/1.0 (route-weather)",
    "Accept-Language": "uk,en",
}
_WEATHER_CACHE: dict[tuple[float, float], tuple[float, dict]] = {}
_ASSESSMENT_CACHE: dict[str, tuple[float, dict]] = {}

WEATHER_CODE_LABELS = {
    0: "РЇСЃРЅРѕ",
    1: "РџРµСЂРµРІР°Р¶РЅРѕ СЏСЃРЅРѕ",
    2: "РњС–РЅР»РёРІР° С…РјР°СЂРЅС–СЃС‚СЊ",
    3: "РџРѕС…РјСѓСЂРѕ",
    45: "РўСѓРјР°РЅ",
    48: "РўСѓРјР°РЅ С‚Р° С–РЅС–Р№",
    51: "Р›РµРіРєР° РјСЂСЏРєР°",
    53: "РњСЂСЏРєР°",
    55: "РЎРёР»СЊРЅР° РјСЂСЏРєР°",
    56: "РљСЂРёР¶Р°РЅР° РјСЂСЏРєР°",
    57: "РЎРёР»СЊРЅР° РєСЂРёР¶Р°РЅР° РјСЂСЏРєР°",
    61: "Р›РµРіРєРёР№ РґРѕС‰",
    63: "Р”РѕС‰",
    65: "РЎРёР»СЊРЅРёР№ РґРѕС‰",
    66: "РљСЂРёР¶Р°РЅРёР№ РґРѕС‰",
    67: "РЎРёР»СЊРЅРёР№ РєСЂРёР¶Р°РЅРёР№ РґРѕС‰",
    71: "РЎР»Р°Р±РєРёР№ СЃРЅС–Рі",
    73: "РЎРЅС–Рі",
    75: "РЎРёР»СЊРЅРёР№ СЃРЅС–Рі",
    77: "РЎРЅС–РіРѕРІР° РєСЂСѓРїР°",
    80: "Р—Р»РёРІР°",
    81: "РЎРёР»СЊРЅР° Р·Р»РёРІР°",
    82: "Р”СѓР¶Рµ СЃРёР»СЊРЅР° Р·Р»РёРІР°",
    85: "РЎРЅС–РіРѕРІС– Р·Р°СЂСЏРґРё",
    86: "РЎРёР»СЊРЅС– СЃРЅС–РіРѕРІС– Р·Р°СЂСЏРґРё",
    95: "Р“СЂРѕР·Р°",
    96: "Р“СЂРѕР·Р° Р· РіСЂР°РґРѕРј",
    99: "РЎРёР»СЊРЅР° РіСЂРѕР·Р° Р· РіСЂР°РґРѕРј",
}


def _decode_mojibake(value):
    if isinstance(value, str):
        try:
            return value.encode("cp1251").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return value
    if isinstance(value, list):
        return [_decode_mojibake(item) for item in value]
    if isinstance(value, dict):
        return {key: _decode_mojibake(item) for key, item in value.items()}
    return value


def _verify_external_ssl() -> bool:
    if has_app_context():
        return bool(current_app.config.get("EXTERNAL_REQUESTS_VERIFY_SSL", False))
    return False


def _open_external_url(request: Request, timeout: float):
    if request.full_url.startswith("https://") and not _verify_external_ssl():
        return urlopen(request, timeout=timeout, context=ssl._create_unverified_context())
    return urlopen(request, timeout=timeout)


def _weather_cache_seconds() -> int:
    if has_app_context():
        return int(current_app.config.get("ROUTE_WEATHER_CACHE_SECONDS", 30))
    return 30


def _assessment_cache_seconds() -> int:
    if has_app_context():
        return int(current_app.config.get("ROUTE_RISK_CACHE_SECONDS", 30))
    return 30


def _assumed_route_speed_kmh() -> float:
    if has_app_context():
        return float(current_app.config.get("ROUTE_RISK_ASSUMED_SPEED_KMH", 56.0))
    return 56.0


def _read_weather(latitude: float, longitude: float) -> dict | None:
    cache_key = (round(float(latitude), 3), round(float(longitude), 3))
    now = time.time()
    cached = _WEATHER_CACHE.get(cache_key)
    if cached and cached[0] > now:
        return cached[1]

    url = (
        f"{WEATHER_API_URL}?"
        f"latitude={float(latitude):.5f}&longitude={float(longitude):.5f}"
        "&current=temperature_2m,precipitation,weather_code,wind_speed_10m,is_day"
        "&wind_speed_unit=ms"
        "&timezone=auto"
        "&forecast_days=1"
    )
    request = Request(url, headers=HTTP_HEADERS)
    try:
        with _open_external_url(request, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, URLError, TimeoutError, ssl.SSLError, json.JSONDecodeError):
        return None

    current = payload.get("current") or {}
    if not current:
        return None

    result = {
        "temperature_c": current.get("temperature_2m"),
        "precipitation_mm": current.get("precipitation"),
        "wind_speed_ms": current.get("wind_speed_10m"),
        "weather_code": current.get("weather_code"),
        "is_day": bool(current.get("is_day", 1)),
        "observed_at": current.get("time"),
        "condition_label": WEATHER_CODE_LABELS.get(current.get("weather_code"), "РќРµРІС–РґРѕРјС– СѓРјРѕРІРё"),
    }
    _WEATHER_CACHE[cache_key] = (now + _weather_cache_seconds(), result)
    return result


def _point_risk(weather: dict | None) -> tuple[int, list[str]]:
    if not weather:
        return 0, []

    score = 0
    factors: list[str] = []
    temperature = float(weather.get("temperature_c") or 0.0)
    precipitation = float(weather.get("precipitation_mm") or 0.0)
    wind_speed = float(weather.get("wind_speed_ms") or 0.0)
    weather_code = int(weather.get("weather_code") or 0)

    if precipitation >= 6:
        score += 26
        factors.append("СЃРёР»СЊРЅС– РѕРїР°РґРё")
    elif precipitation >= 2:
        score += 16
        factors.append("РѕРїР°РґРё РЅР° РјР°СЂС€СЂСѓС‚С–")
    elif precipitation > 0:
        score += 8
        factors.append("РЅРµР·РЅР°С‡РЅС– РѕРїР°РґРё")

    if wind_speed >= 17:
        score += 22
        factors.append("СЃРёР»СЊРЅРёР№ РІС–С‚РµСЂ")
    elif wind_speed >= 12:
        score += 13
        factors.append("РїРѕСЂРёРІС‡Р°СЃС‚РёР№ РІС–С‚РµСЂ")
    elif wind_speed >= 8:
        score += 6
        factors.append("РїРѕРјС–С‚РЅРёР№ РІС–С‚РµСЂ")

    if temperature <= -10:
        score += 20
        factors.append("СЃРёР»СЊРЅРёР№ РјРѕСЂРѕР·")
    elif temperature <= 0:
        score += 12
        factors.append("СЂРёР·РёРє СЃР»РёР·СЊРєРѕС— РґРѕСЂРѕРіРё")
    elif temperature >= 33:
        score += 10
        factors.append("РІРёСЃРѕРєР° СЃРїРµРєР°")

    if weather_code in {45, 48}:
        score += 18
        factors.append("РїРѕРіР°РЅР° РІРёРґРёРјС–СЃС‚СЊ")
    elif weather_code in {66, 67}:
        score += 28
        factors.append("РєСЂРёР¶Р°РЅРёР№ РґРѕС‰")
    elif weather_code in {71, 73, 75, 77, 85, 86}:
        score += 22
        factors.append("СЃРЅС–Рі РЅР° РјР°СЂС€СЂСѓС‚С–")
    elif weather_code in {95, 96, 99}:
        score += 30
        factors.append("РіСЂРѕР·Р°")
    elif weather_code in {80, 81, 82}:
        score += 14
        factors.append("Р·Р»РёРІРё")

    return min(score, 100), factors


def _risk_level(score: float) -> tuple[str, str]:
    if score >= 70:
        return "critical", "РІРёСЃРѕРєРёР№"
    if score >= 45:
        return "high", "РїС–РґРІРёС‰РµРЅРёР№"
    if score >= 20:
        return "medium", "РїРѕРјС–СЂРЅРёР№"
    return "low", "РЅРёР·СЊРєРёР№"


def _road_status(score: float) -> tuple[str, str]:
    if score >= 75:
        return "very_bad", "РґСѓР¶Рµ РїРѕРіР°РЅРёР№"
    if score >= 55:
        return "bad", "РїРѕРіР°РЅРёР№"
    if score >= 30:
        return "fair", "Р·Р°РґРѕРІС–Р»СЊРЅРёР№"
    if score >= 12:
        return "good", "РґРѕР±СЂРёР№"
    return "excellent", "С‡СѓРґРѕРІРёР№"


def _recommendation(score: float, factors: list[str], road_alerts: list[dict]) -> tuple[str, str, str]:
    closed_count = sum(1 for item in road_alerts if item.get("status") == "closed")
    restricted_count = sum(1 for item in road_alerts if item.get("status") == "restricted")
    severe_weather = any(
        phrase in factors
        for phrase in ["РєСЂРёР¶Р°РЅРёР№ РґРѕС‰", "РіСЂРѕР·Р°", "СЃРёР»СЊРЅРёР№ РјРѕСЂРѕР·", "СЃРёР»СЊРЅС– РѕРїР°РґРё", "СЃРЅС–Рі РЅР° РјР°СЂС€СЂСѓС‚С–"]
    )

    if score >= 75 or (closed_count and severe_weather):
        return (
            "postpone",
            "РєСЂР°С‰Рµ РІС–РґРєР»Р°СЃС‚Рё",
            "РЈРјРѕРІРё РЅР° РјР°СЂС€СЂСѓС‚С– Р·Р°СЂР°Р· СЂРёР·РёРєРѕРІР°РЅС–: РІР°СЂС‚Рѕ РїРµСЂРµРЅРµСЃС‚Рё РІРёС—Р·Рґ Р°Р±Рѕ РїРµСЂРµС‡РµРєР°С‚Рё РїРѕРіС–СЂС€РµРЅРЅСЏ.",
        )
    if score >= 35 or closed_count or restricted_count:
        return (
            "detour",
            "РєСЂР°С‰Рµ РѕР±'С—С…Р°С‚Рё",
            "РќР° РјР°СЂС€СЂСѓС‚С– С” С„Р°РєС‚РѕСЂРё СЂРёР·РёРєСѓ: СЂРµРєРѕРјРµРЅРґРѕРІР°РЅРѕ РїРµСЂРµРІС–СЂРёС‚Рё РѕР±'С—Р·Рґ Р°Р±Рѕ Р·РјС–РЅРёС‚Рё С€Р»СЏС….",
        )
    return (
        "go",
        "РєСЂР°С‰Рµ С—С…Р°С‚Рё",
        "РЎРёС‚СѓР°С†С–СЏ РЅР° РјР°СЂС€СЂСѓС‚С– РєРѕРЅС‚СЂРѕР»СЊРѕРІР°РЅР°, РєСЂРёС‚РёС‡РЅРёС… СЂРёР·РёРєС–РІ РЅРµ РІРёСЏРІР»РµРЅРѕ.",
    )


def _auto_reroute_trigger(score: float, road_alerts: list[dict], severe_weather_warning: bool) -> tuple[bool, str | None, str | None]:
    weather_threshold = int(current_app.config.get("AUTO_REROUTE_WEATHER_SCORE_THRESHOLD", 55)) if has_app_context() else 55
    blocking_statuses = set(current_app.config.get("AUTO_REROUTE_ROAD_ALERT_STATUSES", ("closed", "restricted"))) if has_app_context() else {"closed", "restricted"}

    blocking_alert = next((item for item in road_alerts if item.get("status") in blocking_statuses), None)
    if blocking_alert:
        title = blocking_alert.get("title") or "РґРѕСЂРѕР¶РЅС” РѕР±РјРµР¶РµРЅРЅСЏ"
        return True, "road_alert", f"РњР°СЂС€СЂСѓС‚ РїРѕС‚СЂРµР±СѓС” РїРµСЂРµР±СѓРґРѕРІРё С‡РµСЂРµР· РґРѕСЂРѕР¶РЅС” РѕР±РјРµР¶РµРЅРЅСЏ: {title}"

    if severe_weather_warning and score >= weather_threshold:
        return True, "weather", "РњР°СЂС€СЂСѓС‚ РїРѕС‚СЂРµР±СѓС” РїРµСЂРµР±СѓРґРѕРІРё С‡РµСЂРµР· РЅРµСЃРїСЂРёСЏС‚Р»РёРІС– РїРѕРіРѕРґРЅС– СѓРјРѕРІРё."

    return False, None, None


def _estimate_duration_minutes(distance_km: float | None) -> int:
    distance = max(float(distance_km or 0.0), 0.0)
    if distance <= 0:
        return 0
    return max(10, round((distance / _assumed_route_speed_kmh()) * 60))


def _format_weather_now(weather: dict | None) -> str:
    if not weather:
        return "РџРѕРіРѕРґРЅС– РґР°РЅС– С‚РёРјС‡Р°СЃРѕРІРѕ РЅРµРґРѕСЃС‚СѓРїРЅС–"
    return (
        f"{weather.get('condition_label', 'РќРµРІС–РґРѕРјРѕ')}, "
        f"{float(weather.get('temperature_c') or 0.0):.1f}В°C, "
        f"{float(weather.get('precipitation_mm') or 0.0):.1f} РјРј, "
        f"{float(weather.get('wind_speed_ms') or 0.0):.1f} Рј/СЃ"
    )


def _normalize_point(label: str, longitude: float, latitude: float) -> dict:
    weather = _read_weather(latitude, longitude)
    point_score, factors = _point_risk(weather)
    level_code, level_label = _risk_level(point_score)
    payload = {
        "label": label,
        "longitude": round(float(longitude), 6),
        "latitude": round(float(latitude), 6),
        "available": bool(weather),
        "risk_score": point_score,
        "risk_level": level_code,
        "risk_label": level_label,
        "factors": factors,
    }
    if not weather:
        payload["summary"] = f"{label}: РїРѕРіРѕРґРЅС– РґР°РЅС– С‚РёРјС‡Р°СЃРѕРІРѕ РЅРµРґРѕСЃС‚СѓРїРЅС–"
        return payload

    payload.update(
        {
            "temperature_c": round(float(weather["temperature_c"]), 1),
            "precipitation_mm": round(float(weather["precipitation_mm"]), 1),
            "wind_speed_ms": round(float(weather["wind_speed_ms"]), 1),
            "weather_code": int(weather["weather_code"]),
            "condition_label": weather["condition_label"],
            "is_day": bool(weather["is_day"]),
            "observed_at": weather["observed_at"],
        }
    )
    payload["summary"] = _format_weather_now(payload)
    return payload


def _assessment_cache_key(
    *,
    route_id: int | None,
    origin_name: str,
    destination_name: str,
    planned_distance_km: float,
    planned_start_at: datetime | None,
    geometry: list[list[float]],
    road_alerts: list[dict],
    vehicle_signature: str = "",
) -> str:
    geometry_key = ";".join(
        f"{round(point[0], 4)},{round(point[1], 4)}"
        for point in [geometry[0], geometry[len(geometry) // 2], geometry[-1]]
    ) if geometry else ""
    alerts_key = ";".join(
        f"{item.get('status', '')}:{(item.get('title') or '')[:40]}"
        for item in road_alerts[:4]
    )
    return "|".join(
        [
            str(route_id or "preview"),
            origin_name,
            destination_name,
            f"{float(planned_distance_km or 0.0):.1f}",
            planned_start_at.isoformat() if planned_start_at else "",
            geometry_key,
            alerts_key,
            vehicle_signature,
        ]
    )



def build_route_assessment(
    *,
    origin_name: str,
    destination_name: str,
    start_latitude: float,
    start_longitude: float,
    end_latitude: float,
    end_longitude: float,
    planned_distance_km: float,
    geometry: list[list[float]] | None = None,
    planned_start_at: datetime | None = None,
    road_alerts: list[dict] | None = None,
    route_id: int | None = None,
    vehicle=None,
) -> dict:
    route_alerts = list(road_alerts or [])
    coordinates = geometry or [
        [float(start_longitude), float(start_latitude)],
        [float(end_longitude), float(end_latitude)],
    ]
    if len(coordinates) >= 3:
        anchor_points = [
            ("РЎС‚Р°СЂС‚", coordinates[0][0], coordinates[0][1]),
            ("РЎРµСЂРµРґРёРЅР°", coordinates[len(coordinates) // 2][0], coordinates[len(coordinates) // 2][1]),
            ("Р¤С–РЅС–С€", coordinates[-1][0], coordinates[-1][1]),
        ]
    else:
        middle_longitude = (float(start_longitude) + float(end_longitude)) / 2
        middle_latitude = (float(start_latitude) + float(end_latitude)) / 2
        anchor_points = [
            ("РЎС‚Р°СЂС‚", float(start_longitude), float(start_latitude)),
            ("РЎРµСЂРµРґРёРЅР°", middle_longitude, middle_latitude),
            ("Р¤С–РЅС–С€", float(end_longitude), float(end_latitude)),
        ]
    vehicle_signature = ""
    if vehicle is not None:
        latest_records = getattr(vehicle, "telemetry_records", None) or []
        latest_record = max(latest_records, key=lambda item: item.timestamp) if latest_records else None
        charge_marker = ""
        if latest_record is not None:
            charge_marker = (
                latest_record.battery_level_percent
                if latest_record.battery_level_percent is not None
                else latest_record.fuel_level_percent
            )
        vehicle_signature = "|".join(
            [
                str(getattr(vehicle, "id", "")),
                str(getattr(vehicle, "fuel_type", "")),
                str(getattr(vehicle, "battery_capacity_kwh", "")),
                str(charge_marker),
            ]
        )
    cache_key = _assessment_cache_key(
        route_id=route_id,
        origin_name=origin_name,
        destination_name=destination_name,
        planned_distance_km=planned_distance_km,
        planned_start_at=planned_start_at,
        geometry=coordinates,
        road_alerts=route_alerts,
        vehicle_signature=vehicle_signature,
    )
    now = time.time()
    cached = _ASSESSMENT_CACHE.get(cache_key)
    if cached and cached[0] > now:
        return cached[1]

    points = [_normalize_point(label, longitude, latitude) for label, longitude, latitude in anchor_points]
    available_points = [point for point in points if point.get("available")]
    point_scores = [point["risk_score"] for point in available_points]
    weighted_score = (
        point_scores[0] * 0.35 + point_scores[1] * 0.30 + point_scores[2] * 0.35
        if len(point_scores) == 3
        else (mean(point_scores) if point_scores else 0.0)
    )

    factors: list[str] = []
    for point in points:
        factors.extend(point.get("factors") or [])

    closed_count = sum(1 for item in route_alerts if item.get("status") == "closed")
    restricted_count = sum(1 for item in route_alerts if item.get("status") == "restricted")
    warning_count = sum(1 for item in route_alerts if item.get("status") == "warning")
    alert_score = closed_count * 26 + restricted_count * 16 + warning_count * 6

    distance_score = 0
    if planned_distance_km >= 350:
        distance_score = 12
        factors.append("РґРѕРІРіРёР№ РјР°СЂС€СЂСѓС‚")
    elif planned_distance_km >= 180:
        distance_score = 7
        factors.append("РїРѕРјС–С‚РЅР° РїСЂРѕС‚СЏР¶РЅС–СЃС‚СЊ РјР°СЂС€СЂСѓС‚Сѓ")
    elif planned_distance_km >= 80:
        distance_score = 3

    total_score = min(round(weighted_score + alert_score + distance_score), 100)
    recommendation_code, recommendation_label, recommendation_text = _recommendation(
        total_score,
        factors,
        route_alerts,
    )
    current_weather = points[0] if points else None
    severe_weather_warning = total_score >= 55 or any(
        factor in factors
        for factor in ["СЃРёР»СЊРЅС– РѕРїР°РґРё", "СЃРёР»СЊРЅРёР№ РІС–С‚РµСЂ", "РєСЂРёР¶Р°РЅРёР№ РґРѕС‰", "СЃРЅС–Рі РЅР° РјР°СЂС€СЂСѓС‚С–", "РіСЂРѕР·Р°"]
    )
    unique_factors = list(dict.fromkeys(factors))[:8]
    level_code, level_label = _risk_level(total_score)
    road_status_code, road_status_label = _road_status(total_score)
    duration_minutes = _estimate_duration_minutes(planned_distance_km)
    current_weather_summary = _format_weather_now(current_weather)
    energy_analysis = build_ev_route_plan(vehicle, planned_distance_km=planned_distance_km, geometry=coordinates)

    auto_reroute_recommended, auto_reroute_reason, auto_reroute_message = _auto_reroute_trigger(
        total_score,
        route_alerts,
        severe_weather_warning,
    )

    payload = {
        "available": bool(available_points),
        "source": "Open-Meteo",
        "score": total_score,
        "level": level_code,
        "level_label": level_label,
        "road_status": road_status_code,
        "road_status_label": road_status_label,
        "recommendation": recommendation_code,
        "recommendation_label": recommendation_label,
        "recommendation_text": recommendation_text,
        "estimated_duration_minutes": duration_minutes,
        "current_weather": current_weather,
        "current_weather_summary": current_weather_summary,
        "weather_updated_at": current_weather.get("observed_at") if current_weather else None,
        "weather_warning": severe_weather_warning,
        "weather_warning_text": (
            "РЈРІР°РіР°: РЅР° РјР°СЂС€СЂСѓС‚С– Р·Р°СЂР°Р· РЅРµСЃРїСЂРёСЏС‚Р»РёРІР° РїРѕРіРѕРґР°. Р РµРєРѕРјРµРЅРґСѓС”С‚СЊСЃСЏ Р·РјРµРЅС€РёС‚Рё С€РІРёРґРєС–СЃС‚СЊ С– Р±СѓС‚Рё РѕСЃРѕР±Р»РёРІРѕ СѓРІР°Р¶РЅРёРј."
            if severe_weather_warning
            else ""
        ),
        "auto_reroute_recommended": auto_reroute_recommended,
        "auto_reroute_reason": auto_reroute_reason,
        "auto_reroute_message": auto_reroute_message,
        "weather_points": points,
        "factors": unique_factors,
        "weather_summary": current_weather_summary,
        "energy_analysis": energy_analysis,
        "energy_summary_short": energy_analysis.get("summary_short") if energy_analysis else "",
        "road_alert_count": len(route_alerts),
        "closed_alert_count": closed_count,
        "restricted_alert_count": restricted_count,
    }
    payload = _decode_mojibake(payload)
    _ASSESSMENT_CACHE[cache_key] = (now + _assessment_cache_seconds(), payload)
    return payload


def build_route_assessment_for_route(route, *, geometry: list[list[float]] | None = None, road_alerts: list[dict] | None = None) -> dict:
    try:
        return build_route_assessment(
            origin_name=route.origin_name,
            destination_name=route.destination_name,
            start_latitude=route.start_latitude,
            start_longitude=route.start_longitude,
            end_latitude=route.end_latitude,
            end_longitude=route.end_longitude,
            planned_distance_km=route.planned_distance_km,
            geometry=geometry,
            planned_start_at=route.planned_start_at,
            road_alerts=road_alerts,
            route_id=getattr(route, "id", None),
            vehicle=getattr(route, "vehicle", None),
        )
    except ExternalLookupError:
        energy_analysis = build_ev_route_plan(
            getattr(route, "vehicle", None),
            planned_distance_km=route.planned_distance_km,
            geometry=geometry or [],
        )
        return _decode_mojibake({
            "available": False,
            "source": "Open-Meteo",
            "score": 0,
            "level": "low",
            "level_label": "РЅРёР·СЊРєРёР№",
            "road_status": "unknown",
            "road_status_label": "РЅРµРІС–РґРѕРјРёР№",
            "recommendation": "go",
            "recommendation_label": "РєСЂР°С‰Рµ С—С…Р°С‚Рё",
            "recommendation_text": "РџРѕРіРѕРґРЅС– РґР°РЅС– С‚РёРјС‡Р°СЃРѕРІРѕ РЅРµРґРѕСЃС‚СѓРїРЅС–, С‚РѕРјСѓ РѕС†С–РЅРєР° СЂРёР·РёРєСѓ Р±Р°Р·СѓС”С‚СЊСЃСЏ Р»РёС€Рµ РЅР° РјР°СЂС€СЂСѓС‚С–.",
            "estimated_duration_minutes": _estimate_duration_minutes(route.planned_distance_km),
            "current_weather": None,
            "current_weather_summary": "РџРѕРіРѕРґРЅС– РґР°РЅС– С‚РёРјС‡Р°СЃРѕРІРѕ РЅРµРґРѕСЃС‚СѓРїРЅС–",
            "weather_updated_at": None,
            "weather_warning": False,
            "weather_warning_text": "",
            "auto_reroute_recommended": False,
            "auto_reroute_reason": None,
            "auto_reroute_message": None,
            "weather_points": [],
            "factors": [],
            "weather_summary": "РџРѕРіРѕРґРЅС– РґР°РЅС– С‚РёРјС‡Р°СЃРѕРІРѕ РЅРµРґРѕСЃС‚СѓРїРЅС–",
            "energy_analysis": energy_analysis,
            "energy_summary_short": energy_analysis.get("summary_short") if energy_analysis else "",
            "road_alert_count": len(road_alerts or []),
            "closed_alert_count": 0,
            "restricted_alert_count": 0,
        })

