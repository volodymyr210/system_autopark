from ..extensions import db
from ..models import Driver, Vehicle
from ..security import validate_int, validate_string
from . import api_bp
from .resources import register_crud_routes

DRIVER_STATUS_OPTIONS = {"available", "on_trip", "on_break", "delay", "offline"}


def update_driver(driver: Driver, data: dict) -> None:
    if "full_name" in data:
        driver.full_name = validate_string(data["full_name"], "ПІБ", required=True, max_length=120)
    if "license_number" in data:
        driver.license_number = validate_string(data["license_number"], "Номер посвідчення", required=True, max_length=64)
    if "phone" in data and data["phone"] is not None:
        driver.phone = validate_string(data["phone"], "Телефон", max_length=32)

    if "status" in data and data["status"] is not None:
        status = str(data["status"]).strip()
        if status not in DRIVER_STATUS_OPTIONS:
            raise ValueError(f"Unsupported driver status: {status}")
        driver.status = status

    if "assigned_vehicle_id" in data:
        vehicle_id = data["assigned_vehicle_id"]
        if vehicle_id in (None, ""):
            driver.assigned_vehicle_id = None
        else:
            vehicle = db.session.get(Vehicle, validate_int(vehicle_id, "ID транспорту", required=True, minimum=1))
            if not vehicle:
                raise ValueError(f"Assigned vehicle not found: {vehicle_id}")
            driver.assigned_vehicle_id = vehicle.id

    if not (driver.full_name or "").strip():
        raise ValueError("Driver full name is required")
    if not (driver.license_number or "").strip():
        raise ValueError("Driver license number is required")


register_crud_routes(api_bp, Driver, "drivers", lambda item: item.to_dict(), update_driver)
