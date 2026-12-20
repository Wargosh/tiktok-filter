"""Modo HTTP: saca el ranking de ligas pidiendolo a TikTok por internet, sin celular.

Como funciona:
- Cada LIVE muestra el ranking de la liga de su anfitrion, pero cada liga esta partida en
  GRUPOS de ~100 creadores: un LIVE solo muestra el grupo de su anfitrion.
- Semillas: output/http/conocidos.json, txt/tsv previos, y observados.jsonl del modo telefono.
- Si no hay semillas, intenta el feed LIVE (webcast/feed) con la sesion. Ese feed no esta
  verificado en vivo en este cambio: si falla, sigue con semillas y conocidos.
- Quien esta en LIVE: consulta publica por username, o room_id ya visto en un ranking
  anterior (encadena sin lookup). A cada sala se le pide el ranking de liga (sesion).
- Cada ranking trae ~99 @ y se agregan a conocidos. Se juntan grupos por liga en Excel + txt.

La sesion (cookie "sessionid") se lee de la variable TIKTOK_SESSIONID o de sesion.txt
(ignorado por git). Nunca se imprime ni se guarda en logs.
"""
import json
import os
import random
import re
import ssl
import time
import urllib.parse
import urllib.request
from datetime import datetime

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
    "http_max_feed": 3,             # paginas del feed LIVE al arrancar sin semillas
    "http_delay_lookup_sec": 0.8,  # pausa entre consultas publicas (+- 50 %)
    "http_delay_ranklist_sec": 4.0,  # pausa entre rankings (+- 40 %)
    "http_delay_feed_sec": 3.0,    # pausa entre paginas del feed (+- 40 %)
    "http_usar_cel_semillas": True,  # si faltan ligas y hay cel libre por ADB, busca 1 semilla rapida
    "http_cel_semillas_max_lives": 35,  # tope de LIVEs a revisar al buscar semilla rapida en el cel
    "http_min_usuarios_por_liga": 99,  # umbral minimo de usuarios unicos antes de buscar otro grupo en el cel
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

_SSL_CTX = None


def _ssl_ctx():
    global _SSL_CTX
    if _SSL_CTX is None:
        ctx = ssl.create_default_context()
        try:
            import certifi
            ctx.load_verify_locations(certifi.where())
        except Exception:
            pass
        _SSL_CTX = ctx
    return _SSL_CTX


def _get(url, cookie=None):
    h = {"User-Agent": UA, "Referer": "https://www.tiktok.com/"}
    if cookie:
        h["Cookie"] = cookie
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=20, context=_ssl_ctx()) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def _pause(base, spread):
    time.sleep(max(0.2, base * random.uniform(1 - spread, 1 + spread)))


class Client:
    def __init__(self, session, cfg):
        self.cookie = "sessionid=" + session
        self.cfg = {**DEFAULTS, **{k: v for k, v in cfg.items() if k.startswith("http_")}}
        self.lookups = 0
        self.ranklists = 0
        self.feeds = 0
        self._last_rank = 0.0
        self._feed_max_time = 0
        self._feed_dead = False
        self.last_lookup_missing = False
        self.last_board_ok = False

    def lookup(self, user):
        """(room_id, anchor_id) si el usuario esta en LIVE ahora; si no, None. Sin sesion."""
        self.last_lookup_missing = False
        if self.lookups >= self.cfg["http_max_lookups"]:
            raise CapReached("consultas")
        self.lookups += 1
        _pause(self.cfg["http_delay_lookup_sec"], 0.5)
        q = urllib.parse.urlencode({**BASE, "sourceType": "54", "uniqueId": user.lstrip("@")})
        try:
            resp = _get("https://www.tiktok.com/api-live/user/room/?" + q)
        except Exception:
            return None
        if not isinstance(resp, dict):
            return None
        u = (resp.get("data") or {}).get("user") or {}
        if resp.get("statusCode") in (10202, 10221) and not u.get("id"):
            self.last_lookup_missing = True
            return None
        if u.get("status") == 2 and u.get("roomId") not in (None, "", "0") and u.get("id"):
            return str(u["roomId"]), str(u["id"])
        return None

    def board(self, room_id, anchor_id):
        """Ranking de liga del grupo del anfitrion: (liga, filas). Necesita sesion."""
        self.last_board_ok = False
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
        self.last_board_ok = True
        return parse(d)

    def feed_lives(self):
        """Pagina del feed de LIVE recomendados (webcast/feed). Sin semillas previas.

        Devuelve lista de dicts {room_id, anchor_id, username}. Necesita sesion.
        Pocas paginas y con pausa (http_max_feed / http_delay_feed_sec).
        """
        if self._feed_dead:
            return []
        if self.feeds >= self.cfg["http_max_feed"]:
            raise CapReached("feed")
        self.feeds += 1
        _pause(self.cfg["http_delay_feed_sec"], 0.4)
        prev_max_time = self._feed_max_time or 0
        params = {**FULL, "channel": "tiktok_web", "channel_id": "86",
                  "device_platform": "web", "max_time": str(prev_max_time)}
        q = urllib.parse.urlencode(params)
        try:
            d = _get("https://webcast.tiktok.com/webcast/feed/?" + q, self.cookie)
        except Exception as e:
            self._feed_dead = True
            print(f"  Feed LIVE no disponible ({e})")
            return []
        code = d.get("status_code")
        if code == 20003:
            raise SessionExpired()
        if code not in (None, 0):
            self._feed_dead = True
            print(f"  Feed LIVE respondio status_code={code}")
        extra = d.get("extra") or {}
        if extra.get("max_time"):
            try:
                self._feed_max_time = int(extra["max_time"])
            except (TypeError, ValueError):
                pass
        rooms = parse_feed(d)
        if not rooms and prev_max_time == 0:
            self._feed_dead = True
        return rooms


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


def parse_feed(d):
    """Extrae salas del JSON del feed webcast. -> [{room_id, anchor_id, username}]"""
    items = d.get("data")
    if isinstance(items, dict):
        items = items.get("data") or items.get("list") or []
    if not isinstance(items, list):
        items = []
    out, seen = [], set()
    for it in items:
        room = it.get("data") if isinstance(it.get("data"), dict) else it
        if not isinstance(room, dict):
            continue
        # A veces el room viene anidado otra vez.
        if "owner" not in room and isinstance(room.get("data"), dict):
            room = room["data"]
        rid = str(room.get("id_str") or room.get("id") or room.get("room_id") or "")
        owner = room.get("owner") or room.get("owner_info") or {}
        if not isinstance(owner, dict):
            owner = {}
        anchor = str(owner.get("id_str") or owner.get("id") or room.get("owner_user_id") or "")
        user = (owner.get("display_id") or owner.get("unique_id") or
                owner.get("uniqueId") or "")
        user = str(user).lstrip("@")
        if not rid or rid == "0" or not anchor or anchor == "0":
            continue
        if rid in seen:
            continue
        seen.add(rid)
        out.append({"room_id": rid, "anchor_id": anchor, "username": user})
    return out


def lives_in_rows(rows):
    """Salas en vivo mencionadas en un ranking (room_id_str). Evita lookups publicos."""
    out, seen = [], set()
    for r in rows or []:
        rid = str(r.get("room_id") or "")
        aid = str(r.get("user_id") or "")
        if not rid or rid == "0" or not aid or aid == "0" or rid in seen:
            continue
        seen.add(rid)
        out.append({"room_id": rid, "anchor_id": aid,
                    "username": (r.get("username") or "").lstrip("@")})
    return out


# ---------------- conocidos (semillas) ----------------

def _read_known_file():
    """Lee conocidos.json -> ({username: liga}, set(descartados))."""
    if not KNOWN_FILE.exists():
        return {}, set()
    try:
        data = json.loads(KNOWN_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"No pude leer {KNOWN_FILE.name}: {e}")
        return {}, set()
    ligas = data.get("ligas", data) if isinstance(data, dict) else {}
    known = {}
    if isinstance(ligas, dict):
        for lg, users in ligas.items():
            if lg in VALID and isinstance(users, list):
                for u in users:
                    clean = str(u or "").strip().lstrip("@")
                    if clean:
                        known[clean] = lg
    raw_disc = data.get("descartados", []) if isinstance(data, dict) else []
    discarded = {str(u or "").strip().lstrip("@") for u in raw_disc if str(u or "").strip().lstrip("@")}
    return known, discarded


def load_known():
    """{username: liga}. Archivos de output/, observados del telefono, luego conocidos.json."""
    known = {}
    out = ROOT / "output"
    files = []
    if out.exists():
        for p in out.glob("ranking_*.txt"):
            m = re.match(r"ranking_([A-D][1-5])_", p.name)
            if m:
                files.append((p.stat().st_mtime, m.group(1), p, "txt"))
        respaldo = out / "respaldo"
        if respaldo.exists():
            for p in respaldo.glob("parcial_*.tsv"):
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
    # Observaciones del modo telefono (historial); conocidos.json manda despues.
    try:
        from . import semillas
        for u, lg in semillas.load_observados().items():
            known[u] = lg
    except Exception:
        pass
    file_known, discarded = _read_known_file()
    for u in discarded:
        known.pop(u, None)
    for u, lg in file_known.items():
        known[u] = lg
    return known


def save_known(known, discarded=None):
    HTTP_DIR.mkdir(parents=True, exist_ok=True)
    if discarded is None:
        _, discarded = _read_known_file()
    discarded_clean = sorted(u for u in (discarded or ()) if u and u not in known)
    ligas = {}
    for u, lg in known.items():
        ligas.setdefault(lg, []).append(u)
    data = {"actualizado": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "ligas": {lg: sorted(ligas[lg]) for lg in sorted(ligas)}}
    if discarded_clean:
        data["descartados"] = discarded_clean
    tmp = KNOWN_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, KNOWN_FILE)


def update_known_users(liga, usernames):
    """Actualiza conocidos.json para una liga sin reescanear todo output/."""
    lg = (liga or "").strip().upper()
    if lg not in VALID:
        return False
    users = [u.strip().lstrip("@") for u in (usernames or []) if u and u.strip().lstrip("@")]
    if not users:
        return False
    if KNOWN_FILE.exists():
        known, discarded = _read_known_file()
        if not known and not discarded:
            known = load_known()
    else:
        known, discarded = load_known(), set()
    changed = False
    for u in users:
        if known.get(u) != lg:
            known[u] = lg
            changed = True
        if u in discarded:
            discarded.discard(u)
            changed = True
    if changed or not KNOWN_FILE.exists():
        save_known(known, discarded)
    return True


# ---------------- extraccion ----------------

def _same_group(a, b):
    sa, sb = {r["username"] for r in a}, {r["username"] for r in b}
    return len(sa & sb) >= 0.5 * min(len(sa), len(sb) or 1)


def merge_groups(target, extra):
    """Fusiona grupos de `extra` en `target` omitiendo grupos repetidos."""
    for lg, lst in (extra or {}).items():
        dst = target.setdefault(lg, [])
        for rows in lst:
            if not any(_same_group(g, rows) for g in dst):
                dst.append(rows)
    return target


def unique_user_count(group_list):
    """Cantidad de @username unicos no vacios en una lista de grupos."""
    seen = set()
    for rows in group_list or []:
        for r in rows or []:
            u = (r.get("username") or "").strip().lstrip("@")
            if u:
                seen.add(u)
    return len(seen)


def extract(wanted, cfg, session, priority_users=None, existing_groups=None):
    """Busca grupos de las ligas pedidas. Devuelve ({liga: [grupo(filas)]}, client).

    Orden de fuentes (perfil bajo: pocas peticiones, con pausas):
      1. Salas encadenadas cuyo anfitrion ya es conocido de una liga pedida
      2. Semillas prioritarias (`priority_users`, ej. recien vistas EN LIVE en el cel)
         y luego creadores conocidos de las ligas pedidas -> lookup
      3. Solo despues: salas encadenadas de liga desconocida u otra liga, de una en una
      4. Feed LIVE de TikTok (webcast/feed) si no hay semillas o se agotaron
         (webcast/feed no esta verificado en vivo en este cambio)
    """
    c = Client(session, cfg)
    max_g = int(c.cfg["http_max_grupos_por_liga"])
    known = load_known()
    _, discarded = _read_known_file()
    prio_seeds = []
    if isinstance(priority_users, dict):
        for lg, users in priority_users.items():
            if lg not in wanted:
                continue
            for u in users or []:
                clean = (u or "").strip().lstrip("@")
                if not clean:
                    continue
                if clean not in prio_seeds:
                    prio_seeds.append(clean)
                known[clean] = lg
                discarded.discard(clean)
    elif priority_users:
        for u in priority_users:
            clean = (u or "").strip().lstrip("@")
            if clean and clean not in prio_seeds:
                prio_seeds.append(clean)
    print(f"Creadores conocidos: {len(known)}  "
          + (", ".join(f"{lg}:{n}" for lg, n in sorted(_count(known).items())) or "(ninguno)"))
    if not known and not prio_seeds:
        print("Sin semillas previas: voy a descubrir LIVEs por el feed de TikTok.")
    groups = {lg: list(lst) for lg, lst in (existing_groups or {}).items()}  # liga -> [filas]
    seen_users = set()   # usuarios ya vistos en algun ranking de esta corrida o previa
    for lst in groups.values():
        for rows in lst:
            for r in rows:
                u = (r.get("username") or "").strip().lstrip("@")
                if u:
                    seen_users.add(u)
    tried = set()
    tried_rooms = set()
    queued_rooms = set()
    live_queue = []      # [{room_id, anchor_id, username}] salas en vivo por encadenar

    def need(lg):
        return lg in wanted and len(groups.get(lg, [])) < max_g

    def enqueue_lives(rows):
        for item in lives_in_rows(rows):
            rid = item["room_id"]
            if rid not in tried_rooms and rid not in queued_rooms:
                queued_rooms.add(rid)
                live_queue.append(item)

    def record(liga, rows, host):
        h = (host or "").strip().lstrip("@")
        moved = 0
        old_host_lg = known.get(h) if (h and h != "?") else None
        if h and h != "?":
            if old_host_lg and old_host_lg != liga:
                print(f"  [conocidos] @{h} cambio de liga: {old_host_lg} -> {liga}")
            known[h] = liga
            discarded.discard(h)
            seen_users.add(h)
        for r in rows:
            u = r["username"]
            if u:
                prev = known.get(u)
                if prev and prev != liga and u != h:
                    moved += 1
                known[u] = liga
                discarded.discard(u)
                seen_users.add(u)
        if moved:
            print(f"  [conocidos] {moved} usuario(s) actualizados hacia {liga}")
        save_known(known, discarded)
        enqueue_lives(rows)
        lst = groups.setdefault(liga, [])
        if any(_same_group(g, rows) for g in lst):
            print(f"  {liga}: es un grupo que ya tenia (anfitrion @{host})")
            return False
        lst.append(rows)
        tag = "  <- pedida" if liga in wanted else ""
        top = rows[0]["username"] if rows else "?"
        print(f"  {liga} grupo {len(lst)}: {len(rows)} usuarios, primero @{top} (LIVE de @{host}){tag}")
        return True

    def pull_board(room_id, anchor_id, host):
        liga, rows = c.board(room_id, anchor_id)
        if not liga or not rows:
            if not liga and c.last_board_ok:
                h = (host or "").strip().lstrip("@")
                if h and h != "?" and h in known:
                    old_lg = known.pop(h)
                    discarded.add(h)
                    save_known(known, discarded)
                    print(f"  [conocidos] @{h} ya no pertenece a {old_lg} (sin liga en ranking): removido")
            return False
        record(liga, rows, host or "?")
        return True

    def candidates():
        """Primero semillas prioritarias (sin barajar), luego conocidos de ligas faltantes."""
        hot = [u for u in prio_seeds
               if u not in seen_users and u not in tried
               and (known.get(u) is None or need(known.get(u)))]
        hot_set = set(hot)
        prio = [u for u, lg in known.items()
                if need(lg) and u not in seen_users and u not in tried and u not in hot_set]
        random.shuffle(prio)
        if hot or prio:
            return hot + prio, True
        if any(not groups.get(lg) for lg in wanted):
            rest = [u for u, lg in known.items() if u not in seen_users and u not in tried]
            random.shuffle(rest)
            return rest, False
        return [], False

    def _room_known_liga(item):
        u = (item.get("username") or "").lstrip("@")
        return known.get(u)

    def drain_live_queue(wanted_only):
        """Pide ranking de salas ya vistas en vivo.

        wanted_only=True: solo anfitriones ya conocidos de una liga pedida que aun falta.
        wanted_only=False: como maximo UNA sala de liga desconocida u otra liga, para no
        gastar el tope de rankings antes de volver a probar las ligas pedidas. Prioriza
        salas cuya liga aun es desconocida sobre salas ya conocidas de otras ligas.
        """
        if not wanted_only:
            if not any(need(lg) for lg in wanted):
                return False
            live_queue[:] = [it for it in live_queue if it["room_id"] not in tried_rooms]
            idx = None
            fallback = None
            for i, item in enumerate(live_queue):
                lg = _room_known_liga(item)
                if lg in wanted and need(lg):
                    continue
                if lg is None:
                    idx = i
                    break
                if fallback is None:
                    fallback = i
            if idx is None:
                idx = fallback
            if idx is None:
                return False
            if c.ranklists >= c.cfg["http_max_ranklist"]:
                raise CapReached("rankings")
            item = live_queue.pop(idx)
            rid = item["room_id"]
            tried_rooms.add(rid)
            raw_host = (item.get("username") or "").strip().lstrip("@")
            if raw_host:
                tried.add(raw_host)
            host = raw_host or "?"
            print(f"En LIVE (encadenado): @{host} room={rid} -> pido su ranking")
            pull_board(rid, item["anchor_id"], host)
            return True

        kept = []
        got = False
        while live_queue and any(need(lg) for lg in wanted):
            item = live_queue.pop(0)
            rid = item["room_id"]
            if rid in tried_rooms:
                continue
            lg = _room_known_liga(item)
            if not (lg in wanted and need(lg)):
                kept.append(item)
                continue
            if c.ranklists >= c.cfg["http_max_ranklist"]:
                kept.append(item)
                kept.extend(live_queue)
                live_queue[:] = kept
                raise CapReached("rankings")
            tried_rooms.add(rid)
            raw_host = (item.get("username") or "").strip().lstrip("@")
            if raw_host:
                tried.add(raw_host)
            host = raw_host or "?"
            print(f"En LIVE (encadenado): @{host} room={rid} -> pido su ranking")
            if pull_board(rid, item["anchor_id"], host):
                got = True
        live_queue[:] = kept + live_queue
        return got

    def try_known_lookups():
        pool, prio = candidates()
        if not pool:
            return "empty", prio
        found = False
        for u in pool[:40]:
            if c.ranklists >= c.cfg["http_max_ranklist"]:
                raise CapReached("rankings")
            tried.add(u)
            r = c.lookup(u)
            if not r:
                if c.last_lookup_missing and u in known:
                    old_lg = known.pop(u)
                    discarded.add(u)
                    save_known(known, discarded)
                    print(f"  [conocidos] @{u} ya no existe (estaba en {old_lg}): removido")
                continue
            room_id, anchor_id = r
            if room_id in tried_rooms:
                continue
            print(f"En LIVE: @{u} (conocido como {known.get(u, '?')}) -> pido su ranking")
            tried_rooms.add(room_id)
            if pull_board(room_id, anchor_id, u):
                found = True
                break
        if found:
            return "found", prio
        if not prio and len(pool) <= 40:
            return "exhausted", prio
        return "miss", prio

    def try_feed():
        if c._feed_dead or c.feeds >= c.cfg["http_max_feed"]:
            return False
        print(f"Descubro LIVEs por el feed (pagina {c.feeds + 1}/{c.cfg['http_max_feed']})...")
        rooms = c.feed_lives()
        if not rooms:
            print("  Feed sin salas utiles.")
            return False
        added = 0
        for item in rooms:
            rid = item["room_id"]
            if rid not in tried_rooms and rid not in queued_rooms:
                queued_rooms.add(rid)
                live_queue.append(item)
                added += 1
        print(f"  Feed: {len(rooms)} salas ({added} nuevas)")
        if not added:
            print("  Feed sin salas nuevas.")
            return False
        return True

    def wanted_lookups_pending():
        return any(need(lg) and any(known.get(u) == lg and u not in tried and u not in seen_users
                                    for u in known)
                   for lg in wanted)

    try:
        # Arranque en frio: sin conocidos ni semillas prioritarias, pedir feed antes de lookups.
        if not known and not prio_seeds:
            try_feed()
        while any(need(lg) for lg in wanted):
            if drain_live_queue(wanted_only=True):
                continue
            status, prio = try_known_lookups()
            if status == "found":
                continue
            # Mientras queden conocidos de ligas pedidas sin probar, no gastar rankings
            # en salas de otras ligas ni desconocidas.
            if wanted_lookups_pending() and status == "miss":
                continue
            if drain_live_queue(wanted_only=False):
                continue
            if status in ("empty", "exhausted"):
                if try_feed():
                    continue
                if not live_queue:
                    break
                continue
            if status == "miss":
                continue
            break
    except CapReached as e:
        print(f"Llegue al tope de {e} de esta corrida (se cambia en config.json).")
    print(f"Consultas publicas: {c.lookups}  |  rankings: {c.ranklists}  |  feed: {c.feeds}")
    return groups, c


def _count(known):
    n = {}
    for lg in known.values():
        n[lg] = n.get(lg, 0) + 1
    return n


def save_league(liga, group_list, stamp=None):
    """Un Excel + txt por liga con todos sus grupos (sin repetir usernames)."""
    from openpyxl import Workbook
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
