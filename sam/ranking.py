"""Recorre el ranking de liga (TikTok LIVE) abierto en pantalla y obtiene el @username de cada puesto.

Pantalla esperada: un LIVE con la hoja "Daily Ranking" abierta en la pestaña "League DX".
Por cada fila: tocar -> se abre la tarjeta del usuario -> leer el username (debajo del nombre)
-> atras -> siguiente. Cuando se acaban las filas visibles, scroll dentro de la lista.

Se lee la jerarquia de la UI (no OCR) y se evita depender de ids ofuscados de TikTok:
solo se usa el id estable "user_name" y el texto "followers"/"seguidores" de la tarjeta.
"""
import re
import xml.etree.ElementTree as ET

from .device import dump_screen, sleep
from . import respaldo
from .guard import NotInTikTok


def _poll(pred, timeout, interval=0.3):
    """Sondea hasta que pred() sea verdadero o se acabe el tiempo. Evita sleep fijos largos."""
    import time
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        sleep(interval, jitter=False)
    return bool(pred())

BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
FOLLOWERS_RE = re.compile(r"(followers|seguidores)", re.I)


# Coordenadas calibradas en un Redmi 1080x2400; se escalan al tamano real de la pantalla.
SCREEN_W, SCREEN_H = 1080, 2400
_SCREEN_SET = False


def _set_screen(d):
    global SCREEN_W, SCREEN_H, _SCREEN_SET
    try:
        SCREEN_W, SCREEN_H = d.window_size()
        _SCREEN_SET = True
    except Exception:
        pass


def _x(v):
    return int(v * SCREEN_W / 1080)


def _y(v):
    return int(v * SCREEN_H / 2400)


def _bounds(node):
    m = BOUNDS_RE.match(node.attrib.get("bounds", ""))
    return tuple(map(int, m.groups())) if m else (0, 0, 0, 0)


def _rid(node):
    return node.attrib.get("resource-id", "").split("/")[-1]


def _tree(d):
    return ET.fromstring(d.dump_hierarchy(compressed=False))


def _ranking_list(root):
    """RecyclerView scrollable que contiene filas con user_name."""
    for n in root.iter("node"):
        if n.attrib.get("scrollable") == "true" and "RecyclerView" in n.attrib.get("class", ""):
            # la lista del ranking esta en una hoja (arranca abajo); el feed de LIVEs
            # tambien es un RecyclerView a pantalla completa y no cuenta
            if _bounds(n)[1] < _y(400):
                continue
            if any(_rid(c) == "user_name" for c in n.iter("node")):
                return n
    return None


def _rows(root):
    """Devuelve filas visibles: puesto, nombre visible, puntos y centro para tocar."""
    lst = _ranking_list(root)
    if lst is None:
        return [], None
    lb = _bounds(lst)
    rows = []
    for row in lst:
        texts = [(n.attrib.get("text", ""), _rid(n), _bounds(n)) for n in row.iter("node")]
        name = next((t for t, r, _ in texts if r == "user_name"), None)
        if name is None:
            continue
        pos = next((t for t, r, b in texts if t.strip().isdigit() and b[0] < _x(150)), "")
        score = next((t for t, r, b in texts if b[0] > _x(850) and t.strip()), "")
        x1, y1, x2, y2 = _bounds(row)
        # solo filas completamente dentro de la lista visible
        if y1 < lb[1] or y2 > lb[3]:
            continue
        rows.append({"puesto": pos.strip(), "nombre_visible": name.strip(), "puntos": score.strip(),
                     "tap": ((x1 + x2) // 2, (y1 + y2) // 2)})
    return rows, lb


def _find(root, pred):
    return next((n for n in root.iter("node") if pred(n)), None)


def _center(node):
    x1, y1, x2, y2 = _bounds(node)
    return (x1 + x2) // 2, (y1 + y2) // 2


def _card_username(root):
    """Username de la tarjeta de usuario (texto user_name justo encima de 'followers')."""
    fol = _find(root, lambda n: FOLLOWERS_RE.search(n.attrib.get("text", "")))
    if fol is None:
        return None
    ftop = _bounds(fol)[1]
    cands = [n for n in root.iter("node")
             if _rid(n) == "user_name" and ftop - _y(350) < _bounds(n)[3] <= ftop]
    if not cands:
        return None
    return cands[-1].attrib.get("text", "").strip().lstrip("@") or None


DAILY_PILL_RE = re.compile(r"daily|diari|\bno\.|n[uú]m\.|league|liga", re.I)


def _ranking_entrance(root):
    """Pastilla del ranking. Prefiere la de liga ('Daily No. X' / 'Num. X' / 'League X');
    si no hay, devuelve la pastilla generica (Popular LIVE, Gaming Ranking...)."""
    daily = _find(root, lambda n: _bounds(n)[1] < _y(400) and n.attrib.get("text")
                  and DAILY_PILL_RE.search(n.attrib.get("text", ""))
                  and n.attrib.get("package") == "com.zhiliaoapp.musically")
    return daily if daily is not None else _find(root, lambda n: _rid(n) == "tv_ranking_entrance_text")


def _host_block(root):
    """Bloque del anfitrion arriba a la izquierda del LIVE (contiene user_name)."""
    name = _find(root, lambda n: _rid(n) == "user_name" and _bounds(n)[1] < _y(400))
    return name


def _wait_state(d, timeout=6.0):
    """Espera hasta reconocer la pantalla: 'card', 'list' o 'live'.

    Devuelve 'card' en cuanto el @ es visible. 'list' y 'live' solo se aceptan
    pasado un rato, para no confundir la animacion del toque con un fallo.
    """
    import time
    start = time.time()
    root = None
    while True:
        elapsed = time.time() - start
        root = _tree(d)
        if _card_username(root):
            return "card", root
        if _ranking_list(root) is not None and elapsed > 2.2:
            return "list", root
        if _ranking_entrance(root) is not None and _ranking_list(root) is None and elapsed > 1.6:
            return "live", root
        if elapsed >= timeout:
            return "unknown", root
        sleep(0.12, jitter=False)


LEAGUE_RE = re.compile(r"(?:League|Liga)\s*([A-Z]\d)", re.I)


def current_league(d=None, root=None):
    """Devuelve la liga de la pestana del ranking abierto (ej. 'D5') o None."""
    if d is not None and not _SCREEN_SET:
        _set_screen(d)
    root = root if root is not None else _tree(d)
    for n in root.iter("node"):
        m = LEAGUE_RE.search(n.attrib.get("text", ""))
        if m and _y(900) < _bounds(n)[1] < _y(1300):
            return m.group(1).upper()
    return None


def _close_sheet(d, root=None):
    """Cierra la hoja del ranking tocando el video encima de la hoja y esperando a que
    termine la animacion. 'atras' solo como ultimo recurso y solo si la hoja sigue
    visible de forma estable (si no, 'atras' saca del LIVE)."""
    def _gone(wait):
        return _poll(lambda: _ranking_list(_tree(d)) is None, timeout=wait, interval=0.2)

    lst = _ranking_list(root if root is not None else _tree(d))
    if lst is None:
        return True
    top = _bounds(lst)[1]
    # arrastrar la hoja hacia abajo (tocar el video puede sacar del LIVE)
    for _ in range(2 if top - _y(150) >= _y(250) else 0):
        d.swipe(_x(540), top - _y(150), _x(540), _y(2300), duration=0.3)
        if _gone(2.0):
            return True
    if _ranking_list(_tree(d)) is not None and _in_live(d):
        d.press("back")
        if _gone(2.0):
            return True
    print("  [aviso] no pude cerrar la hoja del ranking")
    return False


LIVE_ACTIVITY = "LivePlayActivity"
FEED_LIVE_ICON = (77, 173)   # icono LIVE arriba a la izquierda del feed "Para ti"


def _in_live(d):
    try:
        return LIVE_ACTIVITY in (d.app_current() or {}).get("activity", "")
    except Exception:
        return False


def ensure_in_live(d, tries=4):
    """Si no estamos dentro de un LIVE (p. ej. en el feed de videos normales),
    entra por el icono LIVE de arriba a la izquierda. Devuelve True si quedo en un LIVE.

    Antes se esperaba 5 s fijos tras cada intento (hasta 20 s si fallaba). Ahora se
    sondea la activity y se sigue en cuanto aparece LivePlayActivity (tope ~2.2 s)."""
    for _ in range(tries):
        if _in_live(d):
            return True
        act = (d.app_current() or {}).get("activity", "")
        if "SplashActivity" in act or "MainActivity" in act:
            print("  [live] no estoy en un LIVE: entro por el icono LIVE de arriba a la izquierda")
            icon = None
            try:
                icon = _find(_tree(d), lambda n: (n.attrib.get("content-desc", "").strip().upper() == "LIVE"
                                                  or n.attrib.get("text", "").strip().upper() == "LIVE")
                             and _bounds(n)[0] < SCREEN_W // 3 and _bounds(n)[1] < SCREEN_H // 6)
            except Exception:
                pass
            d.click(*(_center(icon) if icon is not None else (_x(FEED_LIVE_ICON[0]), _y(FEED_LIVE_ICON[1]))))
        else:
            print(f"  [live] pantalla inesperada ({act.split('.')[-1]}): atras")
            d.press("back")
        if _poll(_in_live_bound(d), timeout=2.2, interval=0.35):
            return True
    ok = _in_live(d)
    if not ok:
        print("  [live] no pude entrar a un LIVE")
    return ok


def _in_live_bound(d):
    """Callable sin argumentos para _poll (el device se captura en el cierre)."""
    return lambda: _in_live(d)


# @ de TikTok: letras, numeros, punto y guion bajo. Solo cuenta si ya trae @ en pantalla.
_AT_USER_RE = re.compile(r"^@([A-Za-z0-9._]{2,24})$")
_AT_IN_TEXT_RE = re.compile(r"(?:^|[\s(])@([A-Za-z0-9._]{2,24})(?:$|[\s)])")


def _host_visible_and_at(root):
    """Lee del arbol ya cargado el nombre visible del anfitrion y, solo si ya esta
    escrito con @ en la cabecera del LIVE, el username. No toca la pantalla."""
    host = _host_block(root)
    visible = host.attrib.get("text", "").strip() if host is not None else ""
    username = None
    if root is None:
        return visible, None
    for n in root.iter("node"):
        pkg = n.attrib.get("package", "")
        if pkg and pkg != "com.zhiliaoapp.musically":
            continue
        y1 = _bounds(n)[1]
        x1 = _bounds(n)[0]
        if y1 >= _y(400) or x1 > SCREEN_W // 2:
            continue
        for key in ("text", "content-desc"):
            t = (n.attrib.get(key) or "").strip()
            if not t:
                continue
            m = _AT_USER_RE.match(t) or _AT_IN_TEXT_RE.search(t)
            if m:
                username = m.group(1)
                break
        if username:
            break
    return visible, username


def _record_seen_league(root, liga):
    """Guarda lo que ya se ve del anfitrion + liga. Sin toques, sin dump extra y sin esperas.

    El @ solo se guarda si ya aparece en la cabecera. Si solo hay nombre visible,
    se anota aparte (no se hace pasar por @) y no sirve como semilla HTTP.
    """
    if not liga or root is None:
        return
    try:
        from . import semillas
        visible, username = _host_visible_and_at(root)
        if semillas.observe(liga, username=username, visible=visible, fuente="telefono"):
            if username:
                print(f"  [semilla] @{username} visto en {liga}")
            elif visible:
                print(f"  [semilla] {liga}: nombre visible {visible!r} (sin @ en pantalla)")
    except Exception as e:
        print(f"  [semilla] no pude guardar ({e})")


def _host_sig(d, root=None):
    """Firma del LIVE actual: textos de la cabecera (anfitrion) arriba de y=280."""
    if root is None:
        try:
            root = _tree(d)
        except Exception:
            return None
    host = _find(root, lambda n: _rid(n) == "user_name" and _bounds(n)[1] < _y(280))
    return host.attrib.get("text", "").strip() or None if host is not None else None


_DRAWER_UP_RE = re.compile(r"^(up|arriba|collapse|contraer)$", re.I)


def _collapse_live_drawer(d, root=None):
    """Si TikTok abrio el cajon superior 'Discover / Hangout' que tapa el LIVE,
    lo colapsa tocando el boton 'Up' (o deslizando arriba) para no salir con 'back'."""
    root = root if root is not None else _tree(d)
    if _host_sig(d, root=root) is not None or _ranking_list(root) is not None:
        return False
    handle = _find(
        root,
        lambda n: _DRAWER_UP_RE.match((n.attrib.get("content-desc") or "").strip())
        and SCREEN_W * 0.35 < _center(n)[0] < SCREEN_W * 0.65
        and _y(350) < _center(n)[1] < _y(900),
    )
    if handle is not None:
        print("  [live] colapso el cajon superior (Discover/Following) para ver el LIVE")
        d.click(*_center(handle))
        _poll(lambda: _host_sig(d) is not None or _ranking_entrance(_tree(d)) is not None, timeout=1.8, interval=0.25)
        return True
    has_drawer = _find(
        root,
        lambda n: _rid(n) == "tv_empty_desc"
        or (n.attrib.get("text", "").strip() in ("Discover", "Hangout", "Descubrir") and _bounds(n)[1] < _y(260)),
    )
    if has_drawer is not None:
        print("  [live] deslizo hacia arriba el cajon superior para ver el LIVE")
        d.swipe(_x(540), _y(620), _x(540), _y(180), duration=0.25)
        _poll(lambda: _host_sig(d) is not None or _ranking_entrance(_tree(d)) is not None, timeout=1.8, interval=0.25)
        return True
    return False


def _targets(target):
    if isinstance(target, str):
        target = target.split(",")
    return {t.strip().upper() for t in target if t and t.strip()}


def find_league(d, target, max_lives=80):
    _set_screen(d)
    """Desde un LIVE, pasa de LIVE en LIVE hasta encontrar uno cuya liga este en `target`
    (una liga o varias: 'C5' / 'C5,C4' / {'C5','C4'}). Deja abierto su ranking en la
    pestana de liga y devuelve la liga encontrada (o None).

    Mientras busca, las ligas que ve (aunque no sean la pedida) se guardan como semilla
    HTTP: anfitrion + liga + momento en output/http/."""
    targets = _targets(target)
    print(f"  Buscando liga: {', '.join(sorted(targets))}")
    opened_here = False
    for i in range(max_lives):
        if not ensure_in_live(d):
            return False
        root = _tree(d)
        observed = False
        closed_sheet = False
        if _ranking_list(root) is None and _host_sig(d, root=root) is None:
            if _collapse_live_drawer(d, root=root):
                root = _tree(d)
        if _ranking_list(root) is not None:
            lg = current_league(root=root)
            print(f"  LIVE {i+1}: liga {lg}")
            if lg in targets:
                print(f"  >> Encontrada liga {lg}")
                return lg
            # Cerrar la hoja. La semilla se lee del arbol del LIVE ya cerrado
            # (ese dump lo hace la busqueda de todos modos; no hay toque extra).
            if not _close_sheet(d, root=root):
                continue
            closed_sheet = True
            root = _tree(d)
            if lg:
                _record_seen_league(root, lg)
                observed = True
        ent = _ranking_entrance(root)
        if ent is not None:
            pill = ent.attrib.get("text", "")
            m = LEAGUE_RE.search(pill)
            if m and m.group(1).upper() not in targets:
                seen_lg = m.group(1).upper()
                print(f"  LIVE {i+1}: liga {seen_lg}")
                if not observed:
                    _record_seen_league(root, seen_lg)
            elif not m and opened_here:
                # ya se abrio la hoja de este LIVE y no era de liga: no reabrir
                pass
            elif not m and not re.search(r"daily|diari|no\.|n[uú]m", pill, re.I):
                # solo la pastilla "Daily No. X" lleva al ranking de liga
                print(f"  LIVE {i+1}: sin liga ({pill.strip()[:30]})")
            else:
                opened_here = True
                d.click(*_center(ent))
                # Antes: sleep(2.0) fijo. Ahora sigue en cuanto aparece la lista.
                _poll(lambda: _ranking_list(_tree(d)) is not None, timeout=1.8, interval=0.25)
                select_league_tab(d)
                continue
        if ent is None:
            print(f"  LIVE {i+1}: sin liga visible")
        # siguiente LIVE (nunca deslizar con una hoja abierta: moveria la lista)
        if _ranking_list(root) is not None:
            if not _close_sheet(d, root=root):
                continue
            closed_sheet = True
            root = _tree(d)
        if closed_sheet and not ensure_in_live(d):
            return False
        before = _host_sig(d, root=root)
        if before is None:
            # dentro de un LIVE pero sin cabecera visible: hay un panel encima
            print("  [aviso] hay un panel encima del LIVE; lo cierro con 'atras'")
            d.press("back")
            _poll(lambda: _host_sig(d) is not None, timeout=1.5, interval=0.3)
            if not ensure_in_live(d):
                return False
            before = _host_sig(d)
        d.swipe(_x(540), _y(1700), _x(540), _y(500), duration=0.3)
        opened_here = False
        _wait_new_live(d, before)
        if before and _host_sig(d) == before:
            # no cambio de LIVE: hay alguna hoja/panel encima que se come el deslizar
            print("  [aviso] el LIVE no cambio; cierro lo que este abierto con 'atras'")
            d.press("back")
            _poll(lambda: _host_sig(d) != before, timeout=1.5, interval=0.3)
    print(f"No encontre un LIVE de las ligas {', '.join(sorted(targets))} en {max_lives} intentos.")
    return None


def select_league_tab(d, root=None):
    """En la hoja de ranking, toca la pestana 'League ...' si existe y no esta activa."""
    root = root if root is not None else _tree(d)
    tab = _find(root, lambda n: n.attrib.get("text", "").strip().startswith(("League", "Liga"))
                and _y(900) < _bounds(n)[1] < _y(1300))
    if tab is None:
        return False
    if tab.attrib.get("selected") == "true":
        return True
    before_names = [r["nombre_visible"] for r in _rows(root)[0][:3]]
    had_lg = current_league(root=root) is not None
    d.click(*_center(tab))
    sleep(0.35, jitter=False)

    def _tab_ready():
        r2 = _tree(d)
        t2 = _find(r2, lambda n: n.attrib.get("text", "").strip().startswith(("League", "Liga"))
                   and _y(900) < _bounds(n)[1] < _y(1300))
        if t2 is not None and t2.attrib.get("selected") == "true":
            return True
        if not had_lg and current_league(root=r2) is not None:
            return True
        if before_names:
            after_names = [r["nombre_visible"] for r in _rows(r2)[0][:3]]
            if after_names and after_names != before_names:
                return True
        return False

    _poll(_tab_ready, timeout=0.75, interval=0.2)
    return True


def reopen_ranking(d):
    """Desde un LIVE, abre la hoja de ranking y la pestana de liga."""
    for _ in range(3):
        root = _tree(d)
        if _ranking_list(root) is not None:
            return True
        ent = _ranking_entrance(root)
        if ent is not None:
            d.click(*_center(ent))
            _poll(lambda: _ranking_list(_tree(d)) is not None, timeout=1.8, interval=0.25)
            select_league_tab(d)
            if _ranking_list(_tree(d)) is not None:
                return True
        sleep(0.6)
    return False


def _username_from_live(d, root):
    """Estamos dentro del LIVE del usuario: toca al anfitrion y lee su username de la tarjeta."""
    host = _host_block(root)
    if host is None:
        return None
    d.click(*_center(host))
    sleep(0.2, jitter=False)
    state, root2 = _wait_state(d, timeout=4)
    username = _card_username(root2) if state == "card" else None
    if state == "card":
        d.press("back")
        sleep(0.15, jitter=False)
        _wait_card_closed(d)
    return username


def _wait_card_closed(d, timeout=3.0):
    """Espera a que la tarjeta se cierre, para no leer la tarjeta anterior en la fila siguiente."""
    import time
    start = time.time()
    while True:
        if not _card_username(_tree(d)):
            return True
        if time.time() - start >= timeout:
            return False
        sleep(0.12, jitter=False)


def _wait_new_live(d, before, timeout=2.2):
    """Tras pasar al siguiente LIVE, sigue en cuanto cambia el anfitrion."""
    import time
    end = time.time() + timeout
    sleep(0.35, jitter=False)
    while time.time() < end:
        now = _host_sig(d)
        if before and now and now != before:
            return
        if not before and now:
            return
        sleep(0.28, jitter=False)


def scroll_to_top(d, max_swipes=40):
    """Sube la lista hasta que se vea el puesto 1."""
    for _ in range(max_swipes):
        rows, lb = _rows(_tree(d))
        if lb is None:
            return False
        if any(r["puesto"] == "1" for r in rows):
            return True
        x = (lb[0] + lb[2]) // 2
        d.swipe(x, lb[1] + 60, x, lb[3] - 60, duration=0.25)
        sleep(0.6)
    return False


LAST_LEAGUE = None


def scrape(d, cfg, league=None):
    _set_screen(d)
    """Envuelve _scrape: si se pierde TikTok sin poder volver, devuelve lo ya extraido."""
    results = []
    try:
        _scrape(d, cfg, league, results)
    except NotInTikTok as e:
        print(f"Detenido: {e} Se guarda lo extraido hasta ahora.")
    results.sort(key=lambda r: int(r["puesto"]) if r["puesto"].isdigit() else 999)
    return results


def _scrape(d, cfg, league, results):
    global LAST_LEAGUE
    LAST_LEAGUE = None
    target = cfg["target_count"]
    if league:
        targets = _targets(league)
        cur = current_league(d)
        if cur not in targets:
            cur = find_league(d, targets, cfg.get("max_lives_search", 80))
            if not cur:
                return
        LAST_LEAGUE = cur
        print(f"== Extrayendo liga {cur} ==")
    seen, attempts, got_users = set(), {}, {}
    stale_scrolls = 0
    up_tries = 0
    if not league:
        try:
            LAST_LEAGUE = current_league(d)
        except Exception:
            pass
    previas = respaldo.load(LAST_LEAGUE)
    if previas:
        print(f"Retomando {LAST_LEAGUE or 'liga'}: ya hay {len(previas)} usuarios guardados de antes, sigo desde ahi.")
        for p in previas:
            if not p.get("username"):
                continue
            results.append(p)
            seen.add(p["puesto"])
            got_users[p["username"]] = p["puesto"]
    select_league_tab(d)
    scroll_to_top(d)

    while len(results) < target and stale_scrolls < 3:
        rows, lb = _rows(_tree(d))
        if lb is None:
            if reopen_ranking(d):
                if not seen:
                    scroll_to_top(d)
                continue
            dump_screen(d, "sin_lista")
            print("No encuentro la lista del ranking en pantalla. Abre 'Daily Ranking' > 'League' y reintenta.")
            break

        rows = [r for r in rows if r["puesto"]]
        # Tras entrar a un LIVE, TikTok a veces reabre la lista mucho mas abajo
        # y se saltan puestos. Si falta uno anterior, se sube hasta verlo.
        missing_n = next((i for i in range(1, target + 1) if str(i) not in seen), None)
        vis_pos = [int(r["puesto"]) for r in rows if r["puesto"].isdigit()]
        if missing_n and vis_pos and min(vis_pos) > missing_n and up_tries < 15:
            up_tries += 1
            print(f"  Lista en el puesto {min(vis_pos)}, falta el {missing_n}: subo")
            x = (lb[0] + lb[2]) // 2
            d.swipe(x, lb[1] + 70, x, lb[3] - 70, duration=0.28)
            sleep(0.45)
            stale_scrolls = 0
            continue
        up_tries = 0
        # el puesto es unico; el nombre visible puede variar entre lecturas (emojis)
        new_rows = [r for r in rows if r["puesto"] not in seen]
        last_pos = max((int(r["puesto"]) for r in rows), default=0)
        max_seen = max((int(p) for p in seen), default=0)

        if not new_rows and last_pos >= max_seen and rows:
            stale_scrolls += 1
        else:
            stale_scrolls = 0

        lost_list = False
        state = "list"
        for r in new_rows:
            d.click(*r["tap"])
            # Pausa corta y luego se sondea: antes se esperaba tap_delay entero
            # aunque la tarjeta ya estuviera en pantalla.
            sleep(min(0.25, float(cfg["tap_delay_sec"])), jitter=False)
            state, root = _wait_state(d)
            username = None
            if state == "card":
                username = _card_username(root)
                d.press("back")
                sleep(min(0.15, float(cfg["back_delay_sec"])), jitter=False)
                _wait_card_closed(d)
            elif state == "live":
                username = _username_from_live(d, root)
                lost_list = True
            interrupted = getattr(d, "recovered", False)
            if interrupted:
                d.recovered = False
                state = "unknown"
            if username and username in got_users:
                # casi siempre es la tarjeta anterior leida otra vez: se trata como fallo
                print(f"{r['puesto']:>3}. @{username} ya estaba (puesto {got_users[username]}), lectura repetida")
                username = None
            attempts[r["puesto"]] = attempts.get(r["puesto"], 0) + 1
            if not username and attempts[r["puesto"]] < 3:
                # reintento: no se marca como visto
                print(f"{r['puesto']:>3}. {r['nombre_visible']!r} -> fallo, reintento luego  [{state}]")
                if state == "card":
                    state = "unknown"
                break
            seen.add(r["puesto"])
            if username:
                got_users[username] = r["puesto"]
            if not username:
                dump_screen(d, f"sin_username_{r['puesto']}")
            r["username"] = username or ""
            fila = {k: r[k] for k in ("puesto", "nombre_visible", "username", "puntos")}
            results.append(fila)
            respaldo.append(LAST_LEAGUE, fila)
            print(f"[{len(results)}/{target}] {r['puesto']:>3}. {r['nombre_visible']!r} -> @{username}  [{state}]")
            if len(results) >= target or lost_list or state == "unknown":
                break

        if len(results) >= target:
            break
        if lost_list or state == "unknown":
            if not reopen_ranking(d):
                dump_screen(d, "no_reabre")
                print("No pude volver a abrir el ranking.")
                break
            continue
        # scroll dentro de la lista (de abajo hacia arriba)
        x = (lb[0] + lb[2]) // 2
        d.swipe(x, lb[3] - 60, x, lb[1] + 60, duration=0.4)
        sleep(cfg["scroll_delay_sec"])

    if stale_scrolls >= 3:
        print("No aparecen filas nuevas: fin de la lista.")


def collect_seeds(d, cfg, targets, per_league=1, max_lives=None):
    """Modo hibrido rapido: busca en el celular 1 (o `per_league`) @username reales EN LIVE
    para las ligas indicadas y los guarda en output/http/ (observados + conocidos), sin extraer
    los 100 puestos. Devuelve {liga: [usernames]}."""
    _set_screen(d)
    pending = sorted(_targets(targets))
    if not pending:
        return {}
    per_league = max(1, int(per_league))
    max_lives = int(max_lives if max_lives is not None else cfg.get("http_cel_semillas_max_lives", 35))
    found = {}

    def _save_seed(lg, u):
        clean = (u or "").strip().lstrip("@")
        if not clean:
            return False
        bucket = found.setdefault(lg, [])
        if clean in bucket:
            return False
        try:
            from . import semillas
            semillas.observe(lg, username=clean, fuente="telefono_semilla")
        except Exception as e:
            print(f"  [semilla-cel] no pude guardar @{clean} ({e})")
        bucket.append(clean)
        print(f"  [semilla-cel] {lg}: @{clean}")
        return True

    def _read_rows_fallback(lg, need_n):
        if not reopen_ranking(d):
            return
        select_league_tab(d)
        rows, lb = _rows(_tree(d))
        if lb is None or not rows:
            return
        limit = max(3, need_n + 2)
        for r in rows[:limit]:
            if len(found.get(lg, [])) >= need_n:
                break
            d.click(*r["tap"])
            sleep(min(0.25, float(cfg.get("tap_delay_sec", 0.25))), jitter=False)
            state, root2 = _wait_state(d, timeout=4.0)
            username = None
            if state == "card":
                username = _card_username(root2)
                d.press("back")
                sleep(min(0.15, float(cfg.get("back_delay_sec", 0.15))), jitter=False)
                _wait_card_closed(d)
            elif state == "live":
                username = _username_from_live(d, root2)
            if username:
                _save_seed(lg, username)
            if state != "card":
                reopen_ranking(d)

    try:
        while pending:
            cur = None
            try:
                cur = current_league(d)
            except Exception:
                cur = None
            if cur in pending:
                lg = cur
            else:
                lg = find_league(d, pending, max_lives=max_lives)
            if not lg or lg not in pending:
                break

            # Prioridad 1: anfitrion del LIVE actual (garantizado EN LIVE ahora mismo).
            _close_sheet(d)
            root = _tree(d)
            _, host_at = _host_visible_and_at(root)
            if not host_at:
                host_at = _username_from_live(d, root)
            if host_at:
                _save_seed(lg, host_at)

            # Prioridad 2: respaldo en filas visibles de la hoja si aun falta semilla.
            if len(found.get(lg, [])) < per_league:
                _read_rows_fallback(lg, per_league)

            pending.remove(lg)
            if pending:
                _close_sheet(d)
                before = _host_sig(d)
                d.swipe(_x(540), _y(1700), _x(540), _y(500), duration=0.3)
                _wait_new_live(d, before)
    except NotInTikTok as e:
        print(f"  [semilla-cel] detenido ({e}); uso lo ya recogido.")

    return {lg: us for lg, us in found.items() if us}
