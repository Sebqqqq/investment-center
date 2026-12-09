"""Comiesięczny raport (fakty i dane, bez rekomendacji) oraz kalendarz makro."""
import json
import os
import urllib.request
from datetime import date, datetime, timedelta, timezone

import notify

MONTHS = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec",
          "sierpień", "wrzesień", "październik", "listopad", "grudzień"]

# Najważniejsze publikacje danych w USA (identyfikatory release w FRED)
FRED_RELEASES = {10: "Inflacja CPI (USA)", 50: "Rynek pracy, payrolls (USA)", 53: "PKB (USA)",
                 54: "Wydatki i dochody, PCE (USA)", 9: "Sprzedaż detaliczna (USA)"}


def calendar():
    key = os.environ.get("FRED_API_KEY")
    if not key:
        return {"note": "Kalendarz publikacji makro wymaga darmowego klucza FRED (FRED_API_KEY).", "events": []}
    events = []
    start, end = date.today().isoformat(), (date.today() + timedelta(days=45)).isoformat()
    for rid, label in FRED_RELEASES.items():
        try:
            url = (f"https://api.stlouisfed.org/fred/release/dates?release_id={rid}&api_key={key}&file_type=json"
                   f"&include_release_dates_with_no_data=true&realtime_start={start}&realtime_end={end}&sort_order=asc")
            with urllib.request.urlopen(url, timeout=20) as r:
                for d in json.loads(r.read()).get("release_dates", []):
                    events.append({"date": d["date"], "event": label})
        except Exception:  # noqa: BLE001
            continue
    return {"note": None, "events": sorted(events, key=lambda e: e["date"])[:20]}


def _p(v):
    return "brak" if v is None else f"{v:+.1f}%"


def _z(v):
    return "brak" if v is None else f"{v:,.2f} zł".replace(",", " ")


def build(state, assets, portfolio, sentiment, hacks, fx, cfg, now):
    month = now.strftime("%Y-%m")
    prev = (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    alerts = [a for a in state.get("alerts_log", []) if a["at"][:7] in (month, prev)]
    for a in alerts:  # ocena: co stało się z ceną od momentu alertu
        cur = assets.get(a.get("symbol") or "", {}).get("price_usd")
        a["change_since"] = ((cur / a["price_usd_at_alert"] - 1) * 100) if cur and a.get("price_usd_at_alert") else None
    hist = state.get("value_history", [])
    month_start = next((h for h in hist if h["date"][:7] == prev), None) or (hist[0] if hist else None)
    rep = {
        "id": month, "title": f"Raport: {MONTHS[now.month - 1]} {now.year}", "created": now.isoformat(),
        "portfolio": None if not portfolio else {
            "total_pln": portfolio["total_pln"], "cash_pln": portfolio["cash_pln"],
            "deposits_pln": portfolio["deposits_pln"], "total_pnl_pln": portfolio["total_pnl_pln"],
            "unrealized_pln": portfolio["unrealized_pln"], "fees_pln": portfolio["fees_pln"],
            "change_vs_start_pct": ((portfolio["total_pln"] / month_start["total_pln"] - 1) * 100)
            if month_start and month_start.get("total_pln") else None,
            "positions": [{k: p.get(k) for k in ("symbol", "name", "value_pln", "pnl_pln", "pnl_pct", "weight")}
                          for p in portfolio["positions"]],
            "risk_flags": portfolio["risk_flags"],
        },
        "market": [{"symbol": s, "name": a.get("name"), "price_pln": a.get("price_pln"), "ch_30d": a.get("ch_30d"),
                    "dd_90d": a.get("dd_90d"), "held": a.get("held", False)} for s, a in assets.items()],
        "macro": state.get("macro"),
        "fx": {"USD": fx.get("USD"), "EUR": fx.get("EUR"), "date": fx.get("_date")},
        "sentiment_crypto": (sentiment.get("crypto") or [None])[0],
        "sentiment_stocks": sentiment.get("stocks"),
        "hacks": hacks[:10],
        "alerts": alerts,
        "budget": cfg["budget"],
        "notes": [
            "Dywidendy: publiczne API eToro nie udostępnia historii dywidend. Sprawdź je w eToro: Portfel, Historia, Raport konta.",
            "Raport zawiera dane i fakty. Nie wskazuje, co kupić ani jak podzielić budżet: tę decyzję podejmujesz Ty.",
        ],
    }
    return rep


def summary_text(rep):
    lines = []
    p = rep["portfolio"]
    if p:
        lines += [f"Wartość portfela: <b>{_z(p['total_pln'])}</b> (zmiana w miesiącu {_p(p['change_vs_start_pct'])})",
                  f"Wolne środki: {_z(p['cash_pln'])} · Niezrealizowany wynik: {_z(p['unrealized_pln'])}",
                  f"Opłaty widoczne w API: {_z(p['fees_pln'])}"]
        if p["deposits_pln"]:
            lines.append(f"Wpłacono: {_z(p['deposits_pln'])} · Wynik łączny: {_z(p['total_pnl_pln'])}")
        lines.append("")
        for x in p["positions"][:8]:
            lines.append(f"• {x['symbol']}: {_z(x['value_pln'])} ({_p(x['pnl_pct'])}), {x['weight']:.0f}% portfela")
    else:
        lines.append("Portfel eToro nie jest jeszcze podłączony.")
    lines += ["", "<b>Rynek, 30 dni:</b>"]
    lines += [f"• {m['name']}: {_p(m['ch_30d'])}" for m in rep["market"][:10]]
    m = rep.get("macro") or {}
    if m:
        lines += ["", "<b>Makro:</b>"] + [f"• {v['label']}: {v.get('value')}{v.get('unit', '')} ({v.get('date')})"
                                         for v in m.values() if "value" in v]
    lines += ["", f"USD/PLN {rep['fx']['USD']}, EUR/PLN {rep['fx']['EUR']} (NBP {rep['fx']['date']})"]
    lines += ["", f"Alerty w okresie: {len(rep['alerts'])}. Pełny raport jest w panelu."]
    lines += ["", f"Budżet miesięczny: {rep['budget']['monthly_min_pln']} do {rep['budget']['monthly_max_pln']} zł. "
              "Jak go podzielić i czy zostawić rezerwę, decydujesz Ty."]
    return "\n".join(lines)


def maybe_monthly(state, assets, portfolio, sentiment, hacks, fx, cfg, now, dry=False):
    month = now.strftime("%Y-%m")
    if state.get("last_report_month") == month and os.environ.get("FORCE_REPORT") != "1":
        return None
    rep = build(state, assets, portfolio, sentiment, hacks, fx, cfg, now)
    reports = [r for r in state.get("reports", []) if r["id"] != month]
    state["reports"] = (reports + [rep])[-24:]
    state["last_report_month"] = month
    if not dry:
        notify.send("RAPORT", rep["title"], summary_text(rep))
    return rep["title"]
