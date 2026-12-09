"""Prototipo: ranking de LIGA de TikTok LIVE por HTTP (sin tocar el celular).

VERIFICADO el 8-dic-2026 desde el box, con una sesion real (cookie sessionid) y SIN firma
(X-Bogus / msToken no hicieron falta; solo los parametros web "completos").

Uso:
    export TIKTOK_SESSIONID=<valor de la cookie sessionid>      (Linux/Mac)
    set TIKTOK_SESSIONID=<valor>                                 (cmd de Windows)
    python liga_http.py <usuario_que_esta_en_LIVE> [rank_type]

- Paso 1 (sin login): /api-live/user/room -> room_id y anchor_id del creador.
- Paso 2: /webcast/ranklist/list/v2/ con rank_type=16 (la pestana "League" del Daily Ranking).
  La liga que devuelve es la del creador del live que se consulta (A1, C5, ...), no se puede
  pedir una liga por nombre: hay que consultar un live cuyo anfitrion este en esa liga.
- La cookie NUNCA se imprime ni se guarda; el JSON crudo se guarda ya limpiado.
"""
import json, os, random, sys, time, urllib.parse, urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
BASE = {"aid": "1988", "app_name": "tiktok_web", "device_platform": "web_pc",
        "browser_language": "es-ES", "browser_platform": "Win32"}
# Sin estos parametros "completos" TikTok responde status_code 10011 "Request params error".
FULL = {**BASE, "app_language": "es", "browser_name": "Mozilla",
        "browser_online": "true", "browser_version": "5.0 (Windows NT 10.0; Win64; x64)",
        "channel": "tiktok_web", "cookie_enabled": "true", "focus_state": "true",
        "from_page": "user", "history_len": "3", "is_fullscreen": "false",
        "is_page_visible": "true", "os": "windows", "priority_region": "EC", "region": "EC",
        "referer": "", "screen_height": "1080", "screen_width": "1920",
        "tz_name": "America/Guayaquil", "webcast_language": "es", "msToken": "",
        "version_code": "180800", "update_version_code": "2.0.0", "identity": "audience",
        "live_id": "12", "did_rule": "3"}


def get(url, cookie=None, data=None):
    h = {"User-Agent": UA, "Referer": "https://www.tiktok.com/"}
    if cookie:
        h["Cookie"] = cookie
    if data is not None:
        h["Content-Type"] = "application/x-www-form-urlencoded"
        data = urllib.parse.urlencode(data).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=20) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def room_of(user):
    q = urllib.parse.urlencode({**BASE, "sourceType": "54", "uniqueId": user.lstrip("@")})
    d = get("https://www.tiktok.com/api-live/user/room/?" + q)
    u = d.get("data", {}).get("user", {})
    return u.get("roomId"), u.get("id"), u.get("status")  # status 2 = en vivo


def ranklist(path, room_id, anchor_id, cookie, **extra):
    q = urllib.parse.urlencode({**FULL, "room_id": room_id, "anchor_id": anchor_id, **extra})
    return get("https://webcast.tiktok.com/webcast/ranklist/%s/?%s" % (path, q), cookie)


def entrance(room_id, anchor_id, cookie):
    return ranklist("entrance/v3", room_id, anchor_id, cookie)


def league_list(room_id, anchor_id, cookie, rank_type="16"):
    return ranklist("list/v2", room_id, anchor_id, cookie, rank_type=rank_type,
                    gap_interval="0", region_type="0", use_simple_user="true", league_phase="0")


def scrub(obj, secret):
    s = json.dumps(obj, ensure_ascii=False, indent=1)
    return s.replace(secret, "***") if secret else s


def parse(d):
    """-> (liga, filas[(rank, @usuario, nickname, score, room_id_si_esta_en_vivo)])"""
    rv = (d.get("data") or {}).get("rank_view") or {}
    import re
    ow = json.dumps(rv.get("owner_rank") or {})
    # la etiqueta fiable es class_label.tip_text ("A1", "C5"...); string_value es el respaldo
    m = (re.findall(r'"tip_text": "([A-D][1-5])"', ow) or re.findall(r'"string_value": "([A-D][1-5])"', ow))
    rows = []
    for r in rv.get("ranks") or []:
        u = r.get("rank_user") or {}
        rid = r.get("room_id_str") or ""
        rows.append((r.get("rank"), u.get("display_id") or "", u.get("nickname") or "",
                     r.get("score"), rid if rid not in ("", "0") else ""))
    return (m[0] if m else "?"), rows


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    user, rank_type = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "16")
    sid = os.environ.get("TIKTOK_SESSIONID")
    if not sid:
        sys.exit("Falta la variable TIKTOK_SESSIONID (sin sesion responde 20003 'User doesn't login').")
    cookie = "sessionid=" + sid
    t0 = time.time()
    room_id, anchor_id, status = room_of(user)
    print("room_id=%s anchor_id=%s status=%s (%.1fs)" % (room_id, anchor_id, status, time.time() - t0))
    if status != 2:
        sys.exit("Ese usuario no esta en LIVE.")
    t1 = time.time()
    d = league_list(room_id, anchor_id, cookie, rank_type)
    print("status_code=%s (%.1fs)" % (d.get("status_code"), time.time() - t1))
    open("liga_raw.json", "w", encoding="utf-8").write(scrub(d, sid))
    liga, rows = parse(d)
    print("Liga del anfitrion @%s: %s  (%d filas)" % (user, liga, len(rows)))
    for rank, uid, nick, score, rid in rows:
        print("%3s  @%-28s %-22s score=%-10s %s" % (rank, uid, nick[:22], score, "LIVE room=" + rid if rid else ""))
    with open("liga_%s.txt" % liga, "w", encoding="utf-8") as f:
        f.write("\n".join("@" + r[1] for r in rows))
    print("JSON (sin cookie) en liga_raw.json; @usuarios en liga_%s.txt" % liga)


if __name__ == "__main__":
    main()
