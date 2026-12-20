import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

from .config import ROOT


def _ensure_adb_path():
    pt = ROOT / "tools" / "platform-tools"
    if pt.exists():
        cur_path = os.environ.get("PATH", "")
        parts = cur_path.split(os.pathsep) if cur_path else []
        if str(pt) not in parts:
            os.environ["PATH"] = str(pt) + (os.pathsep + cur_path if cur_path else "")


def has_connected_device(serial=None) -> bool:
    """True si hay un Android listo ('device') por ADB. No importa uiautomator2."""
    _ensure_adb_path()
    try:
        res = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=4)
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False
    if res.returncode != 0:
        return False
    lines = res.stdout.splitlines()
    started = False
    for line in lines:
        s = line.strip()
        if not started:
            if s.lower().startswith("list of devices attached"):
                started = True
            continue
        if not s:
            continue
        parts = s.split()
        if len(parts) >= 2 and parts[1] == "device":
            if not serial or parts[0] == serial:
                return True
    return False


def _push_u2_apk_fallback(serial=None) -> bool:
    """Respaldo con 'adb push' cuando adbutils devuelve AdbError: FAIL al subir u2.apk."""
    try:
        import uiautomator2 as u2
        from uiautomator2 import core as u2_core
        apk_path = Path(u2.__file__).resolve().parent / "assets" / "u2.apk"
        if not apk_path.is_file():
            return False
        target_path = u2_core.get_apk_path()
        cmd = ["adb"]
        if serial:
            cmd.extend(["-s", serial])
        cmd.extend(["push", str(apk_path), str(target_path)])
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return res.returncode == 0
    except Exception:
        return False


def connect(serial=None):
    _ensure_adb_path()
    import uiautomator2 as u2
    try:
        d = u2.connect(serial) if serial else u2.connect()
    except Exception as e:
        if "AdbError" in type(e).__name__ and _push_u2_apk_fallback(serial):
            d = u2.connect(serial) if serial else u2.connect()
        else:
            raise
    info = d.info
    print(f"Conectado: {d.serial} ({info.get('productName')}) pantalla {info.get('displayWidth')}x{info.get('displayHeight')}")
    return d


def dump_screen(d, label="screen"):
    """Guarda captura + jerarquia de la UI para calibrar los selectores."""
    out = ROOT / "dumps"
    out.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    png = out / f"{stamp}_{label}.png"
    xml = out / f"{stamp}_{label}.xml"
    d.screenshot(str(png))
    xml.write_text(d.dump_hierarchy(compressed=False), encoding="utf-8")
    print(f"Guardado: {png.name} y {xml.name}")
    return png, xml


def sleep(sec, jitter=True):
    """Pausa. La variacion al azar solo aplica a esperas largas: en los sondeos
    cortos (cada fila) sumaba mas tiempo del que tardaba la pantalla en cambiar."""
    import random
    extra = random.uniform(0.0, 0.08) if jitter and sec >= 0.5 else 0.0
    time.sleep(max(0.0, sec + extra))
