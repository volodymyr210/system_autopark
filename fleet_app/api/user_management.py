from flask import jsonify
from flask_jwt_extended import jwt_required

from ..extensions import db
from ..models import Driver, User, UserRole
from ..security import audit_event, validate_email, validate_password, validate_username
from ..utils import current_user, read_json, role_required
from . import api_bp


def _normalize_role(raw_value: str | None) -> UserRole:
    try:
        return UserRole(str(raw_value or UserRole.DISPATCHER.value).strip().lower())
    except ValueError as error:
        raise ValueError("Оберіть коректну роль користувача.") from error


def _validate_driver(driver_id: int | None, role: UserRole) -> int | None:
    if role != UserRole.DRIVER:
        return None
    if not driver_id:
        raise ValueError("Для ролі водія потрібно вказати ID водія.")
    try:
        clean_driver_id = int(driver_id)
    except (TypeError, ValueError) as error:
        raise ValueError("ID водія має бути числом.") from error
    driver = db.session.get(Driver, clean_driver_id)
    if not driver:
        raise ValueError("Водія з таким ID не знайдено.")
    return clean_driver_id


def _apply_user_payload(user: User, data: dict, is_new: bool = False) -> None:
    username = validate_username(data.get("username"))
    email = validate_email(data.get("email"))
    password = (data.get("password") or "").strip()
    role = _normalize_role(data.get("role"))
    driver_id = _validate_driver(data.get("driver_id"), role)

    if is_new and not password:
        raise ValueError("Вкажіть пароль для нового користувача.")
    if password:
        password = validate_password(password)

    username_conflict = User.query.filter(User.username == username, User.id != user.id).first()
    if username_conflict:
        raise ValueError("Користувач із таким логіном уже існує.")

    email_conflict = User.query.filter(User.email == email, User.id != user.id).first()
    if email_conflict:
        raise ValueError("Користувач із таким email уже існує.")

    if driver_id is not None:
        driver_conflict = User.query.filter(User.driver_id == driver_id, User.id != user.id).first()
        if driver_conflict:
            raise ValueError("Цей водій уже прив'язаний до іншого облікового запису.")

    user.username = username
    user.email = email
    user.role = role
    user.driver_id = driver_id
    if password:
        user.set_password(password)


@api_bp.get("/users")
@jwt_required()
@role_required("admin")
def list_users():
    users = User.query.order_by(User.created_at.desc(), User.id.desc()).all()
    return jsonify([user.to_dict() for user in users])


@api_bp.post("/users")
@jwt_required()
@role_required("admin")
def create_user():
    user = User()
    try:
        _apply_user_payload(user, read_json(), is_new=True)
        db.session.add(user)
        db.session.commit()
        audit_event(
            "user.create",
            target="users",
            target_id=user.id,
            extra={"username": user.username, "role": user.role.value},
        )
    except ValueError as error:
        db.session.rollback()
        return jsonify({"error": str(error)}), 400
    return jsonify(user.to_dict()), 201


@api_bp.get("/users/<int:user_id>")
@jwt_required()
@role_required("admin")
def get_user(user_id: int):
    user = db.session.get(User, user_id)
    if not user:
        return jsonify({"error": "Користувача не знайдено."}), 404
    return jsonify(user.to_dict())


@api_bp.put("/users/<int:user_id>")
@jwt_required()
@role_required("admin")
def update_user(user_id: int):
    user = db.session.get(User, user_id)
    if not user:
        return jsonify({"error": "Користувача не знайдено."}), 404
    try:
        _apply_user_payload(user, read_json(), is_new=False)
        db.session.commit()
        audit_event(
            "user.update",
            target="users",
            target_id=user.id,
            extra={"username": user.username, "role": user.role.value},
        )
    except ValueError as error:
        db.session.rollback()
        return jsonify({"error": str(error)}), 400
    return jsonify(user.to_dict())


@api_bp.delete("/users/<int:user_id>")
@jwt_required()
@role_required("admin")
def delete_user(user_id: int):
    user = db.session.get(User, user_id)
    if not user:
        return jsonify({"error": "Користувача не знайдено."}), 404

    me = current_user()
    if me and me.id == user.id:
        return jsonify({"error": "Не можна видалити власний обліковий запис."}), 409

    username = user.username
    db.session.delete(user)
    db.session.commit()
    audit_event("user.delete", target="users", target_id=user_id, extra={"username": username})
    return jsonify({"status": "deleted"})
