from __future__ import annotations

from typing import Any

from ..models import ChargingStation
from .routing import cumulative_distances, fetch_road_route, haversine_km
from .vehicle_specs import resolve_vehicle_profile


DEFAULT_BATTERY_CAPACITY_KWH = 60.0
DEFAULT_CURRENT_CHARGE_PERCENT = 80.0
SAFE_RESERVE_PERCENT = 12.0
ROUTE_CORRIDOR_THRESHOLD_KM = 18.0


def _latest_vehicle_charge_percent(vehicle) -> float:
    telemetry_records = getattr(vehicle, "telemetry_records", None) or []
    if telemetry_records:
        latest = max(telemetry_records, key=lambda item: item.timestamp)
        if latest.battery_level_percent is not None:
            return max(0.0, min(float(latest.battery_level_percent), 100.0))
        if latest.fuel_level_percent is not None:
            return max(0.0, min(float(latest.fuel_level_percent), 100.0))
    return DEFAULT_CURRENT_CHARGE_PERCENT


def _nearest_route_index(coordinates: list[list[float]], station_point: tuple[float, float]) -> tuple[int, float]:
    best_index = 0
    best_distance = None
    for index, point in enumerate(coordinates):
        distance = haversine_km((point[0], point[1]), station_point)
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best_index = index
    return best_index, float(best_distance or 0.0)


def _serialize_station(
    station: ChargingStation,
    *,
    route_progress_km: float,
    remaining_distance_km: float,
    corridor_distance_km: float,
) -> dict[str, Any]:
    return {
        "id": station.id,
        "name": station.name,
        "latitude": round(float(station.latitude), 6),
        "longitude": round(float(station.longitude), 6),
        "connector_type": station.connector_type,
        "power_kw": station.power_kw,
        "availability_status": station.availability_status,
        "route_progress_km": round(route_progress_km, 1),
        "remaining_distance_km": round(remaining_distance_km, 1),
        "corridor_distance_km": round(corridor_distance_km, 1),
    }


def _merge_route_segments(first_segment: dict[str, Any] | None, second_segment: dict[str, Any] | None) -> tuple[list[list[float]] | None, float | None]:
    if not first_segment or not second_segment:
        return None, None

    first_coordinates = first_segment.get("coordinates") or []
    second_coordinates = second_segment.get("coordinates") or []
    if len(first_coordinates) < 2 or len(second_coordinates) < 2:
        return None, None

    merged_coordinates = list(first_coordinates)
    if first_coordinates[-1] == second_coordinates[0]:
        merged_coordinates.extend(second_coordinates[1:])
    else:
        merged_coordinates.extend(second_coordinates)

    total_distance_km = float(first_segment.get("distance_km") or 0.0) + float(second_segment.get("distance_km") or 0.0)
    return merged_coordinates, round(total_distance_km, 2)


def _nearest_available_station(longitude: float, latitude: float) -> tuple[ChargingStation, float] | None:
    stations = (
        ChargingStation.query
        .filter(ChargingStation.availability_status != "maintenance")
        .all()
    )
    if not stations:
        return None

    return min(
        (
            (
                station,
                haversine_km(
                    (longitude, latitude),
                    (float(station.longitude), float(station.latitude)),
                ),
            )
            for station in stations
        ),
        key=lambda item: item[1],
    )


def build_ev_charging_reroute_proposal(
    route,
    vehicle,
    *,
    critical_threshold_percent: float = 20.0,
) -> dict[str, Any] | None:
    if not route or not vehicle or getattr(vehicle, "fuel_type", "") != "electric":
        return None
    if vehicle.current_latitude is None or vehicle.current_longitude is None:
        return None
    if route.end_latitude is None or route.end_longitude is None:
        return None

    current_charge_percent = _latest_vehicle_charge_percent(vehicle)
    if current_charge_percent > float(critical_threshold_percent):
        return None

    nearest = _nearest_available_station(
        float(vehicle.current_longitude),
        float(vehicle.current_latitude),
    )
    if not nearest:
        return {
            "available": False,
            "reason": "no_station",
            "current_charge_percent": round(current_charge_percent, 1),
            "critical_threshold_percent": round(float(critical_threshold_percent), 1),
            "summary": "Рівень заряду критичний, але доступних зарядних станцій не знайдено.",
        }

    station, straight_distance_km = nearest
    station_payload = {
        "id": station.id,
        "name": station.name,
        "latitude": round(float(station.latitude), 6),
        "longitude": round(float(station.longitude), 6),
        "connector_type": station.connector_type,
        "power_kw": station.power_kw,
        "availability_status": station.availability_status,
    }
    current_point = [float(vehicle.current_longitude), float(vehicle.current_latitude)]
    station_point = [float(station.longitude), float(station.latitude)]
    finish_point = [float(route.end_longitude), float(route.end_latitude)]

    leg_to_station = fetch_road_route(
        current_point[0],
        current_point[1],
        station_point[0],
        station_point[1],
        provider="osrm",
    )
    leg_to_finish = fetch_road_route(
        station_point[0],
        station_point[1],
        finish_point[0],
        finish_point[1],
        provider="osrm",
    )
    merged_geometry, merged_distance_km = _merge_route_segments(leg_to_station, leg_to_finish)

    if not merged_geometry:
        first_geometry = leg_to_station.get("coordinates") if leg_to_station else [current_point, station_point]
        second_geometry = leg_to_finish.get("coordinates") if leg_to_finish else [station_point, finish_point]
        merged_geometry = list(first_geometry)
        if second_geometry:
            merged_geometry.extend(
                second_geometry[1:]
                if merged_geometry and second_geometry[0] == merged_geometry[-1]
                else second_geometry
            )

    distance_to_station_km = float(
        (leg_to_station or {}).get("distance_km") or straight_distance_km or 0.0
    )
    distance_after_charge_km = float(
        (leg_to_finish or {}).get("distance_km")
        or haversine_km((station_point[0], station_point[1]), (finish_point[0], finish_point[1]))
        or 0.0
    )
    total_distance_km = float(merged_distance_km or (distance_to_station_km + distance_after_charge_km))

    profile = resolve_vehicle_profile(vehicle)
    battery_capacity_kwh = float(getattr(vehicle, "battery_capacity_kwh", None) or profile.get("battery_capacity_kwh") or DEFAULT_BATTERY_CAPACITY_KWH)
    consumption_kwh_100km = float(profile.get("energy_consumption_kwh_100km", 18.5))
    charge_drop_to_station = (distance_to_station_km * consumption_kwh_100km / 100.0) / battery_capacity_kwh * 100.0 if battery_capacity_kwh > 0 else 0.0
    station_arrival_percent = round(max(0.0, current_charge_percent - charge_drop_to_station), 1)
    after_full_charge_arrival_percent = round(
        max(
            0.0,
            min(
                100.0,
                100.0 - ((distance_after_charge_km * consumption_kwh_100km / 100.0) / battery_capacity_kwh * 100.0 if battery_capacity_kwh > 0 else 0.0),
            ),
        ),
        1,
    )

    return {
        "available": True,
        "reason": "critical_charge",
        "current_charge_percent": round(current_charge_percent, 1),
        "critical_threshold_percent": round(float(critical_threshold_percent), 1),
        "station": station_payload,
        "geometry": merged_geometry,
        "distance_km": round(total_distance_km, 2),
        "distance_to_station_km": round(distance_to_station_km, 2),
        "distance_after_charge_km": round(distance_after_charge_km, 2),
        "station_arrival_battery_percent": station_arrival_percent,
        "predicted_arrival_after_charge_percent": after_full_charge_arrival_percent,
        "summary": (
            f"Заряд {current_charge_percent:.1f}% нижче критичного порогу {float(critical_threshold_percent):.1f}%. "
            f"Пропонується заїхати на найближчу зарядну станцію: {station.name} "
            f"({distance_to_station_km:.1f} км до зарядки)."
        ),
    }


def build_ev_route_plan(vehicle, *, planned_distance_km: float, geometry: list[list[float]] | None = None) -> dict[str, Any] | None:
    if not vehicle or getattr(vehicle, "fuel_type", "") != "electric":
        return None

    profile = resolve_vehicle_profile(vehicle)
    battery_capacity_kwh = float(getattr(vehicle, "battery_capacity_kwh", None) or profile.get("battery_capacity_kwh") or DEFAULT_BATTERY_CAPACITY_KWH)
    consumption_kwh_100km = float(profile.get("energy_consumption_kwh_100km", 18.5))
    current_charge_percent = _latest_vehicle_charge_percent(vehicle)
    route_distance_km = max(float(planned_distance_km or 0.0), 0.0)
    if route_distance_km <= 0 and geometry and len(geometry) >= 2:
        _, derived_distance = cumulative_distances(geometry)
        route_distance_km = max(route_distance_km, float(derived_distance or 0.0))

    available_energy_kwh = battery_capacity_kwh * current_charge_percent / 100.0
    reserve_energy_kwh = battery_capacity_kwh * SAFE_RESERVE_PERCENT / 100.0
    usable_energy_kwh = max(available_energy_kwh - reserve_energy_kwh, 0.0)
    estimated_consumption_kwh = route_distance_km * consumption_kwh_100km / 100.0
    safe_range_km = (usable_energy_kwh / consumption_kwh_100km) * 100.0 if consumption_kwh_100km > 0 else 0.0
    full_safe_range_km = ((battery_capacity_kwh - reserve_energy_kwh) / consumption_kwh_100km) * 100.0 if consumption_kwh_100km > 0 else 0.0
    predicted_arrival_percent = ((available_energy_kwh - estimated_consumption_kwh) / battery_capacity_kwh) * 100.0 if battery_capacity_kwh > 0 else 0.0
    predicted_arrival_percent = round(max(0.0, min(predicted_arrival_percent, 100.0)), 1)

    payload: dict[str, Any] = {
        "available": True,
        "vehicle_registration": vehicle.registration_number,
        "current_charge_percent": round(current_charge_percent, 1),
        "battery_capacity_kwh": round(battery_capacity_kwh, 1),
        "consumption_kwh_100km": round(consumption_kwh_100km, 1),
        "estimated_consumption_kwh": round(estimated_consumption_kwh, 1),
        "safe_range_km": round(safe_range_km, 1),
        "predicted_arrival_battery_percent": predicted_arrival_percent,
        "requires_charging_stop": estimated_consumption_kwh > usable_energy_kwh,
        "charging_stop_station": None,
        "route_geometry_coordinates": None,
        "route_distance_km": round(route_distance_km, 2),
        "summary_short": "",
        "summary": "",
    }

    if not payload["requires_charging_stop"]:
        payload["summary_short"] = f"До фінішу ~{predicted_arrival_percent}%"
        payload["summary"] = (
            f"Заряду вистачає на весь маршрут. Орієнтовна витрата: {payload['estimated_consumption_kwh']:.1f} кВт·год, "
            f"очікуваний залишок після прибуття: {predicted_arrival_percent:.1f}%."
        )
        return payload

    coordinates = geometry or []
    if len(coordinates) < 2:
        payload["summary_short"] = "Потрібна зарядка"
        payload["summary"] = (
            f"Орієнтовної батареї недостатньо для {route_distance_km:.1f} км. "
            "Побудуйте маршрут із проміжною зарядною станцією."
        )
        return payload

    cumulative, total_route_km = cumulative_distances(coordinates)
    route_length_km = total_route_km or route_distance_km
    reachable_candidates: list[tuple[float, dict[str, Any]]] = []

    stations = (
        ChargingStation.query
        .filter(ChargingStation.availability_status != "maintenance")
        .order_by(ChargingStation.power_kw.desc(), ChargingStation.name.asc())
        .all()
    )

    target_progress_km = min(max(safe_range_km * 0.7, 20.0), max(route_length_km - 20.0, 20.0))
    for station in stations:
        station_point = (float(station.longitude), float(station.latitude))
        nearest_index, corridor_distance_km = _nearest_route_index(coordinates, station_point)
        if corridor_distance_km > ROUTE_CORRIDOR_THRESHOLD_KM:
            continue

        route_progress_km = cumulative[nearest_index]
        remaining_distance_km = max(route_length_km - route_progress_km, 0.0)
        reachable_now = route_progress_km <= safe_range_km + 5.0
        can_finish_after_charge = remaining_distance_km <= full_safe_range_km + 10.0
        if not reachable_now:
            continue

        station_payload = _serialize_station(
            station,
            route_progress_km=route_progress_km,
            remaining_distance_km=remaining_distance_km,
            corridor_distance_km=corridor_distance_km,
        )
        score = corridor_distance_km * 3.0 + abs(route_progress_km - target_progress_km)
        if not can_finish_after_charge:
            score += 120.0
        reachable_candidates.append((score, station_payload))

    chosen_station = min(reachable_candidates, key=lambda item: item[0])[1] if reachable_candidates else None
    payload["charging_stop_station"] = chosen_station
    payload["summary_short"] = "Потрібна зарядка"

    if chosen_station:
        start_point = coordinates[0]
        end_point = coordinates[-1]
        leg_to_station = fetch_road_route(
            float(start_point[0]),
            float(start_point[1]),
            chosen_station["longitude"],
            chosen_station["latitude"],
        )
        leg_to_finish = fetch_road_route(
            chosen_station["longitude"],
            chosen_station["latitude"],
            float(end_point[0]),
            float(end_point[1]),
        )
        merged_geometry, charging_route_distance_km = _merge_route_segments(leg_to_station, leg_to_finish)
        if merged_geometry:
            payload["route_geometry_coordinates"] = merged_geometry
        if charging_route_distance_km:
            payload["route_distance_km"] = charging_route_distance_km

        distance_after_charge_km = float(leg_to_finish.get("distance_km") or chosen_station["remaining_distance_km"]) if leg_to_finish else float(chosen_station["remaining_distance_km"])
        arrival_to_station_percent = round(
            max(
                SAFE_RESERVE_PERCENT,
                min(
                    100.0,
                    ((available_energy_kwh - (chosen_station["route_progress_km"] * consumption_kwh_100km / 100.0)) / battery_capacity_kwh) * 100.0,
                ),
            ),
            1,
        )
        after_stop_percent = round(
            max(
                SAFE_RESERVE_PERCENT,
                min(
                    100.0,
                    100.0 - (distance_after_charge_km * consumption_kwh_100km / 100.0) / battery_capacity_kwh * 100.0,
                ),
            ),
            1,
        )
        payload["arrival_to_station_percent"] = arrival_to_station_percent
        payload["summary"] = (
            f"Потрібна проміжна зарядка. Рекомендована станція: {chosen_station['name']} "
            f"(приблизно через {chosen_station['route_progress_km']:.1f} км маршруту, "
            f"{chosen_station['power_kw']:.0f} кВт). Після повної зарядки очікуваний залишок на фініші: ~{after_stop_percent:.1f}%."
        )
        payload["predicted_arrival_after_charge_percent"] = after_stop_percent
    else:
        payload["summary"] = (
            "Потрібна проміжна зарядка, але на поточному маршруті не знайдено зручної зарядної станції "
            "в межах доступного запасу ходу."
        )

    return payload
