"""Wysyłka powiadomień: Telegram (prywatny bot) lub ntfy jako zapas. Bez konfiguracji: wydruk na konsolę."""
import json
import os
import urllib.parse
import urllib.request

CATEGORIES = {
    "PROG_ZAKUPU": "🟢 TWÓJ PRÓG ZAKUPOWY",
    "OBSERWACJA": "🔵 DO OBSERWACJI",
    "OSTRZEZENIE": "🟡 OSTRZEŻENIE",
    "ZAGROZENIE": "🔴 ZAGROŻENIE KAPITAŁU",
    "PROG_ZYSKU": "🟣 TWÓJ PRÓG ZYSKU",
    "RAPORT": "⚪ RAPORT INWESTYCYJNY",
    "AWARIA": "⚙️ AWARIA SYSTEMU",
}


def _telegram(text):
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return False
    for i in range(0, len(text), 3900):  # limit Telegrama: 4096 znaków
        data = urllib.parse.urlencode({
            "chat_id": chat, "text": text[i:i + 3900], "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }).encode()
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=20) as r:
            if json.loads(r.read()).get("ok") is not True:
                raise RuntimeError("Telegram odrzucił wiadomość")
    return True


def _ntfy(title, text):
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        return False
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=text.encode(), headers={"Title": title.encode("utf-8").decode("latin-1", "ignore")})
    urllib.request.urlopen(req, timeout=20).read()
    return True


def send(category, title, body):
    head = f"{CATEGORIES.get(category, category)}\n<b>{_esc(title)}</b>"
    text = f"{head}\n\n{body}"
    if _telegram(text):
        return "telegram"
    if _ntfy(f"{CATEGORIES.get(category, category)}: {title}", _strip(body)):
        return "ntfy"
    print("\n" + "=" * 60 + "\n" + _strip(text) + "\n" + "=" * 60)
    return "console"


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _strip(s):
    import re
    return re.sub(r"<[^>]+>", "", s)


esc = _esc
