# Planetes

[Open the globe](https://planetes-livid.vercel.app) · [API health](https://planetes-backend.onrender.com/api/health)

Makoto Yukimura’s manga *Planetes* inspired the project. The goal was a globe you could freely pan and zoom around to see what shares Earth’s orbit, without learning a simulator first. That’s why the controls are search, filters and a point you can click, not a panel full of simulation settings.

What's that dot near Earth? Search for **Vanguard 1** (NORAD **00005**), click its point, and check how old the orbital elements are. Clear the search and switch on debris to see what else shares that part of the globe. You can do this without opening a raw catalogue or an orbital mechanics textbook.

## Which numbers should I trust?

- **Satellites, debris and rocket bodies:** KeepTrack supplies the orbital elements. The API propagates them with SGP4 at one UTC instant per request and rotates the result to place it relative to Earth. That is a calculated position, not a live tracking fix. Check the TLE epoch separately from the calculation time.
- **Asteroids:** NASA NeoWs supplies Earth-approach events. The globe uses stable, illustrative placements and compresses the miss distance for display. Click a point for the actual date, miss distance and speed from NASA, not the point's coordinates.
- **Investigation reports:** These explain the selected record. They fall back to a deterministic report without Groq. They are not collision predictions or manoeuvre advice.

## Decisions that changed the app

| Problem | What changed |
| --- | --- |
| Searching for an object outside the first 2,000 points returned nothing. | Search the full KeepTrack catalogue before taking the display sample. |
| A mesh for every object made a large catalogue expensive to pick. | Draw each category as a batch of Three.js points. Keep its object order aligned with buffer indices so clicks still resolve after filtering. |
| Fetching an individual record for every dot did not scale. | Cache the catalogue in the API process with a lock around refresh. Return the last copy as degraded when a refresh fails. |
| One incomplete NASA event could hide every satellite. | Parse each event separately, match it to the Earth approach on its feed date, and keep valid events and the orbital catalogue if other entries fail. Both asteroid routes use the same parser. |

The default orbital sample is 2,000 points. This is a display choice, not a claim about the full catalogue or a guarantee about frame rate.

## Run it locally

Start the API (Python 3.11) in one terminal:

```sh
cd backend
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
uvicorn main:app --reload --port 8000
```

Add `KEEPTRACK_API_KEY` and `NASA_API_KEY` to `backend/.env` for live data. `GROQ_API_KEY` is optional. Without live keys the app can start, but the feeds are marked degraded rather than replaced with fake objects. The backend tests use local fixtures.

Start the UI (Node 22) in another terminal:

```sh
cd frontend
npm ci
npm run dev
```

Vite proxies `/api` to port 8000 locally. Open the URL it prints. The public API may take a moment to cold-start.

## Verify a change

```sh
# From backend/, with the virtual environment active:
python -m pytest -q

# From frontend/:
npm run build
```

Useful API checks:

```text
GET  /api/objects?search=00005
GET  /api/asteroids
GET  /api/health
POST /api/investigate
```

The object response includes `degraded_sources` and a `nasa_rejected` count for malformed NASA entries. An empty but valid NASA feed is not treated as an outage.

## Deploy

Render builds with `pip install -r backend/requirements.txt` and starts with `cd backend && uvicorn main:app --host 0.0.0.0 --port $PORT`. Configure the feed keys and set its health check to `/api/health`.

Vercel uses the repository-root `vercel.json`. Set `VITE_API_URL` to the backend URL including `/api`, and put the frontend origin in the backend's `ALLOWED_ORIGINS`. Each backend process keeps its own catalogue cache; scaling out does not share it.
