import asyncio
import hashlib
import hmac
import math
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="PoE 2 Tracker API")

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

_rates_cache: Dict[str, Any] = {"timestamp": 0, "data": None}
_flips_cache: Dict[str, Any] = {"key": None, "timestamp": 0, "data": None}
_white_cache: Dict[str, Dict[str, Any]] = {}
_quick_prices_cache: Dict[str, Any] = {"key": None, "timestamp": 0, "data": None}

QUICK_PRICE_CATEGORIES = [
    ("Currency", "Currency"),
    ("SoulCores", "Soul Cores"),
    ("Ritual", "Ritual / Omens"),
    ("UncutGems", "Uncut Gems"),
    ("Essences", "Essences"),
    ("Expedition", "Expedition"),
    ("Delirium", "Delirium"),
    ("Breach", "Breach"),
    ("Runes", "Runes"),
    ("Fragments", "Fragments"),
]


# ==================== AUTH ====================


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


# ==================== HELPERS ====================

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

WHITE_BASE_CATEGORIES = {
    "Belts": {
        "base_names": {
            "Heavy Belt": "Headhunter",
            "Utility Belt": "Ingenuity / Mageblood",
            "Fine Belt": "Shavronne's Satchel",
            "Ornate Belt": "Ryslatha's Coil",
            "Rawhide Belt": "Goregirdle",
        }
    }
}


def _to_float(val: Any) -> float:
    try:
        return float(val) if val is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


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
    for field in ("ApiId", "apiId", "api_id", "Id", "id", "detailsId", "Text", "text", "Name", "name"):
        norm = normalize_currency(obj.get(field))
        if norm:
            return norm
    return None


def round_rate(val: float) -> float:
    return round(val, 4) if val < 10 else round(val, 2)


def _classify_liquidity(volume: int) -> str:
    if volume >= 500:
        return "Deep"
    if volume >= 100:
        return "Medium"
    return "Thin"


def _resolve_scout_league_meta(leagues: Any, preferred_league: str) -> Tuple[str, float, float]:
    """Returns (league_name, divine_in_ex, chaos_in_ex)."""
    if isinstance(leagues, list) and leagues:
        dicts = [l for l in leagues if isinstance(l, dict)]
        chosen = next(
            (
                l
                for l in dicts
                if preferred_league.lower()
                in str(l.get("Value") or l.get("value") or l.get("Name") or l.get("name") or "").lower()
            ),
            dicts[0] if dicts else None,
        )
        if chosen:
            name = str(
                chosen.get("Value")
                or chosen.get("value")
                or chosen.get("Name")
                or chosen.get("name")
                or chosen.get("ShortName")
                or preferred_league
            )
            div_ex = _to_float(chosen.get("DivinePrice") or chosen.get("divinePrice"))
            div_chaos = _to_float(chosen.get("ChaosDivinePrice") or chosen.get("chaosDivinePrice"))
            chaos_ex = (div_ex / div_chaos) if (div_ex > 0 and div_chaos > 0) else 0.0
            return name, div_ex, chaos_ex
    return preferred_league, 0.0, 0.0


async def fetch_poe2scout_pairs(
    client: httpx.AsyncClient, preferred_league: str
) -> Tuple[str, Dict[Tuple[str, str], float]]:
    leagues_res = await client.get("https://api.poe2scout.com/poe2/Leagues")
    leagues_res.raise_for_status()
    league_name, _, _ = _resolve_scout_league_meta(leagues_res.json(), preferred_league)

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
        c1 = extract_id(p.get("CurrencyOne") or p.get("currencyOne") or p.get("currency_one"))
        c2 = extract_id(p.get("CurrencyTwo") or p.get("currencyTwo") or p.get("currency_two"))
        if not c1 or not c2 or c1 == c2:
            continue

        d1 = p.get("CurrencyOneData") or p.get("currencyOneData") or p.get("currency_one_data") or {}
        d2 = p.get("CurrencyTwoData") or p.get("currencyTwoData") or p.get("currency_two_data") or {}
        if not isinstance(d1, dict) or not isinstance(d2, dict):
            continue

        p1 = _to_float(d1.get("PairPrice") or d1.get("pairPrice"))
        p2 = _to_float(d2.get("PairPrice") or d2.get("pairPrice"))
        if p1 <= 0 or p2 <= 0:
            v1 = _to_float(d1.get("VolumeTraded") or d1.get("volumeTraded") or d1.get("volume_traded"))
            v2 = _to_float(d2.get("VolumeTraded") or d2.get("volumeTraded") or d2.get("volume_traded"))
            if v1 > 0 and v2 > 0:
                p1 = v2 / v1
                p2 = v1 / v2

        if p1 > 0:
            pair_rates[(c1, c2)] = p1
        if p2 > 0:
            pair_rates[(c2, c1)] = p2

    return league_name, pair_rates


async def fetch_poeninja_values(
    client: httpx.AsyncClient, preferred_league: str
) -> Tuple[str, Dict[str, float]]:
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

    id_to_name: Dict[str, str] = {}
    for item in core.get("items") or []:
        if isinstance(item, dict) and item.get("id"):
            id_to_name[str(item["id"])] = item.get("name") or str(item["id"])

    for line in data.get("lines") or []:
        if not isinstance(line, dict):
            continue
        raw_id = line.get("id")
        norm = normalize_currency(raw_id) or normalize_currency(id_to_name.get(str(raw_id)))
        val = _to_float(line.get("primaryValue"))
        if norm and val > 0:
            values[norm] = val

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


# ==================== ROUTES ====================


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
    if not force and _rates_cache["data"] and (now - _rates_cache["timestamp"] < CACHE_TTL_SECONDS):
        return {"cached": True, **_rates_cache["data"]}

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
        "divineInExalted": make_buy_sell("divine", "exalted"),
        "divineInChaos": make_buy_sell("divine", "chaos"),
        "divineInVaal": make_buy_sell("divine", "vaal"),
        "chaosInExalted": make_buy_sell("chaos", "exalted"),
        "chaosInVaal": make_buy_sell("chaos", "vaal"),
        "vaalInExalted": make_buy_sell("vaal", "exalted"),
    }

    targets = []
    for key, display_name, gold_step in TARGET_META:
        ex_pair = make_buy_sell(key, "exalted")
        ch_pair = make_buy_sell(key, "chaos")
        va_pair = make_buy_sell(key, "vaal")
        dv_pair = {"buy": 1.0, "sell": 1.0} if key == "divine" else make_buy_sell(key, "divine")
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
                        "divine": dv_pair,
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

    _rates_cache["timestamp"] = now
    _rates_cache["data"] = payload
    return {"cached": False, **payload}


@app.get("/api/flips", dependencies=[Depends(require_auth)])
async def get_market_flips(
    league: str = "Conquerors of Wraeclast",
    max_divines: float = 3.0,   # Hard bankroll cap (2-3 Divines max)
    min_roi: float = 2.0,
    max_roi: float = 80.0,      # Filter obvious stale/bad outlier pairs
    min_volume: int = 50,       # Skip illiquid noise
    debug: bool = False,        # Visit /api/flips?debug=true to inspect raw poe2scout keys
    force: bool = False,
):
    cache_key = f"{league}:{max_divines}:{min_roi}:{max_roi}:{min_volume}"
    now = time.time()
    if (
        not force
        and not debug
        and _flips_cache.get("key") == cache_key
        and _flips_cache.get("data")
        and (now - _flips_cache["timestamp"] < CACHE_TTL_SECONDS)
    ):
        return {"cached": True, **_flips_cache["data"]}

    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=20.0, follow_redirects=True) as client:
            leagues_res = await client.get("https://api.poe2scout.com/poe2/Leagues")
            if leagues_res.status_code != 200:
                raise HTTPException(
                    status_code=502,
                    detail=f"poe2scout /Leagues returned HTTP {leagues_res.status_code}",
                )
            league_name, div_ex, chaos_ex = _resolve_scout_league_meta(leagues_res.json(), league)

            encoded = quote(league_name, safe="")
            pairs_res = await client.get(
                f"https://api.poe2scout.com/poe2/Leagues/{encoded}/SnapshotPairs"
            )
            if pairs_res.status_code != 200:
                raise HTTPException(
                    status_code=502,
                    detail=f"poe2scout /SnapshotPairs ({league_name}) returned HTTP {pairs_res.status_code}",
                )
            raw_pairs = pairs_res.json()
            if isinstance(raw_pairs, dict):
                raw_pairs = (
                    raw_pairs.get("items") or raw_pairs.get("pairs") or raw_pairs.get("data") or []
                )
            if not isinstance(raw_pairs, list):
                raise HTTPException(status_code=502, detail="Unexpected poe2scout response format")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=502, detail=f"poe2scout fetch failed: {type(e).__name__}: {str(e)}"
        )

    # Anchor base rates to /Leagues rather than noisy SnapshotPairs
    base_to_ex: Dict[str, float] = {"exalted": 1.0}
    if div_ex > 0:
        base_to_ex["divine"] = div_ex
    if chaos_ex > 0:
        base_to_ex["chaos"] = chaos_ex

    base_icons: Dict[str, str] = {}
    item_quotes: Dict[str, Dict[str, Dict[str, Any]]] = {}

    def get_meta(obj: Any) -> Tuple[str, str, str]:
        if not isinstance(obj, dict):
            s = str(obj or "").strip()
            return s.lower(), s, ""
        raw_id = str(
            obj.get("ApiId")
            or obj.get("apiId")
            or obj.get("api_id")
            or obj.get("Id")
            or obj.get("id")
            or obj.get("Text")
            or obj.get("text")
            or ""
        ).strip()
        name = str(
            obj.get("Text") or obj.get("text") or obj.get("Name") or obj.get("name") or raw_id
        ).strip()
        icon = str(
            obj.get("IconUrl") or obj.get("iconUrl") or obj.get("icon_url") or obj.get("image") or ""
        ).strip()
        return raw_id.lower(), name, icon

    for p in raw_pairs:
        if not isinstance(p, dict):
            continue
        c1_obj = p.get("CurrencyOne") or p.get("currencyOne") or p.get("currency_one") or {}
        c2_obj = p.get("CurrencyTwo") or p.get("currencyTwo") or p.get("currency_two") or {}
        d1 = p.get("CurrencyOneData") or p.get("currencyOneData") or p.get("currency_one_data") or {}
        d2 = p.get("CurrencyTwoData") or p.get("currencyTwoData") or p.get("currency_two_data") or {}
        if not isinstance(d1, dict) or not isinstance(d2, dict):
            continue

        id1, name1, icon1 = get_meta(c1_obj)
        id2, name2, icon2 = get_meta(c2_obj)
        if not id1 or not id2 or id1 == id2:
            continue

        norm1 = normalize_currency(id1) or normalize_currency(name1)
        norm2 = normalize_currency(id2) or normalize_currency(name2)

        v1 = _to_float(d1.get("VolumeTraded") or d1.get("volumeTraded") or d1.get("volume_traded"))
        v2 = _to_float(d2.get("VolumeTraded") or d2.get("volumeTraded") or d2.get("volume_traded"))

        # Prefer PairPrice only (avoid RelativePrice, which may be Exalted-denominated)
        p1 = _to_float(d1.get("PairPrice") or d1.get("pairPrice"))
        p2 = _to_float(d2.get("PairPrice") or d2.get("pairPrice"))
        if (p1 <= 0 or p2 <= 0) and v1 > 0 and v2 > 0:
            p1 = v2 / v1
            p2 = v1 / v2
        if p1 <= 0 or p2 <= 0:
            continue

        if norm1 in ("divine", "chaos", "exalted") and icon1:
            base_icons[norm1] = icon1
        if norm2 in ("divine", "chaos", "exalted") and icon2:
            base_icons[norm2] = icon2

        if norm1 == "divine" and norm2 == "exalted" and "divine" not in base_to_ex:
            base_to_ex["divine"] = p1
        elif norm2 == "divine" and norm1 == "exalted" and "divine" not in base_to_ex:
            base_to_ex["divine"] = p2
        elif norm1 == "chaos" and norm2 == "exalted" and "chaos" not in base_to_ex:
            base_to_ex["chaos"] = p1
        elif norm2 == "chaos" and norm1 == "exalted" and "chaos" not in base_to_ex:
            base_to_ex["chaos"] = p2

        if norm2 in ("divine", "chaos", "exalted") and int(v1) >= min_volume:
            item_quotes.setdefault(id1, {})[norm2] = {
                "name": name1,
                "icon": icon1,
                "price": p1,
                "volume": int(v1),
            }
        if norm1 in ("divine", "chaos", "exalted") and int(v2) >= min_volume:
            item_quotes.setdefault(id2, {})[norm1] = {
                "name": name2,
                "icon": icon2,
                "price": p2,
                "volume": int(v2),
            }

    div_rate = base_to_ex.get("divine", 0.0)
    max_budget_ex = max_divines * div_rate if div_rate > 0 else float("inf")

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

                unit_cost_ex = buy_q["price"] * base_to_ex[buy_base]
                unit_rev_ex = sell_q["price"] * base_to_ex[sell_base]
                if unit_cost_ex <= 0 or unit_rev_ex <= unit_cost_ex:
                    continue

                # Cap position size to BOTH market volume AND your 2-3 Divine max budget
                budget_cap_qty = int(math.floor(max_budget_ex / unit_cost_ex))
                max_size = min(buy_q["volume"], sell_q["volume"], budget_cap_qty)
                if max_size < 1:
                    continue

                # Apply strict whole-orb rounding at buy & sell steps
                spend_buy_orbs = math.ceil(max_size * buy_q["price"] - 1e-9)
                recv_sell_orbs = math.floor(max_size * sell_q["price"] + 1e-9)

                total_cost_ex = spend_buy_orbs * base_to_ex[buy_base]
                total_rev_ex = recv_sell_orbs * base_to_ex[sell_base]
                total_profit_ex = round(total_rev_ex - total_cost_ex)
                if total_cost_ex <= 0 or total_profit_ex <= 0:
                    continue

                roi = ((total_rev_ex - total_cost_ex) / total_cost_ex) * 100.0
                if roi < min_roi or roi > max_roi:
                    continue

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
                        "minRoiPercent": max(0.0, round(roi - 3.0, 1)),
                        "maxSize": max_size,
                        "profitEx": total_profit_ex,
                        "liquidity": _classify_liquidity(min(buy_q["volume"], sell_q["volume"])),
                    }
                )

    flips.sort(key=lambda x: x["profitEx"], reverse=True)

    payload: Dict[str, Any] = {
        "league": league_name,
        "updatedAt": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
        "divineInExalted": round(base_to_ex.get("divine", 0), 2),
        "chaosInExalted": round(base_to_ex.get("chaos", 0), 2),
        "maxDivines": max_divines,
        "flips": flips[:50],
    }
    if debug:
        payload["rawSample"] = raw_pairs[:2]
        return {"cached": False, **payload}

    _flips_cache["key"] = cache_key
    _flips_cache["timestamp"] = now
    _flips_cache["data"] = payload
    return {"cached": False, **payload}


@app.get("/api/white-items", dependencies=[Depends(require_auth)])
async def get_white_items(
    league: str = "Conquerors of Wraeclast",
    min_ex: float = 3.0,
    limit_per_category: int = 2,
    force: bool = False,
):
    cache_key = f"{league}:{min_ex}:{limit_per_category}"
    now = time.time()
    cached = _white_cache.get(cache_key)
    if not force and cached and (now - cached["timestamp"] < CACHE_TTL_SECONDS):
        return {"cached": True, **cached["data"]}

    resolved_league = league
    base_prices: Dict[str, Tuple[float, Optional[int]]] = {}

    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
            resolved_league, ninja_vals = await fetch_poeninja_values(client, league)
            div_in_ex = (
                ninja_vals["divine"] / ninja_vals["exalted"]
                if "divine" in ninja_vals and "exalted" in ninja_vals and ninja_vals["exalted"] > 0
                else 300.0
            )

            encoded = quote(resolved_league, safe="")
            res = await client.get(
                f"https://poe.ninja/poe2/api/economy/temp/overview?league={encoded}&type=BaseType"
            )
            if res.status_code == 200:
                data = res.json()
                for line in data.get("lines") or []:
                    if not isinstance(line, dict):
                        continue
                    name = str(line.get("name") or "").strip()
                    ex_val = _to_float(line.get("exaltedValue"))
                    if ex_val <= 0:
                        div_val = _to_float(line.get("divineValue"))
                        ex_val = div_val * div_in_ex
                    ilvl = line.get("levelRequired") or line.get("itemLevel")
                    if name and ex_val > 0:
                        prev = base_prices.get(name)
                        if not prev or ex_val > prev[0]:
                            base_prices[name] = (round(ex_val, 1), int(ilvl) if ilvl else None)
    except Exception:
        pass

    categories_out = []
    encoded_league = quote(resolved_league, safe="")

    for cat_name, cfg in WHITE_BASE_CATEGORIES.items():
        items_out = []
        for base_name, chance_target in cfg["base_names"].items():
            price_info = base_prices.get(base_name)
            ex_val = price_info[0] if price_info else None
            ilvl = price_info[1] if price_info else None
            if ex_val is not None and ex_val < min_ex:
                continue
            items_out.append(
                {
                    "name": base_name,
                    "category": cat_name,
                    "exaltedValue": ex_val,
                    "itemLevel": ilvl,
                    "chanceTarget": chance_target,
                    "tradeUrl": f"https://www.pathofexile.com/trade2/search/poe2/{encoded_league}?q={quote(base_name)}",
                }
            )

        items_out.sort(key=lambda x: x["exaltedValue"] or 0, reverse=True)
        categories_out.append(
            {
                "category": cat_name,
                "items": items_out[:limit_per_category],
            }
        )

    payload = {
        "league": resolved_league,
        "updatedAt": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
        "categories": categories_out,
    }
    _white_cache[cache_key] = {"timestamp": now, "data": payload}
    return {"cached": False, **payload}


@app.get("/api/quick-prices", dependencies=[Depends(require_auth)])
async def get_quick_prices(
    league: str = "Conquerors of Wraeclast",
    force: bool = False,
):
    now = time.time()
    if (
        not force
        and _quick_prices_cache.get("key") == league
        and _quick_prices_cache.get("data")
        and (now - _quick_prices_cache["timestamp"] < CACHE_TTL_SECONDS)
    ):
        return {"cached": True, **_quick_prices_cache["data"]}

    resolved_league = league
    primary_currency = "exalted"
    raw_items: List[Dict[str, Any]] = []
    currency_prim_vals: Dict[str, float] = {}

    async with httpx.AsyncClient(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        try:
            leagues_res = await client.get("https://poe.ninja/poe2/api/economy/leagues")
            if leagues_res.status_code == 200:
                leagues = leagues_res.json()
                if isinstance(leagues, list) and leagues:
                    ids = [
                        (l.get("id") or l.get("name") or str(l)) if isinstance(l, dict) else str(l)
                        for l in leagues
                    ]
                    match = next((n for n in ids if league.lower() in n.lower()), None)
                    resolved_league = match or ids[0]
        except Exception:
            pass

        encoded = quote(resolved_league, safe="")

        async def fetch_category(api_type: str, label: str):
            url = (
                f"https://poe.ninja/poe2/api/economy/exchange/current/overview"
                f"?league={encoded}&type={api_type}"
            )
            try:
                res = await client.get(url)
                if res.status_code != 200:
                    return api_type, None, [], {}
                data = res.json()
                prim = (data.get("core") or {}).get("primary")
                prim_norm = normalize_currency(prim)

                meta_by_id: Dict[str, Dict[str, Any]] = {}
                for obj in (data.get("items") or []) + ((data.get("core") or {}).get("items") or []):
                    if isinstance(obj, dict) and obj.get("id"):
                        meta_by_id[str(obj["id"])] = obj

                local_curr_vals: Dict[str, float] = {}
                if prim_norm:
                    local_curr_vals[prim_norm] = 1.0

                cat_items = []
                for line in data.get("lines") or []:
                    if not isinstance(line, dict):
                        continue
                    item_id = str(line.get("id") or "").strip()
                    if not item_id:
                        continue
                    meta = meta_by_id.get(item_id, {})
                    name = str(meta.get("name") or item_id).strip()
                    price = _to_float(line.get("primaryValue"))

                    if api_type == "Currency" and price > 0:
                        norm = normalize_currency(item_id) or normalize_currency(name)
                        if norm:
                            local_curr_vals[norm] = price

                    # Skip Mirror of Kalandra
                    if "mirror of kalandra" in name.lower():
                        continue
                    if price <= 0:
                        continue

                    icon = str(meta.get("image") or "")
                    if icon.startswith("/"):
                        icon = f"https://web.poecdn.com{icon}"

                    cat_items.append(
                        {
                            "id": f"{api_type}-{item_id}",
                            "name": name,
                            "category": label,
                            "rawPrice": price,
                            "volume": int(round(_to_float(line.get("volumePrimaryValue")))),
                            "icon": icon,
                        }
                    )
                return api_type, prim, cat_items, local_curr_vals
            except Exception:
                return api_type, None, [], {}

        results = await asyncio.gather(
            *(fetch_category(api_type, label) for api_type, label in QUICK_PRICE_CATEGORIES)
        )

        for _, prim, cat_items, local_curr_vals in results:
            if prim:
                primary_currency = str(prim).lower()
            currency_prim_vals.update(local_curr_vals)
            raw_items.extend(cat_items)

    ex_unit = currency_prim_vals.get("exalted", 1.0)
    div_unit = currency_prim_vals.get("divine", 300.0 * ex_unit)

    items: List[Dict[str, Any]] = []
    for item in raw_items:
        raw_p = item["rawPrice"]
        price_ex = raw_p / ex_unit if ex_unit > 0 else raw_p
        price_div = raw_p / div_unit if div_unit > 0 else 0.0

        items.append(
            {
                "id": item["id"],
                "name": item["name"],
                "category": item["category"],
                "priceEx": round(price_ex, 2),
                "priceDiv": round(price_div, 4),
                "volume": item["volume"],
                "icon": item["icon"],
            }
        )

    # Sort descending (most expensive first)
    items.sort(key=lambda x: x["priceEx"], reverse=True)

    payload = {
        "league": resolved_league,
        "updatedAt": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
        "primaryCurrency": primary_currency,
        "divineInExalted": round(div_unit / ex_unit, 1) if ex_unit > 0 else 0,
        "items": items,
    }

    _quick_prices_cache["key"] = league
    _quick_prices_cache["timestamp"] = now
    _quick_prices_cache["data"] = payload
    return {"cached": False, **payload}
