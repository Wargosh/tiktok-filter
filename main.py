"""SAM - extractor del ranking diario de TikTok LIVE.

Uso:
  python main.py check      Verifica que el Android esta conectado.
  python main.py liga       Muestra la liga del ranking abierto.
  python main.py inspect    Guarda captura + estructura de la pantalla actual (para calibrar).
  python main.py run [N] [--liga D5]
                            Recorre el ranking (N puestos, por defecto 100) y guarda Excel + txt
                            en output/. Con --liga busca un LIVE de esa liga si el abierto es de otra.

  python main.py http --liga C1,C2,C3 [--sin-cel | --cel]
                            Modo HTTP (sin celular): pide el ranking de liga a TikTok por internet
                            con tu sesion y junta varios grupos de cada liga. Si falta alguna liga y
                            hay un celular libre conectado por ADB, busca 1 semilla rapida en LIVE y
                            vuelve a HTTP (desactivable con --sin-cel). Ver sam/http_liga.py.

Todos los toques pasan por sam/guard.py: si TikTok no esta al frente (llamada, otra app,
notificacion encima) el script espera y vuelve a TikTok antes de seguir.
"""
import contextlib
import os
import re
import sys
from datetime import datetime
from pathlib import Path


class _Tee:
    """Muestra en consola al instante y guarda cada linea en logs/ con la hora."""

    def __init__(self, stream, path):
        self.stream, self.f, self.bol = stream, open(path, "a", encoding="utf-8", buffering=1), True

    def write(self, s):
        self.stream.write(s)
        self.stream.flush()
        for part in s.splitlines(keepends=True):
            if self.bol:
                self.f.write(datetime.now().strftime("%H:%M:%S ") )
            self.f.write(part)
            self.bol = part.endswith("\n")
        self.f.flush()

    def flush(self):
        self.stream.flush()
        self.f.flush()


def _no_quickedit():
    """En Windows, un clic dentro de la consola activa el 'modo seleccion' y congela el
    programa al imprimir. Se desactiva ese modo (QuickEdit) en esta ventana."""
    if os.name != "nt":
        return
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-10)  # STD_INPUT_HANDLE
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            ENABLE_QUICK_EDIT, ENABLE_EXTENDED_FLAGS = 0x0040, 0x0080
            k.SetConsoleMode(h, (mode.value & ~ENABLE_QUICK_EDIT) | ENABLE_EXTENDED_FLAGS)
    except Exception:
        pass


_LOCK = None


@contextlib.contextmanager
def _phone_lock():
    """Intenta tomar logs/.run.lock sin bloquear; cede True si quedo reservado, False si esta ocupado."""
    path = Path(__file__).parent / "logs" / ".run.lock"
    path.parent.mkdir(exist_ok=True)
    f = open(path, "a+")
    locked = False
    try:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
        except OSError:
            locked = False
        yield locked
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_UN)
            except OSError:
                pass
        f.close()


def _single_instance():
    """Candado del sistema: solo una extraccion a la vez. Se libera solo si el proceso
    termina o se cae, asi que una ventana colgada que ya se cerro no bloquea nada."""
    global _LOCK
    path = Path(__file__).parent / "logs" / ".run.lock"
    path.parent.mkdir(exist_ok=True)
    _LOCK = open(path, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            _LOCK.seek(0)
            msvcrt.locking(_LOCK.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(_LOCK, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _setup_log(name):
    logs = Path(__file__).parent / "logs"
    logs.mkdir(exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_.,-]+", "_", name).strip("_") or "run"
    path = logs / f"{datetime.now():%Y-%m-%d_%H%M}_{safe}.log"
    sys.stdout = _Tee(sys.stdout, path)
    sys.stderr = _Tee(sys.stderr, path)
    print(f"Log: {path}")
    _watchdog(path)


def _watchdog(path, idle_sec=150):
    """Si el log no avanza en idle_sec, guarda en el log donde esta trabado el programa."""
    import faulthandler, threading, time, os
    def run():
        dumped = 0.0
        while True:
            time.sleep(20)
            try:
                last = os.path.getmtime(path)
            except OSError:
                continue
            if time.time() - last > idle_sec and last != dumped:
                dumped = last
                with open(path, "a", encoding="utf-8") as f:
                    f.write(f"\n[watchdog] sin avance {idle_sec}s; pila actual:\n")
                    f.flush()
                    faulthandler.dump_traceback(file=f, all_threads=True)
    threading.Thread(target=run, daemon=True).start()


def _open_watch():
    """Abre la ventana de seguimiento (seguir.ps1) si no hay una abierta ya."""
    import os, subprocess
    if os.name != "nt" or os.environ.get("TIKTOK_FILTER_CONSOLE") == "1":
        return
    root = Path(__file__).parent
    pidf = root / "logs" / ".watch.pid"
    try:
        pid = int(pidf.read_text().strip())
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True).stdout
        if str(pid) in out:
            return
    except Exception:
        pass
    try:
        subprocess.Popen(["powershell", "-NoExit", "-ExecutionPolicy", "Bypass",
                          "-File", str(root / "seguir.ps1")],
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
    except Exception as e:
        print(f"No pude abrir la ventana de seguimiento: {e}")

from sam import device, export, ranking
from sam.guard import SafeDevice, NotInTikTok
from sam.config import load_config


def _http(args):
    """main.py http --liga C1,C2 [--sin-cel | --cel]: modo HTTP con apoyo opcional de semillas del cel."""
    import time
    from sam import http_liga
    from sam.ligas import normalize
    no_phone = "--sin-cel" in args
    force_phone = "--cel" in args
    clean_args = [a for a in args if a not in ("--sin-cel", "--cel")]
    text = (clean_args[clean_args.index("--liga") + 1]
            if "--liga" in clean_args and clean_args.index("--liga") + 1 < len(clean_args)
            else " ".join(clean_args))
    wanted, bad = normalize(text)
    if bad:
        print(f"Ignoro ligas no validas: {', '.join(bad)} (validas: A1-A3, B1-B5, C1-C5, D1-D5)")
    if not wanted:
        print("Indica las ligas, por ejemplo:  python main.py http --liga C1,C2,C3")
        return
    interactive = os.environ.get("TIKTOK_FILTER_CONSOLE") == "1" or sys.stdin.isatty()
    cfg = load_config()
    t0 = time.time()
    print(f"Inicio: {datetime.now():%Y-%m-%d %H:%M:%S}  modo HTTP  ligas: {','.join(wanted)}")
    groups = None
    session = ""
    for _ in range(3):
        session = http_liga.load_session()
        if not session and interactive:
            session = http_liga.ask_session()
        if not session:
            print("Sin la sesion de TikTok no se puede usar el modo HTTP.")
            return
        try:
            groups, client = http_liga.extract(wanted, cfg, session)
            break
        except http_liga.SessionExpired:
            print("\nLa sesion de TikTok caduco o no es valida. Hay que pegarla de nuevo.")
            http_liga.forget_session()
            os.environ.pop("TIKTOK_SESSIONID", None)
            if not interactive:
                return
    if groups is None:
        return
    min_users = int(cfg.get("http_min_usuarios_por_liga", 99))
    need_phone = [lg for lg in wanted if http_liga.unique_user_count(groups.get(lg)) < min_users]
    allow_phone = (not no_phone) and (force_phone or cfg.get("http_usar_cel_semillas", True))
    if need_phone and allow_phone:
        if not device.has_connected_device(cfg.get("device_serial")):
            if force_phone:
                print("[aviso] Se paso --cel pero no hay ningun celular conectado por ADB.")
        else:
            seeds = {}
            with _phone_lock() as locked:
                if not locked:
                    print("[aviso] El celular esta ocupado en otra extraccion; continuo solo en modo HTTP.")
                else:
                    detalle = ", ".join(
                        f"{lg} ({http_liga.unique_user_count(groups.get(lg))}/{min_users})"
                        if groups.get(lg) else lg
                        for lg in need_phone
                    )
                    print(f"\nFaltan o quedaron incompletas ({detalle}) y hay celular conectado: busco 1 semilla rapida en TikTok...")
                    try:
                        d = device.connect(cfg.get("device_serial"))
                        sd = SafeDevice(d, cfg.get("max_wait_outside_sec", 900))
                        sd.ensure_tiktok()
                        seeds = ranking.collect_seeds(sd, cfg, need_phone, per_league=1)
                    except Exception as e:
                        print(f"[aviso] No pude sacar semillas con el celular ({type(e).__name__}: {e}); sigo con lo ya obtenido.")
            seeded = [lg for lg in need_phone if seeds.get(lg)]
            if seeded:
                resumen = ", ".join(f"{lg} (@{seeds[lg][0]})" for lg in seeded)
                print(f"Semillas conseguidas desde el celular: {resumen}. Reintento HTTP para traer todos los disponibles...")
                try:
                    extra_groups, _ = http_liga.extract(
                        seeded, cfg, session, priority_users=seeds, existing_groups=groups
                    )
                    http_liga.merge_groups(groups, extra_groups)
                except http_liga.SessionExpired:
                    print("\nLa sesion de TikTok caduco antes del reintento HTTP. Hay que pegarla de nuevo.")
                    http_liga.forget_session()
                    os.environ.pop("TIKTOK_SESSIONID", None)
            elif seeds == {} and force_phone:
                print(f"El celular no encontro LIVE de las ligas pendientes: {', '.join(need_phone)}.")
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    print("\n===== Resumen =====")
    missing = []
    for lg in wanted:
        if groups.get(lg):
            _, n = http_liga.save_league(lg, groups[lg], stamp)
            print(f"{lg}: {len(groups[lg])} grupo(s), {n} usuarios")
        else:
            missing.append(lg)
    others = {lg: len(g) for lg, g in groups.items() if lg not in wanted}
    if others:
        print("Tambien vi (guardado en output/http/conocidos.json para la proxima): "
              + ", ".join(f"{lg} ({n} grupo{'s' if n > 1 else ''})" for lg, n in sorted(others.items())))
    if missing:
        print(f"No encontre: {', '.join(missing)}. Prueba de nuevo mas tarde (cuando haya mas gente en LIVE),")
        print("el telefono solo deja semilla HTTP si el @ del anfitrion ya se veia, o si extrajo el ranking.")
        print("Tambien puedes usar extraer.bat.")
    print(f"Fin: {datetime.now():%H:%M:%S}  ({time.time() - t0:.0f} s)")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    try:
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
        sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass
    if cmd == "run":
        raw_args = sys.argv[2:]
        if "--liga" in raw_args:
            li = raw_args.index("--liga")
            if li + 1 >= len(raw_args) or not raw_args[li + 1].strip() or raw_args[li + 1].startswith("-"):
                print("Falta el valor para --liga. Ejemplo: python main.py run --liga D5")
                return
            rem_args = raw_args[:li] + raw_args[li + 2:]
        else:
            rem_args = raw_args
        if rem_args:
            try:
                int(rem_args[0])
            except ValueError:
                print(f"Cantidad no valida: {rem_args[0]!r}. Usa un numero entero, ej: python main.py run 100")
                return
        _no_quickedit()
        if not _single_instance():
            print("Ya hay otra extraccion corriendo con este celular. Cierra esa ventana")
            print("o espera a que termine antes de abrir otra.")
            if os.environ.get("TIKTOK_FILTER_CONSOLE") == "1":
                input("Enter para cerrar...")
            return
        _setup_log("run_" + "_".join(a.lstrip("-") for a in sys.argv[2:]) if len(sys.argv) > 2 else "run")
        _open_watch()
        print(f"Inicio: {datetime.now():%Y-%m-%d %H:%M:%S}  comando: {' '.join(sys.argv[1:])}")
    if cmd == "rescatar":
        # main.py rescatar [log]: recupera a Excel/txt lo extraido en un log (por defecto el ultimo)
        from sam import respaldo
        logs = sorted((Path(__file__).parent / "logs").glob("*.log"), key=lambda p: p.stat().st_mtime)
        path = Path(sys.argv[2]) if len(sys.argv) > 2 else (logs[-1] if logs else None)
        if not path:
            print("No hay logs.")
            return
        for lg, rows in respaldo.from_log(path).items():
            export.save(rows, f"{lg}_parcial")
            if not respaldo.load(lg):
                for r in rows:
                    respaldo.append(lg, r)
            print(f"{lg}: {len(rows)} usuarios rescatados de {path.name}")
        return
    if cmd == "http":
        _no_quickedit()
        _setup_log("http_" + "_".join(a.lstrip("-") for a in sys.argv[2:]))
        _http(sys.argv[2:])
        return
    cfg = load_config()
    if cmd == "check":
        try:
            device.connect(cfg.get("device_serial"))
        except Exception as e:
            print(f"[aviso] No se pudo conectar con el celular por ADB ({type(e).__name__}: {e}). Si vas a usar extraer_http.bat no hace falta.")
        return
    d = device.connect(cfg.get("device_serial"))

    if cmd == "inspect":
        device.dump_screen(d, sys.argv[2] if len(sys.argv) > 2 else "inspect")
        return
    if cmd == "liga":
        print("Liga abierta:", ranking.current_league(d))
        return
    if cmd == "run":
        args = sys.argv[2:]
        league = None
        if "--liga" in args:
            i = args.index("--liga")
            league = args[i + 1]
            args = args[:i] + args[i + 2:]
        if args:
            cfg["target_count"] = int(args[0])
        sd = SafeDevice(d, cfg.get("max_wait_outside_sec", 900))
        try:
            sd.ensure_tiktok()
        except NotInTikTok as e:
            print(e)
            return
        # --liga acepta varias separadas por coma: se extrae cada una en cuanto
        # aparece un LIVE de cualquiera de ellas, hasta completar todas.
        if league:
            from sam.ligas import normalize
            pending, bad = normalize(league)
            if bad:
                print(f"Ignoro ligas no validas: {', '.join(bad)} (validas: A1-A3, B1-B5, C1-C5, D1-D5)")
            if not pending:
                print("No hay ninguna liga valida para buscar.")
                return
        else:
            pending = [None]
        done = []
        while pending:
            want = ",".join(pending) if pending[0] else None
            results = ranking.scrape(sd, cfg, want)
            lg = ranking.LAST_LEAGUE
            if not lg:
                try:
                    lg = ranking.current_league(d)
                except Exception:
                    lg = None
            if league and (not lg or lg not in pending or not results):
                print(f"No pude extraer ninguna de: {', '.join(pending)}")
                break
            export.save(results, lg or "liga")
            from sam import respaldo
            if len(results) >= cfg["target_count"]:
                respaldo.close(lg)
            else:
                print(f"{lg} quedo incompleta ({len(results)}/{cfg['target_count']}): el respaldo sigue abierto para retomarla.")
            missing = sum(1 for r in results if not r["username"])
            print(f"Listo {lg or ''}: {len(results)} filas, {missing} sin username.  {datetime.now():%H:%M:%S}")
            done.append(lg)
            if not league:
                break
            pending.remove(lg)
            if pending:
                print(f"Faltan: {', '.join(pending)}")
        if league:
            print(f"Ligas extraidas: {', '.join(done) or 'ninguna'}"
                  + (f"  |  sin extraer: {', '.join(pending)}" if pending else ""))
        print(f"Fin: {datetime.now():%H:%M:%S}")
        return
    print(__doc__)


if __name__ == "__main__":
    main()
