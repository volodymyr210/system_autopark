from ..models import Vehicle, VehicleStatus
from ..security import validate_float, validate_string
from . import api_bp
from .resources import register_crud_routes


def update_vehicle(vehicle: Vehicle, data: dict) -> None:
    if "registration_number" in data:
        vehicle.registration_number = validate_string(data["registration_number"], "Держ. номер", required=True, max_length=32)
    if "model" in data:
        vehicle.model = validate_string(data["model"], "Модель", required=True, max_length=120)
    if "category" in data and data["category"] is not None:
        vehicle.category = validate_string(data["category"], "Категорія", max_length=50)
    if "fuel_type" in data and data["fuel_type"] is not None:
        fuel_type = validate_string(data["fuel_type"], "Тип пального", max_length=30)
        if fuel_type not in {"diesel", "petrol", "electric"}:
            raise ValueError("Оберіть коректний тип пального.")
        vehicle.fuel_type = fuel_type
    if "battery_capacity_kwh" in data and data["battery_capacity_kwh"] not in (None, ""):
        vehicle.battery_capacity_kwh = validate_float(data["battery_capacity_kwh"], "Батарея", minimum=0)
    if "odometer_km" in data and data["odometer_km"] not in (None, ""):
        vehicle.odometer_km = validate_float(data["odometer_km"], "Пробіг", minimum=0) or 0
    if data.get("status"):
        vehicle.status = VehicleStatus(data["status"])


register_crud_routes(api_bp, Vehicle, "vehicles", lambda item: item.to_dict(), update_vehicle)
