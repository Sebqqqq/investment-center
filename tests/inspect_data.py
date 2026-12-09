"""Podgląd odszyfrowanych danych panelu i porównanie cen z drugim źródłem (kontrola jakości)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import crypto_box  # noqa: E402
import sources as S  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
d = crypto_box.load(os.path.join(ROOT, "data", "dashboard.enc.json"), os.environ["DASHBOARD_PASSWORD"])
print("wygenerowano:", d["generated_at"], "| USD/PLN:", d["fx"]["USD"], d["fx"]["_date"])
for s, a in d["assets"].items():
    print(f"{s:7} {a.get('price_usd') or 0:>12,.2f} {a.get('ccy','')}  PLN {a.get('price_pln') or 0:>12,.2f}  "
          f"1d {a.get('ch_1d') or 0:+6.1f}%  30d {a.get('ch_30d') or 0:+6.1f}%  dd90 {a.get('dd_90d') or 0:+6.1f}%  "
          f"vol× {a.get('vol_ratio') or 0:.1f}  upd {a.get('updated')}")
print("F&G krypto:", d["sentiment"]["crypto"][0] if d["sentiment"]["crypto"] else None, "| akcje:", d["sentiment"]["stocks"])
print("Makro:", {k: v.get("value") for k, v in (d["macro"] or {}).items()})
print("Włamania 14 dni:", len(d["hacks"]), [h["name"] for h in d["hacks"][:5]])
print("Raporty:", [r["title"] for r in d["reports"]])

# kontrola krzyżowa: CoinGecko vs Yahoo
for s, y in (("BTC", "BTC-USD"), ("ETH", "ETH-USD")):
    yp = S.yahoo_chart(y, "5d")["price"]
    cg = d["assets"][s]["price_usd"]
    print(f"Kontrola {s}: CoinGecko {cg:,.2f} vs Yahoo {yp:,.2f} -> różnica {abs(cg / yp - 1) * 100:.2f}%")
