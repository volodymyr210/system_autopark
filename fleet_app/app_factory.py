from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, url_for
from sqlalchemy import inspect

from .api import api_bp
from .api import auth, charging, driver_portal, drivers, incidents, maintenance, reports, road_alerts, routes, telemetry, user_management, vehicles  # noqa: F401
from .config import Config
from .extensions import db, jwt, migrate, socketio
from . import realtime  # noqa: F401
from .services.seed import seed_data
from .services.simulator import ensure_simulation_started


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    app.config.from_object(config_class)
    configure_logging(app)

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    socketio.init_app(
        app,
        cors_allowed_origins=app.config["SOCKETIO_CORS_ALLOWED_ORIGINS"],
    )

    app.register_blueprint(api_bp)
    register_routes(app)
    register_error_handlers(app)
    register_shell_commands(app)

    with app.app_context():
        ensure_postgis()
        db.create_all()
        ensure_runtime_schema()
        seed_data()

    ensure_simulation_started(app)
    return app


def configure_logging(app: Flask) -> None:
    log_dir = Path(app.root_path).parent / "logs"
    log_dir.mkdir(exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")

    file_handler = RotatingFileHandler(log_dir / "fleet_app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.INFO)

    for logger_name in ("fleet.audit", "fleet.security", app.logger.name):
        logger = logging.getLogger(logger_name)
        logger.setLevel(logging.INFO)
        if not any(isinstance(handler, RotatingFileHandler) for handler in logger.handlers):
            logger.addHandler(file_handler)


def register_routes(app: Flask) -> None:
    @app.get("/")
    def index():
        return redirect(url_for("dashboard"))

    @app.get("/login")
    def login_page():
        return render_template(
            "login.html",
            title="Вхід",
            subtitle="Безпечний доступ до системи керування автопарком.",
            eyebrow="Авторизація",
            page_key="login",
            auth_page=True,
        )

    @app.get("/dashboard")
    def dashboard():
        return render_template(
            "dashboard.html",
            title="Панель моніторингу",
            subtitle="Карта транспорту, порушення, телеметрія та ключові показники в реальному часі.",
            eyebrow="Оперативний контроль",
            page_key="dashboard",
            auth_page=False,
        )

    @app.get("/driver")
    def driver_dashboard():
        return render_template(
            "driver.html",
            title="Кабінет водія",
            subtitle="Ваш маршрут, транспорт, телеметрія та швидкі дії під час рейсу.",
            eyebrow="Робоче місце водія",
            page_key="driver",
            auth_page=False,
        )

    @app.get("/reports")
    def reports_page():
        return render_template(
            "reports_page.html",
            title="Аналітика та звітність",
            subtitle="Звіти за день, тиждень або місяць з графіками, таблицями та експортом у PDF / Excel.",
            eyebrow="Звітність",
            page_key="reports",
            auth_page=False,
        )

    @app.get("/vehicles")
    def vehicles_page():
        return render_management_page(
            title="Транспорт",
            subtitle="Додавання, редагування, перегляд і видалення транспортних засобів.",
            entity_key="vehicles",
        )

    @app.get("/drivers")
    def drivers_page():
        return render_management_page(
            title="Водії",
            subtitle="Керування персоналом, ліцензіями та прив'язкою до транспорту.",
            entity_key="drivers",
        )

    @app.get("/routes")
    def routes_page():
        return render_management_page(
            title="Маршрути",
            subtitle="Планування маршрутів і контроль їхніх статусів.",
            entity_key="routes",
        )

    @app.get("/users")
    def users_page():
        return render_management_page(
            title="Користувачі",
            subtitle="Створення облікових записів, призначення ролей та прив'язка до водіїв.",
            entity_key="users",
        )

    @app.get("/maintenance")
    def maintenance_page():
        return render_management_page(
            title="Техобслуговування",
            subtitle="Планування та відстеження технічного обслуговування транспорту.",
            entity_key="maintenance",
        )

    @app.get("/charging-stations")
    def charging_page():
        return render_management_page(
            title="Зарядні станції",
            subtitle="Довідник зарядних точок з координатами та доступністю.",
            entity_key="charging-stations",
        )

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})


def wants_json_response() -> bool:
    return request.path.startswith("/api/")


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(404)
    def handle_not_found(error):
        if wants_json_response():
            return jsonify({"error": "Ресурс не знайдено."}), 404
        return render_template(
            "error.html",
            title="Сторінку не знайдено",
            message="Сторінку не знайдено.",
            page_key="error",
            auth_page=False,
        ), 404

    @app.errorhandler(500)
    def handle_internal_error(error):
        db.session.rollback()
        app.logger.exception("Unhandled server error")
        if wants_json_response():
            return jsonify({"error": "Внутрішня помилка сервера. Спробуйте пізніше."}), 500
        return render_template(
            "error.html",
            title="Помилка сервера",
            message="Внутрішня помилка сервера. Спробуйте пізніше.",
            page_key="error",
            auth_page=False,
        ), 500


def render_management_page(title: str, subtitle: str, entity_key: str):
    return render_template(
        "management.html",
        title=title,
        subtitle=subtitle,
        eyebrow="Керування даними",
        form_title=f"Форма: {title.lower()}",
        table_title=f"Таблиця: {title.lower()}",
        page_key="management",
        entity_key=entity_key,
        auth_page=False,
    )


def ensure_postgis() -> None:
    db.session.execute(db.text("CREATE EXTENSION IF NOT EXISTS postgis"))
    db.session.commit()


def ensure_runtime_schema() -> None:
    engine = db.engine
    if engine.dialect.name == "postgresql":
        db.session.execute(db.text("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'DRIVER'"))
        db.session.commit()

    inspector = inspect(engine)
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    if "driver_id" not in user_columns:
        db.session.execute(db.text("ALTER TABLE users ADD COLUMN driver_id INTEGER"))
        db.session.commit()


def register_shell_commands(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db():
        ensure_postgis()
        db.create_all()
        seed_data()
        print("Database initialized and seeded.")

    @app.cli.command("seed-data")
    def seed_command():
        seed_data()
        print("Seed completed.")


__all__ = ["create_app", "socketio"]
