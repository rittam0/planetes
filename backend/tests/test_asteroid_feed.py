import httpx
import pytest

import main
from routers import asteroids, objects


def approach(date, distance, speed="12.5", body="Earth"):
    return {
        "close_approach_date": date,
        "orbiting_body": body,
        "miss_distance": {"kilometers": distance},
        "relative_velocity": {"kilometers_per_second": speed},
    }


def event(object_id, date, distance="38000000"):
    return {
        "neo_reference_id": object_id,
        "name": f"Sample {object_id}",
        "close_approach_data": [
            approach("2026-12-19", "55000000"),
            approach(date, "4000000", body="Mars"),
            approach(date, distance),
        ],
    }


@pytest.mark.asyncio
async def test_partial_nasa_feed_preserves_orbital_results(monkeypatch):
    date = "2026-12-18"
    feed = {
        "near_earth_objects": {
            date: [
                event("1234", date),
                event("2345", date, "NaN"),
                {"id": "3456", "close_approach_data": []},
                event("4567", date, "52000000"),
            ],
            "2026-12-20": None,
        },
        "_api_latency_ms": 1,
    }

    async def nasa_feed(start, end):
        return feed

    satellite = {
        "name": "Vanguard 1",
        "type": 1,
        "tle1": "1 00005U 58002B   26204.05730786  .00000276  00000+0  34013-3 0  9998",
        "tle2": "2 00005  34.2507 203.6367 1836871 300.2143  42.9032 10.86019063447180",
    }

    async def catalogue():
        return [satellite], {"latency_ms": 0}

    monkeypatch.setattr(objects, "fetch_catalogue", catalogue)
    monkeypatch.setattr(objects, "fetch_asteroid_feed", nasa_feed)
    monkeypatch.setattr(asteroids, "fetch_asteroid_feed", nasa_feed)
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        globe_response = await client.get("/api/objects")
        asteroid_response = await client.get("/api/asteroids")
        search_response = await client.get("/api/objects", params={"search": "1234"})

    assert globe_response.status_code == asteroid_response.status_code == search_response.status_code == 200
    globe, asteroid_data, search = (
        response.json() for response in (globe_response, asteroid_response, search_response)
    )
    assert globe["objects"][0]["name"] == "Vanguard 1"
    assert globe["objects"][0]["position_mode"] == "sgp4"
    assert globe["degraded_sources"] == ["nasa"]
    assert globe["nasa_rejected"] == asteroid_data["nasa_rejected"] == 3
    assert asteroid_data["data_status"] == "degraded"

    # Only compare timestamps within each independent response.
    globe_events = [{k: v for k, v in obj.items() if k != "retrieved_at"} for obj in globe["objects"][1:]]
    asteroid_events = [{k: v for k, v in obj.items() if k != "retrieved_at"} for obj in asteroid_data["objects"]]
    assert globe_events == asteroid_events
    assert [obj["norad_id"] for obj in asteroid_data["objects"]] == ["1234", "4567"]
    assert globe_events[0]["real_miss_distance_km"] == 38_000_000
    assert globe_events[0]["altitude_km"] == 38_000
    assert globe_events[0]["approach_date"] == date
    assert globe_events[0]["position_accuracy"] == "not_ephemeris"
    assert "diameter_km" not in globe_events[0]
    assert "hazardous" not in globe_events[0]
    assert search["nasa_asteroids"] == 1
    assert [obj["norad_id"] for obj in search["objects"]] == ["1234"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("feed", "status"), [
    ({"near_earth_objects": {}}, "live"),
    ({"near_earth_objects": []}, "degraded"),
    (None, "degraded"),
])
async def test_empty_feed_is_not_always_an_outage(monkeypatch, feed, status):
    async def fetch(start, end):
        return feed

    monkeypatch.setattr(asteroids, "fetch_asteroid_feed", fetch)
    payload = await asteroids.get_asteroids()
    assert payload["data_status"] == status
    assert payload["objects"] == []
    assert ("warning" in payload) == (status == "degraded")
