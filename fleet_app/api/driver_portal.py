from __future__ import annotations

from statistics import mean

from flask import current_app, jsonify
from flask_jwt_extended import jwt_required
from geoalchemy2.elements import WKTElement

from ..extensions import db
from ..models import ChargingStation, Driver, MaintenanceRecord, Route, RouteStatus, Telemetry, VehicleStatus, utcnow
from ..security import audit_event, validate_string
from ..services.ev_planning import build_ev_charging_reroute_proposal
from ..services.incidents import driver_incidents
from ..services.road_alerts import official_road_alerts, relevant_alerts_for_route
from ..services.route_assessment import build_route_assessment_for_route
from ..services.routing import adapt_route_from_position, build_linestring_wkt, route_coordinates, route_deviation_meters, sync_route_geometry
from ..services.simulator import invalidate_route_cache, pause_route_auto_reroute
from ..utils import current_user, read_json, role_required
from . import api_bp


DRIVER_STATUS_OPTIONS = ["available", "on_trip", "on_break", "delay"]


def _resolve_driver() -> Driver | None:
    user = current_user()
    if not user:
        return None
    if user.driver_id:
        return db.session.get(Driver, user.driver_id)
    return None


def _serialize_route(
    route: Route,
    vehicle=None,
    alert_catalog: list[dict] | None = None,
    *,
    include_charging_proposal: bool = False,
) -> dict:
    geometry = route_coordinates(route)
    if route.geometry is None or len(geometry) <= 2:
        sync_route_geometry(route)
        db.session.commit()
        geometry = route_coordinates(route)
    road_alerts = relevant_alerts_for_route(route, alerts=alert_catalog, limit=4)
    payload = route.to_dict()
    payload["geometry"] = geometry
    payload["can_start"] = route.status == RouteStatus.PLANNED
    payload["can_complete"] = route.status in {RouteStatus.PLANNED, RouteStatus.IN_PROGRESS}
    payload["duration_minutes"] = None
    if route.planned_start_at and route.planned_end_at:
        payload["duration_minutes"] = max(
            0,
            round((route.planned_end_at - route.planned_start_at).total_seconds() / 60),
        )
    payload["road_alerts"] = road_alerts
    payload["route_assessment"] = build_route_assessment_for_route(
        route,
        geometry=geometry,
        road_alerts=road_alerts,
    )
    payload["ev_charging_reroute_proposal"] = None
    if include_charging_proposal and route.status in {RouteStatus.PLANNED, RouteStatus.IN_PROGRESS}:
        payload["ev_charging_reroute_proposal"] = build_ev_charging_reroute_proposal(
            route,
            vehicle,
            critical_threshold_percent=current_app.config.get("EV_CRITICAL_CHARGE_PERCENT", 20),
        )
    payload["deviation_meters"] = None
    payload["off_route_threshold_meters"] = current_app.config.get("ROUTE_DEVIATION_THRESHOLD_METERS", 120)
    payload["is_off_route"] = False
    payload["reroute_available"] = False
    if vehicle and vehicle.current_latitude is not None and vehicle.current_longitude is not None:
        deviation = route_deviation_meters(route, vehicle.current_latitude, vehicle.current_longitude)
        payload["deviation_meters"] = deviation
        payload["is_off_route"] = bool(
            deviation is not None and deviation > payload["off_route_threshold_meters"]
        )
        payload["reroute_available"] = route.status in {RouteStatus.PLANNED, RouteStatus.IN_PROGRESS}
    assessment = payload["route_assessment"]
    payload["auto_reroute_recommended"] = bool(assessment.get("auto_reroute_recommended"))
    payload["auto_reroute_reason"] = assessment.get("auto_reroute_reason")
    payload["auto_reroute_message"] = assessment.get("auto_reroute_message")
    return payload


def _driver_routes(driver: Driver) -> list[Route]:
    query = Route.query
    if driver.assigned_vehicle_id:
        items = query.filter(
            (Route.driver_id == driver.id) | (Route.vehicle_id == driver.assigned_vehicle_id)
        ).all()
    else:
        items = query.filter_by(driver_id=driver.id).all()

    deduplicated: dict[int, Route] = {item.id: item for item in items}
    status_order = {
        RouteStatus.IN_PROGRESS: 0,
        RouteStatus.PLANNED: 1,
        RouteStatus.COMPLETED: 2,
    }
    return sorted(
        deduplicated.values(),
        key=lambda route: (
            status_order.get(route.status, 9),
            -(route.planned_start_at.timestamp() if route.planned_start_at else 0),
        ),
    )


def _driver_alert_count(driver_id: int) -> int:
    return (
        Telemetry.query.join(Route, Route.id == Telemetry.route_id)
        .filter(Route.driver_id == driver_id, Telemetry.speed_kmh > 90)
        .count()
    )


@api_bp.get("/driver/dashboard")
@jwt_required()
@role_required("driver")
def driver_dashboard_payload():
    driver = _resolve_driver()
    if not driver:
        return jsonify({"error": "Driver profile is not linked to this account"}), 404

    alert_catalog = official_road_alerts(
        limit=20,
        cache_seconds=current_app.config.get("ROAD_ALERTS_CACHE_SECONDS", 900),
    )
    routes = _driver_routes(driver)
    active_route = next((item for item in routes if item.status == RouteStatus.IN_PROGRESS), None)
    upcoming_route = next((item for item in routes if item.status == RouteStatus.PLANNED), None)
    current_route = active_route or upcoming_route
    vehicle = (
        current_route.vehicle
        if current_route and current_route.vehicle
        else driver.assigned_vehicle or (routes[0].vehicle if routes and routes[0].vehicle else None)
    )
    telemetry = []
    if vehicle:
        telemetry = (
            Telemetry.query.filter_by(vehicle_id=vehicle.id)
            .order_by(Telemetry.timestamp.desc())
            .limit(15)
            .all()
        )
    maintenance = []
    if vehicle:
        maintenance = (
            MaintenanceRecord.query.filter_by(vehicle_id=vehicle.id)
            .order_by(MaintenanceRecord.due_date.asc())
            .limit(5)
            .all()
        )

    summary = {
        "route_count": len(routes),
        "active_route_count": sum(1 for item in routes if item.status == RouteStatus.IN_PROGRESS),
        "completed_route_count": sum(1 for item in routes if item.status == RouteStatus.COMPLETED),
        "planned_distance_km": round(sum(item.planned_distance_km or 0 for item in routes), 1),
        "average_speed_kmh": round(mean([item.speed_kmh for item in telemetry]), 1) if telemetry else 0.0,
        "speeding_violations": _driver_alert_count(driver.id),
        "active_incident_count": sum(1 for item in driver_incidents(driver.id, limit=20) if item.status != "resolved"),
    }
    incident_items = driver_incidents(driver.id, limit=8)

    return jsonify(
        {
            "driver": driver.to_dict(),
            "vehicle": vehicle.to_dict() if vehicle else None,
            "current_route": _serialize_route(
                current_route,
                vehicle=vehicle,
                alert_catalog=alert_catalog,
                include_charging_proposal=True,
            ) if current_route else None,
            "routes": [
                _serialize_route(
                    item,
                    vehicle=current_route.vehicle if current_route and item.id == current_route.id and current_route.vehicle else item.vehicle,
                    alert_catalog=alert_catalog,
                )
                for item in routes[:10]
            ],
            "telemetry": [item.to_dict() for item in telemetry],
            "maintenance": [item.to_dict() for item in maintenance],
            "charging_stations": [station.to_dict() for station in ChargingStation.query.order_by(ChargingStation.name.asc()).all()],
            "road_alerts": relevant_alerts_for_route(current_route, alerts=alert_catalog, limit=6) if current_route else alert_catalog[:6],
            "incidents": [item.to_dict() for item in incident_items],
            "summary": summary,
            "status_options": DRIVER_STATUS_OPTIONS,
        }
    )


@api_bp.post("/driver/routes/<int:route_id>/start")
@jwt_required()
@role_required("driver")
def start_driver_route(route_id: int):
    driver = _resolve_driver()
    if not driver:
        return jsonify({"error": "Driver profile is not linked to this account"}), 404

    route = db.session.get(Route, route_id)
    if not route or route.driver_id != driver.id:
        return jsonify({"error": "Route not found"}), 404
    if route.status == RouteStatus.COMPLETED:
        return jsonify({"error": "Completed route cannot be started again"}), 400

    route.status = RouteStatus.IN_PROGRESS
    if route.vehicle:
        route.vehicle.status = VehicleStatus.ACTIVE
    driver.status = "on_trip"
    db.session.commit()
    audit_event("driver.route.start", target="routes", target_id=route.id, extra={"driver_id": driver.id})
    return jsonify({"message": "Route started", "route": _serialize_route(route, vehicle=route.vehicle, include_charging_proposal=True)})


@api_bp.post("/driver/routes/<int:route_id>/complete")
@jwt_required()
@role_required("driver")
def complete_driver_route(route_id: int):
    driver = _resolve_driver()
    if not driver:
        return jsonify({"error": "Driver profile is not linked to this account"}), 404

    route = db.session.get(Route, route_id)
    if not route or route.driver_id != driver.id:
        return jsonify({"error": "Route not found"}), 404

    route.status = RouteStatus.COMPLETED
    route.planned_end_at = utcnow()
    if route.vehicle:
        route.vehicle.status = VehicleStatus.IDLE
    driver.status = "available"
    db.session.commit()
    audit_event("driver.route.complete", target="routes", target_id=route.id, extra={"driver_id": driver.id})
    return jsonify({"message": "Route completed", "route": _serialize_route(route, vehicle=route.vehicle)})


@api_bp.post("/driver/routes/<int:route_id>/reroute")
@jwt_required()
@role_required("driver")
def reroute_driver_route(route_id: int):
    driver = _resolve_driver()
    if not driver:
        return jsonify({"error": "Driver profile is not linked to this account"}), 404

    route = db.session.get(Route, route_id)
    if not route or route.driver_id != driver.id:
        return jsonify({"error": "Route not found"}), 404
    if route.status == RouteStatus.COMPLETED:
        return jsonify({"error": "Completed route cannot be adapted"}), 400
    if not route.vehicle or route.vehicle.current_latitude is None or route.vehicle.current_longitude is None:
        return jsonify({"error": "Current vehicle position is unavailable"}), 400

    data = read_json()
    try:
        reason = validate_string(data.get("reason"), "Причина", max_length=64) if isinstance(data, dict) else ""
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    prefer_alternative = bool(data.get("prefer_alternative")) if isinstance(data, dict) else False

    adaptation = adapt_route_from_position(
        route,
        route.vehicle.current_latitude,
        route.vehicle.current_longitude,
        prefer_alternative=prefer_alternative,
        provider="osrm",
    )
    db.session.commit()
    invalidate_route_cache(route.id, reset_progress=True)
    audit_event(
        "driver.route.reroute",
        target="routes",
        target_id=route.id,
        extra={"driver_id": driver.id, "reason": reason or None},
    )
    message = "Route adapted to the current vehicle position"
    if reason == "weather":
        message = "Маршрут автоматично перебудовано через погіршення погоди"
    elif reason == "traffic":
        message = "Маршрут автоматично перебудовано через інтенсивний трафік"
    elif reason == "road_alert":
        message = "Маршрут автоматично перебудовано через дорожні обмеження"
    elif adaptation.get("used_alternative"):
        message = "Маршрут перебудовано альтернативним шляхом"
    return jsonify(
        {
            "message": message,
            "route": _serialize_route(route, vehicle=route.vehicle, include_charging_proposal=True),
            "adaptation": adaptation,
            "road_alerts": relevant_alerts_for_route(route),
            "reroute_reason": reason or None,
        }
    )


@api_bp.post("/driver/routes/<int:route_id>/charging-reroute")
@jwt_required()
@role_required("driver")
def confirm_driver_charging_reroute(route_id: int):
    driver = _resolve_driver()
    if not driver:
        return jsonify({"error": "Driver profile is not linked to this account"}), 404

    route = db.session.get(Route, route_id)
    if not route or (route.driver_id != driver.id and route.vehicle_id != driver.assigned_vehicle_id):
        return jsonify({"error": "Route not found"}), 404
    if route.status == RouteStatus.COMPLETED:
        return jsonify({"error": "Completed route cannot be adapted"}), 400
    if not route.vehicle or route.vehicle.current_latitude is None or route.vehicle.current_longitude is None:
        return jsonify({"error": "Current vehicle position is unavailable"}), 400

    proposal = build_ev_charging_reroute_proposal(
        route,
        route.vehicle,
        critical_threshold_percent=current_app.config.get("EV_CRITICAL_CHARGE_PERCENT", 20),
    )
    if not proposal:
        return jsonify({"error": "Заряду достатньо, перебудова через зарядку зараз не потрібна."}), 400
    if not proposal.get("available"):
        return jsonify({"error": proposal.get("summary") or "Не вдалося знайти доступну зарядну станцію."}), 400

    geometry = proposal.get("geometry") or []
    if len(geometry) < 2:
        return jsonify({"error": "Не вдалося побудувати маршрут через зарядну станцію."}), 400

    route.start_latitude = route.vehicle.current_latitude
    route.start_longitude = route.vehicle.current_longitude
    route.geometry = WKTElement(build_linestring_wkt(geometry), srid=4326)
    route.planned_distance_km = max(float(proposal.get("distance_km") or 0), 0.1)
    if route.status == RouteStatus.PLANNED:
        route.status = RouteStatus.IN_PROGRESS
    route.vehicle.status = VehicleStatus.ACTIVE
    driver.status = "on_trip"

    db.session.commit()
    db.session.refresh(route)
    invalidate_route_cache(route.id, reset_progress=True)
    pause_route_auto_reroute(route.id)
    station = proposal.get("station") or {}
    audit_event(
        "driver.route.charging_reroute",
        target="routes",
        target_id=route.id,
        extra={
            "driver_id": driver.id,
            "vehicle_id": route.vehicle_id,
            "station_id": station.get("id"),
            "current_charge_percent": proposal.get("current_charge_percent"),
        },
    )
    return jsonify(
        {
            "message": f"Маршрут оновлено через зарядну станцію {station.get('name', '')}.",
            "route": _serialize_route(route, vehicle=route.vehicle, include_charging_proposal=True),
            "proposal": proposal,
        }
    )


@api_bp.post("/driver/status")
@jwt_required()
@role_required("driver")
def update_driver_status():
    driver = _resolve_driver()
    if not driver:
        return jsonify({"error": "Driver profile is not linked to this account"}), 404

    data = read_json()
    try:
        status = validate_string(data.get("status"), "Статус", required=True, max_length=32)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    if status not in DRIVER_STATUS_OPTIONS:
        return jsonify({"error": "Непідтримуваний статус водія."}), 400

    driver.status = status
    db.session.commit()
    audit_event("driver.status.update", target="drivers", target_id=driver.id, extra={"status": status})
    return jsonify({"message": "Status updated", "driver": driver.to_dict()})
