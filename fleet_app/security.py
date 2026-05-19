from __future__ import annotations

import logging
import re
from collections import defaultdict, deque
from datetime import timedelta
from typing import Any

from flask import current_app, request
from flask_jwt_extended import get_jwt_identity

from .extensions import db
from .models import User, utcnow


audit_logger = logging.getLogger("fleet.audit")
security_logger = logging.getLogger("fleet.security")

_login_attempts: dict[str, deque] = defaultdict(deque)
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,80}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.remote_addr or "unknown"


def login_rate_limit_key(identity: str) -> str:
    return f"{client_ip()}:{identity.strip().lower() or 'empty'}"


def login_is_limited(identity: str) -> bool:
    key = login_rate_limit_key(identity)
    now = utcnow()
    window = timedelta(seconds=current_app.config["LOGIN_RATE_LIMIT_WINDOW_SECONDS"])
    attempts = _login_attempts[key]
    while attempts and now - attempts[0] > window:
        attempts.popleft()
    return len(attempts) >= current_app.config["LOGIN_RATE_LIMIT_MAX_ATTEMPTS"]


def remember_failed_login(identity: str) -> None:
    _login_attempts[login_rate_limit_key(identity)].append(utcnow())


def clear_failed_logins(identity: str) -> None:
    _login_attempts.pop(login_rate_limit_key(identity), None)


def audit_event(action: str, *, target: str | None = None, target_id: Any = None, extra: dict | None = None) -> None:
    user_id = None
    username = None
    try:
        identity = get_jwt_identity()
        if identity is not None:
            user = db.session.get(User, int(identity))
            if user:
                user_id = user.id
                username = user.username
    except Exception:
        pass

    audit_logger.info(
        "action=%s user_id=%s username=%s ip=%s target=%s target_id=%s extra=%s",
        action,
        user_id,
        username,
        client_ip(),
        target,
        target_id,
        extra or {},
    )


def validate_string(value: Any, field: str, *, required: bool = False, max_length: int = 255) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"{field}: обов'язкове поле.")
    if len(text) > max_length:
        raise ValueError(f"{field}: занадто довге значення.")
    return text


def validate_float(
    value: Any,
    field: str,
    *,
    required: bool = False,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float | None:
    if value in (None, ""):
        if required:
            raise ValueError(f"{field}: обов'язкове поле.")
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field}: має бути числом.") from error
    if minimum is not None and number < minimum:
        raise ValueError(f"{field}: значення замале.")
    if maximum is not None and number > maximum:
        raise ValueError(f"{field}: значення завелике.")
    return number


def validate_int(value: Any, field: str, *, required: bool = False, minimum: int | None = None) -> int | None:
    number = validate_float(value, field, required=required, minimum=minimum)
    if number is None:
        return None
    if int(number) != number:
        raise ValueError(f"{field}: має бути цілим числом.")
    return int(number)


def validate_username(value: Any) -> str:
    username = validate_string(value, "Логін", required=True, max_length=80)
    if not _USERNAME_RE.match(username):
        raise ValueError("Логін має містити 3-80 символів: літери, цифри, крапка, дефіс або підкреслення.")
    return username


def validate_email(value: Any) -> str:
    email = validate_string(value, "Email", required=True, max_length=120).lower()
    if not _EMAIL_RE.match(email):
        raise ValueError("Вкажіть коректний email.")
    return email


def validate_password(value: Any) -> str:
    password = str(value or "")
    if len(password) < 8:
        raise ValueError("Пароль має містити щонайменше 8 символів.")
    return password


def validate_latitude(value: Any, field: str = "Широта", *, required: bool = True) -> float | None:
    return validate_float(value, field, required=required, minimum=-90.0, maximum=90.0)


def validate_longitude(value: Any, field: str = "Довгота", *, required: bool = True) -> float | None:
    return validate_float(value, field, required=required, minimum=-180.0, maximum=180.0)
