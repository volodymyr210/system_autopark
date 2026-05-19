from flask import current_app, jsonify, request
from flask_jwt_extended import jwt_required

from ..extensions import db
from ..models import Route
from ..services.road_alerts import official_road_alerts, relevant_alerts_for_route
from ..utils import role_required
from . import api_bp


@api_bp.get("/road-alerts")
@jwt_required()
@role_required("admin", "dispatcher")
def list_road_alerts():
    route_id = request.args.get("route_id", type=int)
    limit = max(1, min(request.args.get("limit", default=12, type=int), 30))
    force_refresh = request.args.get("refresh", default=0, type=int) == 1
    cache_seconds = current_app.config.get("ROAD_ALERTS_CACHE_SECONDS", 900)
    try:
        alerts = official_road_alerts(force_refresh=force_refresh, limit=max(limit, 20), cache_seconds=cache_seconds)
    except Exception:
        alerts = []

    if route_id is not None:
        route = db.session.get(Route, route_id)
        if not route:
            return jsonify({"error": "Route not found"}), 404
        alerts = relevant_alerts_for_route(route, alerts=alerts, limit=limit)
    else:
        alerts = alerts[:limit]

    return jsonify(alerts)
