"""Semillas de creadores por liga: lo que ve el modo telefono alimenta el modo HTTP.

Durante la busqueda de liga el celular pasa por LIVEs de otras ligas. Cada vez que
se reconoce una liga y se obtiene el @ del anfitrion, se guarda aqui para que el
modo HTTP pueda arrancar (o acelerar) sin depender solo de corridas HTTP previas.

Archivos (ambos bajo output/http/, ignorados por git junto con output/):
- observados.jsonl  historial append-only: username, liga, momento, fuente
- conocidos.json    mapa {liga: [usuarios]} que usa el modo HTTP (se actualiza al observar)
"""
import json
from datetime import datetime

from .config import ROOT
from .ligas import VALID

HTTP_DIR = ROOT / "output" / "http"
OBSERVADOS = HTTP_DIR / "observados.jsonl"


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def observe(username, liga, fuente="telefono", visible=""):
    """Registra un anfitrion visto en una liga. Devuelve True si se guardo."""
    u = (username or "").strip().lstrip("@")
    lg = (liga or "").strip().upper()
    if not u or lg not in VALID:
        return False
    HTTP_DIR.mkdir(parents=True, exist_ok=True)
    row = {"username": u, "liga": lg, "visto": _now(), "fuente": fuente}
    if visible:
        row["visible"] = str(visible).strip()
    with open(OBSERVADOS, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    # Actualiza conocidos.json (el modo HTTP lo lee al arrancar).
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
    """{username: liga} desde el historial (la ultima observacion de cada usuario manda)."""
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
