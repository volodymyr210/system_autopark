from __future__ import annotations

from datetime import timedelta

from ..extensions import db
from ..models import (
    ChargingStation,
    Driver,
    EmergencyIncident,
    MaintenanceRecord,
    MaintenanceStatus,
    Route,
    RouteStatus,
    Telemetry,
    User,
    UserRole,
    Vehicle,
    VehicleStatus,
    maintenance_default_due_date,
    utcnow,
)
from .telemetry import create_telemetry


def seed_data() -> None:
    if User.query.first():
        cleanup_demo_artifacts()
        ensure_charging_station_network()
        ensure_driver_accounts()
        return

    admin = User(username="admin", email="admin@fleet.local", role=UserRole.ADMIN)
    admin.set_password("admin123")
    dispatcher = User(username="dispatcher", email="dispatcher@fleet.local", role=UserRole.DISPATCHER)
    dispatcher.set_password("dispatcher123")
    db.session.add_all([admin, dispatcher])

    vehicles = [
        Vehicle(
            registration_number="AA1234EV",
            model="Ford Transit",
            category="cargo",
            fuel_type="diesel",
            odometer_km=12450,
            status=VehicleStatus.IDLE,
        ),
        Vehicle(
            registration_number="BC5678EE",
            model="Nissan Leaf",
            category="electric",
            fuel_type="electric",
            battery_capacity_kwh=62,
            odometer_km=8020,
            status=VehicleStatus.IDLE,
        ),
        Vehicle(
            registration_number="KA9012BX",
            model="Mercedes Sprinter",
            category="service",
            fuel_type="diesel",
            odometer_km=22130,
            status=VehicleStatus.IDLE,
        ),
    ]
    for vehicle, lat, lon in [
        (vehicles[0], 50.4501, 30.5234),
        (vehicles[1], 50.4547, 30.5238),
        (vehicles[2], 50.4475, 30.5147),
    ]:
        vehicle.update_position(lat, lon)
    db.session.add_all(vehicles)
    db.session.flush()

    drivers = [
        Driver(full_name="Р†РІР°РЅ РџРµС‚СЂРµРЅРєРѕ", license_number="DRV001234", phone="+380671112233", assigned_vehicle_id=vehicles[0].id),
        Driver(full_name="РћР»РµРЅР° РљРѕРІР°Р»СЊ", license_number="DRV001235", phone="+380672224455", assigned_vehicle_id=vehicles[1].id),
        Driver(full_name="РњР°РєСЃРёРј Р‘РѕРЅРґР°СЂ", license_number="DRV001236", phone="+380673336677", assigned_vehicle_id=vehicles[2].id),
    ]
    db.session.add_all(drivers)
    db.session.flush()

    routes = [
        Route(
            name="РљРёС—РІ Р¦РµРЅС‚СЂ - Р‘РѕСЂРёСЃРїС–Р»СЊ",
            vehicle_id=vehicles[0].id,
            driver_id=drivers[0].id,
            origin_name="РљРёС—РІ Р¦РµРЅС‚СЂ",
            destination_name="Р‘РѕСЂРёСЃРїС–Р»СЊ",
            start_latitude=50.4501,
            start_longitude=30.5234,
            end_latitude=50.3450,
            end_longitude=30.8947,
            planned_distance_km=36.5,
            planned_start_at=utcnow(),
            planned_end_at=utcnow() + timedelta(hours=1),
            status=RouteStatus.PLANNED,
        ),
        Route(
            name="РџРѕРґС–Р» - РўСЂРѕС”С‰РёРЅР°",
            vehicle_id=vehicles[1].id,
            driver_id=drivers[1].id,
            origin_name="РџРѕРґС–Р»",
            destination_name="РўСЂРѕС”С‰РёРЅР°",
            start_latitude=50.4672,
            start_longitude=30.5150,
            end_latitude=50.5153,
            end_longitude=30.6056,
            planned_distance_km=17.8,
            planned_start_at=utcnow(),
            planned_end_at=utcnow() + timedelta(minutes=50),
            status=RouteStatus.PLANNED,
        ),
    ]
    for route in routes:
        route.update_geometry()
    db.session.add_all(routes)

    maintenance = [
        MaintenanceRecord(
            vehicle_id=vehicles[0].id,
            service_type="Р—Р°РјС–РЅР° РјР°СЃР»Р°",
            due_date=maintenance_default_due_date(7),
            status=MaintenanceStatus.SCHEDULED,
            notes="РџР»Р°РЅРѕРІРµ РўРћ РїС–СЃР»СЏ 13 000 РєРј",
        ),
        MaintenanceRecord(
            vehicle_id=vehicles[2].id,
            service_type="РџРµСЂРµРІС–СЂРєР° РіР°Р»СЊРј",
            due_date=maintenance_default_due_date(-2),
            status=MaintenanceStatus.OVERDUE,
            notes="РўРµСЂРјС–РЅРѕРІР° РїРµСЂРµРІС–СЂРєР° РїРµСЂРµРґ РЅР°СЃС‚СѓРїРЅРёРј РІРёС—Р·РґРѕРј",
        ),
    ]
    db.session.add_all(maintenance)
    db.session.commit()

    ensure_charging_station_network()

    create_telemetry(
        {
            "vehicle_id": vehicles[0].id,
            "route_id": routes[0].id,
            "latitude": 50.4501,
            "longitude": 30.5234,
            "speed_kmh": 0,
            "fuel_level_percent": 86.0,
            "engine_temperature_c": 68.0,
            "event_type": "seed",
        }
    )
    create_telemetry(
        {
            "vehicle_id": vehicles[1].id,
            "route_id": routes[1].id,
            "latitude": 50.4672,
            "longitude": 30.515,
            "speed_kmh": 0,
            "fuel_level_percent": 16.0,
            "battery_level_percent": 16.0,
            "event_type": "seed",
        }
    )
    ensure_driver_accounts()


def cleanup_demo_artifacts() -> None:
    demo_events = [
        "demo_seed",
        "chaos_demo_seed",
        "ev_low_charge_demo",
        "off_route_demo",
        "chaos_off_route",
    ]
    demo_vehicle = Vehicle.query.filter_by(registration_number="DE9999CH").first()
    demo_driver = Driver.query.filter_by(license_number="DRVCHAOS01").first()
    demo_user = User.query.filter(
        (User.username == "chaosdriver") | (User.email == "chaosdriver@fleet.local")
    ).first()
    demo_vehicle_id = demo_vehicle.id if demo_vehicle else None
    demo_driver_id = demo_driver.id if demo_driver else None
    demo_route_ids = [
        route_id
        for (route_id,) in db.session.query(Route.id)
        .filter(
            (Route.driver_id == demo_driver_id if demo_driver_id is not None else db.false())
            | (Route.vehicle_id == demo_vehicle_id if demo_vehicle_id is not None else db.false())
        )
        .all()
    ]

    Telemetry.query.filter(Telemetry.event_type.in_(demo_events)).delete(synchronize_session=False)
    if demo_vehicle_id is not None:
        Telemetry.query.filter(Telemetry.vehicle_id == demo_vehicle_id).delete(synchronize_session=False)
        MaintenanceRecord.query.filter(MaintenanceRecord.vehicle_id == demo_vehicle_id).delete(synchronize_session=False)
    if demo_route_ids:
        Telemetry.query.filter(Telemetry.route_id.in_(demo_route_ids)).delete(synchronize_session=False)
    EmergencyIncident.query.filter(
        (EmergencyIncident.driver_id == demo_driver_id if demo_driver_id is not None else db.false())
        | (EmergencyIncident.vehicle_id == demo_vehicle_id if demo_vehicle_id is not None else db.false())
        | (EmergencyIncident.route_id.in_(demo_route_ids) if demo_route_ids else db.false())
    ).delete(synchronize_session=False)

    if demo_driver_id is not None:
        Route.query.filter(Route.driver_id == demo_driver_id).delete(synchronize_session=False)
    if demo_vehicle_id is not None:
        Route.query.filter(Route.vehicle_id == demo_vehicle_id).delete(synchronize_session=False)

    if demo_user:
        User.query.filter_by(id=demo_user.id).delete(synchronize_session=False)
    if demo_driver_id is not None:
        Driver.query.filter_by(id=demo_driver_id).delete(synchronize_session=False)
    if demo_vehicle_id is not None:
        Vehicle.query.filter_by(id=demo_vehicle_id).delete(synchronize_session=False)

    db.session.commit()


def ensure_charging_station_network() -> None:
    stations = [
        {
            "name": "Електрохаб Печерськ",
            "latitude": 50.4270,
            "longitude": 30.5380,
            "connector_type": "CCS",
            "power_kw": 120,
            "availability_status": "available",
        },
        {
            "name": "Електрохаб Лівобережна",
            "latitude": 50.4512,
            "longitude": 30.5983,
            "connector_type": "CCS",
            "power_kw": 80,
            "availability_status": "available",
        },
        {
            "name": "Зарядний хаб Львів Центр",
            "latitude": 49.8419,
            "longitude": 24.0315,
            "connector_type": "Type 2 / CCS",
            "power_kw": 90,
            "availability_status": "available",
        },
        {
            "name": "Зарядний хаб Одеса Порт",
            "latitude": 46.4825,
            "longitude": 30.7233,
            "connector_type": "CCS",
            "power_kw": 100,
            "availability_status": "busy",
        },
        {
            "name": "Зарядний хаб Дніпро Січеславська",
            "latitude": 48.4647,
            "longitude": 35.0462,
            "connector_type": "CCS / CHAdeMO",
            "power_kw": 120,
            "availability_status": "available",
        },
        {
            "name": "Зарядний хаб Харків Наукова",
            "latitude": 49.9935,
            "longitude": 36.2304,
            "connector_type": "Type 2",
            "power_kw": 70,
            "availability_status": "maintenance",
        },
        {
            "name": "Зарядний хаб Вінниця Поділля",
            "latitude": 49.2331,
            "longitude": 28.4682,
            "connector_type": "CCS",
            "power_kw": 80,
            "availability_status": "available",
        },
        {
            "name": "Зарядний хаб Івано-Франківськ Центр",
            "latitude": 48.9226,
            "longitude": 24.7111,
            "connector_type": "Type 2 / CCS",
            "power_kw": 75,
            "availability_status": "available",
        },
        {
            "name": "Зарядний хаб Ужгород Собранецька",
            "latitude": 48.6208,
            "longitude": 22.2879,
            "connector_type": "CCS / Type 2",
            "power_kw": 90,
            "availability_status": "available",
        },
        {
            "name": "Зарядний хаб Тернопіль Центр",
            "latitude": 49.5535,
            "longitude": 25.5948,
            "connector_type": "CCS",
            "power_kw": 80,
            "availability_status": "available",
        },
        {
            "name": "Зарядний хаб Полтава Європейська",
            "latitude": 49.5883,
            "longitude": 34.5514,
            "connector_type": "CCS / CHAdeMO",
            "power_kw": 100,
            "availability_status": "busy",
        },
        {
            "name": "Зарядний хаб Запоріжжя Соборний",
            "latitude": 47.8388,
            "longitude": 35.1396,
            "connector_type": "CCS",
            "power_kw": 120,
            "availability_status": "available",
        },
        {
            "name": "Зарядний хаб Чернігів Перемоги",
            "latitude": 51.4982,
            "longitude": 31.2893,
            "connector_type": "Type 2",
            "power_kw": 60,
            "availability_status": "available",
        },
        {
            "name": "Зарядний хаб Луцьк Волі",
            "latitude": 50.7472,
            "longitude": 25.3254,
            "connector_type": "CCS / Type 2",
            "power_kw": 70,
            "availability_status": "available",
        },
    ]

    for station_data in stations:
        station = ChargingStation.query.filter_by(name=station_data["name"]).first()
        if not station:
            station = ChargingStation(name=station_data["name"])
            db.session.add(station)
        station.latitude = station_data["latitude"]
        station.longitude = station_data["longitude"]
        station.connector_type = station_data["connector_type"]
        station.power_kw = station_data["power_kw"]
        station.availability_status = station_data["availability_status"]
        station.update_geometry()

    db.session.commit()

def ensure_driver_accounts() -> None:
    drivers = Driver.query.order_by(Driver.id.asc()).all()
    for index, driver in enumerate(drivers, start=1):
        linked_user = User.query.filter_by(driver_id=driver.id).first()
        if linked_user:
            if linked_user.role != UserRole.DRIVER:
                linked_user.role = UserRole.DRIVER
            continue

        username = f"driver{index}"
        email = f"driver{index}@fleet.local"
        existing_user = User.query.filter((User.username == username) | (User.email == email)).first()
        if existing_user:
            existing_user.driver_id = driver.id
            existing_user.role = UserRole.DRIVER
            continue

        user = User(
            username=username,
            email=email,
            role=UserRole.DRIVER,
            driver_id=driver.id,
        )
        user.set_password("driver123")
        db.session.add(user)

    db.session.commit()






