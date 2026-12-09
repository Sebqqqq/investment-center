"""Test połączenia z eToro. Klucze wpisujesz ukryte, nie są nigdzie zapisywane.

Uruchom: python tools/etoro_test.py
Wynik (bez kluczy) możesz skopiować do czatu z Claude.
"""
import getpass
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ["ETORO_API_KEY"] = getpass.getpass("Public API Key (wklej i Enter, nie będzie widoczny): ").strip()
os.environ["ETORO_USER_KEY"] = getpass.getpass("User Key (wklej i Enter, nie będzie widoczny): ").strip()

import etoro  # noqa: E402

for name in ("ETORO_API_KEY", "ETORO_USER_KEY"):
    os.environ[name] = os.environ[name].strip().strip('"').strip("'")
print(f"\nDługość Public API Key: {len(os.environ['ETORO_API_KEY'])} znaków, User Key: {len(os.environ['ETORO_USER_KEY'])} znaków")
if not os.environ["ETORO_API_KEY"] or not os.environ["ETORO_USER_KEY"]:
    raise SystemExit("❌ Któryś klucz jest pusty. Wklejaj prawym przyciskiem myszy (Ctrl+V w ukrytym polu bywa ignorowane).")
if os.environ["ETORO_API_KEY"] == os.environ["ETORO_USER_KEY"]:
    raise SystemExit("❌ Oba klucze są takie same. Drugi musi być User Key wygenerowanym dla klucza „AI Investment Center odczyt”.")

try:
    pf = etoro.portfolio()
    print(f"\n✅ Portfel: {len(pf['positions'])} pozycji, wolne środki {pf['cash_usd']:.2f} USD, "
          f"niezrealizowany wynik {pf['unrealized_pnl_usd']} USD")
    for p in pf["positions"][:30]:
        print(f"   {p.get('symbol') or p['instrument_id']:10} typ={p.get('type')} wartość={p['value_usd']:.2f} USD "
              f"wynik={p['pnl_usd']} dźwignia={p['leverage']} rozliczenie={p['settlement']}")
    missing = [k for k in ("symbol", "pnl_usd", "current_rate") if any(p.get(k) is None for p in pf["positions"])]
    print("   Brakujące pola:", ", ".join(missing) if missing else "brak, wszystko odczytane")
except etoro.EToroError as e:
    print("\n❌ Portfel:", e)
try:
    h = etoro.trade_history()
    print(f"✅ Historia transakcji: {len(h)} zamkniętych w ostatnim roku")
except etoro.EToroError as e:
    print("❌ Historia:", e)
