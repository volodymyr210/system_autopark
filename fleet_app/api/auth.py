from flask import jsonify
from flask_jwt_extended import create_access_token, get_jwt_identity, jwt_required

from ..extensions import db
from ..models import User, UserRole
from ..security import (
    audit_event,
    clear_failed_logins,
    login_is_limited,
    remember_failed_login,
    security_logger,
    validate_email,
    validate_password,
    validate_username,
)
from ..utils import read_json, role_required
from . import api_bp


@api_bp.post("/auth/register")
@jwt_required()
@role_required("admin")
def register():
    data = read_json()
    try:
        username = validate_username(data.get("username"))
        email = validate_email(data.get("email"))
        password = validate_password(data.get("password"))
        role = UserRole(str(data.get("role") or UserRole.DISPATCHER.value).strip().lower())
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    if User.query.filter((User.username == username) | (User.email == email)).first():
        return jsonify({"error": "Користувач із таким логіном або email уже існує."}), 409

    user = User(
        username=username,
        email=email,
        role=role,
        driver_id=data.get("driver_id"),
    )
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    audit_event(
        "user.registered",
        target="users",
        target_id=user.id,
        extra={"username": user.username, "role": user.role.value},
    )
    return jsonify(user.to_dict()), 201


@api_bp.post("/auth/login")
def login():
    data = read_json()
    identity = ((data.get("username") or data.get("email")) or "").strip()
    password = (data.get("password") or "").strip()
    if login_is_limited(identity):
        security_logger.warning("login_rate_limited identity=%s", identity)
        return jsonify({"error": "Забагато спроб входу. Спробуйте трохи пізніше."}), 429

    user = User.query.filter((User.username == identity) | (User.email == identity)).first()
    if not user or not user.check_password(password):
        remember_failed_login(identity)
        security_logger.warning("login_failed identity=%s", identity)
        return jsonify({"error": "Невірний логін або пароль."}), 401

    clear_failed_logins(identity)
    access_token = create_access_token(
        identity=str(user.id),
        additional_claims={
            "role": user.role.value,
            "username": user.username,
            "driver_id": user.driver_id,
        },
    )
    security_logger.info("login_success user_id=%s username=%s", user.id, user.username)
    return jsonify({"access_token": access_token, "user": user.to_dict()})


@api_bp.get("/auth/me")
@jwt_required()
def me():
    user = db.session.get(User, int(get_jwt_identity()))
    if not user:
        return jsonify({"error": "Користувача не знайдено."}), 404
    return jsonify(user.to_dict())
