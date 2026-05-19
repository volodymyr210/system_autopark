from functools import wraps

from flask import jsonify, request
from flask_jwt_extended import get_jwt, get_jwt_identity

from .extensions import db
from .models import User


def role_required(*roles: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            claims = get_jwt()
            if claims.get("role") not in roles:
                return jsonify({"error": "Недостатньо прав доступу."}), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def read_json() -> dict:
    return request.get_json(silent=True) or {}


def current_user() -> User | None:
    identity = get_jwt_identity()
    if identity is None:
        return None
    return db.session.get(User, int(identity))
