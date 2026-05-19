from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from itertools import pairwise
from statistics import mean

from ..models import Driver, MaintenanceRecord, MaintenanceStatus, Route, Telemetry, Vehicle, utcnow
from .ev_planning import build_ev_route_plan

VEHICLE_PROFILES = {
    "ford transit": {
        "tank_capacity_l": 70.0,
        "fuel_consumption_l_100km": 10.8,
    },
    "mercedes sprinter": {
        "tank_capacity_l": 75.0,
        "fuel_consumption_l_100km": 11.9,
    },
    "nissan leaf": {
        "energy_consumption_kwh_100km": 17.8,
    },
}
DEFAULT_TANK_CAPACITY_L = 65.0
DEFAULT_FUEL_CONSUMPTION_L_PER_100KM = 10.5
DEFAULT_ELECTRIC_CONSUMPTION_KWH_PER_100KM = 18.5


def _vehicle_profile(vehicle: Vehicle) -> dict:
    model = (vehicle.model or "").lower()
    for key, profile in VEHICLE_PROFILES.items():
        if key in model:
            return profile
    if vehicle.fuel_type == "electric":
        return {"energy_consumption_kwh_100km": DEFAULT_ELECTRIC_CONSUMPTION_KWH_PER_100KM}
    return {
        "tank_capacity_l": DEFAULT_TANK_CAPACITY_L,
        "fuel_consumption_l_100km": DEFAULT_FUEL_CONSUMPTION_L_PER_100KM,
    }


def resolve_period(period: str | None) -> tuple[str, datetime, datetime]:
    end_at = utcnow()
    period = (period or "week").lower()
    days = {"day": 1, "week": 7, "month": 30}.get(period, 7)
    normalized = period if period in {"day", "week", "month"} else "week"
    return normalized, end_at - timedelta(days=days), end_at


def _matches_period(value: datetime | None, start_at: datetime, end_at: datetime) -> bool:
    if value is None:
        return False
    if value.tzinfo is None:
        return start_at.replace(tzinfo=None) <= value <= end_at.replace(tzinfo=None)
    return start_at <= value <= end_at


def _route_duration_hours(route: Route, telemetry_records: list[Telemetry]) -> float:
    start_at = route.planned_start_at
    end_at = route.planned_end_at

    if telemetry_records:
        ordered = sorted(telemetry_records, key=lambda item: item.timestamp)
        start_at = start_at or ordered[0].timestamp
        end_at = end_at or ordered[-1].timestamp

    if not start_at or not end_at:
        return 0.0

    duration = (end_at - start_at).total_seconds() / 3600
    return round(max(duration, 0.0), 2)


def _route_average_speed(route: Route, telemetry_records: list[Telemetry], duration_hours: float) -> float:
    speeds = [record.speed_kmh for record in telemetry_records if record.speed_kmh is not None]
    if speeds:
        return round(mean(speeds), 2)
    if duration_hours > 0:
        return round(route.planned_distance_km / duration_hours, 2)
    return 0.0


def _positive_drop(records: list[Telemetry], attribute: str) -> float:
    ordered = sorted(records, key=lambda item: item.timestamp)
    total = 0.0
    for previous, current in pairwise(ordered):
        previous_value = getattr(previous, attribute, None)
        current_value = getattr(current, attribute, None)
        if previous_value is None or current_value is None:
            continue
        total += max(previous_value - current_value, 0.0)
    return total


def _estimate_energy_usage(vehicle: Vehicle, telemetry_records: list[Telemetry], distance_km: float) -> tuple[float, str]:
    profile = _vehicle_profile(vehicle)
    if vehicle.fuel_type == "electric":
        drop_percent = _positive_drop(telemetry_records, "battery_level_percent")
        if drop_percent > 0 and vehicle.battery_capacity_kwh:
            return round(vehicle.battery_capacity_kwh * drop_percent / 100.0, 2), "kWh"
        return round(distance_km * profile.get("energy_consumption_kwh_100km", DEFAULT_ELECTRIC_CONSUMPTION_KWH_PER_100KM) / 100.0, 2), "kWh"

    drop_percent = _positive_drop(telemetry_records, "fuel_level_percent")
    if drop_percent > 0:
        return round(profile.get("tank_capacity_l", DEFAULT_TANK_CAPACITY_L) * drop_percent / 100.0, 2), "L"
    return round(distance_km * profile.get("fuel_consumption_l_100km", DEFAULT_FUEL_CONSUMPTION_L_PER_100KM) / 100.0, 2), "L"


def _count_harsh_braking(records: list[Telemetry]) -> int:
    total = 0
    ordered = sorted(records, key=lambda item: item.timestamp)
    for previous, current in pairwise(ordered):
        delta_seconds = (current.timestamp - previous.timestamp).total_seconds()
        if 0 < delta_seconds <= 8 and previous.speed_kmh - current.speed_kmh >= 18:
            total += 1
    return total


def _driver_rating_score(
    trip_count: int,
    total_distance_km: float,
    speeding_violations: int,
    harsh_braking: int,
) -> float:
    if trip_count <= 0 and total_distance_km <= 0:
        return 0.0

    activity_score = min(trip_count * 5.0, 30.0)
    distance_score = min(total_distance_km / 12.0, 20.0)
    safety_score = max(50.0 - speeding_violations * 12.0 - harsh_braking * 7.0, 0.0)
    return round(min(activity_score + distance_score + safety_score, 100.0), 1)


def _maintenance_cost(service_type: str | None) -> float:
    service_name = (service_type or "").lower()
    if "engine" in service_name or "diagnostic" in service_name:
        return 4200.0
    if "brake" in service_name:
        return 5600.0
    if "battery" in service_name:
        return 6800.0
    return 3200.0


def _maintenance_report_status(record: MaintenanceRecord | None) -> str:
    if not record:
        return "заплановано"
    if record.status == MaintenanceStatus.COMPLETED or record.completed_at:
        return "пройдено"
    if record.status == MaintenanceStatus.OVERDUE:
        return "не пройдено"
    return "заплановано"


def analytics_snapshot(period: str | None = None) -> dict:
    period_key, start_at, end_at = resolve_period(period)

    vehicles = Vehicle.query.order_by(Vehicle.registration_number.asc()).all()
    drivers = Driver.query.order_by(Driver.full_name.asc()).all()
    routes = Route.query.order_by(Route.planned_start_at.desc()).all()
    telemetry = Telemetry.query.order_by(Telemetry.timestamp.desc()).all()
    maintenance_records = MaintenanceRecord.query.order_by(MaintenanceRecord.due_date.desc()).all()

    filtered_routes = [
        route for route in routes if _matches_period(route.planned_start_at or route.created_at, start_at, end_at)
    ]
    filtered_telemetry = [
        record for record in telemetry if _matches_period(record.timestamp, start_at, end_at)
    ]

    telemetry_by_vehicle: dict[int, list[Telemetry]] = defaultdict(list)
    telemetry_by_route: dict[int, list[Telemetry]] = defaultdict(list)
    for record in filtered_telemetry:
        telemetry_by_vehicle[record.vehicle_id].append(record)
        if record.route_id:
            telemetry_by_route[record.route_id].append(record)

    routes_by_vehicle: dict[int, list[Route]] = defaultdict(list)
    routes_by_driver: dict[int, list[Route]] = defaultdict(list)
    for route in filtered_routes:
        routes_by_vehicle[route.vehicle_id].append(route)
        if route.driver_id:
            routes_by_driver[route.driver_id].append(route)

    vehicle_reports = []
    trip_reports = []
    driver_reports = []
    fuel_reports = []
    maintenance_reports = []
    gps_reports = []

    for route in filtered_routes:
        route_telemetry = telemetry_by_route.get(route.id, [])
        duration_hours = _route_duration_hours(route, route_telemetry)
        average_speed = _route_average_speed(route, route_telemetry, duration_hours)
        trip_reports.append(
            {
                "route_id": route.id,
                "vehicle": route.vehicle.registration_number if route.vehicle else f"#{route.vehicle_id}",
                "driver": route.driver.full_name if route.driver else "Не призначено",
                "origin": route.origin_name,
                "destination": route.destination_name,
                "started_at": route.planned_start_at.isoformat() if route.planned_start_at else None,
                "finished_at": route.planned_end_at.isoformat() if route.planned_end_at else None,
                "duration_hours": duration_hours,
                "distance_km": round(route.planned_distance_km, 2),
                "average_speed_kmh": average_speed,
                "status": route.status.value,
            }
        )

    for vehicle in vehicles:
        vehicle_routes = routes_by_vehicle.get(vehicle.id, [])
        vehicle_telemetry = telemetry_by_vehicle.get(vehicle.id, [])
        total_drive_hours = round(
            sum(_route_duration_hours(route, telemetry_by_route.get(route.id, [])) for route in vehicle_routes),
            2,
        )
        period_distance = round(sum(route.planned_distance_km for route in vehicle_routes), 2)
        avg_speed = round(mean([record.speed_kmh for record in vehicle_telemetry]), 2) if vehicle_telemetry else 0.0
        max_speed = round(max([record.speed_kmh for record in vehicle_telemetry], default=0.0), 2)
        energy_used, energy_unit = _estimate_energy_usage(vehicle, vehicle_telemetry, period_distance)

        vehicle_reports.append(
            {
                "vehicle_id": vehicle.id,
                "brand_model": vehicle.model,
                "registration_number": vehicle.registration_number,
                "total_odometer_km": round(vehicle.odometer_km, 2),
                "trip_count": len(vehicle_routes),
                "total_drive_hours": total_drive_hours,
                "period_distance_km": period_distance,
                "average_speed_kmh": avg_speed,
                "max_speed_kmh": max_speed,
                "fuel_usage_value": energy_used,
                "fuel_usage_unit": energy_unit,
                "fuel_usage_display": f"{energy_used} {energy_unit}",
                "status": vehicle.status.value,
            }
        )

        fuel_per_100 = round((energy_used / period_distance) * 100, 2) if period_distance > 0 else 0.0
        fuel_reports.append(
            {
                "vehicle": vehicle.registration_number,
                "period_distance_km": period_distance,
                "fuel_used_value": energy_used,
                "fuel_used_unit": energy_unit,
                "fuel_used_display": f"{energy_used} {energy_unit}",
                "period_fuel_display": f"{energy_used} {energy_unit}",
                "avg_per_100km": fuel_per_100,
                "estimated_range_km": (
                    round((build_ev_route_plan(vehicle, planned_distance_km=0, geometry=[] ) or {}).get("safe_range_km", 0.0), 1)
                    if vehicle.fuel_type == "electric"
                    else None
                ),
            }
        )

        for record in sorted(vehicle_telemetry, key=lambda item: item.timestamp, reverse=True)[:120]:
            gps_reports.append(
                {
                    "vehicle": vehicle.registration_number,
                    "timestamp": record.timestamp.isoformat(),
                    "latitude": round(record.latitude, 6),
                    "longitude": round(record.longitude, 6),
                    "speed_kmh": round(record.speed_kmh, 2),
                }
            )

    for driver in drivers:
        driver_routes = routes_by_driver.get(driver.id, [])
        driver_route_ids = {route.id for route in driver_routes}
        driver_telemetry = [
            record for route_id in driver_route_ids for record in telemetry_by_route.get(route_id, [])
        ]
        total_distance = round(sum(route.planned_distance_km for route in driver_routes), 2)
        avg_speed = round(mean([record.speed_kmh for record in driver_telemetry]), 2) if driver_telemetry else 0.0
        speeding_violations = sum(1 for record in driver_telemetry if record.speed_kmh > 90)
        harsh_braking = _count_harsh_braking(driver_telemetry)
        rating_score = _driver_rating_score(
            len(driver_routes),
            total_distance,
            speeding_violations,
            harsh_braking,
        )

        driver_reports.append(
            {
                "full_name": driver.full_name,
                "trip_count": len(driver_routes),
                "total_distance_km": total_distance,
                "average_speed_kmh": avg_speed,
                "speeding_violations": speeding_violations,
                "harsh_braking_count": harsh_braking,
                "rating_score": rating_score,
            }
        )

    for vehicle in vehicles:
        vehicle_records = [record for record in maintenance_records if record.vehicle_id == vehicle.id]
        last_record = max(
            vehicle_records,
            key=lambda item: item.completed_at or item.due_date,
            default=None,
        )
        pending_records = [record for record in vehicle_records if record.status != MaintenanceStatus.COMPLETED]
        next_record = min(pending_records, key=lambda item: item.due_date, default=None)
        next_due = next_record.due_date if next_record else None
        status_value = _maintenance_report_status(next_record or last_record)

        maintenance_reports.append(
            {
                "vehicle": vehicle.registration_number,
                "last_service_at": (last_record.completed_at or last_record.due_date).isoformat() if last_record else None,
                "next_service_at": next_due.isoformat() if next_due else None,
                "service_type": next_record.service_type if next_record else (last_record.service_type if last_record else "—"),
                "cost_estimate": _maintenance_cost(next_record.service_type if next_record else last_record.service_type if last_record else ""),
                "status": status_value,
            }
        )

    vehicle_reports.sort(key=lambda item: item["registration_number"])
    trip_reports.sort(key=lambda item: item["started_at"] or "", reverse=True)
    driver_reports.sort(key=lambda item: item["rating_score"], reverse=True)
    fuel_reports.sort(key=lambda item: item["vehicle"])
    maintenance_reports.sort(key=lambda item: item["next_service_at"] or "")
    gps_reports.sort(key=lambda item: item["timestamp"], reverse=True)

    summary_distance = round(sum(item["distance_km"] for item in trip_reports), 2)
    summary_violations = sum(item["speeding_violations"] for item in driver_reports)

    return {
        "meta": {
            "period": period_key,
            "start_at": start_at.isoformat(),
            "end_at": end_at.isoformat(),
            "generated_at": utcnow().isoformat(),
        },
        "summary": {
            "vehicle_count": len(vehicles),
            "trip_count": len(trip_reports),
            "distance_km": summary_distance,
            "speeding_violations": summary_violations,
            "maintenance_due_count": sum(1 for item in maintenance_reports if item["status"] == "не пройдено"),
        },
        "charts": {
            "mileage_by_vehicle": [
                {"label": item["registration_number"], "value": item["period_distance_km"]}
                for item in sorted(vehicle_reports, key=lambda item: item["period_distance_km"], reverse=True)[:8]
            ],
            "max_speed_by_vehicle": [
                {"label": item["registration_number"], "value": item["max_speed_kmh"]}
                for item in sorted(vehicle_reports, key=lambda item: item["max_speed_kmh"], reverse=True)[:8]
            ],
            "driver_ranking": [
                {"label": item["full_name"], "value": item["rating_score"]}
                for item in driver_reports[:8]
            ],
        },
        "vehicles": vehicle_reports,
        "trips": trip_reports,
        "drivers": driver_reports,
        "fuel": fuel_reports,
        "maintenance": maintenance_reports,
        "gps": gps_reports[:200],
    }
