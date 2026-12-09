"""Pobieranie danych z darmowych, publicznych źródeł (bez kluczy API)."""
import csv
import io
import json
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

UA = "Mozilla/5.0 (AIInvestmentCenter personal monitor)"


class SourceError(Exception):
    pass


def http_get(url, headers=None, timeout=25, retries=2):
    h = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        h.update(headers)
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            code = getattr(e, "code", None)
            if code in (400, 401, 403, 404):
                break
            time.sleep(2 + attempt * 4)
    raise SourceError(f"{url.split('?')[0]}: {last}")


def get_json(url, headers=None, timeout=20, retries=2):
    return json.loads(http_get(url, headers, timeout=timeout, retries=retries))


# ---------- Kursy walut NBP ----------
def nbp_rates():
    """Średnie kursy NBP (tabela A); zapasowo kursy EBC (frankfurter.app). Zwraca {'USD': 3.9, ..., '_date': ...}."""
    try:
        data = get_json("https://api.nbp.pl/api/exchangerates/tables/A/?format=json", timeout=15, retries=1)[0]
        out = {r["code"]: r["mid"] for r in data["rates"]}
        out["_date"], out["_source"] = data["effectiveDate"], "NBP"
        return out
    except (SourceError, KeyError, IndexError):
        d = get_json("https://api.frankfurter.app/latest?from=PLN", timeout=15, retries=1)
        out = {k: round(1 / v, 4) for k, v in d["rates"].items()}
        out["_date"], out["_source"] = d["date"], "EBC (zapasowo)"
        return out


# ---------- Kryptowaluty: CoinGecko ----------
def coingecko_markets(ids):
    q = urllib.parse.urlencode({
        "vs_currency": "usd", "ids": ",".join(ids), "order": "market_cap_desc",
        "per_page": 250, "page": 1, "sparkline": "false",
        "price_change_percentage": "24h,7d,30d",
    })
    return get_json(f"https://api.coingecko.com/api/v3/coins/markets?{q}")


def coingecko_history(coin_id, days=180):
    """Dzienne ceny zamknięcia i wolumeny w USD."""
    d = get_json(f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart?vs_currency=usd&days={days}&interval=daily")
    closes = [p[1] for p in d.get("prices", [])]
    vols = [v[1] for v in d.get("total_volumes", [])]
    return closes, vols


# ---------- Akcje, ETF, surowce: Yahoo Finance (nieoficjalny endpoint) ----------
def yahoo_chart(symbol, rng="1y"):
    s = urllib.parse.quote(symbol)
    try:
        d = get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{s}?range={rng}&interval=1d", timeout=12, retries=0)
    except SourceError:  # drugi serwer Yahoo
        d = get_json(f"https://query2.finance.yahoo.com/v8/finance/chart/{s}?range={rng}&interval=1d", timeout=12, retries=0)
    res = (d.get("chart") or {}).get("result")
    if not res:
        raise SourceError(f"Yahoo: brak danych dla {symbol}")
    res = res[0]
    meta = res["meta"]
    q = res["indicators"]["quote"][0]
    closes = [c for c in q.get("close", []) if c is not None]
    vols = [v for v in q.get("volume", []) if v is not None]
    return {
        "price": meta.get("regularMarketPrice") or (closes[-1] if closes else None),
        "currency": meta.get("currency", "USD"),
        "name": meta.get("longName") or meta.get("shortName") or symbol,
        "closes": closes, "volumes": vols,
        "time": meta.get("regularMarketTime"),
    }


# ---------- Nastroje ----------
def crypto_fear_greed():
    d = get_json("https://api.alternative.me/fng/?limit=31")["data"]
    return [{"value": int(x["value"]), "label": x["value_classification"],
             "date": datetime.fromtimestamp(int(x["timestamp"]), timezone.utc).strftime("%Y-%m-%d")} for x in d]


def stock_fear_greed():
    """CNN Fear & Greed (nieoficjalny endpoint, bywa blokowany: brak danych nie jest awarią krytyczną)."""
    d = get_json("https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
                 {"Referer": "https://edition.cnn.com/", "Origin": "https://edition.cnn.com"}, timeout=10, retries=0)
    fg = d["fear_and_greed"]
    return {"value": round(fg["score"]), "label": fg["rating"]}


# ---------- Bezpieczeństwo kryptowalut: DefiLlama ----------
def defillama_hacks(days=14):
    now = time.time()
    rows = get_json("https://api.llama.fi/hacks")
    out = []
    for r in rows:
        if now - r.get("date", 0) <= days * 86400:
            out.append({
                "date": datetime.fromtimestamp(r["date"], timezone.utc).strftime("%Y-%m-%d"),
                "name": r.get("name"), "amount_usd": r.get("amount"),
                "technique": r.get("technique"), "chain": r.get("chain") or [],
                "source": r.get("source"),
            })
    return sorted(out, key=lambda x: x["date"], reverse=True)


# ---------- Makro: FRED (CSV bez klucza) ----------
FRED_SERIES = {
    "CPIAUCSL": "Inflacja CPI USA (r/r)",
    "FEDFUNDS": "Stopa Fed",
    "DGS10": "Rentowność 10-letnich obligacji USA",
    "UNRATE": "Bezrobocie USA",
    "DCOILBRENTEU": "Ropa Brent (USD)",
}


def fred_series(sid):
    raw = http_get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}").decode()
    rows = [r for r in csv.reader(io.StringIO(raw))][1:]
    vals = [(d, float(v)) for d, v in rows if v not in (".", "")]
    return vals


def macro_snapshot():
    out = {}
    for sid, label in FRED_SERIES.items():
        try:
            vals = fred_series(sid)
            d, v = vals[-1]
            item = {"label": label, "date": d, "value": v}
            if sid == "CPIAUCSL" and len(vals) > 12:
                item["value"] = round((v / vals[-13][1] - 1) * 100, 2)
                item["unit"] = "%"
            out[sid] = item
        except SourceError as e:
            out[sid] = {"label": label, "error": str(e)}
    return out


# ---------- Wiadomości: Google News RSS ----------
def news(query, lang="pl", max_items=4, max_age_h=72):
    hl, gl, ceid = ("pl", "PL", "PL:pl") if lang == "pl" else ("en-US", "US", "US:en")
    q = urllib.parse.quote(query)
    raw = http_get(f"https://news.google.com/rss/search?q={q}+when:3d&hl={hl}&gl={gl}&ceid={ceid}", timeout=10, retries=0)
    root = ET.fromstring(raw)
    items = []
    for it in root.iter("item"):
        src = it.find("source")
        pub = it.findtext("pubDate") or ""
        try:
            ts = datetime.strptime(pub, "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=timezone.utc)
            if (datetime.now(timezone.utc) - ts).total_seconds() > max_age_h * 3600:
                continue
        except ValueError:
            pass
        items.append({"title": it.findtext("title"), "link": it.findtext("link"),
                      "source": src.text if src is not None else "", "date": pub[:16]})
        if len(items) >= max_items:
            break
    return items
