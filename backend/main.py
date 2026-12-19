import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routers import objects, asteroids, conjunctions, investigate, metrics

app = FastAPI(
    title="Planetes Orbital Data API",
    description="Explore positions calculated from orbital elements and Earth-approach events reported by NASA.",
    version="1.0.0"
)

default_origins = ["http://localhost:3000", "http://127.0.0.1:3000"]
configured_origins = [
    origin.strip()
    for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(dict.fromkeys(default_origins + configured_origins)),
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(objects.router)
app.include_router(asteroids.router)
app.include_router(conjunctions.router)
app.include_router(investigate.router)
app.include_router(metrics.router)

@app.get("/")
async def root():
    return {
        "status": "Planetes API running",
        "version": "1.0.0",
        "features": [
            "Searchable KeepTrack catalogue of satellites, rocket bodies and debris",
            "NASA NeoWs Earth-approach events with illustrative globe placement",
            "SGP4 orbital propagation on real TLE data",
            "Groq structured AI reports with deterministic fallback",
            "LangGraph stateful selected-object investigation workflow"
        ]
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
