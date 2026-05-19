from __future__ import annotations

from flask import jsonify
from flask_jwt_extended import jwt_required
from sqlalchemy import or_

from ..extensions import db
from ..models import Driver, EmergencyIncident, Route, RouteStatus
from ..security import audit_event, validate_string
from ..services.incidents import acknowledge_incident, active_incidents, create_incident, driver_incidents, resolve_incident
from ..utils import current_user, read_json, role_required
from . import api_bp


INCIDENT_TYPES = {"sos", "accident", "breakdown", "medical", "security"}
INCIDENT_SEVERITIES = {"medium", "high", "critical"}


def _resolve_driver() -> Driver | None:
    user = current_user()
    if not user or not user.driver_id:
        return None
    return db.session.get(Driver, user.driver_id)


def _driver_current_route(driver: Driver) -> Route | None:
    filters = [Route.driver_id == driver.id]
    if driver.assigned_vehicle_id:
        filters.append(Route.vehicle_id == driver.assigned_vehicle_id)
    routes = Route.query.filter(or_(*filters)).order_by(Route.planned_start_at.desc()).all()
    return next((route for route in routes if route.status == RouteStatus.IN_PROGRESS), None) or next(
        (route for route in routes if route.status == RouteStatus.PLANNED),
        None,
    )


@api_bp.get("/incidents/active")
@jwt_required()
@role_required("admin", "dispatcher")
def list_active_incidents():
    return jsonify([item.to_dict() for item in active_incidents()])


@api_bp.post("/incidents/<int:incident_id>/acknowledge")
@jwt_required()
@role_required("admin", "dispatcher")
def acknowledge_emergency_incident(incident_id: int):
    incident = db.session.get(EmergencyIncident, incident_id)
    if not incident:
        return jsonify({"error": "Аварійний виклик не знайдено."}), 404
    if incident.status == "resolved":
        return jsonify({"error": "Закритий аварійний виклик не можна підтвердити."}), 400

    incident = acknowledge_incident(incident)
    audit_event("incident.acknowledge", target="emergency_incidents", target_id=incident.id)
    return jsonify(
        {
            "message": "Аварійний виклик підтверджено диспетчером.",
            "incident": incident.to_dict(),
        }
    )


@api_bp.post("/incidents/<int:incident_id>/resolve")
@jwt_required()
@role_required("admin", "dispatcher")
def resolve_emergency_incident(incident_id: int):
    incident = db.session.get(EmergencyIncident, incident_id)
    if not incident:
        return jsonify({"error": "Аварійний виклик не знайдено."}), 404

    incident = resolve_incident(incident)
    audit_event("incident.resolve", target="emergency_incidents", target_id=incident.id)
    return jsonify(
        {
            "message": "Аварійний виклик закрито.",
            "incident": incident.to_dict(),
        }
    )


@api_bp.get("/driver/incidents")
@jwt_required()
@role_required("driver")
def list_driver_incidents():
    driver = _resolve_driver()
    if not driver:
        return jsonify({"error": "Профіль водія не прив'язаний до цього акаунта."}), 404
    return jsonify([item.to_dict() for item in driver_incidents(driver.id)])


@api_bp.post("/driver/incidents/sos")
@jwt_required()
@role_required("driver")
def create_driver_sos():
    driver = _resolve_driver()
    if not driver:
        return jsonify({"error": "Профіль водія не прив'язаний до цього акаунта."}), 404

    payload = read_json()
    try:
        incident_type = validate_string(payload.get("incident_type") or "sos", "Тип виклику", max_length=32).lower()
        severity = validate_string(payload.get("severity") or "critical", "Критичність", max_length=16).lower()
        message = validate_string(payload.get("message"), "Повідомлення", max_length=500) or None
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    if incident_type not in INCIDENT_TYPES:
        return jsonify({"error": "Непідтримуваний тип аварійного виклику."}), 400
    if severity not in INCIDENT_SEVERITIES:
        return jsonify({"error": "Непідтримуваний рівень критичності."}), 400

    route = _driver_current_route(driver)
    vehicle = driver.assigned_vehicle or (route.vehicle if route else None)
    latitude = vehicle.current_latitude if vehicle else None
    longitude = vehicle.current_longitude if vehicle else None

    incident = create_incident(
        driver_id=driver.id,
        vehicle_id=vehicle.id if vehicle else None,
        route_id=route.id if route else None,
        incident_type=incident_type,
        severity=severity,
        message=message,
        latitude=latitude,
        longitude=longitude,
    )
    audit_event(
        "incident.create",
        target="emergency_incidents",
        target_id=incident.id,
        extra={"driver_id": driver.id, "severity": severity},
    )
    return jsonify(
        {
            "message": "Аварійний виклик відправлено диспетчеру.",
            "incident": incident.to_dict(),
            "incidents": [item.to_dict() for item in driver_incidents(driver.id)],
        }
    ), 201
