"""Adapt NeoWs approach events to the globe's object format."""

import hashlib
import math
from datetime import datetime, timedelta, timezone
from typing import Any


def asteroid_date_range() -> tuple[str, str]:
    today = datetime.now(timezone.utc).date()
    return today.isoformat(), (today + timedelta(days=7)).isoformat()


def parse_asteroid_feed(
    payload: Any, retrieved_at: datetime,
) -> tuple[list[dict], int] | None:
    """Return valid events and the rejected count, or None for an unusable feed."""
    groups = payload.get("near_earth_objects") if isinstance(payload, dict) else None
    if not isinstance(groups, dict):
        return None

    objects = []
    rejected = 0
    for date, items in groups.items():
        if not isinstance(items, list):
            rejected += 1
            continue
        for item in items:
            obj = _parse_event(date, item, retrieved_at)
            if obj is None:
                rejected += 1
            else:
                objects.append(obj)
    return objects, rejected


def _parse_event(date: str, item: Any, retrieved_at: datetime) -> dict | None:
    if not isinstance(item, dict):
        return None
    object_id = item.get("neo_reference_id") or item.get("id")
    if not isinstance(object_id, (str, int)) or isinstance(object_id, bool):
        return None

    approaches = item.get("close_approach_data")
    if not isinstance(approaches, list):
        return None

    for approach in approaches:
        if not isinstance(approach, dict):
            continue
        if approach.get("close_approach_date") != date or approach.get("orbiting_body") != "Earth":
            continue
        distance = _number(approach.get("miss_distance"), "kilometers")
        speed = _number(approach.get("relative_velocity"), "kilometers_per_second")
        if distance is not None and speed is not None:
            break
    else:
        return None

    object_id = str(object_id)
    name = item.get("name")
    estimated_diameter = item.get("estimated_diameter")
    diameter = _number(
        estimated_diameter.get("kilometers") if isinstance(estimated_diameter, dict) else None,
        "estimated_diameter_max",
    )
    # Stable placement for the globe, not an observed latitude or longitude.
    digest = hashlib.sha256(object_id.encode()).digest()
    unit = [int.from_bytes(digest[i:i + 4], "big") / (2**32 - 1) for i in (0, 4, 8)]
    obj = {
        "norad_id": object_id,
        "name": name if isinstance(name, str) and name else f"NASA {object_id}",
        "category": "asteroid",
        "altitude_km": round(max(15000, min(80000, distance / 1000))),
        "velocity_kms": speed,
        "latitude": round(unit[0] * 180 - 90, 2),
        "longitude": round(unit[1] * 360 - 180, 2),
        "inclination_deg": round(unit[2] * 180, 2),
        "period_min": 0,
        "operator": "N/A",
        "country": "N/A",
        "launch_date": "N/A",
        "mass_kg": "Unknown",
        "mission": "Near-Earth Object",
        "approach_date": date,
        "source": "nasa",
        "data_status": "live",
        "visualization_mode": "representative_compressed",
        "position_accuracy": "not_ephemeris",
        "position_mode": "representative",
        "real_miss_distance_km": round(distance),
        "retrieved_at": retrieved_at.isoformat(),
    }
    if diameter is not None:
        obj["diameter_km"] = diameter
    hazard = item.get("is_potentially_hazardous_asteroid")
    if isinstance(hazard, bool):
        obj["hazardous"] = hazard
    return obj


def _number(record: Any, key: str) -> float | None:
    value = record.get(key) if isinstance(record, dict) else None
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number >= 0 else None
