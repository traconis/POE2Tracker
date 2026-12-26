import hashlib
import hmac
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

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

TOKEN_TTL_SECONDS = 60 * 60 * 24 * 30  # 30 days
CACHE_TTL_SECONDS = 120
WHITE_CACHE_TTL_SECONDS = 300
_cache: Dict[str, Any] = {"timestamp": 0, "data": None}
_white_cache: Dict[str, Any] = {"timestamp": 0, "data": None}


class LoginRequest(BaseModel):
    pin: str


def get_app_pin() -> str:
    pin = os.getenv("APP_PIN", "").strip()
    if not pin:
        raise HTTPException(
            status_code=503,
            detail="APP_PIN is not configured in Render Environment Variables.",
        )
    return pin


def get_signing_secret() -> bytes:
    secret = os.getenv("SESSION_SECRET", "").strip() or get_app_pin()
    return f"poe2tracker-auth:{secret}".encode("utf-8")


def create_token() -> str:
    expires = int(time.time()) + TOKEN_TTL_SECONDS
    sig = hmac.new(
        get_signing_secret(), str(expires).encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"{expires}.{sig}"


def verify_token(token: str) -> bool:
    try:
        expires_str, sig = token.split(".", 1)
        if int(expires_str) < int(time.time()):
            return False
        expected = hmac.new(
            get_signing_secret(), expires_str.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(sig, expected)
    except Exception:
        return False


def require_auth(authorization: Optional[str] = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")
    token = authorization.removeprefix("Bearer ").strip()
    if not verify_token(token):
        raise HTTPException(status_code=401, detail="Invalid or expired session")


ALIASES = {
    "exalted": {"exalted", "exalted-orb", "exalted orb", "ex"},
    "chaos": {"chaos", "chaos-orb", "chaos orb"},
    "vaal": {"vaal", "vaal-orb", "vaal orb"},
    "annulment": {"annul", "annulment", "orb-of-annulment", "orb of annulment"},
    "divine": {"divine", "divine-orb", "divine orb", "div"},
    "chance": {"chance", "orb-of-chance", "orb of chance"},
    "alchemy": {"alch", "alchemy", "orb-of-alchemy", "orb of alchemy"},
    "regal": {"regal", "regal-orb", "regal orb"},
}

TARGET_META = [
    ("annulment", "Orb of Annulment", 150),
    ("divine", "Divine Orb", 250),
    ("chance", "Orb of Chance", 100),
    ("alchemy", "Orb of Alchemy", 50),
    ("regal", "Regal Orb", 50),
]

# Easy-to-expand category registry for white (Normal) base items.
# Add "amulets", "rings", "armours", etc. here later!
WHITE_BASE_CATEGORIES: List[Dict[str, Any]] = [
    {
        "id": "belts",
        "name": "Belts",
        "uniqueType": "UniqueAccessory",
        "suffix": " belt",
        "bases": {
            "heavy belt",
            "utility belt",
            "fine belt",
            "double belt",
            "ornate belt",
            "plate belt",
            "wide belt",
            "long belt",
            "mail belt",
            "linen belt",
            "rawhide belt",
            "stalking belt",
            "forking belt",
            "invoking belt",
            "sinew belt",
            "loaded belt",
        },
    }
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


def round_rate(val: float) -> float:
    return round(val, 4) if val < 10 else round(val, 2)


async def fetch_poe2scout_pairs(
    client: httpx.AsyncClient, preferred_league: str
) -> Tuple[str, Dict[Tuple[str, str], float]]:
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
        match = next((n for n in names if preferred_league.lower() in n.lower()), None)
        league_name = match or names[0]

    encoded = quote(league_name, safe="")
    pairs_res = await client.get(
        f"https://api.poe2scout.com/poe2/Leagues/{encoded}/SnapshotPairs"
    )
    pairs_res.raise_for_status()
    raw_pairs = pairs_res.json()
    if isinstance(raw_pairs, dict):
        raw_pairs = (
            raw_pairs.get("items") or raw_pairs.get("pairs") or raw_pairs.get("data") or []
        )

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

        p1 = d1.get("pairPrice") or d1.get("relativePrice") or d1.get("relative_price")
        p2 = d2.get("pairPrice") or d2.get("relativePrice") or d2.get("relative_price")

        if not p1 or not p2:
            v1 = d1.get("volumeTraded") or d1.get("volume_traded") or 0
            v2 = d2.get("volumeTraded") or d2.get("volume_traded") or 0
            if v1 and v2:
                p1 = float(v2) / float(v1)
                p2 = float(v1) / float(v2)

        if p1 and float(p1) > 0:
            pair_rates[(c1, c2)] = float(p1)
        if p2 and float(p2) > 0:
            pair_rates[(c2, c1)] = float(p2)

    return league_name, pair_rates


async def resolve_poeninja_league(
    client: httpx.AsyncClient, preferred_league: str
) -> str:
    leagues_res = await client.get("https://poe.ninja/poe2/api/economy/leagues")
    leagues_res.raise_for_status()
    leagues = leagues_res.json()
    if isinstance(leagues, list) and leagues:
        ids = [
            (l.get("id") or l.get("name") or str(l)) if isinstance(l, dict) else str(l)
            for l in leagues
        ]
        match = next((n for n in ids if preferred_league.lower() in n.lower()), None)
        return match or ids[0]
    return preferred_league


async def fetch_poeninja_values(
    client: httpx.AsyncClient, preferred_league: str
) -> Tuple[str, Dict[str, float]]:
    league_id = await resolve_poeninja_league(client, preferred_league)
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
    if (src, dst) in scout_pairs:
        return scout_pairs[(src, dst)]
    if (dst, src) in scout_pairs and scout_pairs[(dst, src)] > 0:
        return 1.0 / scout_pairs[(dst, src)]
    if src in ninja_vals and dst in ninja_vals and ninja_vals[dst] > 0:
        return ninja_vals[src] / ninja_vals[dst]
    return None


def line_to_exalted(
    line: Dict[str, Any],
    ninja_vals: Dict[str, float],
    primary_currency: Optional[str],
) -> float:
    """Convert a poe.ninja stash overview line into Exalted Orbs."""
    ex_direct = line.get("exaltedValue")
    if ex_direct is not None and float(ex_direct) > 0:
        return float(ex_direct)

    div_val = line.get("divineValue")
    if div_val is not None and float(div_val) > 0 and "divine" in ninja_vals and "exalted" in ninja_vals:
        return float(div_val) * (ninja_vals["divine"] / ninja_vals["exalted"])

    chaos_val = line.get("chaosValue")
    if chaos_val is not None and float(chaos_val) > 0 and "chaos" in ninja_vals and "exalted" in ninja_vals:
        return float(chaos_val) * (ninja_vals["chaos"] / ninja_vals["exalted"])

    prim_val = line.get("primaryValue")
    if prim_val is not None and float(prim_val) > 0:
        if primary_currency == "exalted":
            return float(prim_val)
        if primary_currency and primary_currency in ninja_vals and "exalted" in ninja_vals:
            return float(prim_val) * (ninja_vals[primary_currency] / ninja_vals["exalted"])

    return 0.0


def matches_category(name: str, cat: Dict[str, Any]) -> bool:
    low = name.strip().lower()
    return low in cat["bases"] or low.endswith(cat["suffix"])


@app.get("/")
def health_check():
    return {"status": "ok", "service": "POE2Tracker API"}


@app.post("/api/auth/login")
def login(body: LoginRequest):
    expected_pin = get_app_pin()
    if not hmac.compare_digest(body.pin.strip(), expected_pin):
        raise HTTPException(status_code=401, detail="Incorrect PIN")
    return {"token": create_token()}


@app.get("/api/rates", dependencies=[Depends(require_auth)])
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
        try:
            resolved_league, scout_pairs = await fetch_poe2scout_pairs(client, league)
            if scout_pairs:
                sources_used.append("poe2scout")
        except Exception:
            pass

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
        rounded = round_rate(rate)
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


@app.get("/api/white-items", dependencies=[Depends(require_auth)])
async def get_white_items(
    league: str = "Conquerors of Wraeclast",
    min_exalted: float = 3.0,
    limit_per_category: int = 2,
    force: bool = False,
):
    """
    Return the top white (Normal rarity) base items worth picking up and selling
    per category (starting with Belts), filtered to items worth >= min_exalted.
    """
    now = time.time()
    cache_key = f"{league}:{min_exalted}:{limit_per_category}"
    if (
        not force
        and _white_cache["data"]
        and _white_cache.get("key") == cache_key
        and (now - _white_cache["timestamp"] < WHITE_CACHE_TTL_SECONDS)
    ):
        return {"cached": True, **_white_cache["data"]}

    async with httpx.AsyncClient(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        try:
            ninja_league, ninja_vals = await fetch_poeninja_values(client, league)
        except Exception as e:
            raise HTTPException(
                status_code=502, detail=f"Failed to fetch poe.ninja currency rates: {str(e)}"
            )

        encoded_league = quote(ninja_league, safe="")

        # 1) Fetch BaseType overview from poe.ninja
        base_lines: List[Dict[str, Any]] = []
        base_primary: Optional[str] = None
        try:
            base_res = await client.get(
                f"https://poe.ninja/poe2/api/economy/stash/current/item/overview?league={encoded_league}&type=BaseType"
            )
            if base_res.status_code == 200:
                base_data = base_res.json()
                base_lines = base_data.get("lines") or []
                base_primary = normalize_currency((base_data.get("core") or {}).get("primary"))
        except Exception:
            pass

        # 2) Fetch Unique overviews per category to identify high-value Chance Orb targets
        unique_types_needed = {c["uniqueType"] for c in WHITE_BASE_CATEGORIES if c.get("uniqueType")}
        uniques_by_base: Dict[str, Dict[str, Any]] = {}

        for u_type in unique_types_needed:
            try:
                u_res = await client.get(
                    f"https://poe.ninja/poe2/api/economy/stash/current/item/overview?league={encoded_league}&type={u_type}"
                )
                if u_res.status_code != 200:
                    continue
                u_data = u_res.json()
                u_primary = normalize_currency((u_data.get("core") or {}).get("primary"))
                for line in u_data.get("lines") or []:
                    if not isinstance(line, dict):
                        continue
                    b_type = (line.get("baseType") or "").strip()
                    u_name = (line.get("name") or "").strip()
                    if not b_type or not u_name:
                        continue
                    ex_val = line_to_exalted(line, ninja_vals, u_primary)
                    div_val = float(line.get("divineValue") or 0)
                    if div_val == 0 and ex_val > 0 and "divine" in ninja_vals and "exalted" in ninja_vals:
                        div_val = ex_val / (ninja_vals["divine"] / ninja_vals["exalted"])

                    key = b_type.lower()
                    existing = uniques_by_base.get(key)
                    if not existing or ex_val > existing["exaltedValue"]:
                        uniques_by_base[key] = {
                            "uniqueName": u_name,
                            "baseType": b_type,
                            "exaltedValue": round(ex_val, 1),
                            "divineValue": round(div_val, 2),
                        }
            except Exception:
                pass

    ex_per_div = (
        (ninja_vals["divine"] / ninja_vals["exalted"])
        if ("divine" in ninja_vals and "exalted" in ninja_vals and ninja_vals["exalted"] > 0)
        else 0.0
    )

    categories_out: List[Dict[str, Any]] = []
    for cat in WHITE_BASE_CATEGORIES:
        # Group best plain (uninfluenced) base entry per base name
        best_per_base: Dict[str, Dict[str, Any]] = {}

        for line in base_lines:
            if not isinstance(line, dict):
                continue
            name = (line.get("baseType") or line.get("name") or "").strip()
            if not name or not matches_category(name, cat):
                continue
            # Skip influenced / special variant bases when looking for plain white items
            if line.get("variant"):
                continue

            ex_val = line_to_exalted(line, ninja_vals, base_primary)
            if ex_val < min_exalted:
                continue

            key = name.lower()
            ilvl = line.get("levelRequired") or line.get("itemLevel")
            count = line.get("listingCount") or line.get("count") or 0
            chance_info = uniques_by_base.get(key)

            candidate = {
                "name": name,
                "exaltedValue": round(ex_val, 1),
                "divineValue": round(ex_val / ex_per_div, 2) if ex_per_div > 0 else 0.0,
                "ilvl": ilvl,
                "listings": count,
                "priceSource": "poe.ninja BaseType",
                "chanceTarget": chance_info["uniqueName"] if chance_info else None,
                "chanceTargetDiv": chance_info["divineValue"] if chance_info else None,
                "tradeUrl": f"https://www.pathofexile.com/trade2/search/poe2/{quote(ninja_league, safe='')}",
            }

            if key not in best_per_base or candidate["exaltedValue"] > best_per_base[key]["exaltedValue"]:
                best_per_base[key] = candidate

        ranked = sorted(best_per_base.values(), key=lambda x: x["exaltedValue"], reverse=True)

        # Fallback: if poe.ninja doesn't publish BaseType prices for this category yet,
        # surface the top Chance Orb base hints from high-value Uniques (clearly labeled).
        mode = "direct_base_prices"
        if not ranked:
            mode = "chance_target_hints"
            hint_candidates = []
            for key, u_info in uniques_by_base.items():
                if not matches_category(u_info["baseType"], cat):
                    continue
                # Only suggest bases whose top unique is worth at least ~1 Divine (worth chancing)
                if u_info["divineValue"] < 1.0:
                    continue
                hint_candidates.append(
                    {
                        "name": u_info["baseType"],
                        "exaltedValue": None,
                        "divineValue": None,
                        "ilvl": None,
                        "listings": None,
                        "priceSource": "Chance Target Hint",
                        "chanceTarget": u_info["uniqueName"],
                        "chanceTargetDiv": u_info["divineValue"],
                        "tradeUrl": f"https://www.pathofexile.com/trade2/search/poe2/{quote(ninja_league, safe='')}",
                    }
                )
            ranked = sorted(
                hint_candidates,
                key=lambda x: x["chanceTargetDiv"] or 0,
                reverse=True,
            )

        categories_out.append(
            {
                "id": cat["id"],
                "name": cat["name"],
                "mode": mode,
                "items": ranked[: max(1, limit_per_category)],
            }
        )

    payload = {
        "league": ninja_league,
        "minExalted": min_exalted,
        "limitPerCategory": limit_per_category,
        "updatedAt": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
        "categories": categories_out,
    }

    _white_cache["key"] = cache_key
    _white_cache["timestamp"] = now
    _white_cache["data"] = payload
    return {"cached": False, **payload}
