from flask import jsonify, request
from flask_jwt_extended import jwt_required

from ..services.analytics import analytics_snapshot
from ..services.telemetry import driver_alerts, fleet_overview, maintenance_reminders, telemetry_history
from ..utils import role_required
from . import api_bp


@api_bp.get("/reports/overview")
@jwt_required()
@role_required("admin", "dispatcher")
def overview():
    return jsonify(fleet_overview())


@api_bp.get("/reports/driver-alerts")
@jwt_required()
@role_required("admin", "dispatcher")
def report_driver_alerts():
    return jsonify(driver_alerts())


@api_bp.get("/reports/maintenance")
@jwt_required()
@role_required("admin", "dispatcher")
def report_maintenance():
    return jsonify(maintenance_reminders())


@api_bp.get("/reports/history/<int:vehicle_id>")
@jwt_required()
@role_required("admin", "dispatcher")
def report_history(vehicle_id: int):
    return jsonify(telemetry_history(vehicle_id, limit=200))


@api_bp.get("/reports/analytics")
@jwt_required()
@role_required("admin", "dispatcher")
def analytics():
    period = request.args.get("period", "week")
    return jsonify(analytics_snapshot(period))
