from fastapi import APIRouter, Query
from services.keeptrack import (
    classify_object_type,
    configured_object_limit,
    fetch_catalogue,
    has_valid_tle,
    MAX_ORBITAL_OBJECTS,
    select_balanced_records,
)
from services.asteroid_feed import asteroid_date_range, parse_asteroid_feed
from services.nasa import fetch_asteroid_feed
from services.sgp4_service import propagate_tle
from routers.metrics import record_call, record_latency, record_data_count, record_error
from datetime import datetime, timezone
from sgp4.alpha5 import from_alpha5
import math
import time
import asyncio

router = APIRouter(prefix="/api")

def _satellite_to_object(sat: dict, timestamp: datetime | None = None) -> dict | None:
    tle1 = sat["tle1"]
    tle2 = sat["tle2"]
    propagated = propagate_tle(tle1, tle2, timestamp)
    if not propagated:
        return None
    record_latency("sgp4", propagated.get("latency_ms", 0))

    inclination = 0.0
    eccentricity = 0.0
    mean_motion = 0.0
    try:
        inclination = float(tle2[8:16])
        eccentricity = float(f"0.{tle2[26:33].strip()}")
        mean_motion = float(tle2[52:63])
    except (TypeError, ValueError):
        return None
    period = round(1440.0 / mean_motion, 1)
    semi_major = (398600.4418 / (mean_motion * 2 * math.pi / 86400) ** 2) ** (1 / 3)
    apogee = semi_major * (1 + eccentricity) - 6371.0
    perigee = semi_major * (1 - eccentricity) - 6371.0
    velocity = math.sqrt(sum(value * value for value in propagated["velocity_kms"]))
    norad_id = propagated["norad_id"]
    obj = {
        "norad_id": str(norad_id),
        "name": sat.get("name") or sat.get("altName") or f"NORAD {norad_id}",
        "category": classify_object_type(sat),
        "tle_line1": tle1,
        "tle_line2": tle2,
        "epoch": propagated["tle_epoch"],
        "eccentricity": eccentricity,
        "mean_motion": mean_motion,
        "apogee_km": round(apogee, 2),
        "perigee_km": round(perigee, 2),
        "altitude_km": propagated["altitude_km"],
        "velocity_kms": round(velocity, 2),
        "latitude": propagated["latitude"],
        "longitude": propagated["longitude"],
        "inclination_deg": round(inclination, 2),
        "period_min": period,
        "operator": "Unknown",
        "country": sat.get("country") or "Unknown",
        "launch_date": "Unknown",
        "mass_kg": "Unknown",
        "mission": sat.get("purpose") or "Unknown",
        "source": "keeptrack",
        "data_source": "keeptrack",
        "data_status": "live",
        "position_mode": "sgp4",
        "position_accuracy": "sgp4_derived",
        "visualization_mode": "orbital_position",
        "source_epoch": propagated["tle_epoch"],
        "retrieved_at": propagated["propagated_at"],
        "updated_at": propagated["propagated_at"],
        "api_latency_ms": 0,
        "sgp4_propagation": propagated
    }
    return obj

def _matches_catalogue_record(record: dict, query: str) -> bool:
    name = str(record.get("name") or record.get("altName") or "").casefold()
    if query in name:
        return True
    if not has_valid_tle(record):
        return False
    raw_id = record["tle1"][2:7].strip()
    try:
        return query == raw_id.casefold() or (
            query.isdecimal() and int(query) == from_alpha5(raw_id)
        )
    except (ValueError, IndexError):
        return False


@router.get("/objects")
async def get_objects(
    limit: int | None = Query(default=None, ge=1, le=3000),
    search: str = "",
):
    start = time.time()
    record_call("objects")
    limit = limit or configured_object_limit()
    
    today, week_later = asteroid_date_range()

    # 1. Fetch the cached orbital catalogue and NASA asteroids concurrently.
    sat_task = fetch_catalogue()
    nasa_task = fetch_asteroid_feed(today, week_later)
    
    sat_result, nasa_result = await asyncio.gather(
        sat_task, nasa_task, return_exceptions=True
    )
    
    # Handle KeepTrack result
    if isinstance(sat_result, Exception):
        print(f"[Objects] KeepTrack failed: {sat_result}")
        catalogue, cache = [], None
        record_error("keeptrack")
    else:
        catalogue, cache = sat_result
        record_latency("keeptrack", cache["latency_ms"])
    
    # Handle NASA result
    if isinstance(nasa_result, Exception):
        print(f"[Objects] NASA failed: {nasa_result}")
        neo_data = None
    else:
        neo_data = nasa_result
        if isinstance(neo_data, dict) and neo_data.get("_api_latency_ms"):
            record_latency("nasa", neo_data["_api_latency_ms"])
    
    # 2. Select valid typed TLEs, then propagate all at one current-UTC instant.
    search = search.strip().casefold()
    matching_catalogue = (
        [record for record in catalogue if _matches_catalogue_record(record, search)]
        if search else catalogue
    )
    selected = select_balanced_records(matching_catalogue, limit)
    reserve = select_balanced_records(
        matching_catalogue, min(MAX_ORBITAL_OBJECTS, limit + max(20, limit // 100))
    )
    selected_ids = {id(record) for record in selected}
    selected.extend(record for record in reserve if id(record) not in selected_ids)
    propagated_at = datetime.now(timezone.utc)
    satellites = []
    rejected_count = 0
    for sat in selected:
        obj = _satellite_to_object(sat, propagated_at)
        if obj is None:
            rejected_count += 1
        else:
            if cache and cache.get("stale"):
                obj["data_status"] = "degraded"
            satellites.append(obj)
        if len(satellites) == limit:
            break
    parsed_feed = parse_asteroid_feed(neo_data, propagated_at)
    asteroid_objects, nasa_rejected = parsed_feed if parsed_feed is not None else ([], 0)
    if parsed_feed is None or nasa_rejected:
        record_error("nasa")
    if search:
        asteroid_objects = [
            obj for obj in asteroid_objects
            if search in obj["name"].casefold() or search == obj["norad_id"].casefold()
        ]
    objects = satellites + asteroid_objects
    nasa_count = len(asteroid_objects)

    sgp4_count = len(satellites)
    record_data_count("live_satellites", len(satellites))
    record_data_count("nasa_asteroids", nasa_count)
    record_data_count("synthetic_objects", 0)
    record_data_count("sgp4_propagated", sgp4_count)
    
    total_latency = round((time.time() - start) * 1000, 2)
    
    degraded_sources = [
        source for source, available in (
            ("keeptrack", bool(catalogue) and not (cache or {}).get("stale", False)),
            ("nasa", parsed_feed is not None and not nasa_rejected),
        ) if not available
    ]
    return {
        "objects": objects,
        "total": len(objects),
        "source": "keeptrack+nasa",
        "data_status": "degraded" if degraded_sources else "live",
        "degraded_sources": degraded_sources,
        "api_latency_ms": total_latency,
        "live_satellites": len(satellites),
        "nasa_asteroids": nasa_count,
        "nasa_rejected": nasa_rejected,
        "synthetic_objects": 0,
        "sgp4_propagated": sgp4_count,
        "catalogue": cache,
        "catalogue_record_count": len(catalogue),
        "usable_orbital_count": sum(
            1 for record in catalogue
            if classify_object_type(record) and has_valid_tle(record)
        ),
        "propagation_rejected": rejected_count,
        "active_satellites": sum(
            o["category"] == "active_satellite" for o in satellites
        ),
        "debris": sum(o["category"] == "debris" for o in satellites),
        "rocket_bodies": sum(o["category"] == "rocket_body" for o in satellites),
    }
