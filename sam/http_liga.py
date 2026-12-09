"""Modo HTTP: saca el ranking de ligas pidiendolo a TikTok por internet, sin celular.

Como funciona:
- Cada LIVE muestra el ranking de la liga de su anfitrion, pero cada liga esta partida en
  GRUPOS de ~100 creadores: un LIVE solo muestra el grupo de su anfitrion.
- Por eso se parte de creadores conocidos (output/http/conocidos.json y los txt/tsv que ya
  hay en output/). Se ve quien esta en LIVE (consulta publica, sin sesion) y a ese LIVE se le
  pide su ranking de liga (necesita la sesion de TikTok). Cada ranking trae 99 usuarios con
  su @, que se agregan a conocidos para la proxima vez.
- Se junta lo de todos los grupos encontrados de cada liga en un solo Excel + txt.

La sesion (cookie "sessionid") se lee de la variable TIKTOK_SESSIONID o de sesion.txt
(ignorado por git). Nunca se imprime ni se guarda en logs.
"""
import json
import os
import random
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime

from openpyxl import Workbook

from .config import ROOT
from .ligas import VALID

SESSION_FILE = ROOT / "sesion.txt"
HTTP_DIR = ROOT / "output" / "http"
KNOWN_FILE = HTTP_DIR / "conocidos.json"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
BASE = {"aid": "1988", "app_name": "tiktok_web", "device_platform": "web_pc",
        "browser_language": "es-ES", "browser_platform": "Win32"}
# Sin estos parametros TikTok responde 10011 "Request params error" (verificado 2026-12-08).
FULL = {**BASE, "app_language": "es", "browser_name": "Mozilla", "browser_online": "true",
        "browser_version": "5.0 (Windows NT 10.0; Win64; x64)", "channel": "tiktok_web",
        "cookie_enabled": "true", "focus_state": "true", "from_page": "user", "history_len": "3",
        "is_fullscreen": "false", "is_page_visible": "true", "os": "windows",
        "priority_region": "EC", "region": "EC", "referer": "", "screen_height": "1080",
        "screen_width": "1920", "tz_name": "America/Guayaquil", "webcast_language": "es",
        "msToken": "", "version_code": "180800", "update_version_code": "2.0.0",
        "identity": "audience", "live_id": "12", "did_rule": "3"}

DEFAULTS = {
    "http_max_ranklist": 25,       # rankings de liga pedidos por corrida (con sesion)
    "http_max_lookups": 200,       # consultas publicas "esta en LIVE?" por corrida
    "http_max_grupos_por_liga": 5,
    "http_delay_lookup_sec": 1.0,  # pausa entre consultas publicas (+- 50 %)
    "http_delay_ranklist_sec": 5.0,  # pausa entre rankings (+- 40 %)
}


class SessionExpired(Exception):
    pass


class CapReached(Exception):
    pass


# ---------------- sesion ----------------

def clean_session(text):
    """Acepta el valor solo o pegado como 'sessionid=xxx;' y devuelve solo el valor."""
    s = (text or "").strip().strip('"').strip("'")
    m = re.search(r"sessionid=([^;\s]+)", s)
    if m:
        s = m.group(1)
    s = s.strip().strip(";")
    return s if re.fullmatch(r"[A-Za-z0-9_\-]{16,128}", s) else ""


def load_session():
    v = clean_session(os.environ.get("TIKTOK_SESSIONID", ""))
    if v:
        return v
    if SESSION_FILE.exists():
        return clean_session(SESSION_FILE.read_text(encoding="utf-8", errors="ignore"))
    return ""


def save_session(value):
    SESSION_FILE.write_text(value, encoding="utf-8")


def forget_session():
    if SESSION_FILE.exists():
        SESSION_FILE.unlink()


INSTRUCCIONES = """
Hace falta tu sesion de TikTok (solo una vez, o cuando caduque):
  1. En Chrome abre https://www.tiktok.com con tu cuenta iniciada.
  2. Presiona F12 > pestana "Application" (o "Aplicacion").
  3. A la izquierda: Cookies > https://www.tiktok.com
  4. Busca la fila "sessionid" y copia lo que dice en "Value" (Valor).
  5. Pegalo aqui abajo (clic derecho o Ctrl+V) y presiona Enter.
     No se vera nada al pegar: es normal, es para que nadie lo vea.
Se guarda solo en esta PC, en sesion.txt. No lo compartas con nadie.
"""


def ask_session():
    import getpass
    print(INSTRUCCIONES)
    for _ in range(3):
        v = clean_session(getpass.getpass("sessionid: "))
        if v:
            save_session(v)
            print("Sesion guardada.")
            return v
        print("Eso no parece un sessionid (letras y numeros, unos 32). Prueba otra vez.")
    return ""


# ---------------- HTTP ----------------

def _get(url, cookie=None):
    h = {"User-Agent": UA, "Referer": "https://www.tiktok.com/"}
    if cookie:
        h["Cookie"] = cookie
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=20) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def _pause(base, spread):
    time.sleep(max(0.2, base * random.uniform(1 - spread, 1 + spread)))


class Client:
    def __init__(self, session, cfg):
        self.cookie = "sessionid=" + session
        self.cfg = {**DEFAULTS, **{k: v for k, v in cfg.items() if k.startswith("http_")}}
        self.lookups = 0
        self.ranklists = 0
        self._last_rank = 0.0

    def lookup(self, user):
        """(room_id, anchor_id) si el usuario esta en LIVE ahora; si no, None. Sin sesion."""
        if self.lookups >= self.cfg["http_max_lookups"]:
            raise CapReached("consultas")
        self.lookups += 1
        _pause(self.cfg["http_delay_lookup_sec"], 0.5)
        q = urllib.parse.urlencode({**BASE, "sourceType": "54", "uniqueId": user.lstrip("@")})
        try:
            u = _get("https://www.tiktok.com/api-live/user/room/?" + q).get("data", {}).get("user", {})
        except Exception:
            return None
        if u.get("status") == 2 and u.get("roomId") not in (None, "", "0") and u.get("id"):
            return str(u["roomId"]), str(u["id"])
        return None

    def board(self, room_id, anchor_id):
        """Ranking de liga del grupo del anfitrion: (liga, filas). Necesita sesion."""
        if self.ranklists >= self.cfg["http_max_ranklist"]:
            raise CapReached("rankings")
        wait = self.cfg["http_delay_ranklist_sec"] * random.uniform(0.6, 1.4) - (time.time() - self._last_rank)
        if wait > 0:
            time.sleep(wait)
        self.ranklists += 1
        q = urllib.parse.urlencode({**FULL, "room_id": room_id, "anchor_id": anchor_id,
                                    "rank_type": "16", "gap_interval": "0", "region_type": "0",
                                    "use_simple_user": "true", "league_phase": "0"})
        try:
            d = _get("https://webcast.tiktok.com/webcast/ranklist/list/v2/?" + q, self.cookie)
        finally:
            self._last_rank = time.time()
        code = d.get("status_code")
        if code == 20003:
            raise SessionExpired()
        if code != 0:
            msg = (d.get("data") or {}).get("message", "")
            print(f"  TikTok respondio {code} {msg}")
            return None, []
        return parse(d)


def parse(d):
    """-> (liga, filas[{puesto, nombre_visible, username, puntos, user_id, room_id}])"""
    rv = (d.get("data") or {}).get("rank_view") or {}
    ow = json.dumps(rv.get("owner_rank") or {})
    m = re.findall(r'"tip_text": "([A-D][1-5])"', ow) or re.findall(r'"string_value": "([A-D][1-5])"', ow)
    liga = m[0] if m and m[0] in VALID else None
    rows = []
    for r in rv.get("ranks") or []:
        u = r.get("rank_user") or {}
        rid = str(r.get("room_id_str") or "")
        rows.append({"puesto": r.get("rank"), "nombre_visible": u.get("nickname") or "",
                     "username": u.get("display_id") or "",
                     "puntos": r.get("score_description") or str(r.get("score") or ""),
                     "user_id": str(u.get("id_str") or ""), "room_id": rid if rid not in ("", "0") else ""})
    return liga, rows


# ---------------- conocidos (semillas) ----------------

def load_known():
    """{username: liga}. Primero los archivos viejos de output/, despues conocidos.json (manda)."""
    known = {}
    out = ROOT / "output"
    files = []
    for p in out.glob("ranking_*.txt"):
        m = re.match(r"ranking_([A-D][1-5])_", p.name)
        if m:
            files.append((p.stat().st_mtime, m.group(1), p, "txt"))
    for p in (out / "respaldo").glob("parcial_*.tsv"):
        m = re.match(r"parcial_([A-D][1-5])_", p.name)
        if m:
            files.append((p.stat().st_mtime, m.group(1), p, "tsv"))
    for _, lg, p, kind in sorted(files):
        try:
            lines = p.read_text(encoding="utf-8").splitlines()
        except Exception:
            continue
        if kind == "tsv":
            lines = [(ln.split("\t") + ["", "", ""])[2] for ln in lines[1:]]
        for u in lines:
            u = u.strip().lstrip("@")
            if u:
                known[u] = lg
    if KNOWN_FILE.exists():
        try:
            data = json.loads(KNOWN_FILE.read_text(encoding="utf-8"))
            ligas = data.get("ligas", data)  # acepta el formato viejo {liga: [usuarios]}
            for lg, users in ligas.items():
                if lg in VALID:
                    for u in users:
                        known[u] = lg
        except Exception as e:
            print(f"No pude leer {KNOWN_FILE.name}: {e}")
    return known


def save_known(known):
    HTTP_DIR.mkdir(parents=True, exist_ok=True)
    ligas = {}
    for u, lg in known.items():
        ligas.setdefault(lg, []).append(u)
    data = {"actualizado": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "ligas": {lg: sorted(ligas[lg]) for lg in sorted(ligas)}}
    KNOWN_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------- extraccion ----------------

def _same_group(a, b):
    sa, sb = {r["username"] for r in a}, {r["username"] for r in b}
    return len(sa & sb) >= 0.5 * min(len(sa), len(sb) or 1)


def extract(wanted, cfg, session):
    """Busca grupos de las ligas pedidas. Devuelve ({liga: [grupo(filas)]}, client)."""
    c = Client(session, cfg)
    max_g = int(c.cfg["http_max_grupos_por_liga"])
    known = load_known()
    print(f"Creadores conocidos: {len(known)}  "
          + ", ".join(f"{lg}:{n}" for lg, n in sorted(_count(known).items())))
    groups = {}          # liga -> [filas]
    seen_users = set()   # usuarios ya vistos en algun ranking de esta corrida
    tried = set()

    def need(lg):
        return lg in wanted and len(groups.get(lg, [])) < max_g

    def record(liga, rows, host):
        for r in rows:
            if r["username"]:
                known[r["username"]] = liga
                seen_users.add(r["username"])
        save_known(known)
        lst = groups.setdefault(liga, [])
        if any(_same_group(g, rows) for g in lst):
            print(f"  {liga}: es un grupo que ya tenia (anfitrion @{host})")
            return
        lst.append(rows)
        tag = "  <- pedida" if liga in wanted else ""
        top = rows[0]["username"] if rows else "?"
        print(f"  {liga} grupo {len(lst)}: {len(rows)} usuarios, primero @{top} (LIVE de @{host}){tag}")

    def candidates():
        """Primero conocidos de las ligas que faltan (no vistos hoy); despues el resto."""
        prio = [u for u, lg in known.items() if need(lg) and u not in seen_users and u not in tried]
        random.shuffle(prio)
        if prio:
            return prio, True
        if any(not groups.get(lg) for lg in wanted):
            rest = [u for u, lg in known.items() if u not in seen_users and u not in tried]
            random.shuffle(rest)
            return rest, False
        return [], False

    try:
        while any(need(lg) for lg in wanted):
            pool, prio = candidates()
            if not pool:
                break
            found = False
            for u in pool[:40]:
                if c.ranklists >= c.cfg["http_max_ranklist"]:
                    raise CapReached("rankings")
                tried.add(u)
                r = c.lookup(u)
                if not r:
                    continue
                print(f"En LIVE: @{u} (conocido como {known.get(u, '?')}) -> pido su ranking")
                liga, rows = c.board(*r)
                if not liga or not rows:
                    continue
                record(liga, rows, u)
                found = True
                break
            if not found and not prio and len(pool) <= 40:
                break
    except CapReached as e:
        print(f"Llegue al tope de {e} de esta corrida (se cambia en config.json).")
    print(f"Consultas publicas: {c.lookups}  |  rankings pedidos: {c.ranklists}")
    return groups, c


def _count(known):
    n = {}
    for lg in known.values():
        n[lg] = n.get(lg, 0) + 1
    return n


def save_league(liga, group_list, stamp=None):
    """Un Excel + txt por liga con todos sus grupos (sin repetir usernames)."""
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    stamp = stamp or datetime.now().strftime("%Y-%m-%d_%H%M")
    xlsx = out / f"ranking_{liga}_{stamp}_http.xlsx"
    txt = out / f"ranking_{liga}_{stamp}_http.txt"
    wb = Workbook()
    ws = wb.active
    ws.title = "Ranking"
    ws.append(["Liga", "Puesto", "Nombre visible", "Username", "Puntos", "Grupo"])
    users, seen = [], set()
    for i, rows in enumerate(group_list, 1):
        grupo = f"{i} (@{rows[0]['username']})" if rows else str(i)
        for r in rows:
            if not r["username"] or r["username"] in seen:
                continue
            seen.add(r["username"])
            users.append(r["username"])
            ws.append([liga, r["puesto"], r["nombre_visible"], r["username"], r["puntos"], grupo])
    wb.save(xlsx)
    txt.write_text("\n".join(users), encoding="utf-8")
    print(f"Guardado: {xlsx} y {txt}")
    return xlsx, len(users)
