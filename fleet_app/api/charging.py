from ..models import ChargingStation
from ..security import validate_float, validate_latitude, validate_longitude, validate_string
from . import api_bp
from .resources import register_crud_routes


def update_station(station: ChargingStation, data: dict) -> None:
    if "name" in data:
        station.name = validate_string(data["name"], "Назва", required=True, max_length=120)
    if "latitude" in data:
        station.latitude = validate_latitude(data["latitude"])
    if "longitude" in data:
        station.longitude = validate_longitude(data["longitude"])
    if "connector_type" in data and data["connector_type"] is not None:
        station.connector_type = validate_string(data["connector_type"], "Конектор", max_length=64)
    if "power_kw" in data and data["power_kw"] not in (None, ""):
        station.power_kw = validate_float(data["power_kw"], "Потужність", minimum=0) or 0
    if "availability_status" in data and data["availability_status"] is not None:
        status = validate_string(data["availability_status"], "Статус", max_length=32)
        if status not in {"available", "busy", "maintenance"}:
            raise ValueError("Оберіть коректний статус зарядної станції.")
        station.availability_status = status
    if "latitude" in data or "longitude" in data:
        if station.latitude is not None and station.longitude is not None:
            station.update_geometry()


register_crud_routes(api_bp, ChargingStation, "charging-stations", lambda item: item.to_dict(), update_station)
