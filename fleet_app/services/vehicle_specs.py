from __future__ import annotations


VEHICLE_PROFILES = {
    "ford transit": {
        "speed_range": (28.0, 72.0),
        "fuel_consumption_l_100km": 10.8,
        "tank_capacity_l": 70.0,
    },
    "mercedes sprinter": {
        "speed_range": (25.0, 78.0),
        "fuel_consumption_l_100km": 11.9,
        "tank_capacity_l": 75.0,
    },
    "nissan leaf": {
        "speed_range": (18.0, 68.0),
        "energy_consumption_kwh_100km": 17.8,
    },
}


def resolve_vehicle_profile(vehicle) -> dict:
    model = (getattr(vehicle, "model", "") or "").lower()
    fuel_type = getattr(vehicle, "fuel_type", "")
    for key, profile in VEHICLE_PROFILES.items():
        if key in model:
            return profile
    if fuel_type == "electric":
        return {"speed_range": (18.0, 65.0), "energy_consumption_kwh_100km": 18.5}
    return {"speed_range": (25.0, 75.0), "fuel_consumption_l_100km": 10.5, "tank_capacity_l": 65.0}


def tank_capacity_liters(vehicle) -> float | None:
    profile = resolve_vehicle_profile(vehicle)
    return profile.get("tank_capacity_l")


def fuel_liters_from_percent(vehicle, fuel_level_percent: float | None) -> float | None:
    if fuel_level_percent is None or getattr(vehicle, "fuel_type", "") == "electric":
        return None
    tank_capacity = tank_capacity_liters(vehicle)
    if not tank_capacity:
        return None
    return round(max(0.0, tank_capacity * fuel_level_percent / 100.0), 2)
