"""Pomocnik: odczytuje Twój chat_id z bota Telegram i wysyła wiadomość testową.

1. W Telegramie napisz do @BotFather: /newbot, nadaj nazwę, skopiuj token.
2. Napisz cokolwiek do swojego nowego bota (np. "start").
3. Uruchom: python tools/telegram_chat_id.py  i wklej token (nie wyświetla się na ekranie).
Token nie jest nigdzie zapisywany.
"""
import getpass
import json
import urllib.parse
import urllib.request

import re
import urllib.error

raw = getpass.getpass("Token bota (wklej prawym przyciskiem myszy i Enter): ")
m = re.search(r"\d{6,12}:[A-Za-z0-9_-]{30,}", raw)
digits = sum(c.isdigit() for c in raw)
print(f"Wklejono {len(raw.strip())} znaków.")
if not m:
    raise SystemExit("❌ To nie wygląda na token. Token ma postać 123456789:AAH... (cyfry, dwukropek, ok. 35 znaków).\n"
                     "   Skopiuj go z wiadomości BotFathera, w której jest napisane „Use this token to access the HTTP API”.")
token = m.group(0)
try:
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getMe", timeout=20) as r:
        me = json.loads(r.read())["result"]
    print(f"Token należy do bota: @{me['username']}")
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getWebhookInfo", timeout=20) as r:
        if json.loads(r.read())["result"].get("url"):
            raise SystemExit("❌ Bot ma ustawiony webhook, więc wiadomości do niego nie są widoczne dla skryptu.")
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20) as r:
        upd = json.loads(r.read()).get("result", [])
except urllib.error.HTTPError as e:
    if e.code == 401:
        raise SystemExit("❌ Telegram nie zna tego tokenu (401). Sprawdź, czy skopiowałeś cały token z najnowszej wiadomości BotFathera.\n"
                         "   Jeśli robiłeś /revoke albo tworzyłeś bota kilka razy, ważny jest tylko najnowszy token.")
    if e.code == 409:
        raise SystemExit("❌ Bot ma ustawiony webhook. Napisz do BotFathera albo utwórz nowego bota.")
    raise
chats = {u["message"]["chat"]["id"]: u["message"]["chat"].get("first_name", "") for u in upd if "message" in u}
if not chats:
    raise SystemExit(f"Brak wiadomości do @{me['username']}. Sprawdź, czy w Telegramie piszesz do bota o dokładnie tej nazwie.\n"
                     "Jeśli nazwa jest inna, ten token należy do innego bota: skopiuj token właściwego bota z BotFathera (/mybots).")
for cid, name in chats.items():
    data = urllib.parse.urlencode({"chat_id": cid, "text": "✅ AI Investment Center: test powiadomień działa."}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=20).read()
    print(f"TELEGRAM_CHAT_ID = {cid}   ({name})  <- wiadomość testowa wysłana")
