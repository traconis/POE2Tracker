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
# PoE 2 poe.ninja item types are plural: UniqueAccessories, UniqueArmours, UniqueWeapons, etc.
WHITE_BASE_CATEGORIES: List[Dict[str, Any]] = [
    {
        "id": "belts",
        "name": "Belts",
        "uniqueType": "UniqueAccessories",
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
) -> Tuple[str, Optional[str], Dict[str, float]]:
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

    return league_id, primary, values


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
    """Convert a poe.ninja PoE 2 item overview line (primaryValue) into Exalted Orbs."""
    ex_direct = line.get("exaltedValue")
    if ex_direct is not None and float(ex_direct) > 0:
        return float(ex_direct)

    prim_val = line.get("primaryValue")
    if prim_val is not None and float(prim_val) > 0:
        if primary_currency == "exalted":
            return float(prim_val)
        if primary_currency and primary_currency in ninja_vals and "exalted" in ninja_vals:
            return float(prim_val) * (ninja_vals[primary_currency] / ninja_vals["exalted"])
        return float(prim_val)

    div_val = line.get("divineValue")
    if div_val is not None and float(div_val) > 0 and "divine" in ninja_vals and "exalted" in ninja_vals:
        return float(div_val) * (ninja_vals["divine"] / ninja_vals["exalted"])

    chaos_val = line.get("chaosValue")
    if chaos_val is not None and float(chaos_val) > 0 and "chaos" in ninja_vals and "exalted" in ninja_vals:
        return float(chaos_val) * (ninja_vals["chaos"] / ninja_vals["exalted"])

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
            ninja_league, _, ninja_vals = await fetch_poeninja_values(client, league)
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
    Return the top white (Normal rarity) base items worth picking up per category
    based on live poe.ninja PoE 2 Unique item prices (Chance Orb targets).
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
            ninja_league, exchange_primary, ninja_vals = await fetch_poeninja_values(client, league)
        except Exception as e:
            raise HTTPException(
                status_code=502, detail=f"Failed to fetch poe.ninja currency rates: {str(e)}"
            )

        encoded_league = quote(ninja_league, safe="")
        ex_per_div = (
            (ninja_vals["divine"] / ninja_vals["exalted"])
            if ("divine" in ninja_vals and "exalted" in ninja_vals and ninja_vals["exalted"] > 0)
            else 0.0
        )

        unique_types_needed = {c["uniqueType"] for c in WHITE_BASE_CATEGORIES if c.get("uniqueType")}
        uniques_by_base: Dict[str, Dict[str, Any]] = {}
        upstream_errors: List[str] = []

        for u_type in unique_types_needed:
            url = (
                f"https://poe.ninja/poe2/api/economy/stash/current/item/overview"
                f"?league={encoded_league}&type={u_type}"
            )
            try:
                u_res = await client.get(url)
                if u_res.status_code != 200:
                    upstream_errors.append(f"{u_type}: HTTP {u_res.status_code}")
                    continue
                u_data = u_res.json()
                u_primary = (
                    normalize_currency((u_data.get("core") or {}).get("primary"))
                    or exchange_primary
                )
                for line in u_data.get("lines") or []:
                    if not isinstance(line, dict):
                        continue
                    if line.get("corrupted"):
                        continue
                    b_type = (line.get("baseType") or "").strip()
                    u_name = (line.get("name") or "").strip()
                    if not b_type or not u_name:
                        continue

                    ex_val = line_to_exalted(line, ninja_vals, u_primary)
                    div_val = (ex_val / ex_per_div) if ex_per_div > 0 else 0.0

                    key = b_type.lower()
                    existing = uniques_by_base.get(key)
                    if not existing or ex_val > existing["exaltedValue"]:
                        uniques_by_base[key] = {
                            "uniqueName": u_name,
                            "baseType": b_type,
                            "exaltedValue": round(ex_val, 1),
                            "divineValue": round(div_val, 2),
                            "listings": line.get("listingCount") or line.get("count"),
                        }
            except Exception as e:
                upstream_errors.append(f"{u_type}: {str(e)}")

    if not uniques_by_base and upstream_errors:
        raise HTTPException(
            status_code=502,
            detail=f"poe.ninja item lookup failed ({', '.join(upstream_errors)})",
        )

    # A white base is typically worth chancing/selling (>= min_exalted) when its
    # top unique outcome is worth significantly more than the base threshold.
    min_unique_ex = max(min_exalted * 10.0, 30.0)

    categories_out: List[Dict[str, Any]] = []
    for cat in WHITE_BASE_CATEGORIES:
        hint_candidates = []
        for u_info in uniques_by_base.values():
            if not matches_category(u_info["baseType"], cat):
                continue
            if u_info["exaltedValue"] < min_unique_ex:
                continue
            hint_candidates.append(
                {
                    "name": u_info["baseType"],
                    "exaltedValue": None,
                    "divineValue": None,
                    "ilvl": None,
                    "listings": u_info["listings"],
                    "priceSource": f"poe.ninja {cat['uniqueType']} (Chance Target)",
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
                "mode": "chance_target_hints",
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

_flips_cache: Dict[str, Any] = {"timestamp": 0, "data": None}


def _classify_liquidity(max_size: int) -> str:
    if max_size >= 500:
        return "Deep"
    if max_size >= 100:
        return "Medium"
    return "Thin"


@app.get("/api/flips")
async def get_market_flips(
    league: str = "Conquerors of Wraeclast",
    min_roi: float = 5.0,
    min_size: int = 10,
    force: bool = False,
):
    now = time.time()
    if not force and _flips_cache["data"] and (now - _flips_cache["timestamp"] < CACHE_TTL_SECONDS):
        return {"cached": True, **_flips_cache["data"]}

    async with httpx.AsyncClient(headers=HEADERS, timeout=20.0, follow_redirects=True) as client:
        leagues_res = await client.get("https://api.poe2scout.com/poe2/Leagues")
        leagues_res.raise_for_status()
        leagues = leagues_res.json()

        league_name = league
        if isinstance(leagues, list) and leagues:
            names = [
                (l.get("value") or l.get("name") or l.get("id") or str(l))
                if isinstance(l, dict)
                else str(l)
                for l in leagues
            ]
            league_name = next((n for n in names if league.lower() in n.lower()), names[0])

        encoded = quote(league_name, safe="")
        pairs_res = await client.get(
            f"https://api.poe2scout.com/poe2/Leagues/{encoded}/SnapshotPairs"
        )
        pairs_res.raise_for_status()
        raw_pairs = pairs_res.json()
        if isinstance(raw_pairs, dict):
            raw_pairs = raw_pairs.get("items") or raw_pairs.get("pairs") or raw_pairs.get("data") or []

    # Track base currency values in Exalted (exalted = 1.0)
    base_to_ex: Dict[str, float] = {"exalted": 1.0}
    base_icons: Dict[str, str] = {}

    # item_quotes[item_id][base_currency] = {price_in_base, volume, name, icon}
    item_quotes: Dict[str, Dict[str, Dict[str, Any]]] = {}

    def get_meta(obj: Any) -> Tuple[str, str, str]:
        if not isinstance(obj, dict):
            s = str(obj or "").strip()
            return s.lower(), s, ""
        raw_id = str(obj.get("apiId") or obj.get("api_id") or obj.get("id") or obj.get("text") or "").strip()
        name = str(obj.get("text") or obj.get("name") or raw_id).strip()
        icon = str(obj.get("iconUrl") or obj.get("icon_url") or obj.get("image") or "").strip()
        return raw_id.lower(), name, icon

    for p in raw_pairs:
        if not isinstance(p, dict):
            continue
        c1_obj = p.get("currencyOne") or p.get("currency_one") or {}
        c2_obj = p.get("currencyTwo") or p.get("currency_two") or {}
        d1 = p.get("currencyOneData") or p.get("currency_one_data") or {}
        d2 = p.get("currencyTwoData") or p.get("currency_two_data") or {}

        id1, name1, icon1 = get_meta(c1_obj)
        id2, name2, icon2 = get_meta(c2_obj)
        if not id1 or not id2 or id1 == id2:
            continue

        norm1 = normalize_currency(id1) or normalize_currency(name1)
        norm2 = normalize_currency(id2) or normalize_currency(name2)

        v1 = float(d1.get("volumeTraded") or d1.get("volume_traded") or 0)
        v2 = float(d2.get("volumeTraded") or d2.get("volume_traded") or 0)

        p1 = float(d1.get("pairPrice") or d1.get("relativePrice") or d1.get("relative_price") or 0)
        p2 = float(d2.get("pairPrice") or d2.get("relativePrice") or d2.get("relative_price") or 0)
        if (p1 <= 0 or p2 <= 0) and v1 > 0 and v2 > 0:
            p1 = v2 / v1  # units of c2 per 1 c1
            p2 = v1 / v2  # units of c1 per 1 c2
        if p1 <= 0 or p2 <= 0:
            continue

        if norm1 in ("divine", "chaos", "exalted") and icon1:
            base_icons[norm1] = icon1
        if norm2 in ("divine", "chaos", "exalted") and icon2:
            base_icons[norm2] = icon2

        # Record Divine / Chaos -> Exalted exchange rates
        if norm1 in ("divine", "chaos") and norm2 == "exalted":
            base_to_ex[norm1] = p1
        elif norm2 in ("divine", "chaos") and norm1 == "exalted":
            base_to_ex[norm2] = p2

        # Store quotes for any item priced against Divine, Chaos, or Exalted
        if norm2 in ("divine", "chaos", "exalted"):
            item_quotes.setdefault(id1, {})[norm2] = {
                "name": name1,
                "icon": icon1,
                "price": p1,       # 1 item = p1 units of norm2
                "volume": int(v1), # item units traded in this pair
            }
        if norm1 in ("divine", "chaos", "exalted"):
            item_quotes.setdefault(id2, {})[norm1] = {
                "name": name2,
                "icon": icon2,
                "price": p2,       # 1 item = p2 units of norm1
                "volume": int(v2),
            }

    flips: List[Dict[str, Any]] = []
    for item_id, quotes in item_quotes.items():
        if len(quotes) < 2:
            continue

        bases = [b for b in quotes.keys() if b in base_to_ex and base_to_ex[b] > 0]
        for buy_base in bases:
            for sell_base in bases:
                if buy_base == sell_base:
                    continue

                buy_q = quotes[buy_base]
                sell_q = quotes[sell_base]

                cost_ex = buy_q["price"] * base_to_ex[buy_base]
                rev_ex = sell_q["price"] * base_to_ex[sell_base]
                if cost_ex <= 0 or rev_ex <= cost_ex:
                    continue

                roi = ((rev_ex - cost_ex) / cost_ex) * 100.0
                if roi < min_roi:
                    continue

                # Max executable size capped by the thinner leg of the pair
                max_size = min(buy_q["volume"], sell_q["volume"])
                if max_size < min_size:
                    continue

                profit_per_unit_ex = rev_ex - cost_ex
                total_profit_ex = round(profit_per_unit_ex * max_size)

                # Conservative floor estimate (e.g. ~15% slippage/spread buffer)
                min_roi_est = max(0.0, round(roi * 0.25, 1))

                flips.append(
                    {
                        "id": f"{item_id}-{buy_base}-{sell_base}",
                        "name": buy_q["name"] or sell_q["name"],
                        "icon": buy_q["icon"] or sell_q["icon"],
                        "buyCurrency": buy_base,
                        "buyCurrencyIcon": base_icons.get(buy_base, ""),
                        "buyPrice": round(buy_q["price"], 3) if buy_q["price"] < 10 else round(buy_q["price"], 2),
                        "sellCurrency": sell_base,
                        "sellCurrencyIcon": base_icons.get(sell_base, ""),
                        "sellPrice": round(sell_q["price"], 3) if sell_q["price"] < 10 else round(sell_q["price"], 2),
                        "roiPercent": round(roi, 1),
                        "minRoiPercent": min_roi_est,
                        "maxSize": max_size,
                        "profitEx": total_profit_ex,
                        "liquidity": _classify_liquidity(max_size),
                    }
                )

    flips.sort(key=lambda x: x["profitEx"], reverse=True)

    payload = {
        "league": league_name,
        "updatedAt": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
        "divineInExalted": round(base_to_ex.get("divine", 0), 2),
        "flips": flips[:50],
    }
    _flips_cache["timestamp"] = now
    _flips_cache["data"] = payload
    return {"cached": False, **payload}

