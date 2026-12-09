"""Testy offline: szyfrowanie, portfel z przykładowymi danymi eToro, scenariusze kryzysowe, deduplikacja.

Uruchom: python tests/test_system.py
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
os.environ.setdefault("DASHBOARD_PASSWORD", "test-haslo")
os.environ["AIC_DATA_DIR"] = tempfile.mkdtemp()

import crypto_box  # noqa: E402
import etoro  # noqa: E402
import monitor  # noqa: E402
import notify  # noqa: E402

PASSED = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        raise SystemExit(1)
    PASSED.append(name)


# 1. szyfrowanie
box = crypto_box.encrypt({"a": "zażółć", "n": 1.5}, "x")
check("szyfrowanie: odszyfrowanie poprawnym hasłem", crypto_box.decrypt(box, "x") == {"a": "zażółć", "n": 1.5})
try:
    crypto_box.decrypt(box, "zle")
    check("szyfrowanie: złe hasło odrzucone", False)
except Exception:  # noqa: BLE001
    check("szyfrowanie: złe hasło odrzucone", True)
check("szyfrowanie: brak jawnego tekstu w pliku", "zażółć" not in json.dumps(box))

# 2. klient eToro: tylko GET
src = open(os.path.join(HERE, "..", "src", "etoro.py"), encoding="utf-8").read()
check("eToro: kod nie zawiera metod zapisu", all(m not in src for m in ('method="POST"', 'method="PUT"', 'method="DELETE"', "/orders", "/close")))

# 3. portfel z przykładowej odpowiedzi API (format z dokumentacji, oba warianty wielkości liter)
SAMPLE = {
    "positions": [
        {"position_id": 1, "instrument_id": 100000, "symbol": "BTC", "name": "Bitcoin", "type": "Crypto", "is_buy": True,
         "leverage": 1, "settlement": 1, "units": 0.002, "open_rate": 80000, "amount_usd": 160, "pnl_usd": -64,
         "value_usd": 96, "fees_usd": 1.6},
        {"position_id": 2, "instrument_id": 1001, "symbol": "AAPL", "name": "Apple", "type": "Stocks", "is_buy": True,
         "leverage": 1, "settlement": 1, "units": 0.5, "open_rate": 200, "amount_usd": 100, "pnl_usd": 12,
         "value_usd": 112, "fees_usd": 0},
        {"position_id": 3, "instrument_id": 1002, "symbol": "TSLA", "name": "Tesla", "type": "Stocks", "is_buy": True,
         "leverage": 2, "settlement": 0, "units": 0.2, "open_rate": 250, "amount_usd": 50, "pnl_usd": 30,
         "value_usd": 80, "fees_usd": 0.5},
    ],
    "cash_usd": 40, "unrealized_pnl_usd": -22,
}
fx = {"USD": 4.0, "EUR": 4.3, "_date": "2026-12-09"}
assets = {"BTC": {"symbol": "BTC", "name": "Bitcoin", "cls": "crypto", "price_usd": 48000, "price_pln": 192000,
                  "ch_1d": -18.0, "ch_7d": -25, "ch_30d": -35, "dd_90d": -45.0, "vol_ratio": 4.2, "ccy": "USD"},
          "AAPL": {"symbol": "AAPL", "name": "Apple", "cls": "market", "price_usd": 224, "price_pln": 896,
                   "ch_1d": 0.5, "dd_90d": -3, "ccy": "USD"},
          "TSLA": {"symbol": "TSLA", "name": "Tesla", "cls": "market", "price_usd": 400, "price_pln": 1600,
                   "ch_1d": 1, "dd_90d": -2, "ccy": "USD"},
          "^GSPC": {"symbol": "^GSPC", "name": "S&P 500", "cls": "market", "price_usd": 7000, "ch_1d": -1.2}}
pf = monitor.build_portfolio(SAMPLE, assets, fx, {"deposits": [{"pln": 1000}], "emergency_fund_pln": 5000})
check("portfel: wartość całkowita w PLN", abs(pf["total_pln"] - (96 + 112 + 80 + 40) * 4) < 0.01)
check("portfel: wynik łączny względem wpłat", abs(pf["total_pnl_pln"] - (328 * 4 - 1000)) < 0.01)
btc = next(p for p in pf["positions"] if p["symbol"] == "BTC")
check("portfel: średnia cena zakupu", abs(btc["avg_open_usd"] - 80000) < 0.01)
check("portfel: wynik % pozycji", abs(btc["pnl_pct"] - (-40)) < 0.01)
check("portfel: wykrycie dźwigni / CFD", pf["risk_flags"] == ["TSLA"])
check("portfel: udziały sumują się do 100%", abs(sum(p["weight"] for p in pf["positions"]) + 40 * 4 / pf["total_pln"] * 100 - 100) < 0.01)

# 4. scenariusz kryzysowy: krach BTC, skrajny strach, włamanie w obserwowanym projekcie
cfg = json.load(open(os.path.join(HERE, "..", "config", "watchlist.json"), encoding="utf-8"))
monitor.headlines = lambda a: [{"title": "Test: przyczyna spadku", "link": "https://example.com", "source": "test"}]
sent_msgs = []
notify.send = lambda cat, title, body: sent_msgs.append((cat, title, body)) or "test"
sent_crisis = {"crypto": [{"value": 6, "label": "Extreme Fear"}], "stocks": {"value": 20, "label": "extreme fear"}}
hacks = [{"date": "2026-12-08", "name": "Bitcoin", "amount_usd": 9e7, "technique": "test", "chain": ["Bitcoin"], "source": None}]
state = {}
cands = monitor.evaluate(cfg, assets, pf, sent_crisis, hacks, state)
cats = {(c[0].split(":")[0], c[1]) for c in cands}
check("kryzys: strata pozycji -> ZAGROŻENIE", ("loss", "ZAGROZENIE") in cats)
check("kryzys: spadek 24h posiadanego -> OSTRZEŻENIE", ("drop1d", "OSTRZEZENIE") in cats)
check("kryzys: spadek od szczytu -> ZAGROŻENIE", ("dd90", "ZAGROZENIE") in cats)
check("kryzys: skok wolumenu", ("vol", "OSTRZEZENIE") in cats)
check("kryzys: skrajny Fear & Greed", ("fng", "OBSERWACJA") in cats)
check("kryzys: włamanie w posiadanym projekcie", ("hack", "ZAGROZENIE") in cats)
check("kryzys: pozycja z dźwignią", ("flags", "OSTRZEZENIE") in cats)
body = next(c[3] for c in cands if c[0] == "loss:BTC")
for frag in ("Cena:", "Twoja pozycja:", "Udział w portfelu", "Co piszą media", "Pytania kontrolne", "Źródła", "nie rekomendacja"):
    check(f"treść alertu zawiera: {frag}", frag in body)

# 5. deduplikacja
n1 = len(monitor.dispatch(cands, state, cfg))
n2 = len(monitor.dispatch(cands, state, cfg))
check("deduplikacja: pierwszy przebieg wysyła", n1 == len(cands))
check("deduplikacja: drugi przebieg nic nie powtarza", n2 == 0)
worse = [(k, c, t, b, s + 1) if k == "loss:BTC" else (k, c, t, b, s) for k, c, t, b, s in cands]
check("deduplikacja: pogorszenie wysyła ponownie", len(monitor.dispatch(worse, state, cfg)) == 1)
monitor.dispatch([c for c in cands if c[0] != "fng"], state, cfg)
check("deduplikacja: ustąpienie warunku czyści alert", "fng" not in state["active_alerts"])

# 6. awaria źródła: alert po 3 nieudanych przebiegach
sent_msgs.clear()
st = {}
for _ in range(3):
    monitor.health_alerts({"CoinGecko": {"ok": False, "error": "HTTP 429"}}, st, cfg)
check("awaria: powiadomienie po 3 błędach", len(sent_msgs) == 1 and sent_msgs[0][0] == "AWARIA")

# 7. pełny przebieg z podstawionym eToro (dane rynkowe prawdziwe, z internetu)
etoro.configured = lambda: True
etoro.portfolio = lambda: SAMPLE
etoro.trade_history = lambda days=364: [{"symbol": "ETH", "close": "2026-11-02T10:00:00Z", "investment_usd": 50,
                                         "net_profit_usd": -5, "fees_usd": 0.5}]
os.environ["PRIVATE_CONFIG"] = json.dumps({"deposits": [{"date": "2026-10-01", "pln": 1000}], "emergency_fund_pln": 5000})
monitor.main()
dash = crypto_box.load(os.path.join(os.environ["AIC_DATA_DIR"], "dashboard.enc.json"), os.environ["DASHBOARD_PASSWORD"])
check("pełny przebieg: dane panelu z portfelem", dash["portfolio"] and dash["portfolio"]["total_pln"] > 0 and not dash["demo"])
check("pełny przebieg: raport miesięczny", len(dash["reports"]) == 1 and dash["reports"][0]["portfolio"])
print(f"\nWszystkie testy zaliczone: {len(PASSED)}. Dane testowe panelu: {os.environ['AIC_DATA_DIR']}")
