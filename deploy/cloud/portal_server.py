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

I18N = {
    "it": {"title": "Accedi", "sub": "Un solo accesso per aprire ERP, paghe e magazzino.", "user": "Nome utente", "pw": "Password", "go": "Accedi", "bad": "Nome utente o password non corretti.", "lock": "Troppi tentativi. Riprova tra 15 minuti.", "pick": "Scegli l'applicazione", "pick2": "Ognuna ha il proprio nome utente e la propria password.", "erp": "Contabilità, vendite, acquisti e magazzino", "hr": "Persone, presenze e paghe", "wms": "Ubicazioni, movimenti e spedizioni", "out": "Esci", "foot": "TiTech Digital", "hero": "Magazzino, conti e persone. Un solo accesso.", "show": "Mostra", "hide": "Nascondi", "sec": "Connessione cifrata", "tag": "Accesso riservato"},
    "sq": {"title": "Hyr", "sub": "Një hyrje e vetme për ERP, pagat dhe magazinën.", "user": "Përdoruesi", "pw": "Fjalëkalimi", "go": "Hyr", "bad": "Përdoruesi ose fjalëkalimi nuk është i saktë.", "lock": "Shumë përpjekje. Provoni pas 15 minutash.", "pick": "Zgjidhni aplikacionin", "pick2": "Secili ka përdoruesin dhe fjalëkalimin e vet.", "erp": "Kontabilitet, shitje, blerje dhe magazinë", "hr": "Njerëz, prania dhe pagat", "wms": "Vendndodhje, lëvizje dhe dërgesa", "out": "Dil", "foot": "TiTech Digital", "hero": "Magazina, llogaritë dhe njerëzit. Një hyrje e vetme.", "show": "Shfaq", "hide": "Fshih", "sec": "Lidhje e kriptuar", "tag": "Qasje private"},
    "en": {"title": "Sign in", "sub": "One sign-in to open ERP, payroll and warehouse.", "user": "Username", "pw": "Password", "go": "Sign in", "bad": "Wrong username or password.", "lock": "Too many attempts. Try again in 15 minutes.", "pick": "Choose an application", "pick2": "Each one has its own username and password.", "erp": "Accounting, sales, purchasing and stock", "hr": "People, attendance and payroll", "wms": "Locations, movements and shipping", "out": "Sign out", "foot": "TiTech Digital", "hero": "Warehouse, accounts and people. One sign-in.", "show": "Show", "hide": "Hide", "sec": "Encrypted connection", "tag": "Private access"},
}
LOGOS = {k: open(os.path.join(HERE, "logo_" + k + ".b64")).read().strip() for k in ("erp", "hr", "wms")}


def rack_svg(w=640, h=760, bays=3, levels=4, strip=False, fit="meet"):
    """Elevazione tecnica di una scaffalatura a pallet; tre pallet evidenziati (ERP, HR, WMS)."""
    mx, top, bot = 36, 40, h - 64
    bw = (w - 2 * mx) / bays
    lh = (bot - top) / levels
    hot = {(0, 0): ("#FFFFFF", "ERP"), (1, 0): ("#38BDF8", "HR"), (2, 0): ("#2563EB", "WMS")} if strip else {(0, 2): ("#FFFFFF", "ERP"), (1, 1): ("#38BDF8", "HR"), (2, 2): ("#2563EB", "WMS")}
    o = [f'<svg class="rack" viewBox="0 0 {w} {h}" preserveAspectRatio="xMidYMid {fit}" aria-hidden="true" xmlns="http://www.w3.org/2000/svg">']
    for i in range(bays + 1):
        x = mx + i * bw
        o.append(f'<line x1="{x:.1f}" y1="{top - 14}" x2="{x:.1f}" y2="{bot}" stroke="#7E8DA3" stroke-width="3"/>')
        for k in range(levels * 3):
            y = top + 10 + k * (bot - top) / (levels * 3)
            o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="1.3" fill="#0E1A2B"/>')
    for l in range(levels + 1):
        y = top + l * lh
        o.append(f'<rect x="{mx}" y="{y - 3:.1f}" width="{w - 2 * mx}" height="6" fill="#C9D2DE" opacity="{0.9 if l == levels else 0.55}"/>')
    n = 0
    for b in range(bays):
        for l in range(levels):
            x0 = mx + b * bw + 12
            y1 = top + (l + 1) * lh - 3
            pw, ph = bw - 24, lh * 0.62
            code = f"{chr(65 + b)}-{l + 1:02d}"
            o.append(f'<text x="{mx + b * bw + 10:.1f}" y="{y1 + 17:.1f}" fill="#7E8DA3" font-size="10" font-family="ui-monospace,Menlo,Consolas,monospace">{code}</text>')
            key = (b, l)
            if key in hot:
                col, nm = hot[key]
                o.append(f'<g class="hot" style="--d:{0.5 + 0.35 * n}s"><rect x="{x0:.1f}" y="{y1 - ph:.1f}" width="{pw:.1f}" height="{ph:.1f}" rx="3" fill="{col}"/>')
                tc = "#0E1A2B" if col != "#2563EB" else "#FFFFFF"
                o.append(f'<text x="{x0 + pw / 2:.1f}" y="{y1 - ph / 2 + 5:.1f}" text-anchor="middle" fill="{tc}" font-size="15" font-weight="700" font-family="ui-sans-serif,system-ui,sans-serif" letter-spacing="1">{nm}</text></g>')
                n += 1
            elif (b + l) % 3 != 1:
                o.append(f'<rect x="{x0:.1f}" y="{y1 - ph:.1f}" width="{pw:.1f}" height="{ph:.1f}" rx="3" fill="#FFFFFF" opacity="0.07"/>')
                for c in range(1, 4):
                    cx = x0 + pw * c / 4
                    o.append(f'<line x1="{cx:.1f}" y1="{y1 - ph + 6:.1f}" x2="{cx:.1f}" y2="{y1 - 6:.1f}" stroke="#FFFFFF" opacity="0.09"/>')
    o.append(f'<rect class="scan" x="0" y="0" width="90" height="{h}" fill="url(#g)"/><defs><linearGradient id="g" x1="0" x2="1"><stop offset="0" stop-color="#38BDF8" stop-opacity="0"/><stop offset="1" stop-color="#38BDF8" stop-opacity=".55"/></linearGradient></defs>')
    o.append('</svg>')
    return "".join(o)


RACK = ""
STRIP = ""

PAGE_CSS = """*{box-sizing:border-box}html,body{height:100%}body{margin:0;font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;color:#0E1A2B;background:#fff;-webkit-font-smoothing:antialiased;line-height:1.45}
.simple{min-height:100vh;display:flex;align-items:center;justify-content:center;padding:32px 20px;background:#f4f6f9}.simple .box{background:#fff;border:1px solid #e1e7ef;border-radius:14px;padding:36px 32px 30px;box-shadow:0 8px 30px rgba(16,25,35,.06)}.simple h1{font-size:24px;margin:0 0 4px;text-align:center}.simple p.s{text-align:center;margin:0 0 26px;font-size:14px}.lg{display:block;width:56px;height:56px;border-radius:13px;margin:0 auto 18px}.shell{min-height:100vh;display:grid;grid-template-columns:minmax(0,1.12fr) minmax(0,1fr)}
.stage{position:relative;overflow:hidden;background:#0E1A2B;color:#fff;display:flex;flex-direction:column;justify-content:space-between;padding:44px 56px 36px}
.stage .rack{position:absolute;left:0;right:0;bottom:56px;width:100%;height:68%;opacity:.95}

.stage>div{position:relative;z-index:2}.mark{display:flex;align-items:center;gap:12px;font-weight:700;font-size:18px;letter-spacing:.1px}.mark img{width:38px;height:38px;border-radius:9px}
.stage h2{margin:34px 0 0;font-size:clamp(30px,3.2vw,44px);line-height:1.08;font-weight:800;letter-spacing:-.03em;max-width:13em}
.stage small{color:#9FB0C6;font-size:13px}
.hot{opacity:0;animation:hot .5s ease-out forwards;animation-delay:var(--d)}@keyframes hot{from{opacity:0}to{opacity:1}}
.scan{animation:scan 2.6s cubic-bezier(.3,.1,.2,1) .2s both;transform:translateX(-100px)}@keyframes scan{from{transform:translateX(-100px);opacity:1}to{transform:translateX(660px);opacity:0}}
.side{display:flex;align-items:center;justify-content:center;padding:48px 32px;background:#fff}.box{width:100%;max-width:372px}
.box .mob{display:none}.box h1{font-size:34px;margin:0 0 10px;font-weight:800;letter-spacing:-.03em}.box p.s{margin:0 0 32px;color:#55657A;font-size:16px}
label{display:block;font-size:14px;font-weight:600;margin:0 0 8px;color:#16263B}.f{margin-bottom:20px}.w{position:relative}
input{width:100%;height:52px;padding:0 15px;border:1.5px solid #C9D2DE;border-radius:8px;font-size:16px;background:#fff;color:#0E1A2B;transition:border-color .15s,box-shadow .15s}
input:hover{border-color:#8D9BB0}input:focus{outline:0;border-color:#2563EB;box-shadow:0 0 0 4px rgba(37,99,235,.16)}
.w input{padding-right:84px}.eye{position:absolute;right:6px;top:6px;height:40px;padding:0 12px;border:0;background:transparent;color:#2563EB;font-size:14px;font-weight:600;cursor:pointer;border-radius:6px}.eye:hover{background:#EEF3FE}.eye:focus-visible{outline:2px solid #2563EB}
button.go{width:100%;height:54px;margin-top:8px;border:0;border-radius:8px;background:#2563EB;color:#fff;font-size:16px;font-weight:700;cursor:pointer;transition:background .15s}
button.go:hover{background:#1D4FD0}button.go:focus-visible{outline:0;box-shadow:0 0 0 4px rgba(37,99,235,.3)}
.err{border-left:4px solid #C62828;background:#FDF1F1;color:#8E1B1B;padding:12px 14px;font-size:14.5px;margin-bottom:22px;border-radius:0 6px 6px 0}
.sec{display:flex;align-items:center;gap:8px;margin-top:26px;color:#68788E;font-size:13.5px}
.pg{min-height:100vh;background:#fff}.band{position:relative;overflow:hidden;background:#0E1A2B;color:#fff;height:150px}.band .rack{position:absolute;left:0;bottom:0;width:100%;height:112px;opacity:.95}
.band .in{position:relative;z-index:2;max-width:760px;margin:0 auto;padding:28px 24px 0;display:flex;flex-direction:column;gap:22px}
.band .row{display:flex;align-items:center;justify-content:space-between}.band .mark img{width:34px;height:34px}
.band h1{margin:0;font-size:clamp(26px,4vw,36px);letter-spacing:-.03em;font-weight:800}
form.out button{height:auto;width:auto;margin:0;padding:8px 16px;background:transparent;color:#fff;border:1.5px solid rgba(255,255,255,.45);border-radius:8px;font-size:14px;font-weight:600;cursor:pointer}form.out button:hover{background:rgba(255,255,255,.12)}
.list{max-width:760px;margin:0 auto;padding:8px 24px 40px}.list p.s{margin:26px 0 8px;color:#55657A}
a.app{display:flex;align-items:center;gap:20px;padding:22px 0;border-bottom:1px solid #E1E7EF;text-decoration:none;color:inherit}
a.app:first-of-type{border-top:1px solid #E1E7EF}a.app img{width:64px;height:64px;border-radius:14px;flex:none}a.app div{flex:1;min-width:0}a.app b{display:block;font-size:19px;letter-spacing:-.01em}a.app span{color:#55657A;font-size:15px}
a.app i{flex:none;width:34px;height:34px;border-radius:50%;border:1.5px solid #C9D2DE;display:flex;align-items:center;justify-content:center;color:#2563EB;font-style:normal;font-weight:700;transition:background .15s,border-color .15s,color .15s}
a.app:hover i,a.app:focus-visible i{background:#2563EB;border-color:#2563EB;color:#fff}a.app:focus-visible{outline:2px solid #2563EB;outline-offset:4px;border-radius:6px}
.pg footer{max-width:760px;margin:0 auto;padding:0 24px 32px;color:#8794A7;font-size:13px}
@media(max-width:860px){.shell{grid-template-columns:1fr}.stage{display:none}.side{align-items:flex-start;padding:0;display:block}
.box{max-width:none}.box .mob{display:flex;flex-direction:column;justify-content:space-between;background:#0E1A2B;color:#fff;height:176px;padding:22px 24px 0;margin-bottom:34px}.box .mob .rack{position:static;width:100%;height:84px;opacity:.95}.box form,.box h1,.box p.s,.box .sec{margin-left:24px;margin-right:24px}.box form{margin-top:0}}
@media(prefers-reduced-motion:reduce){.scan{animation:none;opacity:0}.hot{animation:none;opacity:1}}"""

SCRIPT = """(function(){var b=document.getElementById('eye'),p=document.getElementById('p');if(!b)return;b.addEventListener('click',function(){var s=p.type==='password';p.type=s?'text':'password';b.textContent=s?b.dataset.hide:b.dataset.show;b.setAttribute('aria-pressed',s)})})();"""
SCRIPT_HASH = "'sha256-" + base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode() + "'"
LOCK = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>'


def doc(body, lg, script=False):
    sc = f"<script>{SCRIPT}</script>" if script else ""
    return f'<!doctype html><html lang="{lg}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><meta name="color-scheme" content="light"><meta name="theme-color" content="#0E1A2B"><title>TiTech Cloud</title><style>{PAGE_CSS}</style></head><body>{body}{sc}</body></html>'


def login_page(lg, msg=""):
    t = I18N[lg]
    err = f'<div class="err" role="alert">{html.escape(msg)}</div>' if msg else ""
    body = f"""<main class="simple"><div class="box"><img class="lg" alt="" src="{LOGOS["erp"]}">
<h1>{t["title"]}</h1><p class="s">TiTech Cloud</p>
<form method="post" action="/login">{err}
<div class="f"><label for="u">{t["user"]}</label><input id="u" name="username" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" required autofocus></div>
<div class="f"><label for="p">{t["pw"]}</label><div class="w"><input id="p" name="password" type="password" autocomplete="current-password" required><button type="button" class="eye" id="eye" data-show="{t["show"]}" data-hide="{t["hide"]}" aria-pressed="false">{t["show"]}</button></div></div>
<button class="go" type="submit">{t["go"]}</button></form>
<div class="sec">{LOCK}<span>{t["sec"]}</span></div></div></main>"""
    return doc(body, lg, True)


def portal_page(lg):
    t = I18N[lg]
    rows = "".join(f'<a class="app" href="{u}"><img src="{LOGOS[k]}" alt=""><div><b>{n}</b><span>{t[k]}</span></div><i aria-hidden="true">&rsaquo;</i></a>' for k, n, u in (
        ("erp", "TiTechERP", "https://clouderp.titechdigital.it"), ("hr", "TiTech HR", "https://cloudhr.titechdigital.it"), ("wms", "Stokka WMS", "https://wms.titechdigital.it")))
    body = f"""<div class="pg"><header class="band">{STRIP}<div class="in"><div class="row"><div class="mark"><img alt="" src="{LOGOS["erp"]}">TiTech Cloud</div>
<form class="out" method="post" action="/logout"><button type="submit">{t["out"]}</button></form></div><h1>{t["pick"]}</h1></div></header>
<main class="list"><p class="s">{t["pick2"]}</p>{rows}</main><footer>{t["foot"]}</footer></div>"""
    return doc(body, lg)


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
