#!/usr/bin/env python3
"""TiTech Cloud: pagina d'ingresso con login vero (modulo con nome utente e password).

Un solo file, solo libreria standard. Ascolta su 127.0.0.1 (porta 9091); Caddy fa da proxy HTTPS.
La configurazione (utente, hash della password con PBKDF2, chiave per i cookie) sta in un file
leggibile solo dal proprietario: /etc/titech-portal/config.json. Nessuna password nel codice.

  GET  /        pagina d'ingresso se c'e' una sessione valida, altrimenti il modulo di accesso
  POST /login   controlla utente e password, imposta il cookie di sessione
  POST /logout  chiude la sessione
Dopo 5 tentativi sbagliati dallo stesso indirizzo l'accesso resta chiuso 15 minuti.
"""
import base64, hashlib, hmac, json, os, sys, time, html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

CONFIG = os.environ.get("PORTAL_CONFIG", "/etc/titech-portal/config.json")
HERE = os.path.dirname(os.path.abspath(__file__))
SESSION_SECONDS = 12 * 3600
MAX_FAILS, LOCK_SECONDS = 5, 15 * 60
COOKIE = "titech_cloud"
cfg = json.load(open(CONFIG))
SECRET = base64.b64decode(cfg["secret"])
fails = {}  # ip -> [count, locked_until]

PAGE_CSS = """*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#f6f7f9;color:#101923;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:32px 20px}
h1{font-size:24px;margin:0 0 6px;text-align:center}p.s{margin:0 0 28px;color:#5b6573;text-align:center;max-width:420px}
.card{background:#fff;border:1px solid #e3e6ea;border-radius:18px;padding:28px;width:100%;max-width:380px}
label{display:block;font-size:13px;font-weight:600;margin:14px 0 6px}input{width:100%;padding:12px 14px;border:1px solid #cfd5dc;border-radius:10px;font-size:16px}
input:focus{outline:2px solid #101923;border-color:#101923}button{width:100%;margin-top:22px;padding:13px;border:0;border-radius:10px;background:#101923;color:#fff;font-size:16px;font-weight:600;cursor:pointer}
.err{background:#fdecec;color:#9b1c1c;border-radius:10px;padding:10px 12px;font-size:14px;margin-bottom:6px}
.logo{width:72px;height:72px;border-radius:18px;margin:0 auto 18px;display:block}
.g{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:18px;width:100%;max-width:560px}
a.c{background:#fff;border:1px solid #e3e6ea;border-radius:18px;padding:26px 14px 20px;text-align:center;text-decoration:none;color:inherit;display:block}
a.c:hover{border-color:#101923}a.c img{width:76px;height:76px;border-radius:18px;display:block;margin:0 auto 14px}a.c b{display:block;font-size:16px}a.c span{font-size:13px;color:#5b6573}
footer{margin-top:32px;font-size:12px;color:#8a93a0;text-align:center}form.out{margin-top:10px}form.out button{width:auto;margin:0;padding:8px 18px;background:transparent;color:#5b6573;border:1px solid #cfd5dc;font-size:13px;font-weight:500}"""

I18N = {
    "it": {"title": "Accedi a TiTech Cloud", "sub": "Inserisci nome utente e password per vedere le applicazioni.", "user": "Nome utente", "pw": "Password", "go": "Accedi", "bad": "Nome utente o password non corretti.", "lock": "Troppi tentativi. Riprova tra qualche minuto.", "pick": "Scegli un'applicazione. Ognuna ha il proprio nome utente e la propria password.", "erp": "Contabilità, vendite, magazzino", "hr": "Persone e paghe", "wms": "Gestione del magazzino", "out": "Esci", "foot": "TiTech Digital · Accesso riservato"},
    "sq": {"title": "Hyr në TiTech Cloud", "sub": "Shkruani përdoruesin dhe fjalëkalimin për të parë aplikacionet.", "user": "Përdoruesi", "pw": "Fjalëkalimi", "go": "Hyr", "bad": "Përdoruesi ose fjalëkalimi nuk është i saktë.", "lock": "Shumë përpjekje. Provoni pas disa minutash.", "pick": "Zgjidhni një aplikacion. Secili ka përdoruesin dhe fjalëkalimin e vet.", "erp": "Kontabilitet, shitje, magazinë", "hr": "Njerëz dhe pagat", "wms": "Menaxhimi i magazinës", "out": "Dil", "foot": "TiTech Digital · Qasje private"},
    "en": {"title": "Sign in to TiTech Cloud", "sub": "Enter your username and password to see the applications.", "user": "Username", "pw": "Password", "go": "Sign in", "bad": "Wrong username or password.", "lock": "Too many attempts. Try again in a few minutes.", "pick": "Choose an application. Each one has its own username and password.", "erp": "Accounting, sales, stock", "hr": "People and payroll", "wms": "Warehouse management", "out": "Sign out", "foot": "TiTech Digital · Private access"},
}
LOGOS = {k: open(os.path.join(HERE, "logo_" + k + ".b64")).read().strip() for k in ("erp", "hr", "wms")}


def lang(h):
    a = (h.headers.get("Accept-Language") or "en").lower()
    for part in a.split(","):
        c = part.split(";")[0].strip()[:2]
        if c in I18N:
            return c
    return "en"


def sign(exp):
    msg = str(exp).encode()
    return base64.urlsafe_b64encode(msg).decode() + "." + hmac.new(SECRET, msg, hashlib.sha256).hexdigest()


def valid(token):
    try:
        b, sig = token.split(".", 1)
        msg = base64.urlsafe_b64decode(b.encode())
        ok = hmac.compare_digest(sig, hmac.new(SECRET, msg, hashlib.sha256).hexdigest())
        return ok and int(msg) > time.time()
    except Exception:
        return False


def check_password(user, pw):
    salt = base64.b64decode(cfg["salt"])
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, cfg["iterations"])
    ok_pw = hmac.compare_digest(base64.b64encode(h).decode(), cfg["hash"])
    ok_user = hmac.compare_digest(user.encode(), cfg["user"].encode())
    return ok_pw and ok_user


def doc(t, body, lg):
    return f'<!doctype html><html lang="{lg}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>TiTech Cloud</title><style>{PAGE_CSS}</style></head><body>{body}</body></html>'


def login_page(lg, msg=""):
    t = I18N[lg]
    err = f'<div class="err" role="alert">{html.escape(msg)}</div>' if msg else ""
    body = f'''<img class="logo" alt="" src="{LOGOS["erp"]}"><h1>{t["title"]}</h1><p class="s">{t["sub"]}</p>
<form class="card" method="post" action="/login">{err}
<label for="u">{t["user"]}</label><input id="u" name="username" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" required autofocus>
<label for="p">{t["pw"]}</label><input id="p" name="password" type="password" autocomplete="current-password" required>
<button type="submit">{t["go"]}</button></form><footer>{t["foot"]}</footer>'''
    return doc(t, body, lg)


def portal_page(lg):
    t = I18N[lg]
    body = f'''<h1>TiTech Cloud</h1><p class="s">{t["pick"]}</p><div class="g">
<a class="c" href="https://clouderp.titechdigital.it"><img src="{LOGOS["erp"]}" alt=""><b>TiTechERP</b><span>{t["erp"]}</span></a>
<a class="c" href="https://cloudhr.titechdigital.it"><img src="{LOGOS["hr"]}" alt=""><b>TiTech HR</b><span>{t["hr"]}</span></a>
<a class="c" href="https://wms.titechdigital.it"><img src="{LOGOS["wms"]}" alt=""><b>Stokka WMS</b><span>{t["wms"]}</span></a></div>
<form class="out" method="post" action="/logout"><button type="submit">{t["out"]}</button></form><footer>{t["foot"]}</footer>'''
    return doc(t, body, lg)


class H(BaseHTTPRequestHandler):
    server_version = "TiTechCloud"
    sys_version = ""

    def log_message(self, fmt, *a):
        sys.stderr.write("%s %s\n" % (self.client_address[0], fmt % a))

    def ip(self):
        return self.headers.get("X-Forwarded-For", self.client_address[0]).split(",")[0].strip()

    def send(self, code, body="", ctype="text/html; charset=utf-8", headers=()):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("Content-Security-Policy", "default-src 'none'; img-src data:; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def cookie_ok(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE and valid(v):
                return True
        return False

    def same_origin(self):
        o = self.headers.get("Origin")
        return o is None or o == "https://" + (self.headers.get("Host") or "")

    def do_GET(self):
        lg = lang(self)
        if self.path.split("?")[0] not in ("/", "/login"):
            return self.send(404, "Not found", "text/plain")
        self.send(200, portal_page(lg) if self.cookie_ok() else login_page(lg))

    def do_POST(self):
        lg = lang(self)
        if not self.same_origin():
            return self.send(403, "Forbidden", "text/plain")
        n = min(int(self.headers.get("Content-Length") or 0), 4096)
        form = parse_qs(self.rfile.read(n).decode("utf-8", "ignore"))
        path = self.path.split("?")[0]
        if path == "/logout":
            return self.send(303, "", headers=[("Location", "/"), ("Set-Cookie", f"{COOKIE}=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Lax")])
        if path != "/login":
            return self.send(404, "Not found", "text/plain")
        ip, now = self.ip(), time.time()
        cnt, until = fails.get(ip, [0, 0])
        if until > now:
            return self.send(429, login_page(lg, I18N[lg]["lock"]), headers=[("Retry-After", str(int(until - now)))])
        ok = check_password((form.get("username") or [""])[0].strip(), (form.get("password") or [""])[0])
        if ok:
            fails.pop(ip, None)
            tok = sign(int(now) + SESSION_SECONDS)
            return self.send(303, "", headers=[("Location", "/"), ("Set-Cookie", f"{COOKIE}={tok}; Path=/; Max-Age={SESSION_SECONDS}; Secure; HttpOnly; SameSite=Lax")])
        cnt += 1
        fails[ip] = [cnt, now + LOCK_SECONDS if cnt >= MAX_FAILS else 0]
        time.sleep(1)
        self.send(401, login_page(lg, I18N[lg]["lock"] if cnt >= MAX_FAILS else I18N[lg]["bad"]))


if __name__ == "__main__":
    port = int(os.environ.get("PORTAL_PORT", "9091"))
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
