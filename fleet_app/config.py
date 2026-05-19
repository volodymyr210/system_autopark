import os
import secrets
from datetime import timedelta

from dotenv import load_dotenv


load_dotenv()


def _secret_from_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if len(value) >= 32:
        return value
    return secrets.token_urlsafe(48)


def _csv_env(name: str, default: str) -> list[str]:
    return [
        item.strip()
        for item in os.getenv(name, default).split(",")
        if item.strip()
    ]


class Config:
    SECRET_KEY = _secret_from_env("SECRET_KEY")
    JWT_SECRET_KEY = _secret_from_env("JWT_SECRET_KEY")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        hours=float(os.getenv("JWT_ACCESS_TOKEN_HOURS", "2"))
    )
    SOCKETIO_CORS_ALLOWED_ORIGINS = _csv_env(
        "SOCKETIO_CORS_ALLOWED_ORIGINS",
        "http://127.0.0.1:5000,http://localhost:5000",
    )
    LOGIN_RATE_LIMIT_MAX_ATTEMPTS = int(os.getenv("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", "5"))
    LOGIN_RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "300"))
    GOOGLE_MAPS_BROWSER_KEY = os.getenv("GOOGLE_MAPS_BROWSER_KEY", "")
    GOOGLE_MAPS_SERVER_KEY = os.getenv("GOOGLE_MAPS_SERVER_KEY", "")
    GOOGLE_GEOCODING_API_KEY = os.getenv(
        "GOOGLE_GEOCODING_API_KEY",
        os.getenv("GOOGLE_MAPS_SERVER_KEY", ""),
    )
    GOOGLE_ROUTES_API_KEY = os.getenv(
        "GOOGLE_ROUTES_API_KEY",
        os.getenv("GOOGLE_MAPS_SERVER_KEY", ""),
    )
    GOOGLE_PLACES_API_KEY = os.getenv(
        "GOOGLE_PLACES_API_KEY",
        os.getenv("GOOGLE_MAPS_SERVER_KEY", ""),
    )
    DISPATCHER_CONTACT_NAME = os.getenv("DISPATCHER_CONTACT_NAME", "Черговий диспетчер")
    DISPATCHER_CONTACT_PHONE = os.getenv("DISPATCHER_CONTACT_PHONE", "+380670000000")
    DISPATCHER_CONTACT_EMAIL = os.getenv("DISPATCHER_CONTACT_EMAIL", "dispatcher@fleet.local")
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://fleet_user:fleet_password@localhost:5432/fleet_db",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAP_STYLE_URL = os.getenv("MAP_STYLE_URL", "https://demotiles.maplibre.org/style.json")
    SIMULATION_INTERVAL_SECONDS = float(os.getenv("SIMULATION_INTERVAL_SECONDS", "0.333333"))
    SIMULATION_PERSIST_INTERVAL_SECONDS = float(
        os.getenv("SIMULATION_PERSIST_INTERVAL_SECONDS", "30")
    )
    TELEMETRY_RETENTION_MINUTES = int(os.getenv("TELEMETRY_RETENTION_MINUTES", "5"))
    TELEMETRY_CLEANUP_INTERVAL_SECONDS = float(
        os.getenv("TELEMETRY_CLEANUP_INTERVAL_SECONDS", "60")
    )
    ROAD_ALERTS_CACHE_SECONDS = int(os.getenv("ROAD_ALERTS_CACHE_SECONDS", "900"))
    ROUTE_WEATHER_CACHE_SECONDS = int(os.getenv("ROUTE_WEATHER_CACHE_SECONDS", "30"))
    ROUTE_RISK_CACHE_SECONDS = int(os.getenv("ROUTE_RISK_CACHE_SECONDS", "30"))
    ROUTE_RISK_ASSUMED_SPEED_KMH = float(
        os.getenv("ROUTE_RISK_ASSUMED_SPEED_KMH", "56")
    )
    EV_CRITICAL_CHARGE_PERCENT = float(
        os.getenv("EV_CRITICAL_CHARGE_PERCENT", "20")
    )
    AUTO_REROUTE_WEATHER_SCORE_THRESHOLD = int(
        os.getenv("AUTO_REROUTE_WEATHER_SCORE_THRESHOLD", "55")
    )
    AUTO_REROUTE_ROAD_ALERT_STATUSES = tuple(
        filter(
            None,
            [
                item.strip()
                for item in os.getenv(
                    "AUTO_REROUTE_ROAD_ALERT_STATUSES",
                    "closed,restricted",
                ).split(",")
            ],
        )
    )
    EXTERNAL_REQUESTS_VERIFY_SSL = os.getenv("EXTERNAL_REQUESTS_VERIFY_SSL", "0") == "1"
    ROUTE_DEVIATION_THRESHOLD_METERS = float(
        os.getenv("ROUTE_DEVIATION_THRESHOLD_METERS", "120")
    )
    AUTO_REROUTE_DEVIATION_DELAY_SECONDS = float(
        os.getenv("AUTO_REROUTE_DEVIATION_DELAY_SECONDS", "1")
    )
    AUTO_REROUTE_ENABLED = os.getenv("AUTO_REROUTE_ENABLED", "1") == "1"
    AUTO_REROUTE_COOLDOWN_SECONDS = float(
        os.getenv("AUTO_REROUTE_COOLDOWN_SECONDS", "45")
    )
