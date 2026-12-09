"""Szyfrowanie danych panelu (AES-256-GCM, klucz z hasła przez PBKDF2-SHA256).

Ten sam format odszyfrowuje przeglądarka (WebCrypto) w dashboard/index.html.
Bez hasła plik *.enc.json jest bezużyteczny, więc może leżeć w publicznym repozytorium.
"""
import base64
import hashlib
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ITER = 310_000


def _key(password, salt, iterations=ITER):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations, 32)


def encrypt(obj, password):
    salt, iv = os.urandom(16), os.urandom(12)
    ct = AESGCM(_key(password, salt)).encrypt(iv, json.dumps(obj, ensure_ascii=False).encode(), None)
    b = lambda x: base64.b64encode(x).decode()  # noqa: E731
    return {"v": 1, "kdf": "PBKDF2-SHA256", "iter": ITER, "salt": b(salt), "iv": b(iv), "ct": b(ct)}


def decrypt(box, password):
    d = lambda k: base64.b64decode(box[k])  # noqa: E731
    pt = AESGCM(_key(password, d("salt"), box["iter"])).decrypt(d("iv"), d("ct"), None)
    return json.loads(pt)


def save(path, obj, password):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(encrypt(obj, password), f)


def load(path, password, default=None):
    """Odczyt; po zmianie hasła próbuje DASHBOARD_PASSWORD_OLD, a w ostateczności zaczyna od czystego stanu."""
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        box = json.load(f)
    for pw in (password, os.environ.get("DASHBOARD_PASSWORD_OLD")):
        if not pw:
            continue
        try:
            return decrypt(box, pw)
        except Exception:  # noqa: BLE001
            continue
    print(f"  ! Nie można odszyfrować {os.path.basename(path)} (zmienione hasło?). Zaczynam od czystego stanu.")
    return default
