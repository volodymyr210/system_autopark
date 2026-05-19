from flask import jsonify, request
from flask_jwt_extended import jwt_required

from ..models import Telemetry, Vehicle
from ..security import audit_event, validate_float, validate_int, validate_latitude, validate_longitude, validate_string
from ..services.telemetry import create_telemetry, recent_vehicle_snapshot, telemetry_history
from ..utils import read_json, role_required
from . import api_bp


@api_bp.get("/telemetry")
@jwt_required()
@role_required("admin", "dispatcher")
def list_telemetry():
    vehicle_id = request.args.get("vehicle_id", type=int)
    registration_number = (request.args.get("registration_number") or "").strip()
    query = Telemetry.query.join(Vehicle).order_by(Telemetry.timestamp.desc())
    if vehicle_id:
        query = query.filter(Telemetry.vehicle_id == vehicle_id)
    if registration_number:
        query = query.filter(Vehicle.registration_number.ilike(f"%{registration_number}%"))

    items = query.limit(100).all()
    return jsonify(
        [
            {
                **item.to_dict(),
                "vehicle_registration": item.vehicle.registration_number if item.vehicle else None,
            }
            for item in items
        ]
    )


@api_bp.post("/telemetry")
@jwt_required()
@role_required("admin", "dispatcher")
def ingest_telemetry():
    data = read_json()
    try:
        clean_data = {
            "vehicle_id": validate_int(data.get("vehicle_id"), "ID транспорту", required=True, minimum=1),
            "latitude": validate_latitude(data.get("latitude")),
            "longitude": validate_longitude(data.get("longitude")),
            "speed_kmh": validate_float(data.get("speed_kmh"), "Швидкість", minimum=0.0, maximum=250.0) or 0.0,
            "fuel_level_percent": validate_float(
                data.get("fuel_level_percent"),
                "Рівень пального / заряду",
                minimum=0.0,
                maximum=100.0,
            ),
            "engine_temperature_c": validate_float(
                data.get("engine_temperature_c"),
                "Температура двигуна",
                minimum=-50.0,
                maximum=180.0,
            ),
            "battery_level_percent": validate_float(
                data.get("battery_level_percent"),
                "Рівень батареї",
                minimum=0.0,
                maximum=100.0,
            ),
            "heading_degrees": validate_float(data.get("heading_degrees"), "Напрямок", minimum=0.0, maximum=360.0),
            "event_type": validate_string(data.get("event_type") or "telemetry", "Тип події", max_length=64),
            "notes": validate_string(data.get("notes"), "Нотатки", max_length=255) or None,
        }
        if clean_data["fuel_level_percent"] is None:
            clean_data["fuel_level_percent"] = 100.0
        if data.get("route_id") not in (None, ""):
            clean_data["route_id"] = validate_int(data.get("route_id"), "ID маршруту", minimum=1)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    telemetry = create_telemetry(clean_data)
    audit_event("telemetry.create", target="telemetry", target_id=telemetry.id, extra={"vehicle_id": telemetry.vehicle_id})
    return jsonify(telemetry.to_dict()), 201


@api_bp.get("/telemetry/live")
@jwt_required()
@role_required("admin", "dispatcher")
def live_snapshot():
    return jsonify(recent_vehicle_snapshot())


@api_bp.get("/telemetry/history/<int:vehicle_id>")
@jwt_required()
@role_required("admin", "dispatcher")
def history(vehicle_id: int):
    return jsonify(telemetry_history(vehicle_id))
