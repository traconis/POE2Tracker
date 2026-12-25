
import time
from typing import Any, Dict

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="PoE 2 Currency Simulator API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

CACHE_TTL_SECONDS = 300
_cache: Dict[str, Any] = {"timestamp": 0, "data": None}


@app.get("/")
def health_check():
    return {"status": "ok", "service": "POE2Tracker API"}


@app.get("/api/rates")
async def get_currency_rates(league: str = "Standard"):
    now = time.time()
    if _cache["data"] and (now - _cache["timestamp"] < CACHE_TTL_SECONDS):
        return {"cached": True, "league": league, "rates": _cache["data"]}

    try:
        # Placeholder rates — ready to swap with the live PoE 2 API endpoint
        rates = [
            {"id": "divine", "name": "Divine Orb", "buyChaos": 120.0, "sellChaos": 124.0},
            {"id": "exalted", "name": "Exalted Orb", "buyChaos": 1.0, "sellChaos": 1.05},
            {"id": "mirror", "name": "Mirror of Kalandra", "buyChaos": 45000.0, "sellChaos": 46200.0},
        ]
        _cache["timestamp"] = now
        _cache["data"] = rates
        return {"cached": False, "league": league, "rates": rates}
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"Upstream API error: {str(e)}")
