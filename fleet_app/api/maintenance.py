from datetime import datetime

from ..models import MaintenanceRecord, MaintenanceStatus, utcnow
from ..security import validate_int, validate_string
from . import api_bp
from .resources import register_crud_routes


def update_maintenance(item: MaintenanceRecord, data: dict) -> None:
    if "vehicle_id" in data and data["vehicle_id"] is not None:
        item.vehicle_id = validate_int(data["vehicle_id"], "ID транспорту", required=True, minimum=1)
    if "service_type" in data:
        item.service_type = validate_string(data["service_type"], "Тип сервісу", required=True, max_length=120)
    if "notes" in data and data["notes"] is not None:
        item.notes = validate_string(data["notes"], "Примітки", max_length=255)
    if "due_date" in data:
        if data["due_date"]:
            item.due_date = datetime.fromisoformat(data["due_date"])
    if data.get("status"):
        item.status = MaintenanceStatus(data["status"])
        if item.status == MaintenanceStatus.COMPLETED:
            item.completed_at = utcnow()
        else:
            item.completed_at = None
    elif "completed_at" in data and data["completed_at"]:
        item.completed_at = datetime.fromisoformat(data["completed_at"])


register_crud_routes(api_bp, MaintenanceRecord, "maintenance", lambda item: item.to_dict(), update_maintenance)
