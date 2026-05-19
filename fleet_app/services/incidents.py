from __future__ import annotations

from ..extensions import db, socketio
from ..models import EmergencyIncident, utcnow


ACTIVE_INCIDENT_STATUSES = {"new", "acknowledged"}


def active_incidents(limit: int = 20) -> list[EmergencyIncident]:
    return (
        EmergencyIncident.query.filter(EmergencyIncident.status.in_(tuple(ACTIVE_INCIDENT_STATUSES)))
        .order_by(EmergencyIncident.created_at.desc())
        .limit(limit)
        .all()
    )


def driver_incidents(driver_id: int, limit: int = 10) -> list[EmergencyIncident]:
    return (
        EmergencyIncident.query.filter_by(driver_id=driver_id)
        .order_by(EmergencyIncident.created_at.desc())
        .limit(limit)
        .all()
    )


def create_incident(
    *,
    driver_id: int,
    vehicle_id: int | None = None,
    route_id: int | None = None,
    incident_type: str = "sos",
    severity: str = "critical",
    message: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> EmergencyIncident:
    incident = EmergencyIncident(
        driver_id=driver_id,
        vehicle_id=vehicle_id,
        route_id=route_id,
        incident_type=incident_type,
        severity=severity,
        status="new",
        message=message,
        latitude=latitude,
        longitude=longitude,
    )
    db.session.add(incident)
    db.session.commit()
    broadcast_incident_update(incident, action="created")
    return incident


def acknowledge_incident(incident: EmergencyIncident) -> EmergencyIncident:
    incident.status = "acknowledged"
    if incident.acknowledged_at is None:
        incident.acknowledged_at = utcnow()
    db.session.commit()
    broadcast_incident_update(incident, action="acknowledged")
    return incident


def resolve_incident(incident: EmergencyIncident) -> EmergencyIncident:
    incident.status = "resolved"
    if incident.acknowledged_at is None:
        incident.acknowledged_at = utcnow()
    incident.resolved_at = utcnow()
    db.session.commit()
    broadcast_incident_update(incident, action="resolved")
    return incident


def broadcast_incident_update(incident: EmergencyIncident, *, action: str = "updated") -> None:
    payload = {
        "action": action,
        "incident": incident.to_dict(),
    }
    socketio.emit("incident_update", payload, namespace="/fleet", to="fleet:staff")
    socketio.emit("incident_update", payload, namespace="/fleet", to=f"fleet:driver:{incident.driver_id}")
