from flask import jsonify, request
from flask_jwt_extended import jwt_required
from sqlalchemy.exc import IntegrityError, StatementError

from ..extensions import db
from ..models import Driver, EmergencyIncident, MaintenanceRecord, Route, RouteStatus, Telemetry, User, Vehicle
from ..security import audit_event, security_logger
from ..utils import role_required


def format_integrity_error(error: IntegrityError) -> str:
    details = " ".join(
        str(part)
        for part in [getattr(error, "orig", None), getattr(error, "statement", None), getattr(error, "params", None)]
        if part
    ).lower()
    if "foreignkeyviolation" in details or "foreign key constraint" in details:
        return "Пов'язаний запис не знайдено. Перевірте вказані ID."
    if "unique" in details or "duplicate key" in details:
        return "Запис із таким унікальним значенням уже існує."
    if "not-null" in details or "null value" in details:
        return "Заповніть усі обов'язкові поля."
    return "Не вдалося зберегти запис через некоректні або пов'язані дані."


def prepare_item_for_delete(item) -> None:
    if isinstance(item, Route):
        if item.status == RouteStatus.IN_PROGRESS:
            raise ValueError("Маршрут у русі не можна видалити. Спочатку завершіть або скасуйте його.")
        Telemetry.query.filter(Telemetry.route_id == item.id).update(
            {Telemetry.route_id: None},
            synchronize_session=False,
        )
        EmergencyIncident.query.filter(EmergencyIncident.route_id == item.id).update(
            {EmergencyIncident.route_id: None},
            synchronize_session=False,
        )
        return

    if isinstance(item, Driver):
        User.query.filter(User.driver_id == item.id).update(
            {User.driver_id: None},
            synchronize_session=False,
        )
        Route.query.filter(Route.driver_id == item.id).update(
            {Route.driver_id: None},
            synchronize_session=False,
        )
        EmergencyIncident.query.filter(EmergencyIncident.driver_id == item.id).delete(
            synchronize_session=False,
        )
        return

    if isinstance(item, Vehicle):
        route_ids = [
            route_id
            for (route_id,) in db.session.query(Route.id).filter(Route.vehicle_id == item.id).all()
        ]
        Driver.query.filter(Driver.assigned_vehicle_id == item.id).update(
            {Driver.assigned_vehicle_id: None},
            synchronize_session=False,
        )
        EmergencyIncident.query.filter(EmergencyIncident.vehicle_id == item.id).update(
            {EmergencyIncident.vehicle_id: None},
            synchronize_session=False,
        )
        if route_ids:
            EmergencyIncident.query.filter(EmergencyIncident.route_id.in_(route_ids)).update(
                {EmergencyIncident.route_id: None},
                synchronize_session=False,
            )
        Telemetry.query.filter(Telemetry.vehicle_id == item.id).delete(synchronize_session=False)
        MaintenanceRecord.query.filter(MaintenanceRecord.vehicle_id == item.id).delete(
            synchronize_session=False,
        )
        if route_ids:
            Route.query.filter(Route.id.in_(route_ids)).delete(synchronize_session=False)


def register_crud_routes(
    blueprint,
    model,
    endpoint: str,
    serializer,
    updater,
    admin_only_delete: bool = True,
):
    list_url = f"/{endpoint}"
    item_url = f"/{endpoint}/<int:item_id>"

    @blueprint.get(list_url, endpoint=f"list_{endpoint}")
    @jwt_required()
    @role_required("admin", "dispatcher")
    def list_items():
        return jsonify([serializer(item) for item in model.query.all()])

    @blueprint.post(list_url, endpoint=f"create_{endpoint}")
    @jwt_required()
    @role_required("admin", "dispatcher")
    def create_item():
        item = model()
        try:
            updater(item, request.get_json(silent=True) or {})
            db.session.add(item)
            db.session.commit()
        except ValueError as error:
            db.session.rollback()
            return jsonify({"error": str(error)}), 400
        except StatementError:
            db.session.rollback()
            security_logger.exception("create_statement_error endpoint=%s", endpoint)
            return jsonify({"error": "Некоректні дані для збереження."}), 400
        except IntegrityError as error:
            db.session.rollback()
            return jsonify({"error": format_integrity_error(error)}), 409
        audit_event("crud.create", target=endpoint, target_id=getattr(item, "id", None))
        return jsonify(serializer(item)), 201

    @blueprint.get(item_url, endpoint=f"get_{endpoint}")
    @jwt_required()
    @role_required("admin", "dispatcher")
    def get_item(item_id: int):
        item = db.session.get(model, item_id)
        if not item:
            return jsonify({"error": "Запис не знайдено."}), 404
        return jsonify(serializer(item))

    @blueprint.put(item_url, endpoint=f"update_{endpoint}")
    @jwt_required()
    @role_required("admin", "dispatcher")
    def update_item(item_id: int):
        item = db.session.get(model, item_id)
        if not item:
            return jsonify({"error": "Запис не знайдено."}), 404
        try:
            updater(item, request.get_json(silent=True) or {})
            db.session.commit()
        except ValueError as error:
            db.session.rollback()
            return jsonify({"error": str(error)}), 400
        except StatementError:
            db.session.rollback()
            security_logger.exception("update_statement_error endpoint=%s item_id=%s", endpoint, item_id)
            return jsonify({"error": "Некоректні дані для збереження."}), 400
        except IntegrityError as error:
            db.session.rollback()
            return jsonify({"error": format_integrity_error(error)}), 409
        audit_event("crud.update", target=endpoint, target_id=item.id)
        return jsonify(serializer(item))

    delete_decorator = role_required("admin") if admin_only_delete else (lambda fn: fn)

    @blueprint.delete(item_url, endpoint=f"delete_{endpoint}")
    @jwt_required()
    @delete_decorator
    def delete_item(item_id: int):
        item = db.session.get(model, item_id)
        if not item:
            return jsonify({"error": "Запис не знайдено."}), 404
        try:
            prepare_item_for_delete(item)
            target_id = item.id
            db.session.delete(item)
            db.session.commit()
        except ValueError as error:
            db.session.rollback()
            return jsonify({"error": str(error)}), 409
        except IntegrityError as error:
            db.session.rollback()
            security_logger.exception("delete_integrity_error endpoint=%s item_id=%s", endpoint, item_id)
            return jsonify({"error": format_integrity_error(error)}), 409
        audit_event("crud.delete", target=endpoint, target_id=target_id)
        return jsonify({"status": "deleted"})
