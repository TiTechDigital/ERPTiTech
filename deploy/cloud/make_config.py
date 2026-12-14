#!/usr/bin/env python3
"""Crea /etc/titech-portal/config.json dalla riga 'Password:' di un file di accessi. Non stampa nulla di segreto.
Uso: make_config.py <file-accessi> <nome-utente> <config-di-uscita>"""
import base64, hashlib, json, os, sys
src, user, out = sys.argv[1:4]
pw = next(l.split(":", 1)[1].strip() for l in open(src) if l.startswith("Password:"))
salt, secret, it = os.urandom(16), os.urandom(32), 600000
h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, it)
os.makedirs(os.path.dirname(out), exist_ok=True)
fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump({"user": user, "salt": base64.b64encode(salt).decode(), "iterations": it, "hash": base64.b64encode(h).decode(), "secret": base64.b64encode(secret).decode()}, f)
print("config scritta")
