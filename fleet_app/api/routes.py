from datetime import datetime

from flask import jsonify
from flask_jwt_extended import jwt_required

from ..extensions import db
from ..models import Route, RouteStatus, Vehicle
from ..security import audit_event, validate_float, validate_int, validate_latitude, validate_longitude, validate_string
from ..services.road_alerts import relevant_alerts_for_route
from ..services.route_assessment import build_route_assessment, build_route_assessment_for_route
from ..services.routing import (
    ExternalLookupError,
    adapt_route_from_position,
    fetch_road_route,
    geocode_location,
    route_coordinates,
    sync_route_geometry,
)
from ..services.simulator import invalidate_route_cache
from ..utils import read_json, role_required
from . import api_bp
from .resources import register_crud_routes


def parse_datetime(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError("Дата має бути у коректному форматі.") from error


def serialize_route(route: Route) -> dict:
    payload = route.to_dict()
    payload["geometry_coordinates"] = route_coordinates(route)
    road_alerts = relevant_alerts_for_route(route)
    payload["road_alerts"] = road_alerts
    payload["route_assessment"] = build_route_assessment_for_route(route, road_alerts=road_alerts)
    energy_analysis = payload["route_assessment"].get("energy_analysis") or {}
    charging_geometry = energy_analysis.get("route_geometry_coordinates")
    if charging_geometry:
        payload["geometry_coordinates"] = charging_geometry
    if energy_analysis.get("route_distance_km"):
        payload["planned_distance_km"] = energy_analysis["route_distance_km"]
    payload["route_weather_label"] = payload["route_assessment"].get("current_weather_summary")
    payload["route_risk_label"] = payload["route_assessment"].get("road_status_label")
    payload["route_recommendation_label"] = payload["route_assessment"].get("recommendation_label")
    return payload


def update_route(route: Route, data: dict) -> None:
    origin_changed = "origin_name" in data and data.get("origin_name") not in (None, "")
    destination_changed = "destination_name" in data and data.get("destination_name") not in (None, "")

    if "name" in data:
        route.name = validate_string(data.get("name"), "Назва маршруту", required=True, max_length=120)
    if "vehicle_id" in data:
        route.vehicle_id = validate_int(data.get("vehicle_id"), "ID транспорту", required=True, minimum=1)
    if "driver_id" in data:
        route.driver_id = validate_int(data.get("driver_id"), "ID водія", minimum=1)
    if "origin_name" in data:
        route.origin_name = validate_string(data.get("origin_name"), "Початкова точка", required=True, max_length=120)
    if "destination_name" in data:
        route.destination_name = validate_string(data.get("destination_name"), "Кінцева точка", required=True, max_length=120)
    if "start_latitude" in data and data.get("start_latitude") is not None:
        route.start_latitude = validate_latitude(data.get("start_latitude"), "Широта старту")
    if "start_longitude" in data and data.get("start_longitude") is not None:
        route.start_longitude = validate_longitude(data.get("start_longitude"), "Довгота старту")
    if "end_latitude" in data and data.get("end_latitude") is not None:
        route.end_latitude = validate_latitude(data.get("end_latitude"), "Широта фінішу")
    if "end_longitude" in data and data.get("end_longitude") is not None:
        route.end_longitude = validate_longitude(data.get("end_longitude"), "Довгота фінішу")
    if "planned_distance_km" in data and data.get("planned_distance_km") not in (None, ""):
        route.planned_distance_km = validate_float(data.get("planned_distance_km"), "Дистанція", minimum=0.0)
    if "planned_start_at" in data:
        if data["planned_start_at"]:
            route.planned_start_at = parse_datetime(data["planned_start_at"])
    if "planned_end_at" in data:
        route.planned_end_at = parse_datetime(data["planned_end_at"]) if data["planned_end_at"] else None
    if data.get("status"):
        try:
            route.status = RouteStatus(data["status"])
        except ValueError as error:
            raise ValueError("Оберіть коректний статус маршруту.") from error

    if route.origin_name and (
        origin_changed
        or route.start_latitude is None
        or route.start_longitude is None
    ):
        try:
            start = geocode_location(route.origin_name)
        except ExternalLookupError as error:
            raise ValueError(str(error)) from error
        if not start:
            raise ValueError(f"Локацію не знайдено: {route.origin_name}")
        route.start_latitude = start["latitude"]
        route.start_longitude = start["longitude"]

    if route.destination_name and (
        destination_changed
        or route.end_latitude is None
        or route.end_longitude is None
    ):
        try:
            end = geocode_location(route.destination_name)
        except ExternalLookupError as error:
            raise ValueError(str(error)) from error
        if not end:
            raise ValueError(f"Локацію не знайдено: {route.destination_name}")
        route.end_latitude = end["latitude"]
        route.end_longitude = end["longitude"]

    required = {
        "name": route.name,
        "vehicle_id": route.vehicle_id,
        "origin_name": route.origin_name,
        "destination_name": route.destination_name,
        "start_latitude": route.start_latitude,
        "start_longitude": route.start_longitude,
        "end_latitude": route.end_latitude,
        "end_longitude": route.end_longitude,
    }
    missing = [field for field, value in required.items() if value is None or value == ""]
    if missing:
        raise ValueError(f"Заповніть обов'язкові поля маршруту: {', '.join(missing)}")
    sync_route_geometry(route)


@api_bp.post("/routes/preview")
@jwt_required()
@role_required("admin", "dispatcher")
def preview_route():
    data = read_json()
    try:
        origin_name = validate_string(data.get("origin_name"), "Початкова точка", required=True, max_length=120)
        destination_name = validate_string(data.get("destination_name"), "Кінцева точка", required=True, max_length=120)
        vehicle_id = validate_int(data.get("vehicle_id"), "ID транспорту", minimum=1)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    try:
        start = geocode_location(origin_name)
        end = geocode_location(destination_name)
    except ExternalLookupError as error:
        return jsonify({"error": str(error)}), 502

    if not start:
        return jsonify({"error": f"Локацію не знайдено: {origin_name}"}), 404

    if not end:
        return jsonify({"error": f"Локацію не знайдено: {destination_name}"}), 404

    road_route = fetch_road_route(
        start["longitude"],
        start["latitude"],
        end["longitude"],
        end["latitude"],
    )
    if road_route:
        geometry = road_route["coordinates"]
        distance_km = road_route["distance_km"]
        duration_seconds = road_route.get("duration_seconds")
        fallback = False
    else:
        geometry = [
            [start["longitude"], start["latitude"]],
            [end["longitude"], end["latitude"]],
        ]
        distance_km = 0.0
        duration_seconds = None
        fallback = True

    vehicle = db.session.get(Vehicle, int(vehicle_id)) if vehicle_id else None

    route_assessment = build_route_assessment(
        origin_name=origin_name,
        destination_name=destination_name,
        start_latitude=start["latitude"],
        start_longitude=start["longitude"],
        end_latitude=end["latitude"],
        end_longitude=end["longitude"],
        planned_distance_km=distance_km,
        geometry=geometry,
        vehicle=vehicle,
    )
    energy_analysis = route_assessment.get("energy_analysis") or {}
    effective_geometry = energy_analysis.get("route_geometry_coordinates") or geometry
    effective_distance_km = float(energy_analysis.get("route_distance_km") or distance_km or 0.0)

    return jsonify(
        {
            "start_point": [start["longitude"], start["latitude"]],
            "end_point": [end["longitude"], end["latitude"]],
            "start_label": start.get("display_name"),
            "end_label": end.get("display_name"),
            "geometry": effective_geometry,
            "distance_km": effective_distance_km,
            "duration_seconds": duration_seconds,
            "fallback": fallback,
            "route_assessment": route_assessment,
        }
    )


@api_bp.post("/routes/<int:route_id>/adapt")
@jwt_required()
@role_required("admin", "dispatcher")
def adapt_route(route_id: int):
    route = db.session.get(Route, route_id)
    if not route:
        return jsonify({"error": "Маршрут не знайдено."}), 404
    if route.status == RouteStatus.COMPLETED:
        return jsonify({"error": "Завершений маршрут не можна перебудувати."}), 400

    data = read_json()
    latitude = data.get("latitude")
    longitude = data.get("longitude")
    if latitude is None or longitude is None:
        vehicle = route.vehicle
        if vehicle:
            latitude = vehicle.current_latitude
            longitude = vehicle.current_longitude

    if latitude is None or longitude is None:
        return jsonify({"error": "Поточна позиція транспорту недоступна."}), 400

    try:
        current_latitude = validate_latitude(latitude)
        current_longitude = validate_longitude(longitude)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    adaptation = adapt_route_from_position(route, current_latitude, current_longitude)
    db.session.commit()
    invalidate_route_cache(route.id, reset_progress=True)
    audit_event("route.adapt", target="routes", target_id=route.id)
    return jsonify(
        {
            "message": "Маршрут перебудовано від поточної позиції транспорту.",
            "route": serialize_route(route),
            "adaptation": adaptation,
            "road_alerts": relevant_alerts_for_route(route),
        }
    )


register_crud_routes(api_bp, Route, "routes", serialize_route, update_route)
