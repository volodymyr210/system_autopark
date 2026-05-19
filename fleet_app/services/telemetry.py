from __future__ import annotations

from datetime import datetime, timedelta
from statistics import mean

from flask import current_app

from ..extensions import db, socketio
from ..models import (
    Driver,
    MaintenanceRecord,
    MaintenanceStatus,
    Route,
    RouteStatus,
    Telemetry,
    Vehicle,
    VehicleStatus,
    utcnow,
)

_live_vehicle_cache: dict[int, dict] = {}
_route_deviation_started_at: dict[int, datetime] = {}


def _serialize_telemetry_payload(payload: dict | None) -> dict | None:
    if payload is None:
        return None

    data = dict(payload)
    timestamp = data.get("timestamp")
    if isinstance(timestamp, datetime):
        data["timestamp"] = timestamp.isoformat()

    status = data.get("vehicle_status")
    if isinstance(status, VehicleStatus):
        data["vehicle_status"] = status.value
    return data


def _vehicle_snapshot(vehicle: Vehicle, latest_telemetry: dict | None = None) -> dict:
    return {
        "id": vehicle.id,
        "registration_number": vehicle.registration_number,
        "model": vehicle.model,
        "category": vehicle.category,
        "fuel_type": vehicle.fuel_type,
        "battery_capacity_kwh": vehicle.battery_capacity_kwh,
        "odometer_km": vehicle.odometer_km,
        "status": vehicle.status.value,
        "current_latitude": vehicle.current_latitude,
        "current_longitude": vehicle.current_longitude,
        "created_at": vehicle.created_at.isoformat(),
        "latest_telemetry": _serialize_telemetry_payload(latest_telemetry),
    }


def _remember_vehicle_snapshot(vehicle: Vehicle, latest_telemetry: dict | None = None) -> dict:
    snapshot = _vehicle_snapshot(vehicle, latest_telemetry)
    _live_vehicle_cache[vehicle.id] = snapshot
    return snapshot


def create_telemetry(payload: dict, *, update_vehicle: bool = True, broadcast: bool = True) -> Telemetry:
    telemetry = Telemetry(
        vehicle_id=payload["vehicle_id"],
        route_id=payload.get("route_id"),
        latitude=payload["latitude"],
        longitude=payload["longitude"],
        speed_kmh=payload.get("speed_kmh", 0.0),
        fuel_level_percent=payload.get("fuel_level_percent", 100.0),
        engine_temperature_c=payload.get("engine_temperature_c"),
        battery_level_percent=payload.get("battery_level_percent"),
        heading_degrees=payload.get("heading_degrees"),
        event_type=payload.get("event_type", "telemetry"),
        notes=payload.get("notes"),
        timestamp=payload.get("timestamp", utcnow()),
    )
    telemetry.update_geometry()

    vehicle = db.session.get(Vehicle, telemetry.vehicle_id)
    if vehicle and update_vehicle:
        vehicle.update_position(telemetry.latitude, telemetry.longitude)
        status = payload.get("vehicle_status")
        if status is not None:
            vehicle.status = VehicleStatus(status) if isinstance(status, str) else status
        if telemetry.speed_kmh > 0:
            vehicle.odometer_km += telemetry.speed_kmh / 3600.0 * current_app.config["SIMULATION_INTERVAL_SECONDS"]

    route = db.session.get(Route, telemetry.route_id) if telemetry.route_id else None
    if (
        route
        and current_app.config.get("AUTO_REROUTE_ENABLED", True)
        and route.status in {RouteStatus.PLANNED, RouteStatus.IN_PROGRESS}
        and not payload.get("skip_auto_reroute")
    ):
        from .routing import adapt_route_from_position, route_deviation_meters
        from .simulator import invalidate_route_cache

        deviation = route_deviation_meters(route, telemetry.latitude, telemetry.longitude)
        threshold = current_app.config.get("ROUTE_DEVIATION_THRESHOLD_METERS", 120.0)
        deviation_delay = current_app.config.get("AUTO_REROUTE_DEVIATION_DELAY_SECONDS", 3.0)
        over_threshold = deviation is not None and deviation > threshold
        if over_threshold:
            _route_deviation_started_at.setdefault(route.id, telemetry.timestamp)
        else:
            _route_deviation_started_at.pop(route.id, None)

        deviation_started_at = _route_deviation_started_at.get(route.id)
        if (
            over_threshold
            and deviation_started_at is not None
            and (telemetry.timestamp - deviation_started_at).total_seconds() >= deviation_delay
        ):
            adapt_route_from_position(route, telemetry.latitude, telemetry.longitude)
            invalidate_route_cache(route.id, reset_progress=True)
            _route_deviation_started_at.pop(route.id, None)
            if telemetry.event_type in {"telemetry", "simulation"}:
                telemetry.event_type = "auto_reroute"
            if not telemetry.notes:
                telemetry.notes = f"Auto reroute applied after deviation of {round(deviation)} m"

    db.session.add(telemetry)
    db.session.commit()
    if broadcast:
        broadcast_vehicle_update(telemetry)
    return telemetry


def _vehicle_room(vehicle_id: int) -> str:
    return f"fleet:vehicle:{vehicle_id}"


def _staff_room() -> str:
    return "fleet:staff"


def broadcast_vehicle_update(telemetry: Telemetry) -> None:
    vehicle = db.session.get(Vehicle, telemetry.vehicle_id)
    telemetry_payload = telemetry.to_dict()
    vehicle_payload = _remember_vehicle_snapshot(vehicle, telemetry_payload) if vehicle else None
    payload = {
        "vehicle": vehicle_payload,
        "telemetry": telemetry_payload,
    }
    socketio.emit("telemetry_update", payload, namespace="/fleet", to=_staff_room())
    socketio.emit("telemetry_update", payload, namespace="/fleet", to=_vehicle_room(telemetry.vehicle_id))


def broadcast_live_vehicle_update(vehicle: Vehicle, telemetry_payload: dict) -> None:
    serialized_payload = _serialize_telemetry_payload(telemetry_payload)
    vehicle_payload = _remember_vehicle_snapshot(vehicle, serialized_payload)
    payload = {
        "vehicle": vehicle_payload,
        "telemetry": serialized_payload,
    }
    socketio.emit("telemetry_update", payload, namespace="/fleet", to=_staff_room())
    socketio.emit("telemetry_update", payload, namespace="/fleet", to=_vehicle_room(vehicle.id))


def recent_vehicle_snapshot(vehicle_ids: list[int] | set[int] | tuple[int, ...] | None = None) -> list[dict]:
    snapshots: list[dict] = []
    query = Vehicle.query.order_by(Vehicle.registration_number)
    if vehicle_ids is not None:
        query = query.filter(Vehicle.id.in_(list(vehicle_ids)))
    for vehicle in query.all():
        snapshots.append(_live_vehicle_cache.get(vehicle.id) or vehicle.to_dict())
    return snapshots


def cleanup_old_telemetry(retention_minutes: int | None = None) -> int:
    retention = retention_minutes or current_app.config["TELEMETRY_RETENTION_MINUTES"]
    cutoff = utcnow() - timedelta(minutes=retention)
    deleted = (
        Telemetry.query.filter(Telemetry.timestamp < cutoff)
        .delete(synchronize_session=False)
    )
    if deleted:
        db.session.commit()
    return deleted


def telemetry_history(vehicle_id: int, limit: int = 100) -> list[dict]:
    query = (
        Telemetry.query.filter_by(vehicle_id=vehicle_id)
        .order_by(Telemetry.timestamp.desc())
        .limit(limit)
        .all()
    )
    return [entry.to_dict() for entry in reversed(query)]


def driver_alerts(limit: int = 20) -> list[dict]:
    alerts: list[dict] = []
    records = (
        Telemetry.query.filter(Telemetry.speed_kmh > 90)
        .order_by(Telemetry.timestamp.desc())
        .limit(limit)
        .all()
    )
    for record in records:
        route = db.session.get(Route, record.route_id) if record.route_id else None
        driver = db.session.get(Driver, route.driver_id) if route and route.driver_id else None
        alerts.append(
            {
                "telemetry_id": record.id,
                "vehicle_id": record.vehicle_id,
                "driver": driver.full_name if driver else "Unknown",
                "speed_kmh": record.speed_kmh,
                "timestamp": record.timestamp.isoformat(),
                "event_type": "speeding",
            }
        )
    return alerts


def maintenance_reminders() -> list[dict]:
    reminders = (
        MaintenanceRecord.query.filter(MaintenanceRecord.status != MaintenanceStatus.COMPLETED)
        .order_by(MaintenanceRecord.due_date.asc())
        .all()
    )
    now = utcnow()
    items = []
    for item in reminders:
        vehicle = db.session.get(Vehicle, item.vehicle_id)
        due_date = item.due_date
        comparable_now = now if due_date.tzinfo is not None else now.replace(tzinfo=None)
        items.append(
            {
                **item.to_dict(),
                "vehicle_registration": vehicle.registration_number if vehicle else None,
                "is_overdue": due_date < comparable_now,
            }
        )
    return items


def fleet_overview() -> dict:
    vehicles = Vehicle.query.all()
    telemetry = Telemetry.query.order_by(Telemetry.timestamp.desc()).limit(200).all()
    routes = Route.query.all()
    avg_speed = round(mean([item.speed_kmh for item in telemetry]), 2) if telemetry else 0.0

    return {
        "vehicle_count": len(vehicles),
        "active_vehicle_count": sum(1 for vehicle in vehicles if vehicle.status.value == "active"),
        "active_route_count": sum(1 for route in routes if route.status == RouteStatus.IN_PROGRESS),
        "average_speed_kmh": avg_speed,
        "driver_alerts": driver_alerts(limit=10),
        "maintenance_reminders": maintenance_reminders()[:10],
    }
