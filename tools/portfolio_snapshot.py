"""Podgląd portfela w terminalu: pobiera najnowsze zaszyfrowane dane z GitHuba i odszyfrowuje je Twoim hasłem.

Uruchom: python tools/portfolio_snapshot.py
Hasło wpisujesz ukryte; nie jest nigdzie zapisywane.
"""
import getpass
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import crypto_box  # noqa: E402

URL = "https://raw.githubusercontent.com/Sebqqqq/investment-center/main/data/dashboard.enc.json"


def z(v):
    return "brak" if v is None else f"{v:,.2f} zł".replace(",", " ")


def p(v):
    return "brak" if v is None else f"{v:+.1f}%"


req = urllib.request.Request(URL + f"?t={datetime.now().timestamp():.0f}", headers={"User-Agent": "AIInvestmentCenter"})
box = json.loads(urllib.request.urlopen(req, timeout=20).read())
try:
    d = crypto_box.decrypt(box, getpass.getpass("Hasło do panelu (ukryte, Enter): "))
except Exception:  # noqa: BLE001
    raise SystemExit("❌ Nieprawidłowe hasło.")

age = (datetime.now(timezone.utc) - datetime.fromisoformat(d["generated_at"])).total_seconds() / 60
print(f"\nDane z: {d['generated_at'][:16].replace('T', ' ')} UTC ({age:.0f} min temu) | USD/PLN {d['fx']['USD']} ({d['fx'].get('_date')})")
pf = d.get("portfolio")
if not pf:
    raise SystemExit("Brak danych portfela.")
print(f"\nPORTFEL: {z(pf['total_pln'])} | w aktywach {z(pf['invested_value_pln'])} | gotówka {z(pf['cash_pln'])}")
print(f"Niezrealizowany wynik: {z(pf['unrealized_pln'])} | wpłaty: {z(pf['deposits_pln'])} | wynik łączny: {z(pf['total_pnl_pln'])} | opłaty: {z(pf['fees_pln'])}")
if pf["risk_flags"]:
    print("Pozycje z dźwignią/CFD/krótkie:", ", ".join(pf["risk_flags"]))
print("\nPOZYCJE:")
for x in pf["positions"]:
    avg = f"{x['avg_open_usd']:.2f} {x.get('ccy', 'USD')}" if x.get("avg_open_usd") else "brak"
    print(f"  {x['symbol']:10} {x.get('name') or '':28} typ={x.get('type')}  wartość {z(x['value_pln'])}  zainwest. {z(x['invested_pln'])}  "
          f"wynik {z(x['pnl_pln'])} ({p(x['pnl_pct'])})  udział {x['weight']:.1f}%  śr. cena {avg}  24h {p(x.get('ch_1d'))}  od szczytu 90d {p(x.get('dd_90d'))}")
hist = d.get("value_history", [])
if len(hist) > 1:
    print(f"\nHistoria: {hist[0]['date']} {z(hist[0]['total_pln'])} -> {hist[-1]['date']} {z(hist[-1]['total_pln'])}")
print(f"\nZamknięte transakcje (rok): {len(d.get('trades') or [])}")
print("Ostatnie alerty:")
for a in d.get("alerts", [])[-5:]:
    print(f"  {a['at'][:16]} {a['category']}: {a['title']}")
