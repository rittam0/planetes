import time
from datetime import datetime, timezone

from fastapi import APIRouter

from routers.metrics import record_error
from services.asteroid_feed import asteroid_date_range, parse_asteroid_feed
from services.nasa import fetch_asteroid_feed

router = APIRouter(prefix="/api")


@router.get("/asteroids")
async def get_asteroids():
    start = time.perf_counter()
    today, week_later = asteroid_date_range()
    data = await fetch_asteroid_feed(today, week_later)
    parsed_feed = parse_asteroid_feed(data, datetime.now(timezone.utc))
    objects, rejected = parsed_feed if parsed_feed is not None else ([], 0)

    warning = None
    if parsed_feed is None:
        warning = "NASA API unavailable; no asteroid events are being reported."
    elif rejected:
        warning = "Some NASA approach records were incomplete and are not shown."
    if warning:
        record_error("nasa")

    response = {
        "objects": objects,
        "total": len(objects),
        "source": "nasa",
        "data_status": "degraded" if warning else "live",
        "api_latency_ms": round((time.perf_counter() - start) * 1000, 2),
        "nasa_api_latency_ms": data.get("_api_latency_ms", 0) if isinstance(data, dict) else 0,
        "date_range": f"{today} to {week_later}",
        "nasa_rejected": rejected,
    }
    if warning:
        response.update(degraded_data=True, warning=warning)
    return response
