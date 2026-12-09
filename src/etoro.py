"""Klient oficjalnego API eToro, wyłącznie do ODCZYTU.

Klucze czytane są tylko ze zmiennych środowiskowych (GitHub Secrets lub lokalnie
ustawione w sesji), nigdy z plików. Kod celowo obsługuje wyłącznie metodę GET:
nie ma tu żadnej funkcji składania zleceń, zamykania pozycji ani wypłat.
"""
import json
import os
import urllib.parse
import urllib.request
import uuid
from datetime import date, timedelta

BASE = "https://public-api.etoro.com"


class EToroError(Exception):
    pass


def configured():
    return bool(os.environ.get("ETORO_API_KEY") and os.environ.get("ETORO_USER_KEY"))


def _get(path, params=None):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params, safe=",")
    req = urllib.request.Request(url, method="GET", headers={
        "x-request-id": str(uuid.uuid4()),
        "x-api-key": os.environ["ETORO_API_KEY"],
        "x-user-key": os.environ["ETORO_USER_KEY"],
        "Accept": "application/json",
        # Cloudflare eToro blokuje domyślny podpis „Python-urllib” (błąd 1010)
        "User-Agent": "AIInvestmentCenter/1.0 (personal read-only portfolio monitor)",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read()[:300].decode("utf-8", "replace")
        raise EToroError(f"eToro {path}: HTTP {e.code} {body}") from None
    except Exception as e:  # noqa: BLE001
        raise EToroError(f"eToro {path}: {e}") from None


def _g(d, *names, default=None):
    """API eToro miesza wielkość liter w nazwach pól (positionID / positionId)."""
    for n in names:
        if isinstance(d, dict) and d.get(n) is not None:
            return d[n]
    return default


def instruments(ids):
    out = {}
    ids = sorted(set(ids))
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        d = _get("/api/v2/market-data/instruments", {"instrumentsIds": ",".join(map(str, chunk)), "pageSize": 100})
        for r in d.get("results", []):
            out[r["instrumentId"]] = {"symbol": r.get("symbol"), "name": r.get("displayName"), "type": r.get("type")}
    return out


def portfolio():
    """Pozycje z niezrealizowanym wynikiem + wolne środki. Kwoty w USD."""
    d = _get("/api/v1/trading/info/real/pnl")["clientPortfolio"]
    positions = list(d.get("positions") or [])
    for m in d.get("mirrors") or []:  # pozycje w ramach CopyTrader / Smart Portfolio
        for p in m.get("positions") or []:
            p["_mirror"] = m.get("parentUsername")
            positions.append(p)
    rows = []
    for p in positions:
        u = p.get("unrealizedPnL") or {}
        pnl = _g(u, "pnL") if u else None
        if pnl is None:
            pnl = _g(p, "pnL", "pnl")
        close_rate = _g(u, "closeRate") or _g(p, "closeRate")
        amount = _g(p, "amount", default=0) or 0
        rows.append({
            "position_id": _g(p, "positionID", "positionId"),
            "instrument_id": _g(p, "instrumentID", "instrumentId"),
            "is_buy": _g(p, "isBuy", default=True),
            "leverage": _g(p, "leverage", default=1),
            "settlement": _g(p, "settlementTypeID", "settlementTypeId"),
            "units": _g(p, "units", default=0),
            "open_rate": _g(p, "openRate"),
            "open_date": _g(p, "openDateTime"),
            "amount_usd": amount,
            "pnl_usd": pnl,
            "value_usd": amount + (pnl or 0),
            "current_rate": close_rate,
            "fees_usd": (_g(p, "totalFees", default=0) or 0) + (_g(p, "totalExternalFees", default=0) or 0),
            "mirror": p.get("_mirror"),
        })
    meta = instruments([r["instrument_id"] for r in rows if r["instrument_id"]]) if rows else {}
    for r in rows:
        m = meta.get(r["instrument_id"], {})
        r.update(symbol=m.get("symbol"), name=m.get("name"), type=m.get("type"))
    return {
        "positions": rows,
        "cash_usd": d.get("credit", 0) or 0,
        "unrealized_pnl_usd": d.get("unrealizedPnL"),
    }


def trade_history(days=364):
    """Zamknięte transakcje z ostatniego roku (limit API: krócej niż 1 rok)."""
    min_date = (date.today() - timedelta(days=days)).isoformat()
    out, page = [], 1
    while page < 50:
        batch = _get("/api/v1/trading/info/real/trade/history", {"minDate": min_date, "page": page, "pageSize": 100})
        if not isinstance(batch, list) or not batch:
            break
        out.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    ids = [_g(t, "instrumentId", "instrumentID") for t in out]
    meta = instruments([i for i in ids if i]) if out else {}
    return [{
        "instrument_id": _g(t, "instrumentId", "instrumentID"),
        "symbol": meta.get(_g(t, "instrumentId", "instrumentID"), {}).get("symbol"),
        "open": _g(t, "openTimestamp"), "close": _g(t, "closeTimestamp"),
        "open_rate": t.get("openRate"), "close_rate": t.get("closeRate"),
        "investment_usd": t.get("investment"), "net_profit_usd": t.get("netProfit"),
        "fees_usd": t.get("fees"), "units": t.get("units"), "is_buy": t.get("isBuy"),
    } for t in out]
