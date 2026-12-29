_flips_cache: Dict[str, Any] = {"timestamp": 0, "data": None}


def _classify_liquidity(max_size: int) -> str:
    if max_size >= 500:
        return "Deep"
    if max_size >= 100:
        return "Medium"
    return "Thin"


def _to_float(val: Any) -> float:
    try:
        return float(val) if val is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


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

    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=20.0, follow_redirects=True) as client:
            leagues_res = await client.get("https://api.poe2scout.com/poe2/Leagues")
            if leagues_res.status_code != 200:
                raise HTTPException(
                    status_code=502,
                    detail=f"poe2scout /Leagues returned HTTP {leagues_res.status_code}",
                )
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
            if pairs_res.status_code != 200:
                raise HTTPException(
                    status_code=502,
                    detail=f"poe2scout /SnapshotPairs ({league_name}) returned HTTP {pairs_res.status_code}",
                )
            raw_pairs = pairs_res.json()
            if isinstance(raw_pairs, dict):
                raw_pairs = raw_pairs.get("items") or raw_pairs.get("pairs") or raw_pairs.get("data") or []
            if not isinstance(raw_pairs, list):
                raise HTTPException(status_code=502, detail="Unexpected poe2scout response format")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"poe2scout fetch failed: {type(e).__name__}: {str(e)}")

    base_to_ex: Dict[str, float] = {"exalted": 1.0}
    base_icons: Dict[str, str] = {}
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
        if not isinstance(d1, dict) or not isinstance(d2, dict):
            continue

        id1, name1, icon1 = get_meta(c1_obj)
        id2, name2, icon2 = get_meta(c2_obj)
        if not id1 or not id2 or id1 == id2:
            continue

        norm1 = normalize_currency(id1) or normalize_currency(name1)
        norm2 = normalize_currency(id2) or normalize_currency(name2)

        v1 = _to_float(d1.get("volumeTraded") or d1.get("volume_traded"))
        v2 = _to_float(d2.get("volumeTraded") or d2.get("volume_traded"))

        p1 = _to_float(d1.get("pairPrice") or d1.get("relativePrice") or d1.get("relative_price"))
        p2 = _to_float(d2.get("pairPrice") or d2.get("relativePrice") or d2.get("relative_price"))
        if (p1 <= 0 or p2 <= 0) and v1 > 0 and v2 > 0:
            p1 = v2 / v1
            p2 = v1 / v2
        if p1 <= 0 or p2 <= 0:
            continue

        if norm1 in ("divine", "chaos", "exalted") and icon1:
            base_icons[norm1] = icon1
        if norm2 in ("divine", "chaos", "exalted") and icon2:
            base_icons[norm2] = icon2

        if norm1 in ("divine", "chaos") and norm2 == "exalted":
            base_to_ex[norm1] = p1
        elif norm2 in ("divine", "chaos") and norm1 == "exalted":
            base_to_ex[norm2] = p2

        if norm2 in ("divine", "chaos", "exalted"):
            item_quotes.setdefault(id1, {})[norm2] = {
                "name": name1,
                "icon": icon1,
                "price": p1,
                "volume": int(v1),
            }
        if norm1 in ("divine", "chaos", "exalted"):
            item_quotes.setdefault(id2, {})[norm1] = {
                "name": name2,
                "icon": icon2,
                "price": p2,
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

                max_size = min(buy_q["volume"], sell_q["volume"])
                if max_size < min_size:
                    continue

                profit_per_unit_ex = rev_ex - cost_ex
                total_profit_ex = round(profit_per_unit_ex * max_size)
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
