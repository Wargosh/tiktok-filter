from datetime import datetime

from .config import ROOT


def save(results, league="liga"):
    from openpyxl import Workbook
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    xlsx = out / f"ranking_{league}_{stamp}.xlsx"
    txt = out / f"ranking_{league}_{stamp}.txt"

    wb = Workbook()
    ws = wb.active
    ws.title = "Ranking"
    ws.append(["Liga", "Puesto", "Nombre visible", "Username", "Puntos"])
    for r in results:
        ws.append([league, r["puesto"], r["nombre_visible"], r["username"], r.get("puntos", "")])
    wb.save(xlsx)

    usernames = [r["username"] for r in results if r["username"]]
    txt.write_text("\n".join(usernames), encoding="utf-8")
    lg = (league or "").split("_")[0].strip().upper()
    try:
        from .ligas import VALID
        if lg in VALID and usernames:
            from . import http_liga
            http_liga.update_known_users(lg, usernames)
    except Exception:
        pass
    print(f"Guardado: {xlsx} y {txt}")
    return xlsx
