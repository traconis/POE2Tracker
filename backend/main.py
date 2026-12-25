import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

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

HEADERS = {
    "User-Agent": "POE2Tracker/1.0 (https://github.com/traconis/POE2Tracker)",
    "Accept": "application/json",
}

CACHE_TTL_SECONDS = 120
_cache: Dict[str, Any] = {"timestamp": 0, "data": None}

# Map common API IDs/names to our normalized keys
ALIASES = {
    "exalted": {"exalted", "exalted-orb", "exalted orb", "ex"},
    "chaos": {"chaos", "chaos-orb", "chaos orb"},
    "vaal": {"vaal", "vaal-orb", "vaal orb"},
    "annulment": {"annul", "annulment", "orb-of-annulment", "orb of annulment"},
    "divine": {"divine", "divine-orb", "divine orb", "div"},
    "mirror": {"mirror", "mirror-of-kalandra", "mirror of kalandra"},
    "chance": {"chance", "orb-of-chance", "orb of chance"},
    "alchemy": {"alchemy", "orb-of-alchemy", "orb of alchemy"},
    "regal": {"regal", "regal-orb", "regal orb"},
}

TARGET_META = [
    ("annulment", "Orb of Annulment", 150),
    ("divine", "Divine Orb", 250),
    ("chance", "Orb of Chance", 100),
    ("alchemy", "Orb of Alchemy", 50),
    ("regal", "Regal Orb", 50),
    ("mirror", "Mirror of Kalandra", 1000),
]


def normalize_currency(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    cleaned = str(raw).strip().lower()
    for key, names in ALIASES.items():
        if cleaned in names:
            return key
    return None


def extract_id(obj: Any) -> Optional[str]:
    if not isinstance(obj, dict):
        return normalize_currency(str(obj) if obj else None)
    for field in ("apiId", "api_id", "id", "detailsId", "text", "name"):
        norm = normalize_currency(obj.get(field))
        if norm:
            return norm
    return None


async def fetch_poe2scout_pairs(
    client: httpx.AsyncClient, preferred_league: str
) -> Tuple[str, Dict[Tuple[str, str], float]]:
    """Fetch pair-by-pair Currency Exchange rates from api.poe2scout.com."""
    leagues_res = await client.get("https://api.poe2scout.com/poe2/Leagues")
    leagues_res.raise_for_status()
    leagues = leagues_res.json()

    league_name = preferred_league
    if isinstance(leagues, list) and leagues:
        names = [
            (l.get("value") or l.get("name") or l.get("id") or str(l))
            if isinstance(l, dict)
            else str(l)
            for l in leagues
        ]
        # Match requested league if present, otherwise use the current active league
        match = next((n for n in names if preferred_league.lower() in n.lower()), None)
        league_name = match or names[0]

    encoded = quote(league_name, safe="")
    pairs_res = await client.get(
        f"https://api.poe2scout.com/poe2/Leagues/{encoded}/SnapshotPairs"
    )
    pairs_res.raise_for_status()
    raw_pairs = pairs_res.json()
    if isinstance(raw_pairs, dict):
        raw_pairs = raw_pairs.get("items") or raw_pairs.get("pairs") or raw_pairs.get("data") or []

    # pair_rates[(a, b)] = how many units of `b` you get for 1 unit of `a`
    pair_rates: Dict[Tuple[str, str], float] = {}

    for p in raw_pairs:
        if not isinstance(p, dict):
            continue
        c1 = extract_id(p.get("currencyOne") or p.get("currency_one"))
        c2 = extract_id(p.get("currencyTwo") or p.get("currency_two"))
        if not c1 or not c2 or c1 == c2:
            continue

        d1 = p.get("currencyOneData") or p.get("currency_one_data") or {}
        d2 = p.get("currencyTwoData") or p.get("currency_two_data") or {}

        # Try explicit pairPrice / relativePrice, or compute from traded volumes
        p1 = d1.get("pairPrice") or d1.get("relativePrice") or d1.get("relative_price")
        p2 = d2.get("pairPrice") or d2.get("relativePrice") or d2.get("relative_price")

        if not p1 or not p2:
            v1 = d1.get("volumeTraded") or d1.get("volume_traded") or 0
            v2 = d2.get("volumeTraded") or d2.get("volume_traded") or 0
            if v1 and v2:
                p1 = float(v2) / float(v1)  # units of c2 per 1 c1
                p2 = float(v1) / float(v2)  # units of c1 per 1 c2

        if p1 and float(p1) > 0:
            pair_rates[(c1, c2)] = float(p1)
        if p2 and float(p2) > 0:
            pair_rates[(c2, c1)] = float(p2)

    return league_name, pair_rates


async def fetch_poeninja_values(
    client: httpx.AsyncClient, preferred_league: str
) -> Tuple[str, Dict[str, float]]:
    """Fetch live Currency Exchange values from poe.ninja (normalized to primaryValue)."""
    leagues_res = await client.get("https://poe.ninja/poe2/api/economy/leagues")
    leagues_res.raise_for_status()
    leagues = leagues_res.json()

    league_id = preferred_league
    if isinstance(leagues, list) and leagues:
        ids = [
            (l.get("id") or l.get("name") or str(l)) if isinstance(l, dict) else str(l)
            for l in leagues
        ]
        match = next((n for n in ids if preferred_league.lower() in n.lower()), None)
        league_id = match or ids[0]

    encoded = quote(league_id, safe="")
    res = await client.get(
        f"https://poe.ninja/poe2/api/economy/exchange/current/overview?league={encoded}&type=Currency"
    )
    res.raise_for_status()
    data = res.json()

    values: Dict[str, float] = {}
    core = data.get("core") or {}
    primary = normalize_currency(core.get("primary"))
    if primary:
        values[primary] = 1.0

    # Map item IDs to names from core.items if available
    id_to_name: Dict[str, str] = {}
    for item in core.get("items") or []:
        if isinstance(item, dict) and item.get("id"):
            id_to_name[str(item["id"])] = item.get("name") or str(item["id"])

    for line in data.get("lines") or []:
        if not isinstance(line, dict):
            continue
        raw_id = line.get("id")
        norm = normalize_currency(raw_id) or normalize_currency(id_to_name.get(str(raw_id)))
        val = line.get("primaryValue")
        if norm and val and float(val) > 0:
            values[norm] = float(val)

    return league_id, values


def get_pair_rate(
    src: str,
    dst: str,
    scout_pairs: Dict[Tuple[str, str], float],
    ninja_vals: Dict[str, float],
) -> Optional[float]:
    """Return how many `dst` orbs equal 1 `src` orb, preferring real pair-specific data."""
    if (src, dst) in scout_pairs:
        return scout_pairs[(src, dst)]
    if (dst, src) in scout_pairs and scout_pairs[(dst, src)] > 0:
        return 1.0 / scout_pairs[(dst, src)]
    if src in ninja_vals and dst in ninja_vals and ninja_vals[dst] > 0:
        return ninja_vals[src] / ninja_vals[dst]
    return None


@app.get("/")
def health_check():
    return {"status": "ok", "service": "POE2Tracker API"}


@app.get("/api/rates")
async def get_currency_rates(
    league: str = "Conquerors of Wraeclast", force: bool = False
):
    now = time.time()
    if not force and _cache["data"] and (now - _cache["timestamp"] < CACHE_TTL_SECONDS):
        return {"cached": True, **_cache["data"]}

    scout_pairs: Dict[Tuple[str, str], float] = {}
    ninja_vals: Dict[str, float] = {}
    sources_used: List[str] = []
    resolved_league = league

    async with httpx.AsyncClient(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        # 1. Try poe2scout (pair-by-pair Currency Exchange rates)
        try:
            resolved_league, scout_pairs = await fetch_poe2scout_pairs(client, league)
            if scout_pairs:
                sources_used.append("poe2scout")
        except Exception:
            pass

        # 2. Fetch poe.ninja as backup / gap-filler
        try:
            ninja_league, ninja_vals = await fetch_poeninja_values(client, league)
            if ninja_vals:
                sources_used.append("poe.ninja")
                if not scout_pairs:
                    resolved_league = ninja_league
        except Exception:
            pass

    if not scout_pairs and not ninja_vals:
        raise HTTPException(
            status_code=502,
            detail="Could not reach poe2scout or poe.ninja live APIs. Try again shortly.",
        )

    def make_buy_sell(src: str, dst: str) -> Dict[str, float]:
        rate = get_pair_rate(src, dst, scout_pairs, ninja_vals) or 0.0
        # Live hourly digest is a completed-trade ratio; buy/sell both default to live rate
        rounded = round(rate, 4) if rate < 10 else round(rate, 2)
        return {"buy": rounded, "sell": rounded}

    cross_rates = {
        "chaosInExalted": make_buy_sell("chaos", "exalted"),
        "vaalInExalted": make_buy_sell("vaal", "exalted"),
        "chaosInVaal": make_buy_sell("chaos", "vaal"),
    }

    targets = []
    for key, display_name, gold_step in TARGET_META:
        ex_pair = make_buy_sell(key, "exalted")
        ch_pair = make_buy_sell(key, "chaos")
        va_pair = make_buy_sell(key, "vaal")
        if ex_pair["buy"] > 0 or ch_pair["buy"] > 0 or va_pair["buy"] > 0:
            targets.append(
                {
                    "id": key,
                    "name": display_name,
                    "defaultGoldPerStep": gold_step,
                    "prices": {
                        "exalted": ex_pair,
                        "chaos": ch_pair,
                        "vaal": va_pair,
                    },
                }
            )

    payload = {
        "league": resolved_league,
        "source": " + ".join(sources_used),
        "updatedAt": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
        "crossRates": cross_rates,
        "targets": targets,
    }

    _cache["timestamp"] = now
    _cache["data"] = payload
    return {"cached": False, **payload}
