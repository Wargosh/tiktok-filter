# tiktok-filter — Extractor del ranking de ligas de TikTok LIVE (proyecto SAM)

Saca los **@username reales** de los usuarios del ranking diario de una liga de TikTok LIVE
(por ejemplo "League D5", unos 100 puestos) y los guarda en Excel y `.txt`.

No usa APIs de TikTok, porque no hay ninguna pública para esto. Controla un **Android real conectado
por USB** con [`uiautomator2`](https://github.com/openatx/uiautomator2) y lee la jerarquía de la UI
(los textos que hay en pantalla) sin OCR. Hace lo mismo que haría una persona: toca a cada usuario,
lee su @username, vuelve atrás y baja la lista.

---

## 1. Contexto del problema

- En TikTok LIVE los creadores están en **ligas** (A1, B2, C3, D5, etc.). Cada liga tiene una
  **clasificación diaria** de unos 100 creadores que cambia minuto a minuto y se reinicia
  todos los días (alrededor de las 19:00).
- La lista solo muestra el **nombre visible** (que puede estar cortado o tener emojis), **no el @username**.
  Para obtener el @ hay que tocar a cada usuario.
- El objetivo es tener los 100 @username en cualquier momento del día sin copiarlos a mano.

## 2. Requisitos

| Qué | Detalle |
|---|---|
| PC | Windows (probado en Windows 10) o Mac, con Python 3.10 o superior |
| ADB | [Android platform-tools](https://developer.android.com/tools/releases/platform-tools). Si no está en el PATH, `instalar.bat` lo descarga solo en `tools\platform-tools` dentro del proyecto |
| Android | Probado en un Redmi (`2209116AG`, 1080x2400). **Depuración USB** activada; en Xiaomi también "Depuración USB (ajustes de seguridad)" |
| TikTok | Instalado y con sesión iniciada (mejor con una cuenta secundaria), en inglés o en español |

## 3. Instalación (una sola vez, en cualquier PC)

**Forma fácil (Windows):** copia la carpeta del proyecto a cualquier ubicación de la otra PC (sin `.venv`, `output`, `logs`, `dumps`) y haz doble clic en `instalar.bat`. Este:
1. busca Python 3.10+ (si no hay, te dice de dónde instalarlo),
2. crea `.venv` e instala las dependencias,
3. usa el `adb` del PATH o descarga Android platform-tools en `tools\platform-tools`,
4. crea `config.json` y prueba la conexión con el celular (`main.py check`).

No hay rutas fijas: todo se resuelve relativo a la carpeta donde está el proyecto.

**Forma manual:**

```powershell
cd <carpeta-donde-copiaste>\tiktok-filter
python -m venv .venv
.venv\Scripts\activate          # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy config.example.json config.json
```

Conecta el celular, acepta el aviso "¿Permitir depuración USB?" y comprueba:

```powershell
adb devices                     # debe aparecer el celular como "device"
python main.py check            # "Conectado: <serial> ... pantalla 1080x2400"
```

La primera vez, `uiautomator2` instala sola una app auxiliar en el celular.

**Paquete portable (Windows, offline):** el archivo `portable/tiktok-filter-portable.zip` ya trae Python 3.14 embeddable, librerías, `docs/` y ADB listos: basta descomprimirlo en cualquier carpeta y abrir `extraer.bat` o `extraer_http.bat` (no necesita internet para instalar). Para regenerarlo en Windows tras cambios de código:

```powershell
powershell -ExecutionPolicy Bypass -File empaquetar.ps1
```

Esto actualiza `dist\tiktok-filter-portable.zip` y copia la versión nueva en `portable\tiktok-filter-portable.zip`.

## 4. Uso

**Lo más fácil:** doble clic en `extraer.bat`. Te pregunta las ligas: escríbelas separadas solo por comas, sin espacios (por ejemplo `C5,C4,C3`). Si alguien escribe minúsculas, espacios u otros separadores (`c5; c4 d1`), se corrige solo a `C5,C4,D1`; lo que no sea una liga válida (A1-A3, B1-B5, C1-C5, D1-D5) se vuelve a pedir. Enter vacío usa el ranking que ya esté abierto en el cel. Cada liga se guarda en su propio txt y Excel en `output`, y al final se abre esa carpeta.


### 4.1 Dejar abierto el ranking (manual)
1. Abrir TikTok y entrar a cualquier **LIVE**.
2. Tocar la pastilla de arriba a la izquierda, debajo del nombre del anfitrión, que dice
   **"Daily No. X"** o **"League D5 No. X"** (id `tv_ranking_entrance_text`).
3. Se abre la hoja "Daily Ranking". Tocar la pestaña **"League XX"**.
   El script también la selecciona solo si la hoja está abierta.

### 4.2 Comandos

| Comando | Qué hace |
|---|---|
| `python main.py check` | Verifica la conexión con el celular |
| `python main.py liga` | Muestra la liga del ranking abierto (por ejemplo, `D5`) |
| `python main.py run` | Saca los 100 puestos de la liga abierta |
| `python main.py run 20` | Solo los primeros 20 (sirve para pruebas) |
| `python main.py run --liga D5` | Si la liga abierta no es la D5, va pasando de LIVE en LIVE hasta encontrar uno de la D5 y saca ese ranking |
| `python main.py run 100 --liga C3` | Combinación de las dos opciones |
| `python main.py http --liga C1,C2 [--sin-cel \| --cel]` | Modo HTTP: pide el ranking de ligas por internet y junta varios grupos (`--sin-cel` fuerza modo aislado sin tocar ADB; `--cel` habilita apoyo de semilla rápida aunque `http_usar_cel_semillas` sea `false`) |
| `python main.py rescatar [log]` | Recupera a Excel y `.txt` lo extraído en un log (por defecto el último) |
| `python main.py inspect nombre` | Guarda una captura y la jerarquía de la UI en `dumps/` (para depurar o calibrar) |

En Windows conviene poner `$env:PYTHONIOENCODING="utf-8"` antes, para que los emojis se vean en la consola.

**Pruebas unitarias:** `python3 -m unittest discover -s tests -v` ejecuta las pruebas simuladas sin necesidad de celular, `uiautomator2` ni `openpyxl`.

**Ventana de seguimiento:** cada vez que corre `main.py run` (aunque se lance sin el .bat, p. ej. desde el Programador de tareas) se abre sola una ventana *tiktok-filter - seguimiento* (`seguir.ps1`) que muestra el log en vivo y salta al log de cada corrida nueva. Si ya hay una abierta no se abre otra.

**Forma fácil (con consola visible):** doble clic en `extraer.bat`, o desde una terminal `extraer.bat --liga D5`.
Abre una ventana que muestra en vivo cada usuario extraído con su avance (`[37/100] ...`) y queda abierta al terminar.

**Seguimiento / log:** cada corrida escribe `logs/<fecha_hora>_run_....log` en tiempo real, con la hora en cada línea.
Para ver una corrida que se está ejecutando en segundo plano:
`Get-Content logs\<archivo>.log -Wait -Tail 20` (PowerShell). Si la última línea tiene la hora actual, sigue trabajando.

### 4.3 Resultado
En `output/`:
- `ranking_<LIGA>_<AAAA-MM-DD_HHMM>.xlsx` con las columnas **Liga, Puesto, Nombre visible, Username, Puntos**.
- `ranking_<LIGA>_<AAAA-MM-DD_HHMM>.txt` con un username por línea.

Si un puesto no se pudo leer, queda con el username vacío y se guarda una captura `dumps/sin_username_<puesto>.*`.
Cada vez que se guarda una liga válida, los `@username` extraídos también se sincronizan automáticamente en `output/http/conocidos.json` para acelerar futuras corridas del modo HTTP.

### 4.4 Modo HTTP (sin celular) — `extraer_http.bat`

Además del modo con celular existe un modo que pide el ranking de la liga **directamente a TikTok por internet**, sin tocar el celular, y junta varios **grupos** de cada liga. Doble clic en `extraer_http.bat` y escribir las ligas igual que en `extraer.bat` (por ejemplo `C1,C2,C3`), o desde consola `python main.py http --liga C1,C2,C3`. Necesita la sesión de TikTok (`sessionid`), que se pide una sola vez.

Puede arrancar **sin datos previos**: si no hay `conocidos.json` ni salidas antiguas, intenta el feed LIVE de TikTok (`webcast/feed`). Ese feed **no está verificado en vivo** en este cambio. El modo teléfono, mientras busca una liga, anota liga y anfitrión **sin toques extra**: el `@` solo se guarda si ya estaba en pantalla; si no, queda el nombre visible aparte y no se usa como semilla HTTP.

Los modos **aislados** siguen funcionando igual:
- **Solo celular:** `extraer.bat` (`main.py run ...`), independiente de HTTP y de `sesion.txt`.
- **Solo HTTP:** `extraer_http.bat` o `python main.py http --liga C1,C2,C3 --sin-cel` (o `"http_usar_cel_semillas": false` en `config.json`), sin tocar el celular ni ADB.
- **Apoyo híbrido automático:** si en `main.py http` falta alguna liga y hay un celular Android libre conectado por ADB (respeta el candado `logs/.run.lock` para no interferir con una extracción aislada en curso), busca solo 1 semilla `@username` en LIVE por liga faltante y retoma HTTP al instante para bajar el ranking completo. La cookie `sessionid` no se puede extraer de un Android sin root.

Guía completa (sesión, grupos, conocidos, feed, resultados, configuración y problemas): **[docs/MODO_HTTP.md](docs/MODO_HTTP.md)**.

## 5. Cómo funciona por dentro

```
main.py             CLI (check / liga / inspect / run / http / rescatar)
sam/config.py       carga config.example.json y lo combina con config.json
sam/device.py       conexión uiautomator2 (+ PATH portable de ADB) + dump_screen (png + xml)
sam/guard.py        protección contra llamadas, notificaciones y otras apps
sam/ligas.py        validación y normalización de nombres de liga (A1-D5)
sam/ranking.py      navegación y lectura del ranking con celular
sam/respaldo.py     respaldo incremental por usuario y recuperación desde logs
sam/semillas.py     observaciones del teléfono (observados.jsonl) y semillas para HTTP
sam/http_liga.py    modo HTTP sin celular (feed, consultas, ranking, grupos, conocidos)
sam/export.py       guarda Excel y txt (y sincroniza conocidos.json)
docs/MODO_HTTP.md   guía completa y referencia técnica del modo HTTP
```

Flujo de `ranking.scrape()`:

1. **Liga.** Si se pasó `--liga` y la abierta es otra, se llama a `find_league()`:
   - si TikTok abre el cajón superior `Discover / Hangout` tapando la cabecera del LIVE, `_collapse_live_drawer()` toca el botón `Up` (o desliza hacia arriba) para revelarlo sin salir del LIVE con `back`;
   - lee la pastilla `tv_ranking_entrance_text`. Si dice "League XX" y no es la buscada, anota liga y anfitrión (sin toques y filtrando notificaciones de otras apps) y pasa al siguiente LIVE;
   - si solo dice "Daily No. X", abre la hoja (sondea hasta que aparezca la lista, sin espera fija larga), toca "League" y lee la liga;
   - si no coincide, cierra la hoja, anota lo visible y pasa al siguiente LIVE. Prueba hasta `max_lives_search` LIVEs.
   - Para entrar a un LIVE o esperar animaciones se **sondea** la pantalla (activity / lista) en lugar de dormir 5 s fijos.
2. `select_league_tab()` (omite el toque si la pestaña ya está seleccionada y espera el cambio real de pestaña/lista) y `scroll_to_top()` para empezar en el puesto 1.
   - En el modo híbrido HTTP, `collect_seeds()` reutiliza `find_league()` para leer solo 1 `@username` real en LIVE por liga faltante (anfitrión primero, filas visibles como respaldo) sin recorrer los 100 puestos.
   - En `sam/device.py`, `connect()` antepone automáticamente `tools/platform-tools` al `PATH` (útil si se lanza `python\python.exe main.py run` directo desde el Programador de tareas) y aplica respaldo con `adb push` para `u2.apk` si `adbutils` falla en la primera conexión.
3. Lee las filas visibles del `RecyclerView` scrollable que contiene nodos `user_name`:
   el puesto es el número a la izquierda (x < 150), el nombre es `user_name` y los puntos son el texto a la derecha (x > 850).
4. Por cada fila nueva toca el centro de la fila y espera a reconocer la pantalla (`_wait_state`):
   - **`card`**: se abrió la tarjeta del usuario. El @username es el nodo `user_name` justo **encima** del texto
     "N followers · N following". Después hace `back` y vuelve a la lista.
   - **`live`**: el usuario estaba transmitiendo y TikTok entró a su LIVE. El script toca el nombre del anfitrión
     (arriba a la izquierda), lee la tarjeta, la cierra y **vuelve a abrir el ranking** desde la pastilla de ese LIVE
     (es la misma liga). Luego sigue desde donde iba, porque recuerda los puestos ya leídos.
     **No se usa `back` dentro de un LIVE**: en TikTok eso pasa a otro LIVE cualquiera.
5. Hace scroll dentro de la lista y repite hasta llegar a N puestos o hasta que no aparezcan filas nuevas.

### Selectores (calibrados el 2026-11-12, TikTok en inglés)
TikTok **ofusca** casi todos los resource-id (`tzo`, `ziy`, `ual`, etc.) y los cambia entre versiones.
Por eso el script solo usa ids estables y textos:
- `user_name`: nombre en las filas de la lista, @username en la tarjeta y nombre del anfitrión en un LIVE
- `tv_ranking_entrance_text`: la pastilla "Daily No. X" o "League D5 No. X"
- textos `followers` o `seguidores`, `League` o `Liga`
- la posición en pantalla (x/y), para distinguir el puesto, los puntos y la tarjeta

## 6. Configuración (`config.json`)

| Clave | Por defecto | Qué es |
|---|---|---|
| `device_serial` | `null` | Serial ADB si hay varios celulares conectados |
| `target_count` | `100` | Cuántos puestos sacar |
| `tap_delay_sec` | `0.25` | Pausa inicial tras tocar una fila (tope 0.25 s). Luego mira la pantalla y sigue en cuanto aparece la tarjeta |
| `back_delay_sec` | `0.15` | Pausa inicial tras cerrar la tarjeta (tope 0.15 s). Sigue en cuanto la tarjeta desaparece |
| `scroll_delay_sec` | `0.55` | Espera después de cada scroll |
| `max_lives_search` | `80` | LIVEs que prueba al buscar una liga |
| `max_wait_outside_sec` | `900` | Cuánto espera (s) a que TikTok vuelva al frente antes de rendirse y guardar lo extraído |
| `http_max_ranklist` | `25` | Modo HTTP: máximo de rankings pedidos (con sesión) por corrida |
| `http_max_lookups` | `200` | Modo HTTP: máximo de consultas públicas "¿está en LIVE?" por corrida |
| `http_max_grupos_por_liga` | `5` | Modo HTTP: cuántos grupos distintos juntar de cada liga |
| `http_max_feed` | `3` | Modo HTTP: páginas del feed LIVE (no verificado en vivo) al arrancar sin semillas o al agotar conocidos |
| `http_delay_lookup_sec` | `0.8` | Modo HTTP: pausa entre consultas públicas (varía ±50 %) |
| `http_delay_ranklist_sec` | `4.0` | Modo HTTP: pausa entre rankings (varía ±40 %) |
| `http_delay_feed_sec` | `3.0` | Modo HTTP: pausa entre páginas del feed (varía ±40 %) |
| `http_usar_cel_semillas` | `true` | Modo HTTP: si faltan ligas o tienen menos de `http_min_usuarios_por_liga` y hay celular libre por ADB, busca 1 semilla rápida en LIVE (`false` = solo HTTP aislado) |
| `http_cel_semillas_max_lives` | `35` | Modo HTTP híbrido: tope de LIVEs a revisar al buscar semilla rápida en el celular |
| `http_min_usuarios_por_liga` | `99` | Modo HTTP híbrido: umbral mínimo de usuarios únicos por liga antes de buscar otra semilla en el celular (HTTP siempre guarda todos los disponibles: 99+) |

### Protección contra llamadas y notificaciones (`sam/guard.py`)
Todos los toques, swipes y "atrás" pasan por `SafeDevice`. Si TikTok acaba de comprobarse, el "atrás" de la misma fila no repite la consulta, y el chequeo de notificaciones se reutiliza unos segundos. Antes de actuar:
1. Revisa si hay una **llamada** sonando o en curso (`dumpsys telephony.registry`). Si la hay, espera sin tocar nada (así nunca contesta ni cuelga).
2. Revisa que la app al frente sea **TikTok** (`com.zhiliaoapp.musically`). Si no, espera 3 s y la vuelve a abrir con `app_start` (sin reiniciarla).
3. Revisa que el punto a tocar no esté tapado por un elemento de **otra app** (notificación flotante, diálogo). Si lo está, espera a que desaparezca; si sigue después de 20 s, no toca.

Si hubo una interrupción, la fila en curso se reintenta una vez y el ranking se vuelve a abrir. Si no logra volver a TikTok en `max_wait_outside_sec`, se detiene y **guarda lo extraído hasta ese momento**.
Recomendado igual: activar **No molestar** en el celular mientras corre.

Una corrida de 100 tarda unos 8 minutos. Para que sea menos notorio, se recomienda correrlo **cada 3 o 4 horas**.

## 7. Problemas comunes

| Síntoma | Causa / solución |
|---|---|
| `adb devices` vacío | Cable de solo carga, o falta aceptar el aviso de depuración USB en el celular |
| "No encuentro la lista del ranking" | La hoja no está abierta. Abrirla (sección 4.1) o usar `--liga` estando dentro de un LIVE |
| Empieza en un puesto que no es el 1 | Se corrige solo con `scroll_to_top()`. Si falla, subir la lista a mano |
| Muchos `sin_username` | TikTok cambió la UI. Correr `inspect`, revisar el xml en `dumps/` y ajustar `sam/ranking.py` (sección 5) |
| Termina en un LIVE de otra liga | Pasa si se usó `back` dentro de un LIVE. Volver a la liga a mano o usar `--liga` |
| Salen líneas `[guard] ...` | Hubo una llamada, notificación u otra app al frente; el script esperó y volvió a TikTok |
| Usernames repetidos | Se detecta como lectura de la tarjeta anterior y se reintenta el puesto (hasta 3 veces) |
| Termina con 99 filas | El ranking de liga muestra hasta el puesto 99; es normal |
| Emojis como `..` en la consola | Es solo la consola. En el Excel salen bien. Usar `PYTHONIOENCODING=utf-8` |
| Aviso *"Updates to our Terms"* encima del LIVE | Diálogo legal de TikTok; acéptalo o ciérralo en el celular antes de correr la extracción |
| Cajón *"Discover / Hangout"* tapa el LIVE | `_collapse_live_drawer()` lo colapsa automáticamente tocando `Up` (o deslizando hacia arriba) sin salir del LIVE |
| `AdbError: FAIL` en la primera conexión de `uiautomator2` | `sam/device.py` reintenta automáticamente subiendo `u2.apk` con `adb push` directo; si sigue fallando, ejecuta `main.py check` para ver el detalle completo |

## 8. Pendiente / ideas
- [x] Corrida completa de 100 con usuarios en LIVE y búsqueda `--liga D5` (2026-11-12: 100 filas, 0 sin username, ~12 min)
- [ ] Probar la protección `guard.py` con una llamada / notificación real
- [ ] Programar la ejecución cada 3-4 horas (Programador de tareas de Windows)
- [ ] Guardar un historial (cada corrida en una hoja nueva o en una base de datos) y quitar duplicados entre corridas
- [x] Lista de creadores de referencia por liga (`output/http/conocidos.json`, modo HTTP)
- [x] Apoyo híbrido de semillas rápidas desde celular conectado preservando ambos modos aislados (`collect_seeds` + candado `logs/.run.lock`)
- [ ] Verificar `webcast/feed` en vivo con una sesión real (`sesion.txt`)
