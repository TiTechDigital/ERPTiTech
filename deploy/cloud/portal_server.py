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
from urllib.parse import parse_qs, urlsplit

CONFIG = os.environ.get("PORTAL_CONFIG", "/etc/titech-portal/config.json")
HERE = os.path.dirname(os.path.abspath(__file__))
SESSION_SECONDS = 12 * 3600
MAX_FAILS, LOCK_SECONDS = 5, 15 * 60
COOKIE = "titech_cloud"
cfg = json.load(open(CONFIG))
SECRET = base64.b64decode(cfg["secret"])
fails = {}  # ip -> [count, locked_until]

PAGE_CSS = """*{box-sizing:border-box}html,body{height:100%}body{margin:0;font-family:Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#101923;background:#fff;-webkit-font-smoothing:antialiased}
.shell{min-height:100vh;display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,1fr)}
.brand{position:relative;overflow:hidden;background:#0d1620;color:#fff;padding:56px 56px 40px;display:flex;flex-direction:column;justify-content:space-between}
.brand:before{content:"";position:absolute;inset:0;background:radial-gradient(900px 500px at 85% -10%,rgba(56,189,248,.22),transparent 60%),radial-gradient(700px 500px at -10% 110%,rgba(37,99,235,.28),transparent 60%)}
.brand>*{position:relative}.mark{display:flex;align-items:center;gap:12px;font-weight:700;font-size:19px;letter-spacing:.2px}.mark img{width:40px;height:40px;border-radius:10px}
.brand h2{font-size:34px;line-height:1.15;margin:0 0 14px;font-weight:700;letter-spacing:-.4px;max-width:440px}.brand p.l{margin:0;color:#a9b4c2;font-size:16px;line-height:1.55;max-width:420px}
.apps{list-style:none;margin:36px 0 0;padding:0;display:grid;gap:12px}.apps li{display:flex;align-items:center;gap:14px;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.09);border-radius:14px;padding:12px 16px;max-width:420px}
.apps img{width:36px;height:36px;border-radius:9px;flex:none;background:#fff}.apps b{display:block;font-size:15px}.apps span{font-size:13px;color:#a9b4c2}
.brand small{color:#7f8b9a;font-size:12.5px}
.side{display:flex;align-items:center;justify-content:center;padding:40px 28px;background:#fff}.box{width:100%;max-width:380px}
.box .mob{display:none}.box h1{font-size:28px;margin:0 0 8px;font-weight:700;letter-spacing:-.3px}.box p.s{margin:0 0 28px;color:#5b6573;font-size:15px;line-height:1.5}
label{display:block;font-size:13.5px;font-weight:600;margin:0 0 7px;color:#1d2733}.f{margin-bottom:18px}.w{position:relative}
input{width:100%;height:50px;padding:0 14px;border:1px solid #cdd3db;border-radius:12px;font-size:16px;background:#fff;color:#101923;transition:border-color .15s,box-shadow .15s}
input:hover{border-color:#9aa5b1}input:focus{outline:0;border-color:#101923;box-shadow:0 0 0 4px rgba(16,25,35,.1)}
.w input{padding-right:70px}.eye{position:absolute;right:6px;top:6px;height:38px;padding:0 12px;border:0;background:transparent;color:#5b6573;font-size:13px;font-weight:600;cursor:pointer;border-radius:8px;width:auto;margin:0}.eye:hover{background:#f1f3f5;color:#101923}
button.go{width:100%;height:52px;margin-top:6px;border:0;border-radius:12px;background:#101923;color:#fff;font-size:16px;font-weight:600;cursor:pointer;transition:background .15s,transform .05s}
button.go:hover{background:#1b2a3a}button.go:active{transform:translateY(1px)}button.go:focus-visible{outline:0;box-shadow:0 0 0 4px rgba(16,25,35,.25)}
.err{display:flex;gap:10px;align-items:flex-start;background:#fef2f2;color:#991b1b;border:1px solid #fecaca;border-radius:12px;padding:12px 14px;font-size:14px;line-height:1.4;margin-bottom:20px}
.sec{display:flex;align-items:center;gap:8px;margin-top:22px;color:#6b7684;font-size:13px}.sec svg{flex:none}
.foot{margin-top:40px;font-size:12px;color:#8a93a0}
.pg{min-height:100vh;display:flex;flex-direction:column;align-items:center;padding:56px 20px 32px;background:#f6f7f9}
.pg h1{font-size:28px;margin:18px 0 8px;letter-spacing:-.3px;text-align:center}.pg p.s{margin:0 0 34px;color:#5b6573;text-align:center;max-width:440px;line-height:1.5}
.g{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:18px;width:100%;max-width:600px}
a.c{background:#fff;border:1px solid #e3e6ea;border-radius:18px;padding:28px 14px 22px;text-align:center;text-decoration:none;color:inherit;display:block;transition:border-color .15s,box-shadow .15s,transform .15s}
a.c:hover{border-color:#101923;box-shadow:0 8px 24px rgba(16,25,35,.08);transform:translateY(-2px)}a.c img{width:76px;height:76px;border-radius:18px;display:block;margin:0 auto 14px}a.c b{display:block;font-size:16px}a.c span{font-size:13px;color:#5b6573}
.pg .top{display:flex;width:100%;max-width:600px;justify-content:flex-end}form.out button{height:auto;width:auto;margin:0;padding:8px 16px;background:#fff;color:#44505e;border:1px solid #cdd3db;border-radius:10px;font-size:13px;font-weight:600;cursor:pointer}form.out button:hover{background:#f1f3f5}
.pg footer{margin-top:40px;font-size:12px;color:#8a93a0}
@media(max-width:860px){.shell{grid-template-columns:1fr}.brand{display:none}.side{align-items:flex-start;padding-top:64px;min-height:100vh}.box .mob{display:flex;align-items:center;gap:12px;font-weight:700;font-size:18px;margin-bottom:36px}.box .mob img{width:40px;height:40px;border-radius:10px}}"""

I18N = {
    "it": {"title": "Accedi a TiTech Cloud", "sub": "Inserisci nome utente e password per vedere le applicazioni.", "user": "Nome utente", "pw": "Password", "go": "Accedi", "bad": "Nome utente o password non corretti.", "lock": "Troppi tentativi. Riprova tra qualche minuto.", "pick": "Scegli un'applicazione. Ognuna ha il proprio nome utente e la propria password.", "erp": "Contabilità, vendite, magazzino", "hr": "Persone e paghe", "wms": "Gestione del magazzino", "out": "Esci", "foot": "TiTech Digital · Accesso riservato", "hero": "ERP, paghe e magazzino, in un unico posto.", "lead": "Accedi per aprire le tue applicazioni. Ognuna ha il proprio nome utente e la propria password.", "show": "Mostra", "hide": "Nascondi", "sec": "Connessione protetta (HTTPS)", "welcome": "Bentornato"},
    "sq": {"title": "Hyr në TiTech Cloud", "sub": "Shkruani përdoruesin dhe fjalëkalimin për të parë aplikacionet.", "user": "Përdoruesi", "pw": "Fjalëkalimi", "go": "Hyr", "bad": "Përdoruesi ose fjalëkalimi nuk është i saktë.", "lock": "Shumë përpjekje. Provoni pas disa minutash.", "pick": "Zgjidhni një aplikacion. Secili ka përdoruesin dhe fjalëkalimin e vet.", "erp": "Kontabilitet, shitje, magazinë", "hr": "Njerëz dhe pagat", "wms": "Menaxhimi i magazinës", "out": "Dil", "foot": "TiTech Digital · Qasje private", "hero": "ERP, pagat dhe magazina, në një vend.", "lead": "Hyni për të hapur aplikacionet tuaja. Secili ka përdoruesin dhe fjalëkalimin e vet.", "show": "Shfaq", "hide": "Fshih", "sec": "Lidhje e sigurt (HTTPS)", "welcome": "Mirë se u ktheve"},
    "en": {"title": "Sign in to TiTech Cloud", "sub": "Enter your username and password to see the applications.", "user": "Username", "pw": "Password", "go": "Sign in", "bad": "Wrong username or password.", "lock": "Too many attempts. Try again in a few minutes.", "pick": "Choose an application. Each one has its own username and password.", "erp": "Accounting, sales, stock", "hr": "People and payroll", "wms": "Warehouse management", "out": "Sign out", "foot": "TiTech Digital · Private access", "hero": "ERP, payroll and warehouse, in one place.", "lead": "Sign in to open your applications. Each one has its own username and password.", "show": "Show", "hide": "Hide", "sec": "Secure connection (HTTPS)", "welcome": "Welcome back"},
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


SCRIPT = """(function(){var b=document.getElementById('eye'),p=document.getElementById('p');if(!b)return;b.addEventListener('click',function(){var s=p.type==='password';p.type=s?'text':'password';b.textContent=s?b.dataset.hide:b.dataset.show;b.setAttribute('aria-pressed',s)})})();"""
SCRIPT_HASH = "'sha256-" + base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode() + "'"
LOCK = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>'
WARN = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex:none;margin-top:1px"><circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/></svg>'


def doc(body, lg, script=False):
    sc = f"<script>{SCRIPT}</script>" if script else ""
    return f'<!doctype html><html lang="{lg}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><meta name="color-scheme" content="light"><title>TiTech Cloud</title><style>{PAGE_CSS}</style></head><body>{body}{sc}</body></html>'


def login_page(lg, msg=""):
    t = I18N[lg]
    err = f'<div class="err" role="alert">{WARN}<span>{html.escape(msg)}</span></div>' if msg else ""
    apps = "".join(f'<li><img alt="" src="{LOGOS[k]}"><div><b>{n}</b><span>{t[k]}</span></div></li>' for k, n in (("erp", "TiTechERP"), ("hr", "TiTech HR"), ("wms", "Stokka WMS")))
    body = f'''<div class="shell"><aside class="brand"><div class="mark"><img alt="" src="{LOGOS["erp"]}">TiTech Cloud</div>
<div><h2>{t["hero"]}</h2><p class="l">{t["lead"]}</p><ul class="apps">{apps}</ul></div><small>{t["foot"]}</small></aside>
<main class="side"><div class="box"><div class="mob"><img alt="" src="{LOGOS["erp"]}">TiTech Cloud</div>
<h1>{t["welcome"]}</h1><p class="s">{t["sub"]}</p>
<form method="post" action="/login">{err}
<div class="f"><label for="u">{t["user"]}</label><input id="u" name="username" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" required autofocus></div>
<div class="f"><label for="p">{t["pw"]}</label><div class="w"><input id="p" name="password" type="password" autocomplete="current-password" required><button type="button" class="eye" id="eye" data-show="{t["show"]}" data-hide="{t["hide"]}" aria-pressed="false">{t["show"]}</button></div></div>
<button class="go" type="submit">{t["go"]}</button></form>
<div class="sec">{LOCK}<span>{t["sec"]}</span></div></div></main></div>'''
    return doc(body, lg, True)


def portal_page(lg):
    t = I18N[lg]
    body = f'''<div class="pg"><div class="top"><form class="out" method="post" action="/logout"><button type="submit">{t["out"]}</button></form></div>
<h1>TiTech Cloud</h1><p class="s">{t["pick"]}</p><div class="g">
<a class="c" href="https://clouderp.titechdigital.it"><img src="{LOGOS["erp"]}" alt=""><b>TiTechERP</b><span>{t["erp"]}</span></a>
<a class="c" href="https://cloudhr.titechdigital.it"><img src="{LOGOS["hr"]}" alt=""><b>TiTech HR</b><span>{t["hr"]}</span></a>
<a class="c" href="https://wms.titechdigital.it"><img src="{LOGOS["wms"]}" alt=""><b>Stokka WMS</b><span>{t["wms"]}</span></a></div>
<footer>{t["foot"]}</footer></div>'''
    return doc(body, lg)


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
        self.send_header("Content-Security-Policy", "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src " + SCRIPT_HASH + "; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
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
        return o is None or urlsplit(o).netloc == (self.headers.get("Host") or "")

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
