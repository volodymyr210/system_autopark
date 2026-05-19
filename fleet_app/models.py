from __future__ import annotations

from datetime import datetime, timedelta, timezone
from enum import Enum

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKTElement
from sqlalchemy import Enum as SqlEnum
from sqlalchemy.orm import Mapped, foreign, mapped_column, relationship
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db
from .services.vehicle_specs import fuel_liters_from_percent


class UserRole(str, Enum):
    ADMIN = "admin"
    DISPATCHER = "dispatcher"
    DRIVER = "driver"


class VehicleStatus(str, Enum):
    ACTIVE = "active"
    IDLE = "idle"
    MAINTENANCE = "maintenance"
    OFFLINE = "offline"


class RouteStatus(str, Enum):
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class MaintenanceStatus(str, Enum):
    SCHEDULED = "scheduled"
    OVERDUE = "overdue"
    COMPLETED = "completed"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SerializerMixin:
    def to_dict(self) -> dict:
        raise NotImplementedError


class User(db.Model, SerializerMixin):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(db.String(80), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(db.String(120), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(db.String(255), nullable=False)
    driver_id: Mapped[int | None] = mapped_column(db.Integer, index=True)
    role: Mapped[UserRole] = mapped_column(
        SqlEnum(UserRole, name="user_role"),
        default=UserRole.DISPATCHER,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    driver = relationship(
        "Driver",
        primaryjoin="foreign(User.driver_id) == Driver.id",
        uselist=False,
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "driver_id": self.driver_id,
            "role": self.role.value,
            "created_at": self.created_at.isoformat(),
        }


class Driver(db.Model, SerializerMixin):
    __tablename__ = "drivers"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(db.String(120), nullable=False, index=True)
    license_number: Mapped[str] = mapped_column(db.String(64), unique=True, nullable=False)
    phone: Mapped[str | None] = mapped_column(db.String(32))
    status: Mapped[str] = mapped_column(db.String(32), default="available", nullable=False)
    assigned_vehicle_id: Mapped[int | None] = mapped_column(db.ForeignKey("vehicles.id"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    assigned_vehicle = relationship("Vehicle", back_populates="drivers", foreign_keys=[assigned_vehicle_id])
    routes = relationship("Route", back_populates="driver")
    user_accounts = relationship(
        "User",
        primaryjoin="foreign(User.driver_id) == Driver.id",
        viewonly=True,
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "license_number": self.license_number,
            "phone": self.phone,
            "status": self.status,
            "assigned_vehicle_id": self.assigned_vehicle_id,
            "created_at": self.created_at.isoformat(),
        }


class Vehicle(db.Model, SerializerMixin):
    __tablename__ = "vehicles"

    id: Mapped[int] = mapped_column(primary_key=True)
    registration_number: Mapped[str] = mapped_column(db.String(32), unique=True, nullable=False, index=True)
    model: Mapped[str] = mapped_column(db.String(120), nullable=False)
    category: Mapped[str] = mapped_column(db.String(50), default="van", nullable=False)
    fuel_type: Mapped[str] = mapped_column(db.String(30), default="diesel", nullable=False)
    battery_capacity_kwh: Mapped[float | None] = mapped_column(db.Float)
    odometer_km: Mapped[float] = mapped_column(db.Float, default=0.0, nullable=False)
    status: Mapped[VehicleStatus] = mapped_column(
        SqlEnum(VehicleStatus, name="vehicle_status"),
        default=VehicleStatus.IDLE,
        nullable=False,
        index=True,
    )
    current_latitude: Mapped[float | None] = mapped_column(db.Float)
    current_longitude: Mapped[float | None] = mapped_column(db.Float)
    current_position = db.Column(Geometry(geometry_type="POINT", srid=4326))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    telemetry_records = relationship("Telemetry", back_populates="vehicle", cascade="all, delete-orphan")
    routes = relationship("Route", back_populates="vehicle", cascade="all, delete-orphan")
    maintenance_records = relationship(
        "MaintenanceRecord", back_populates="vehicle", cascade="all, delete-orphan"
    )
    drivers = relationship("Driver", back_populates="assigned_vehicle", foreign_keys=[Driver.assigned_vehicle_id])

    def update_position(self, latitude: float | None, longitude: float | None) -> None:
        self.current_latitude = latitude
        self.current_longitude = longitude
        self.current_position = (
            None
            if latitude is None or longitude is None
            else WKTElement(f"POINT({longitude} {latitude})", srid=4326)
        )

    def to_dict(self) -> dict:
        latest = None
        if self.telemetry_records:
            latest = max(self.telemetry_records, key=lambda item: item.timestamp).to_dict()
        return {
            "id": self.id,
            "registration_number": self.registration_number,
            "model": self.model,
            "category": self.category,
            "fuel_type": self.fuel_type,
            "battery_capacity_kwh": self.battery_capacity_kwh,
            "odometer_km": self.odometer_km,
            "status": self.status.value,
            "current_latitude": self.current_latitude,
            "current_longitude": self.current_longitude,
            "fuel_level_liters": latest.get("fuel_level_liters") if latest else None,
            "energy_unit": "%" if self.fuel_type == "electric" else "L",
            "created_at": self.created_at.isoformat(),
            "latest_telemetry": latest,
        }


class Route(db.Model, SerializerMixin):
    __tablename__ = "routes"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(db.String(120), nullable=False)
    vehicle_id: Mapped[int] = mapped_column(db.ForeignKey("vehicles.id"), nullable=False, index=True)
    driver_id: Mapped[int | None] = mapped_column(db.ForeignKey("drivers.id"), index=True)
    origin_name: Mapped[str] = mapped_column(db.String(120), nullable=False)
    destination_name: Mapped[str] = mapped_column(db.String(120), nullable=False)
    start_latitude: Mapped[float] = mapped_column(db.Float, nullable=False)
    start_longitude: Mapped[float] = mapped_column(db.Float, nullable=False)
    end_latitude: Mapped[float] = mapped_column(db.Float, nullable=False)
    end_longitude: Mapped[float] = mapped_column(db.Float, nullable=False)
    planned_distance_km: Mapped[float] = mapped_column(db.Float, default=0.0, nullable=False)
    planned_start_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    planned_end_at: Mapped[datetime | None] = mapped_column()
    status: Mapped[RouteStatus] = mapped_column(
        SqlEnum(RouteStatus, name="route_status"),
        default=RouteStatus.PLANNED,
        nullable=False,
        index=True,
    )
    geometry = db.Column(Geometry(geometry_type="LINESTRING", srid=4326))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    vehicle = relationship("Vehicle", back_populates="routes")
    driver = relationship("Driver", back_populates="routes")

    def update_geometry(self) -> None:
        self.geometry = WKTElement(
            (
                f"LINESTRING({self.start_longitude} {self.start_latitude}, "
                f"{self.end_longitude} {self.end_latitude})"
            ),
            srid=4326,
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "vehicle_id": self.vehicle_id,
            "vehicle_registration": self.vehicle.registration_number if self.vehicle else None,
            "driver_id": self.driver_id,
            "driver_name": self.driver.full_name if self.driver else None,
            "origin_name": self.origin_name,
            "destination_name": self.destination_name,
            "start_latitude": self.start_latitude,
            "start_longitude": self.start_longitude,
            "end_latitude": self.end_latitude,
            "end_longitude": self.end_longitude,
            "planned_distance_km": self.planned_distance_km,
            "planned_start_at": self.planned_start_at.isoformat(),
            "planned_end_at": self.planned_end_at.isoformat() if self.planned_end_at else None,
            "status": self.status.value,
            "created_at": self.created_at.isoformat(),
        }


class Telemetry(db.Model, SerializerMixin):
    __tablename__ = "telemetry"

    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(db.ForeignKey("vehicles.id"), nullable=False, index=True)
    route_id: Mapped[int | None] = mapped_column(db.ForeignKey("routes.id"), index=True)
    timestamp: Mapped[datetime] = mapped_column(default=utcnow, nullable=False, index=True)
    latitude: Mapped[float] = mapped_column(db.Float, nullable=False)
    longitude: Mapped[float] = mapped_column(db.Float, nullable=False)
    speed_kmh: Mapped[float] = mapped_column(db.Float, default=0.0, nullable=False)
    fuel_level_percent: Mapped[float] = mapped_column(db.Float, default=100.0, nullable=False)
    engine_temperature_c: Mapped[float | None] = mapped_column(db.Float)
    battery_level_percent: Mapped[float | None] = mapped_column(db.Float)
    heading_degrees: Mapped[float | None] = mapped_column(db.Float)
    event_type: Mapped[str] = mapped_column(db.String(64), default="telemetry", nullable=False, index=True)
    notes: Mapped[str | None] = mapped_column(db.String(255))
    position = db.Column(Geometry(geometry_type="POINT", srid=4326))

    vehicle = relationship("Vehicle", back_populates="telemetry_records")

    def update_geometry(self) -> None:
        self.position = WKTElement(f"POINT({self.longitude} {self.latitude})", srid=4326)

    def to_dict(self) -> dict:
        fuel_level_liters = fuel_liters_from_percent(self.vehicle, self.fuel_level_percent) if self.vehicle else None
        return {
            "id": self.id,
            "vehicle_id": self.vehicle_id,
            "vehicle_registration": self.vehicle.registration_number if self.vehicle else None,
            "route_id": self.route_id,
            "timestamp": self.timestamp.isoformat(),
            "latitude": self.latitude,
            "longitude": self.longitude,
            "speed_kmh": self.speed_kmh,
            "fuel_level_percent": self.fuel_level_percent,
            "fuel_level_liters": fuel_level_liters,
            "engine_temperature_c": self.engine_temperature_c,
            "battery_level_percent": self.battery_level_percent,
            "heading_degrees": self.heading_degrees,
            "event_type": self.event_type,
            "notes": self.notes,
        }


class EmergencyIncident(db.Model, SerializerMixin):
    __tablename__ = "emergency_incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    driver_id: Mapped[int] = mapped_column(db.ForeignKey("drivers.id"), nullable=False, index=True)
    vehicle_id: Mapped[int | None] = mapped_column(db.ForeignKey("vehicles.id"), index=True)
    route_id: Mapped[int | None] = mapped_column(db.ForeignKey("routes.id"), index=True)
    incident_type: Mapped[str] = mapped_column(db.String(32), default="sos", nullable=False, index=True)
    severity: Mapped[str] = mapped_column(db.String(16), default="critical", nullable=False, index=True)
    status: Mapped[str] = mapped_column(db.String(24), default="new", nullable=False, index=True)
    message: Mapped[str | None] = mapped_column(db.String(500))
    latitude: Mapped[float | None] = mapped_column(db.Float)
    longitude: Mapped[float | None] = mapped_column(db.Float)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False, index=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column()
    resolved_at: Mapped[datetime | None] = mapped_column()

    driver = relationship("Driver")
    vehicle = relationship("Vehicle")
    route = relationship("Route")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "driver_id": self.driver_id,
            "driver_name": self.driver.full_name if self.driver else None,
            "vehicle_id": self.vehicle_id,
            "vehicle_registration": self.vehicle.registration_number if self.vehicle else None,
            "route_id": self.route_id,
            "route_name": self.route.name if self.route else None,
            "incident_type": self.incident_type,
            "severity": self.severity,
            "status": self.status,
            "message": self.message,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "created_at": self.created_at.isoformat(),
            "acknowledged_at": self.acknowledged_at.isoformat() if self.acknowledged_at else None,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
        }


class MaintenanceRecord(db.Model, SerializerMixin):
    __tablename__ = "maintenance_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(db.ForeignKey("vehicles.id"), nullable=False, index=True)
    service_type: Mapped[str] = mapped_column(db.String(120), nullable=False)
    due_date: Mapped[datetime] = mapped_column(nullable=False, index=True)
    status: Mapped[MaintenanceStatus] = mapped_column(
        SqlEnum(MaintenanceStatus, name="maintenance_status"),
        default=MaintenanceStatus.SCHEDULED,
        nullable=False,
        index=True,
    )
    notes: Mapped[str | None] = mapped_column(db.String(255))
    completed_at: Mapped[datetime | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    vehicle = relationship("Vehicle", back_populates="maintenance_records")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "vehicle_id": self.vehicle_id,
            "service_type": self.service_type,
            "due_date": self.due_date.isoformat(),
            "status": self.status.value,
            "notes": self.notes,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "created_at": self.created_at.isoformat(),
        }


class ChargingStation(db.Model, SerializerMixin):
    __tablename__ = "charging_stations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(db.String(120), nullable=False)
    latitude: Mapped[float] = mapped_column(db.Float, nullable=False)
    longitude: Mapped[float] = mapped_column(db.Float, nullable=False)
    connector_type: Mapped[str] = mapped_column(db.String(64), default="CCS", nullable=False)
    power_kw: Mapped[float] = mapped_column(db.Float, default=50.0, nullable=False)
    availability_status: Mapped[str] = mapped_column(db.String(32), default="available", nullable=False)
    location = db.Column(Geometry(geometry_type="POINT", srid=4326))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    def update_geometry(self) -> None:
        self.location = WKTElement(f"POINT({self.longitude} {self.latitude})", srid=4326)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "connector_type": self.connector_type,
            "power_kw": self.power_kw,
            "availability_status": self.availability_status,
            "created_at": self.created_at.isoformat(),
        }


def maintenance_default_due_date(days: int = 30) -> datetime:
    return utcnow() + timedelta(days=days)
