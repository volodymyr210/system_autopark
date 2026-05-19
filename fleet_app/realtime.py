from flask import request
from flask_jwt_extended import decode_token
from flask_socketio import disconnect, emit, join_room

from .extensions import db, socketio
from .models import User, UserRole
from .services.telemetry import recent_vehicle_snapshot


_socket_sessions: dict[str, dict] = {}


def _token_from_auth(auth: dict | None) -> str:
    token = (auth or {}).get("token") or request.args.get("token", "")
    token = str(token or "").strip()
    if token.lower().startswith("bearer "):
        return token[7:].strip()
    return token


def _user_from_socket_auth(auth: dict | None) -> User | None:
    token = _token_from_auth(auth)
    if not token:
        return None
    try:
        decoded = decode_token(token)
        user_id = int(decoded["sub"])
    except Exception:
        return None
    return db.session.get(User, user_id)


def _allowed_vehicle_ids(user: User) -> list[int]:
    if user.role in {UserRole.ADMIN, UserRole.DISPATCHER}:
        return []
    if user.role == UserRole.DRIVER and user.driver and user.driver.assigned_vehicle_id:
        return [user.driver.assigned_vehicle_id]
    return []


def _snapshot_for_session(session: dict) -> list[dict]:
    if session.get("role") in {UserRole.ADMIN.value, UserRole.DISPATCHER.value}:
        return recent_vehicle_snapshot()
    return recent_vehicle_snapshot(session.get("vehicle_ids") or [])


@socketio.on("connect", namespace="/fleet")
def handle_connect(auth=None):
    user = _user_from_socket_auth(auth)
    if not user:
        return False

    vehicle_ids = _allowed_vehicle_ids(user)
    session = {
        "user_id": user.id,
        "role": user.role.value,
        "driver_id": user.driver_id,
        "vehicle_ids": vehicle_ids,
    }
    _socket_sessions[request.sid] = session

    if user.role in {UserRole.ADMIN, UserRole.DISPATCHER}:
        join_room("fleet:staff")
    elif user.role == UserRole.DRIVER:
        if user.driver_id:
            join_room(f"fleet:driver:{user.driver_id}")
        for vehicle_id in vehicle_ids:
            join_room(f"fleet:vehicle:{vehicle_id}")

    emit("fleet_snapshot", _snapshot_for_session(session))


@socketio.on("request_snapshot", namespace="/fleet")
def handle_snapshot_request():
    session = _socket_sessions.get(request.sid)
    if not session:
        disconnect()
        return
    emit("fleet_snapshot", _snapshot_for_session(session))


@socketio.on("disconnect", namespace="/fleet")
def handle_disconnect():
    _socket_sessions.pop(request.sid, None)
