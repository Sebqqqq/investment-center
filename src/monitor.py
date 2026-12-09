"""Główny przebieg monitoringu: dane -> wskaźniki -> alerty -> zaszyfrowane dane panelu.

Uruchamiany co ok. 15 minut przez GitHub Actions (działa przy wyłączonym komputerze)
albo ręcznie: python src/monitor.py
"""
import json
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
import crypto_box  # noqa: E402
import etoro  # noqa: E402
import notify  # noqa: E402
import report  # noqa: E402
import sources as S  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("AIC_DATA_DIR") or os.path.join(ROOT, "data")
STATE_PATH = os.path.join(DATA, "state.enc.json")
DASH_PATH = os.path.join(DATA, "dashboard.enc.json")
NOW = datetime.now(timezone.utc)
DISCLAIMER = ("<i>To informacja o danych rynkowych, nie rekomendacja kupna ani sprzedaży. "
              "Decyzję podejmujesz Ty. Pamiętaj o spreadzie i opłatach eToro, przewalutowaniu "
              "oraz 19% podatku od zysku (PIT-38).</i>")


def pct(a, b):
    return None if not a or not b else (a / b - 1) * 100


def fmt_pln(v):
    return "brak" if v is None else f"{v:,.2f} zł".replace(",", " ")


def fmt_pct(v):
    return "brak" if v is None else f"{v:+.1f}%"


# ------------------------------------------------------------------ wskaźniki
def metrics(closes, vols, price):
    if price is None and closes:
        price = closes[-1]
    m = {"price_usd": price}
    if not closes or price is None:
        return m
    def back(n):
        return closes[-1 - n] if len(closes) > n else None
    m["ch_1d"] = pct(price, back(1))
    m["ch_7d"] = pct(price, back(7) if len(closes) > 7 else closes[0])
    m["ch_30d"] = pct(price, back(30) if len(closes) > 30 else closes[0])
    last90 = closes[-90:]
    m["high_90d"] = max(last90 + [price])
    m["dd_90d"] = pct(price, m["high_90d"])
    m["spark"] = [round(c, 6) for c in closes[-90:]]
    if len(vols) > 21:
        avg = sum(vols[-21:-1]) / 20
        m["vol_ratio"] = vols[-1] / avg if avg else None
    return m


def coingecko_id_for(symbol, state):
    cache = state.setdefault("cg_ids", {})
    if symbol in cache:
        return cache[symbol]
    try:
        coins = S.get_json(f"https://api.coingecko.com/api/v3/search?query={symbol}").get("coins", [])
        match = next((c for c in coins if c.get("symbol", "").upper() == symbol.upper()), None)
        cache[symbol] = match["id"] if match else None
    except S.SourceError:
        return None
    return cache[symbol]


# ------------------------------------------------------------------ zbieranie danych
def collect(cfg, state, health):
    def guard(name, fn, default=None):
        t = time.time()
        try:
            v = fn()
            health[name] = {"ok": True, "at": NOW.isoformat(), "s": round(time.time() - t, 1)}
            return v
        except Exception as e:  # noqa: BLE001
            health[name] = {"ok": False, "at": NOW.isoformat(), "error": str(e)[:300], "s": round(time.time() - t, 1)}
            return default

    fx = guard("NBP", S.nbp_rates) or state.get("fx")
    if not fx:
        raise RuntimeError("Brak kursów walut NBP i brak kursu zapasowego")
    state["fx"] = fx

    pf = None
    if etoro.configured():
        pf = guard("eToro portfel", etoro.portfolio)
        if pf is not None and (not state.get("history_at") or NOW - datetime.fromisoformat(state["history_at"]) > timedelta(hours=12)):
            hist = guard("eToro historia", etoro.trade_history)
            if hist is not None:
                state["trade_history"], state["history_at"] = hist, NOW.isoformat()
    else:
        health["eToro portfel"] = {"ok": None, "at": NOW.isoformat(), "error": "Brak kluczy API (krok do wykonania)"}

    # lista aktywów: obserwowane + posiadane
    assets = {}
    for c in cfg["crypto"]:
        assets[c["symbol"]] = dict(c, cls="crypto", held=False)
    for m in cfg["markets"]:
        assets[m["symbol"]] = dict(m, cls="market", held=False)
    if pf:
        for p in pf["positions"]:
            sym = (p.get("symbol") or "").upper()
            if not sym:
                continue
            if p.get("type") == "Crypto":
                key = sym.replace("USD", "") if sym.endswith("USD") and len(sym) > 5 else sym
                a = assets.setdefault(key, {"symbol": key, "name": p.get("name") or key, "cls": "crypto"})
                a.setdefault("id", coingecko_id_for(key, state))
            else:
                a = assets.setdefault(sym, {"symbol": sym, "name": p.get("name") or sym, "cls": "market",
                                            "kind": (p.get("type") or "").lower()})
            a["held"] = True

    # kryptowaluty
    cg_ids = [a["id"] for a in assets.values() if a["cls"] == "crypto" and a.get("id")]
    markets = {r["id"]: r for r in (guard("CoinGecko", lambda: S.coingecko_markets(cg_ids), []) or [])}
    hcache = state.setdefault("cg_hist", {})
    t_hist = time.time()
    for a in assets.values():
        if a["cls"] != "crypto" or not a.get("id"):
            continue
        h = hcache.get(a["id"])
        if not h or NOW - datetime.fromisoformat(h["at"]) > timedelta(hours=12):
            try:
                closes, vols = S.coingecko_history(a["id"])
                h = hcache[a["id"]] = {"at": NOW.isoformat(), "closes": closes[-120:], "vols": vols[-30:]}
                time.sleep(2.5)  # limit darmowego API CoinGecko
            except S.SourceError as e:
                health["CoinGecko historia"] = {"ok": False, "at": NOW.isoformat(), "error": str(e)[:200]}
        mk = markets.get(a["id"])
        price = mk["current_price"] if mk else None
        closes = list((h or {}).get("closes", [])[:-1])
        vols = list((h or {}).get("vols", []))
        if mk and mk.get("total_volume"):
            vols = vols[:-1] + [mk["total_volume"]]
        a.update(metrics(closes, vols, price))
        if mk:
            a["ch_1d"] = mk.get("price_change_percentage_24h_in_currency")
            a["ch_7d"] = mk.get("price_change_percentage_7d_in_currency")
            a["ch_30d"] = mk.get("price_change_percentage_30d_in_currency")
            a["market_cap_usd"] = mk.get("market_cap")
            a["ath_dd"] = mk.get("ath_change_percentage")
            a["updated"] = mk.get("last_updated")
        a["ccy"] = "USD"
    health.setdefault("CoinGecko historia", {"ok": True, "at": NOW.isoformat()})["s"] = round(time.time() - t_hist, 1)

    # akcje, ETF, surowce
    errors = []
    t_y = time.time()
    from concurrent.futures import ThreadPoolExecutor
    mk_assets = [a for a in assets.values() if a["cls"] == "market"]

    def fetch(sym):
        try:
            return S.yahoo_chart(sym)
        except S.SourceError as e:
            return e
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = dict(zip([a["symbol"] for a in mk_assets], ex.map(fetch, [a["symbol"] for a in mk_assets])))
    for a in mk_assets:
        try:
            y = results[a["symbol"]]
            if isinstance(y, Exception):
                raise y
            a.update(metrics(y["closes"][:-1], y["volumes"], y["price"]))
            a["ccy"] = y["currency"]
            if a.get("name") in (None, a["symbol"]):
                a["name"] = y["name"]
            a["updated"] = datetime.fromtimestamp(y["time"], timezone.utc).isoformat() if y.get("time") else None
        except S.SourceError as e:
            errors.append(f"{a['symbol']}: {e}")
    health["Yahoo Finance"] = {"ok": not errors or len(errors) < len([a for a in assets.values() if a["cls"] == "market"]),
                               "at": NOW.isoformat(), "error": "; ".join(errors)[:300] or None, "s": round(time.time() - t_y, 1)}

    # przeliczenie na PLN
    for a in assets.values():
        ccy = a.get("ccy", "USD")
        rate = 1.0 if ccy == "PLN" else fx.get(ccy) or (fx.get("GBP", 0) / 100 if ccy == "GBp" else None)
        a["fx"] = rate
        a["price_pln"] = a["price_usd"] * rate if a.get("price_usd") is not None and rate else None
        if a.get("kind") == "indeks":
            a["price_pln"] = None  # indeks to punkty, nie cena

    sentiment = {
        "crypto": guard("Fear & Greed krypto", S.crypto_fear_greed, []),
        "stocks": guard("Fear & Greed akcje (CNN)", S.stock_fear_greed),
    }
    hacks = guard("DefiLlama", lambda: S.defillama_hacks(14), [])
    if NOW - datetime.fromisoformat(state.get("macro_at", "2000-01-01T00:00:00+00:00")) > timedelta(hours=12):
        macro = guard("FRED", S.macro_snapshot)
        if macro:
            state["macro"], state["macro_at"] = macro, NOW.isoformat()
    return assets, pf, sentiment, hacks, fx


# ------------------------------------------------------------------ portfel
def build_portfolio(pf, assets, fx, private):
    if not pf:
        return None
    usd = fx["USD"]
    by = {}
    flags = []
    for p in pf["positions"]:
        sym = (p.get("symbol") or str(p["instrument_id"])).upper()
        if p.get("type") == "Crypto" and sym.endswith("USD") and len(sym) > 5:
            sym = sym[:-3]
        if (p.get("leverage") or 1) > 1 or p.get("settlement") == 0 or not p.get("is_buy", True):
            flags.append(sym)
        g = by.setdefault(sym, {"symbol": sym, "name": p.get("name"), "type": p.get("type"), "units": 0,
                                "invested_usd": 0, "value_usd": 0, "pnl_usd": 0, "fees_usd": 0, "cost_basis": 0})
        g["units"] += p.get("units") or 0
        g["invested_usd"] += p["amount_usd"]
        g["value_usd"] += p["value_usd"]
        g["pnl_usd"] += p.get("pnl_usd") or 0
        g["fees_usd"] += p.get("fees_usd") or 0
        g["cost_basis"] += (p.get("open_rate") or 0) * (p.get("units") or 0)
    rows = []
    for g in by.values():
        g["avg_open_usd"] = g["cost_basis"] / g["units"] if g["units"] else None
        g["value_pln"], g["invested_pln"], g["pnl_pln"] = g["value_usd"] * usd, g["invested_usd"] * usd, g["pnl_usd"] * usd
        g["pnl_pct"] = pct(g["value_usd"], g["invested_usd"])
        a = assets.get(g["symbol"]) or {}
        g["ch_1d"], g["dd_90d"], g["price_pln"] = a.get("ch_1d"), a.get("dd_90d"), a.get("price_pln")
        g["ccy"] = a.get("ccy") or "USD"  # cena otwarcia w eToro jest w walucie aktywa (np. EUR dla RHM.DE)
        rows.append(g)
    total_inv = sum(r["value_pln"] for r in rows)
    cash = pf["cash_usd"] * usd
    for r in rows:
        r["weight"] = r["value_pln"] / (total_inv + cash) * 100 if total_inv + cash else 0
    deposits = sum(d.get("pln", 0) for d in private.get("deposits", []))
    return {
        "positions": sorted(rows, key=lambda r: -r["value_pln"]),
        "invested_value_pln": total_inv, "cash_pln": cash, "total_pln": total_inv + cash,
        "unrealized_pln": sum(r["pnl_pln"] for r in rows),
        "deposits_pln": deposits or None,
        "total_pnl_pln": (total_inv + cash - deposits) if deposits else None,
        "fees_pln": sum(r["fees_usd"] for r in rows) * usd,
        "risk_flags": flags,
    }


# ------------------------------------------------------------------ alerty
def headlines(a):
    q = f"{a['name']} {'kryptowaluta' if a['cls'] == 'crypto' else 'akcje'}"
    try:
        items = S.news(a["name"].split(" (")[0], "pl") or S.news(a["name"].split(" (")[0], "en")
    except Exception:  # noqa: BLE001
        items = []
    _ = q
    return items[:3]


def alert_body(a, what, ctx, pos=None):
    lines = [what, ""]
    if a.get("price_pln") is not None:
        lines.append(f"Cena: {fmt_pln(a['price_pln'])} ({a.get('price_usd', 0):,.4g} {a.get('ccy', 'USD')})")
    lines.append(f"Zmiana: 24h {fmt_pct(a.get('ch_1d'))} · 7 dni {fmt_pct(a.get('ch_7d'))} · 30 dni {fmt_pct(a.get('ch_30d'))}")
    if a.get("dd_90d") is not None:
        lines.append(f"Od szczytu 90 dni: {fmt_pct(a['dd_90d'])}")
    if a.get("vol_ratio"):
        lines.append(f"Wolumen: {a['vol_ratio']:.1f}× średniej z 20 dni")
    if pos:
        lines.append(f"Twoja pozycja: {fmt_pln(pos['value_pln'])}, wynik {fmt_pln(pos['pnl_pln'])} ({fmt_pct(pos['pnl_pct'])})")
        lines.append(f"Udział w portfelu: {pos['weight']:.1f}%")
    lines.append(f"Tło rynku: {ctx}")
    news = headlines(a)
    if news:
        lines += ["", "<b>Co piszą media (możliwe przyczyny, niezweryfikowane):</b>"]
        lines += [f"• <a href=\"{n['link']}\">{notify.esc(n['title'])}</a>" for n in news]
    else:
        lines += ["", "Nie znalazłem wiadomości wyjaśniających ruch. Przyczyna jest niepewna."]
    if pos:
        lines += ["", "<b>Pytania kontrolne przed decyzją:</b>",
                  "• Czy zmieniło się to, dlaczego kupiłeś to aktywo?",
                  "• Czy spadek dotyczy tylko tego aktywa, czy całego rynku?",
                  "• Ile wyniesie koszt sprzedaży i podatek, jeśli jest zysk?",
                  "• Czy ta kwota jest Ci potrzebna w najbliższych latach?"]
    lines += ["", "Źródła: CoinGecko / Yahoo Finance, NBP (kurs), Google News.", DISCLAIMER]
    return "\n".join(lines)


def evaluate(cfg, assets, portfolio, sentiment, hacks, state):
    t = cfg["thresholds"]
    pos_by = {p["symbol"]: p for p in (portfolio or {}).get("positions", [])}
    btc = assets.get("BTC", {})
    spx = assets.get("^GSPC", {})
    fng = (sentiment.get("crypto") or [{}])[0]
    ctx = (f"BTC 24h {fmt_pct(btc.get('ch_1d'))}, S&P 500 1d {fmt_pct(spx.get('ch_1d'))}, "
           f"Fear & Greed krypto {fng.get('value', 'brak')} ({fng.get('label', '')})")
    cand = []  # (key, category, title, body, severity)

    for sym, a in assets.items():
        if a.get("price_usd") is None:
            continue
        pos = pos_by.get(sym)
        drop_thr = t["crypto_drop_24h_pct"] if a["cls"] == "crypto" else t["market_drop_1d_pct"]
        name = f"{a.get('name', sym)} ({sym})"
        if pos:
            if pos.get("pnl_pct") is not None and pos["pnl_pct"] <= -t["position_loss_pct"]:
                sev = int(-pos["pnl_pct"] // 10)
                cand.append((f"loss:{sym}", "ZAGROZENIE", f"{name}: pozycja {fmt_pct(pos['pnl_pct'])}",
                             alert_body(a, f"Twoja pozycja straciła {abs(pos['pnl_pct']):.1f}% wartości (próg: {t['position_loss_pct']}%).", ctx, pos), sev))
            if pos.get("pnl_pct") is not None and pos["pnl_pct"] >= t["position_gain_pct"]:
                cand.append((f"gain:{sym}", "PROG_ZYSKU", f"{name}: pozycja {fmt_pct(pos['pnl_pct'])}",
                             alert_body(a, f"Pozycja przekroczyła Twój próg zysku {t['position_gain_pct']}%. Dobry moment, żeby ją przejrzeć.", ctx, pos),
                             int(pos["pnl_pct"] // 25)))
        if a.get("ch_1d") is not None and a["ch_1d"] <= -drop_thr:
            cat = "OSTRZEZENIE" if pos else "OBSERWACJA"
            cand.append((f"drop1d:{sym}", cat, f"{name}: {fmt_pct(a['ch_1d'])} w 24h",
                         alert_body(a, f"Spadek o {abs(a['ch_1d']):.1f}% w ciągu doby (próg: {drop_thr}%).", ctx, pos), int(-a["ch_1d"] // 5)))
        if a.get("dd_90d") is not None and a["dd_90d"] <= -t["drawdown_from_90d_high_pct"]:
            cat = "ZAGROZENIE" if pos else "OBSERWACJA"
            cand.append((f"dd90:{sym}", cat, f"{name}: {fmt_pct(a['dd_90d'])} od szczytu 90 dni",
                         alert_body(a, f"Cena jest {abs(a['dd_90d']):.1f}% poniżej szczytu z 90 dni (próg: {t['drawdown_from_90d_high_pct']}%).", ctx, pos),
                         int(-a["dd_90d"] // 10)))
        if a.get("vol_ratio") and a["vol_ratio"] >= t["volume_spike_x"]:
            cand.append((f"vol:{sym}", "OSTRZEZENIE" if pos else "OBSERWACJA", f"{name}: wolumen {a['vol_ratio']:.1f}× średniej",
                         alert_body(a, "Nietypowo wysoki obrót. Często towarzyszy ważnym wiadomościom.", ctx, pos), int(a["vol_ratio"])))
        if a.get("buy_below_pln") and a.get("price_pln") and a["price_pln"] <= a["buy_below_pln"]:
            cand.append((f"buy:{sym}", "PROG_ZAKUPU", f"{name}: cena poniżej {fmt_pln(a['buy_below_pln'])}",
                         alert_body(a, f"Cena osiągnęła ustawiony przez Ciebie poziom {fmt_pln(a['buy_below_pln'])}.", ctx, pos), 1))
        if a.get("take_profit_above_pln") and a.get("price_pln") and a["price_pln"] >= a["take_profit_above_pln"]:
            cand.append((f"tp:{sym}", "PROG_ZYSKU", f"{name}: cena powyżej {fmt_pln(a['take_profit_above_pln'])}",
                         alert_body(a, f"Cena osiągnęła ustawiony przez Ciebie poziom {fmt_pln(a['take_profit_above_pln'])}.", ctx, pos), 1))

    if fng.get("value") is not None:
        v = fng["value"]
        if v <= t["fear_greed_extreme_low"] or v >= t["fear_greed_extreme_high"]:
            cand.append(("fng", "OBSERWACJA", f"Fear & Greed krypto: {v} ({fng['label']})",
                         f"Indeks nastrojów rynku kryptowalut jest na skrajnym poziomie {v}/100.\n{ctx}\n\n"
                         "Skrajne nastroje bywają punktem zwrotnym, ale mogą też trwać tygodniami. Sam indeks nie jest sygnałem.\n"
                         f"Źródło: alternative.me\n{DISCLAIMER}", 1 if v <= 15 else 2))

    watched = {s.lower() for s in assets} | {(a.get("name") or "").lower() for a in assets.values()}
    held_names = {s.lower() for s in pos_by} | {(p.get("name") or "").lower() for p in pos_by.values()}
    for h in hacks:
        n = (h["name"] or "").lower()
        chains = {c.lower() for c in h["chain"]}
        held_hit = n in held_names or chains & held_names
        if (held_hit or n in watched) and (h["amount_usd"] or 0) >= t["hack_min_usd"]:
            cand.append((f"hack:{h['name']}:{h['date']}", "ZAGROZENIE" if held_hit else "OSTRZEZENIE",
                         f"Incydent bezpieczeństwa: {h['name']}",
                         f"{h['date']}: {h['name']}, strata ok. {(h['amount_usd'] or 0) / 1e6:.1f} mln USD, technika: {h['technique']}, "
                         f"sieci: {', '.join(h['chain'])}.\nŹródło: DefiLlama" + (f", {h['source']}" if h.get("source") else "") + f"\n{DISCLAIMER}", 1))

    if portfolio and portfolio["risk_flags"]:
        cand.append(("flags", "OSTRZEZENIE", "Pozycje z dźwignią, CFD lub krótkie",
                     "W portfelu są pozycje niezgodne z Twoimi zasadami (dźwignia, CFD lub sprzedaż krótka): "
                     + ", ".join(sorted(set(portfolio["risk_flags"]))) + f".\n{DISCLAIMER}", len(portfolio["risk_flags"])))
    return cand


def dispatch(cands, state, cfg, dry=False):
    sent = []
    active = state.setdefault("active_alerts", {})
    cooldown = timedelta(hours=cfg["thresholds"]["realert_cooldown_hours"])
    keys_now = set()
    for key, cat, title, body, sev in cands:
        keys_now.add(key)
        prev = active.get(key)
        fire = prev is None or sev > prev["sev"] or NOW - datetime.fromisoformat(prev["at"]) > cooldown
        if fire:
            channel = "dry-run" if dry else notify.send(cat, title, body)
            if channel == "failed":
                continue  # nie oznaczamy jako wysłany: następny przebieg spróbuje ponownie
            active[key] = {"sev": sev, "at": NOW.isoformat()}
            sent.append({"at": NOW.isoformat(), "key": key, "category": cat, "title": title, "channel": channel})
    for key in list(active):  # warunek minął: następne wystąpienie znów wywoła alert
        if key not in keys_now and not key.startswith("hack:"):
            del active[key]
    return sent


def health_alerts(health, state, cfg):
    fails = state.setdefault("fail_counts", {})
    msgs = []
    for name, h in health.items():
        if h.get("ok") is False:
            fails[name] = fails.get(name, 0) + 1
            if fails[name] == 3 or (name.startswith("eToro") and fails[name] == 1):
                msgs.append(f"• {name}: {h.get('error')}")
        elif h.get("ok"):
            fails[name] = 0
    if msgs:
        notify.send("AWARIA", "Problem ze źródłem danych", "Część danych może być nieaktualna:\n" + "\n".join(msgs)
                    + "\n\nSystem działa dalej na pozostałych źródłach.")


# ------------------------------------------------------------------ main
def main():
    dry = "--dry-run" in sys.argv
    password = os.environ.get("DASHBOARD_PASSWORD")
    if not password:
        sys.exit("Ustaw zmienną DASHBOARD_PASSWORD (hasło do panelu i szyfrowania danych).")
    with open(os.path.join(ROOT, "config", "watchlist.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    private = json.loads(os.environ.get("PRIVATE_CONFIG") or "{}")
    os.makedirs(DATA, exist_ok=True)
    state = crypto_box.load(STATE_PATH, password, {}) or {}
    health = {}
    t0 = time.time()
    timings = {}

    assets, pf, sentiment, hacks, fx = collect(cfg, state, health)
    timings["dane"] = round(time.time() - t0, 1)
    portfolio = build_portfolio(pf, assets, fx, private)

    # historia wartości portfela (jeden punkt dziennie, ostatni nadpisywany)
    if portfolio:
        hist = state.setdefault("value_history", [])
        point = {"date": NOW.strftime("%Y-%m-%d"), "total_pln": round(portfolio["total_pln"], 2),
                 "deposits_pln": portfolio["deposits_pln"]}
        if hist and hist[-1]["date"] == point["date"]:
            hist[-1] = point
        else:
            hist.append(point)

    sent = dispatch(evaluate(cfg, assets, portfolio, sentiment, hacks, state), state, cfg, dry)
    for s in sent:
        a = assets.get(s["key"].split(":")[1]) if ":" in s["key"] else None
        s["price_pln_at_alert"] = a.get("price_pln") if a else None
        s["price_usd_at_alert"] = a.get("price_usd") if a else None
        s["symbol"] = a.get("symbol") if a else None
    state["alerts_log"] = (state.get("alerts_log", []) + sent)[-300:]
    crypto_box.save(STATE_PATH, state, password)  # zapis od razu: wysłane alerty nie powtórzą się po ewentualnym błędzie
    timings["alerty"] = round(time.time() - t0, 1)
    if not dry:
        health_alerts(health, state, cfg)

    try:
        rep = report.maybe_monthly(state, assets, portfolio, sentiment, hacks, fx, cfg, NOW, dry)
    except Exception as e:  # noqa: BLE001
        rep = None
        health["Raport miesięczny"] = {"ok": False, "at": NOW.isoformat(), "error": str(e)[:300]}
    timings["raport"] = round(time.time() - t0, 1)

    state["last_run"] = NOW.isoformat()
    dash = {
        "generated_at": NOW.isoformat(), "fx": fx, "assets": assets, "portfolio": portfolio,
        "value_history": state.get("value_history", []), "trades": state.get("trade_history", []),
        "sentiment": sentiment, "hacks": hacks, "macro": state.get("macro"), "health": health,
        "alerts": state["alerts_log"][-100:], "reports": state.get("reports", [])[-24:],
        "calendar": report.calendar(), "budget": cfg["budget"], "thresholds": cfg["thresholds"],
        "private": {"emergency_fund_pln": private.get("emergency_fund_pln"), "debts_pln": private.get("debts_pln")},
        "demo": portfolio is None,
    }
    crypto_box.save(DASH_PATH, dash, password)
    crypto_box.save(STATE_PATH, state, password)
    # jawny plik diagnostyczny: tylko stan źródeł i czasy, bez kwot i pozycji
    timings["razem"] = round(time.time() - t0, 1)
    with open(os.path.join(DATA, "status.json"), "w", encoding="utf-8") as f:
        json.dump({"last_run": NOW.isoformat(), "timings_s": timings, "alerts_sent": len(sent),
                   "sources": {k: {"ok": v.get("ok"), "s": v.get("s"), "error": v.get("error")} for k, v in health.items()}},
                  f, ensure_ascii=False, indent=1)
    ok = sum(1 for h in health.values() if h.get("ok"))
    print(f"OK {NOW:%Y-%m-%d %H:%M} UTC | aktywa: {len(assets)} | źródła OK: {ok}/{len(health)} | alerty wysłane: {len(sent)}"
          + (f" | raport: {rep}" if rep else ""))
    for name, h in health.items():
        if not h.get("ok"):
            print(f"  ! {name}: {h.get('error')}")
    for s in sent:
        print(f"  > {s['category']}: {s['title']} [{s['channel']}]")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        try:
            notify.send("AWARIA", "Monitoring przerwany błędem", notify.esc(str(e))[:1500])
        except Exception:  # noqa: BLE001
            pass
        sys.exit(1)
