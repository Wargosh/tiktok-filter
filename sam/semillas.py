"""Semillas de creadores por liga: lo que ve el modo telefono alimenta el modo HTTP.

Durante la busqueda de liga el celular pasa por LIVEs de otras ligas. Se guarda lo
que ya esta en pantalla, sin toques ni esperas extra.

Archivos (bajo output/http/, ignorados por git junto con output/):
- observados.jsonl  historial: liga, momento, fuente; username solo si el @ ya era visible;
                    visible es el nombre de pantalla y no se usa como @
- conocidos.json    mapa {liga: [usuarios]} del modo HTTP; solo se actualiza si hay @ real
"""
import json
from datetime import datetime

from .config import ROOT
from .ligas import VALID

HTTP_DIR = ROOT / "output" / "http"
OBSERVADOS = HTTP_DIR / "observados.jsonl"


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def observe(liga, username="", visible="", fuente="telefono"):
    """Registra una observacion. Devuelve True si se guardo.

    username: @ real, solo si ya era visible. Si falta, se guarda el nombre visible
    como dato aparte y conocidos.json no se toca.
    """
    u = (username or "").strip().lstrip("@")
    vis = str(visible or "").strip()
    lg = (liga or "").strip().upper()
    if lg not in VALID or (not u and not vis):
        return False
    HTTP_DIR.mkdir(parents=True, exist_ok=True)
    row = {"liga": lg, "visto": _now(), "fuente": fuente}
    if u:
        row["username"] = u
    if vis:
        row["visible"] = vis
    with open(OBSERVADOS, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    if not u:
        return True
    try:
        from . import http_liga
        known = http_liga.load_known()
        if known.get(u) != lg:
            known[u] = lg
            http_liga.save_known(known)
    except Exception:
        pass
    return True


def load_observados():
    """{username: liga}. Solo filas con @ real; el nombre visible no cuenta como semilla."""
    known = {}
    if not OBSERVADOS.exists():
        return known
    try:
        for line in OBSERVADOS.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            u = (row.get("username") or "").strip().lstrip("@")
            lg = (row.get("liga") or "").strip().upper()
            if u and lg in VALID:
                known[u] = lg
    except Exception:
        pass
    return known
