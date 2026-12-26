import asyncio
import hashlib
import hmac
import os
import statistics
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

TRADE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Origin": "https://www.pathofexile.com",
    "Referer": "https://www.pathofexile.com/trade2/exchange/poe2/",
}

TOKEN_TTL_SECONDS = 60 * 60 * 24 * 30  # 30 days
CACHE_TTL_SECONDS = 120
_cache: Dict[str, Any] = {"timestamp": 0, "data": None}
_live_cache: Dict[str, Dict[str, Any]] = {}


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

# Official pathofexile.com/trade2/exchange tags
TRADE_TAGS = {
    "exalted": "exalted",
    "chaos": "chaos",
    "vaal": "vaal",
    "annulment": "annul",
    "divine": "divine",
    "chance": "chance",
    "alchemy": "alch",
    "regal": "regal",
}

TARGET_META = [
    ("annulment", "Orb of Annulment", 150),
    ("divine", "Divine Orb", 250),
    ("chance", "Orb of Chance", 100),
    ("alchemy", "Orb of Alchemy", 50),
    ("regal", "Regal Orb", 50),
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


async def query_trade2_pair(
    client: httpx.AsyncClient,
    league: str,
    have_tag: str,
    want_tag: str,
    invert: bool = False,
) -> Tuple[Optional[float], Optional[str], int]:
    """
    Query pathofexile.com/api/trade2/exchange/poe2/{league}.
    Returns (median_unit_price, error_message, listings_count).
    - invert=False (BUY):  returns `have` cost per 1 `want` (e.g., Exalted per 1 Annul)
    - invert=True  (SELL): returns `want` received per 1 `have` (e.g., Exalted per 1 Annul)
    """
    encoded_league = quote(league, safe="")
    url = f"https://www.pathofexile.com/api/trade2/exchange/poe2/{encoded_league}"
    payload = {
        "query": {
            "status": {"option": "online"},
            "have": [have_tag],
            "want": [want_tag],
        },
        "sort": {"have": "asc"},
        "engine": "new",
    }

    res = await client.post(url, json=payload)

    if res.status_code == 403:
        return None, "cloudflare_403", 0
    if res.status_code == 429:
        retry_after = float(res.headers.get("Retry-After", "5"))
        return None, f"rate_limited_429 (retry in {int(retry_after)}s)", 0
    if res.status_code != 200:
        return None, f"http_{res.status_code}", 0

    data = res.json()
    raw_results = data.get("result")
    if not isinstance(raw_results, dict) or not raw_results:
        return None, "no_listings", 0

    ratios: List[float] = []
    for entry in raw_results.values():
        if not isinstance(entry, dict):
            continue
        listing = entry.get("listing") or {}
        offers = listing.get("offers") or []
        for offer in offers:
            exch = offer.get("exchange") or {}
            item = offer.get("item") or {}
            exch_amt = exch.get("amount")
            item_amt = item.get("amount")
            if exch_amt and item_amt and float(exch_amt) > 0 and float(item_amt) > 0:
                if invert:
                    # We HAVE target, WANT base -> base received per 1 target
                    ratios.append(float(item_amt) / float(exch_amt))
                else:
                    # We HAVE base, WANT target -> base paid per 1 target
                    ratios.append(float(exch_amt) / float(item_amt))
                break

    if not ratios:
        return None, "no_parseable_offers", 0

    # Skip top 3 listings to filter out price-fixers / AFK bait when enough listings exist
    if invert:
        ratios.sort(reverse=True)  # highest return first
    else:
        ratios.sort()  # lowest cost first

    sample = ratios[3:10] if len(ratios) >= 8 else ratios[:7]
    return round_rate(statistics.median(sample)), None, len(ratios)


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


@app.get("/api/rates/live", dependencies=[Depends(require_auth)])
async def get_live_trade2_rates(
    target: str = "annulment",
    league: str = "Conquerors of Wraeclast",
    force: bool = False,
):
    """
    Fetch real, separate BUY and SELL prices for ONE target currency across
    Exalted, Chaos, and Vaal directly from pathofexile.com/api/trade2/exchange.
    """
    if target not in TRADE_TAGS or target in ("exalted", "chaos", "vaal"):
        raise HTTPException(status_code=400, detail=f"Unsupported target currency: {target}")

    cache_key = f"{league}:{target}"
    now = time.time()
    cached_entry = _live_cache.get(cache_key)
    if not force and cached_entry and (now - cached_entry["timestamp"] < 60):
        return {"cached": True, **cached_entry["data"]}

    target_tag = TRADE_TAGS[target]
    prices: Dict[str, Dict[str, Optional[float]]] = {}
    errors: Dict[str, str] = {}
    counts: Dict[str, Dict[str, int]] = {}

    cookies = {}
    poesessid = os.getenv("POESESSID", "").strip()
    if poesessid:
        cookies["POESESSID"] = poesessid

    async with httpx.AsyncClient(
        headers=TRADE_HEADERS, cookies=cookies, timeout=15.0, follow_redirects=True
    ) as client:
        for base in ("exalted", "chaos", "vaal"):
            base_tag = TRADE_TAGS[base]

            # 1) BUY target using base (have=base, want=target)
            buy_price, buy_err, buy_cnt = await query_trade2_pair(
                client, league, have_tag=base_tag, want_tag=target_tag, invert=False
            )
            if buy_err == "cloudflare_403":
                return {
                    "status": "cloudflare_blocked",
                    "target": target,
                    "message": "Cloudflare blocked Render's IP (HTTP 403) on pathofexile.com.",
                }
            if buy_err:
                errors[f"{base}_buy"] = buy_err

            await asyncio.sleep(1.1)

            # 2) SELL target to get base (have=target, want=base)
            sell_price, sell_err, sell_cnt = await query_trade2_pair(
                client, league, have_tag=target_tag, want_tag=base_tag, invert=True
            )
            if sell_err == "cloudflare_403":
                return {
                    "status": "cloudflare_blocked",
                    "target": target,
                    "message": "Cloudflare blocked Render's IP (HTTP 403) on pathofexile.com.",
                }
            if sell_err:
                errors[f"{base}_sell"] = sell_err

            prices[base] = {"buy": buy_price, "sell": sell_price}
            counts[base] = {"buy": buy_cnt, "sell": sell_cnt}
            await asyncio.sleep(1.1)

    has_any = any(
        (p["buy"] is not None or p["sell"] is not None) for p in prices.values()
    )
    payload = {
        "status": "ok" if (has_any and not errors) else ("partial" if has_any else "error"),
        "target": target,
        "league": league,
        "updatedAt": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
        "prices": prices,
        "counts": counts,
        "errors": errors,
    }

    if has_any:
        _live_cache[cache_key] = {"timestamp": now, "data": payload}

    return {"cached": False, **payload}
