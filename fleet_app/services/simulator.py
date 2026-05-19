from __future__ import annotations

from datetime import datetime
import random
from threading import Lock, Thread
from time import sleep

from flask import current_app
from sqlalchemy.exc import SQLAlchemyError

from ..extensions import db
from ..models import Route, RouteStatus, Vehicle, VehicleStatus, utcnow
from .routing import (
    adapt_route_from_position,
    cumulative_distances,
    has_detailed_route_geometry,
    heading_between_points,
    interpolate_along_route,
    route_coordinates,
    route_deviation_meters,
    sync_route_geometry,
)
from .telemetry import broadcast_live_vehicle_update, create_telemetry
from .vehicle_specs import fuel_liters_from_percent, resolve_vehicle_profile


_state_lock = Lock()
_simulation_started = False
_progress: dict[int, float] = {}
_route_cache: dict[int, dict] = {}
_last_persisted_at: dict[int, datetime] = {}
_live_telemetry_state: dict[int, dict] = {}
_last_cleanup_at: datetime | None = None
_last_reroute_at: dict[int, datetime] = {}
_deviation_started_at: dict[int, datetime] = {}

def _vehicle_profile(vehicle: Vehicle) -> dict:
    return resolve_vehicle_profile(vehicle)


def _planned_average_speed(route: Route) -> float:
    if not route.planned_start_at or not route.planned_end_at or route.planned_distance_km <= 0:
        return 42.0
    duration_hours = max((route.planned_end_at - route.planned_start_at).total_seconds() / 3600, 0.15)
    return route.planned_distance_km / duration_hours


def _latest_vehicle_telemetry(vehicle: Vehicle):
    if not vehicle.telemetry_records:
        return None
    return max(vehicle.telemetry_records, key=lambda item: item.timestamp)


def _route_path(route: Route) -> dict:
    cached = _route_cache.get(route.id)
    if cached:
        if cached.get("detailed", True):
            return cached
        retry_after = current_app.config.get("INCOMPLETE_ROUTE_RETRY_SECONDS", 30)
        cached_at = cached.get("created_at")
        if cached_at and (utcnow() - cached_at).total_seconds() < retry_after:
            return cached

    sync_route_geometry(route)
    coordinates = route_coordinates(route)
    cumulative, total_distance = cumulative_distances(coordinates)
    payload = {
        "coordinates": coordinates,
        "cumulative": cumulative,
        "total_distance": total_distance,
        "detailed": has_detailed_route_geometry(coordinates),
        "created_at": utcnow(),
    }
    _route_cache[route.id] = payload
    return payload


def invalidate_route_cache(route_id: int, *, reset_progress: bool = False) -> None:
    _route_cache.pop(route_id, None)
    _last_persisted_at.pop(route_id, None)
    _deviation_started_at.pop(route_id, None)
    if reset_progress:
        _progress[route_id] = 0.0


def pause_route_auto_reroute(route_id: int) -> None:
    _last_reroute_at[route_id] = utcnow()
    _deviation_started_at.pop(route_id, None)


def ensure_simulation_started(app) -> None:
    global _simulation_started
    with _state_lock:
        if _simulation_started:
            return
        _simulation_started = True
        Thread(target=_simulation_loop, args=(app,), daemon=True).start()


def _simulation_loop(app) -> None:
    while True:
        interval_seconds = app.config.get("SIMULATION_INTERVAL_SECONDS", 1.0)
        with app.app_context():
            try:
                simulate_tick()
            except SQLAlchemyError:
                db.session.rollback()
                try:
                    db.engine.dispose()
                except Exception:
                    pass
            except Exception:
                db.session.rollback()
            finally:
                db.session.remove()
                interval_seconds = current_app.config["SIMULATION_INTERVAL_SECONDS"]
        sleep(interval_seconds)


def simulate_tick() -> None:
    global _last_cleanup_at
    interval = current_app.config["SIMULATION_INTERVAL_SECONDS"]
    persist_interval = current_app.config["SIMULATION_PERSIST_INTERVAL_SECONDS"]
    cleanup_interval = current_app.config["TELEMETRY_CLEANUP_INTERVAL_SECONDS"]
    now = utcnow()
    if _last_cleanup_at is None or (now - _last_cleanup_at).total_seconds() >= cleanup_interval:
        from .telemetry import cleanup_old_telemetry

        cleanup_old_telemetry()
        _last_cleanup_at = now

    routes = (
        Route.query.filter(Route.status.in_([RouteStatus.PLANNED, RouteStatus.IN_PROGRESS]))
        .order_by(Route.planned_start_at.asc())
        .all()
    )

    for route in routes:
        vehicle = Vehicle.query.get(route.vehicle_id)
        if not vehicle:
            continue

        profile = _vehicle_profile(vehicle)
        speed_min, speed_max = profile["speed_range"]
        target_speed = max(min(_planned_average_speed(route), speed_max), speed_min)
        traffic_factor = random.uniform(0.82, 1.12)
        if random.random() < 0.08:
            speed_kmh = round(random.uniform(0, 12), 1)
        elif random.random() < 0.05:
            speed_kmh = round(min(speed_max + random.uniform(5, 12), 105), 1)
        else:
            speed_kmh = round(max(speed_min, min(speed_max, target_speed * traffic_factor)), 1)

        route_path = _route_path(route)
        distance_this_tick_km = speed_kmh * interval / 3600.0
        route_distance_km = max(route_path["total_distance"], route.planned_distance_km, 0.5)
        progress = _progress.get(route.id, 0.0) + distance_this_tick_km / route_distance_km
        timestamp = utcnow()
        should_persist = False

        if route.status == RouteStatus.PLANNED:
            route.status = RouteStatus.IN_PROGRESS

        last_persisted_at = _last_persisted_at.get(route.id)
        if last_persisted_at is None or (timestamp - last_persisted_at).total_seconds() >= persist_interval:
            should_persist = True

        if progress >= 1.0:
            progress = 1.0
            route.status = RouteStatus.COMPLETED
            route.planned_end_at = timestamp
            vehicle.status = VehicleStatus.IDLE
            speed_kmh = 0.0
            should_persist = True
        else:
            vehicle.status = VehicleStatus.ACTIVE

        _progress[route.id] = progress
        last_telemetry = _latest_vehicle_telemetry(vehicle)
        last_state = _live_telemetry_state.get(vehicle.id)

        latitude, longitude = interpolate_along_route(
            route_path["coordinates"],
            route_path["cumulative"],
            progress,
        )
        event_type = "simulation"
        notes = f"Simulated route progress {round(progress * 100, 1)}%"

        last_fuel = (
            last_state["fuel_level_percent"]
            if last_state and last_state.get("fuel_level_percent") is not None
            else (last_telemetry.fuel_level_percent if last_telemetry else 100.0)
        )
        last_battery = (
            last_state["battery_level_percent"]
            if last_state and last_state.get("battery_level_percent") is not None
            else (
                last_telemetry.battery_level_percent
                if last_telemetry and last_telemetry.battery_level_percent is not None
                else 100.0
            )
        )
        last_engine_temp = (
            last_state["engine_temperature_c"]
            if last_state and last_state.get("engine_temperature_c") is not None
            else (last_telemetry.engine_temperature_c if last_telemetry and last_telemetry.engine_temperature_c is not None else 72.0)
        )

        fuel_level_percent = last_fuel
        battery_level_percent = last_battery if vehicle.fuel_type == "electric" else None
        if vehicle.fuel_type == "electric":
            battery_capacity = max(vehicle.battery_capacity_kwh or 55.0, 20.0)
            consumption_kwh = distance_this_tick_km * profile.get("energy_consumption_kwh_100km", 18.5) / 100.0
            battery_drop_percent = consumption_kwh / battery_capacity * 100.0
            battery_level_percent = round(max(12.0, last_battery - battery_drop_percent), 3)
            fuel_level_percent = battery_level_percent
            engine_temperature = None
        else:
            tank_capacity = profile.get("tank_capacity_l", 65.0)
            fuel_consumption = distance_this_tick_km * profile.get("fuel_consumption_l_100km", 10.5) / 100.0
            fuel_drop_percent = fuel_consumption / tank_capacity * 100.0
            fuel_level_percent = round(max(8.0, last_fuel - fuel_drop_percent), 3)
            target_temp = 88.0 if speed_kmh > 0 else 76.0
            engine_temperature = round(
                max(68.0, min(98.0, last_engine_temp + (target_temp - last_engine_temp) * 0.22 + random.uniform(-1.4, 1.4))),
                1,
            )

        previous_latitude = last_state.get("latitude") if last_state else None
        previous_longitude = last_state.get("longitude") if last_state else None
        previous_heading = last_state.get("heading_degrees") if last_state else None

        heading_degrees = round(random.uniform(0, 359), 1)
        if previous_latitude is not None and previous_longitude is not None:
            moved_enough = (
                abs(latitude - previous_latitude) > 0.00001
                or abs(longitude - previous_longitude) > 0.00001
            )
            if moved_enough:
                heading_degrees = round(
                    heading_between_points((previous_longitude, previous_latitude), (longitude, latitude)),
                    1,
                )
            elif previous_heading is not None:
                heading_degrees = previous_heading
        elif len(route_path["coordinates"]) >= 2:
            sample_progress = min(progress + 0.003, 1.0)
            next_latitude, next_longitude = interpolate_along_route(
                route_path["coordinates"],
                route_path["cumulative"],
                sample_progress,
            )
            heading_degrees = round(
                heading_between_points((longitude, latitude), (next_longitude, next_latitude)),
                1,
            )

        payload = {
            "vehicle_id": vehicle.id,
            "route_id": route.id,
            "latitude": round(latitude, 6),
            "longitude": round(longitude, 6),
            "speed_kmh": speed_kmh,
            "fuel_level_percent": fuel_level_percent,
            "engine_temperature_c": engine_temperature,
            "battery_level_percent": battery_level_percent,
            "heading_degrees": heading_degrees,
            "event_type": event_type,
            "notes": notes,
            "vehicle_status": vehicle.status,
            "timestamp": timestamp,
            "skip_auto_reroute": True,
        }
        deviation = route_deviation_meters(route, payload["latitude"], payload["longitude"])
        reroute_threshold = current_app.config.get("ROUTE_DEVIATION_THRESHOLD_METERS", 120.0)
        deviation_delay = current_app.config.get("AUTO_REROUTE_DEVIATION_DELAY_SECONDS", 3.0)
        reroute_cooldown = current_app.config.get("AUTO_REROUTE_COOLDOWN_SECONDS", 45.0)
        reroute_allowed = current_app.config.get("AUTO_REROUTE_ENABLED", True)
        last_reroute_at = _last_reroute_at.get(route.id)
        over_threshold = deviation is not None and deviation > reroute_threshold
        if over_threshold:
            _deviation_started_at.setdefault(route.id, timestamp)
        else:
            _deviation_started_at.pop(route.id, None)
        deviation_started_at = _deviation_started_at.get(route.id)
        can_reroute = (
            reroute_allowed
            and route.status in {RouteStatus.PLANNED, RouteStatus.IN_PROGRESS}
            and over_threshold
            and deviation_started_at is not None
            and (timestamp - deviation_started_at).total_seconds() >= deviation_delay
            and (
                last_reroute_at is None
                or (timestamp - last_reroute_at).total_seconds() >= reroute_cooldown
            )
        )

        if can_reroute:
            adapt_route_from_position(route, payload["latitude"], payload["longitude"])
            invalidate_route_cache(route.id, reset_progress=True)
            _last_reroute_at[route.id] = timestamp
            _deviation_started_at.pop(route.id, None)
            payload["event_type"] = "auto_reroute"
            payload["notes"] = f"Auto reroute applied after deviation of {round(deviation)} m"

        payload["fuel_level_liters"] = fuel_liters_from_percent(vehicle, fuel_level_percent)
        _live_telemetry_state[vehicle.id] = payload

        vehicle.update_position(payload["latitude"], payload["longitude"])
        vehicle.odometer_km += distance_this_tick_km

        if should_persist:
            create_telemetry(payload, update_vehicle=False, broadcast=False)
            _last_persisted_at[route.id] = timestamp
        else:
            db.session.commit()

        broadcast_live_vehicle_update(
            vehicle,
            {
                **payload,
                "vehicle_status": vehicle.status.value,
            },
        )

        if route.status == RouteStatus.COMPLETED:
            _progress.pop(route.id, None)
            _route_cache.pop(route.id, None)
            _last_persisted_at.pop(route.id, None)
            _last_reroute_at.pop(route.id, None)
            _deviation_started_at.pop(route.id, None)
