import time
from typing import Any, Dict

from fastapi import FastAPI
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
async def get_currency_rates(league: str = "Conquerors of Wraeclast"):
    now = time.time()
    if _cache["data"] and (now - _cache["timestamp"] < CACHE_TTL_SECONDS):
        return {"cached": True, "league": league, **_cache["data"]}

    # Cross-rates between the 3 base trading currencies (Exalted, Chaos, Vaal)
    # buy  = how much quote currency you PAY to buy 1 unit of the base currency
    # sell = how much quote currency you RECEIVE when selling 1 unit
    cross_rates = {
        "chaosInExalted": {"buy": 13.80, "sell": 14.20},  # 1 Chaos in Exalted
        "vaalInExalted": {"buy": 5.00, "sell": 5.25},     # 1 Vaal in Exalted
        "chaosInVaal": {"buy": 2.70, "sell": 2.78},       # 1 Chaos in Vaal
    }

    # Target currencies to flip, priced in Exalted, Chaos, and Vaal
    targets = [
        {
            "id": "annulment",
            "name": "Orb of Annulment",
            "defaultGoldPerStep": 150,
            "prices": {
                "exalted": {"buy": 112.0, "sell": 122.0},
                "chaos": {"buy": 9.50, "sell": 9.85},
                "vaal": {"buy": 24.0, "sell": 25.0},
            },
        },
        {
            "id": "divine",
            "name": "Divine Orb",
            "defaultGoldPerStep": 250,
            "prices": {
                "exalted": {"buy": 312.8, "sell": 322.0},
                "chaos": {"buy": 25.10, "sell": 25.85},
                "vaal": {"buy": 66.0, "sell": 69.0},
            },
        },
        {
            "id": "mirror",
            "name": "Mirror of Kalandra",
            "defaultGoldPerStep": 1000,
            "prices": {
                "exalted": {"buy": 700000.0, "sell": 720000.0},
                "chaos": {"buy": 51273.0, "sell": 52800.0},
                "vaal": {"buy": 138000.0, "sell": 142000.0},
            },
        },
    ]

    payload = {"crossRates": cross_rates, "targets": targets}
    _cache["timestamp"] = now
    _cache["data"] = payload
    return {"cached": False, "league": league, **payload}
