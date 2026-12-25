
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
        # Conquerors of Wraeclast live snapshot
        # Base ratios: 1 Divine ≈ 25.1 Chaos | 1 Chaos ≈ 13.8 Exalted | 1 Divine ≈ 312.8 Exalted
        rates = [
            # --- Priced in Chaos Orbs ---
            {"id": "divine-chaos", "name": "Divine Orb", "baseCurrency": "chaos", "buyPrice": 25.10, "sellPrice": 25.85},
            {"id": "exalted-chaos", "name": "Exalted Orb", "baseCurrency": "chaos", "buyPrice": 0.072, "sellPrice": 0.075},
            {"id": "annulment-chaos", "name": "Orb of Annulment", "baseCurrency": "chaos", "buyPrice": 9.52, "sellPrice": 9.81},
            {"id": "vaal-chaos", "name": "Vaal Orb", "baseCurrency": "chaos", "buyPrice": 0.37, "sellPrice": 0.39},
            {"id": "mirror-chaos", "name": "Mirror of Kalandra", "baseCurrency": "chaos", "buyPrice": 51273.0, "sellPrice": 52811.0},

            # --- Priced in Exalted Orbs ---
            {"id": "divine-exalted", "name": "Divine Orb", "baseCurrency": "exalted", "buyPrice": 312.80, "sellPrice": 322.18},
            {"id": "chaos-exalted", "name": "Chaos Orb", "baseCurrency": "exalted", "buyPrice": 13.80, "sellPrice": 14.21},
            {"id": "vaal-exalted", "name": "Vaal Orb", "baseCurrency": "exalted", "buyPrice": 5.11, "sellPrice": 5.26},
            {"id": "annulment-exalted", "name": "Orb of Annulment", "baseCurrency": "exalted", "buyPrice": 131.38, "sellPrice": 135.32},
        ]

        _cache["timestamp"] = now
        _cache["data"] = rates
        return {"cached": False, "league": league, "rates": rates}
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"Upstream API error: {str(e)}")
