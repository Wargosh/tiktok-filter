# Modo HTTP: sacar ligas por internet, sin celular

## Parte 1 — Para quien lo usa

### 1. Qué es

El **modo HTTP** pide el ranking de una liga **directamente a TikTok por internet**, sin tocar el celular.
Es mucho más rápido: un ranking de 99 usuarios tarda unos 2 segundos, cuando con el celular son 10-15 minutos.
Además puede encontrar **varios grupos** de la misma liga en una sola corrida (ver §4).

| | Modo celular (`extraer.bat`) | Modo HTTP (`extraer_http.bat`) |
|---|---|---|
| Necesita | Celular Android conectado por USB | Internet y la sesión de TikTok de tu cuenta |
| Velocidad | 10-15 minutos por liga | ~2 minutos para varias ligas (prueba del 8-dic-2026: C1, C2, C3 en 112 s) |
| Grupos de la liga | El grupo que se ve en el LIVE abierto | Varios grupos por liga (hasta un tope configurable) |
| Estado | Sigue funcionando igual que siempre | Nuevo |

Los dos modos se mantienen **aislados**. Además, si el modo HTTP no encuentra alguna liga y hay un celular Android libre conectado por ADB, puede pedirle automáticamente 1 semilla rápida en LIVE y continuar por internet (ver §5). Si la sesión de TikTok no sirve, el modo celular sigue siendo la alternativa.

### 2. Cómo se usa

1. Doble clic en **`extraer_http.bat`**.
2. Escribe la liga o las ligas. **Sepáralas solo por comas, sin espacios.**
   - Una liga: `C1`
   - Varias: `C1,C2,C3`
   - Si escribes minúsculas, espacios u otros separadores, no pasa nada: se corrige solo (`c2; c1 d1` → `C2,C1,D1`).
     Ligas válidas: **A1-A3, B1-B5, C1-C5, D1-D5**. Lo que no sea una liga válida se vuelve a pedir.
3. Si es la primera vez (o la sesión caducó), te pide tu **sesión de TikTok** (ver §3).
4. Espera. La ventana va mostrando qué LIVE encontró y qué liga y grupo sacó.
5. Al final aparece el **Resumen** con los grupos y usuarios de cada liga, y se abre la carpeta `output`.

Desde una consola también se puede lanzar con:

```powershell
python main.py http --liga C1,C2,C3
python main.py http --liga C1,C2,C3 --sin-cel   # fuerza solo HTTP (aislado, sin ADB)
python main.py http --liga C1,C2,C3 --cel       # habilita apoyo del cel aunque este en false en config.json
```

Si lanzas ese comando sin `--liga` y sin ligas, solo te dice cómo usarlo (en `extraer_http.bat` sí se pregunta la liga).

### 3. La sesión de TikTok (`sessionid`)

El ranking de ligas solo se entrega a quien tiene la sesión iniciada. Por eso el modo HTTP necesita la
cookie **`sessionid`** de tu cuenta de TikTok.

**Cómo conseguirla:**
1. En Chrome abre https://www.tiktok.com con tu cuenta iniciada.
2. Presiona **F12** y ve a la pestaña **Application** (Aplicación).
3. A la izquierda: **Cookies** → `https://www.tiktok.com`.
4. Busca la fila **`sessionid`** y copia lo que dice en **Value** (Valor).
5. Pégalo en la ventana cuando te lo pida. **Al pegar no se ve nada**: es normal, así nadie lo ve en pantalla.
   El programa acepta solo el valor o pegado como `sessionid=xxxx;`.

**Dónde se guarda:** en **`sesion.txt`**, en la carpeta del proyecto de esa PC.
- `sesion.txt` está en `.gitignore`: no se sube a GitHub ni se incluye en el paquete portable.
- También se puede usar la variable de entorno `TIKTOK_SESSIONID`, que tiene prioridad sobre `sesion.txt`.
- El programa nunca imprime la sesión.
- **No se puede leer la sesión desde el celular Android sin root:** Android aísla los datos privados de TikTok (`/data/data/com.zhiliaoapp.musically`) y ADB no tiene permiso para leer esa cookie. Por eso se pega una sola vez desde Chrome.

**Si caduca:** TikTok responde que el usuario no ha iniciado sesión. El programa avisa
*"La sesión de TikTok caducó o no es válida. Hay que pegarla de nuevo."*, borra `sesion.txt`
y te pide la sesión otra vez (hasta 3 intentos). Si se lanzó sin consola interactiva, se detiene.

**Cuidado con tu cuenta:**
- **No compartas `sesion.txt`** ni el valor de `sessionid` con nadie: es el acceso a tu cuenta.
- Si cierras sesión en TikTok, cambias la contraseña o TikTok invalida la sesión, deja de servir y hay que copiarla otra vez.
- Mantén el volumen bajo: los topes y pausas por defecto (§7) existen para no hacer muchas peticiones seguidas. No los subas sin necesidad.

### 4. Los grupos de una liga

Cada liga (por ejemplo C2) está **partida en grupos de unos 100 creadores**.
**Cada LIVE muestra solo el grupo de su anfitrión.** Por eso dos personas que ven "Liga C2" desde LIVE distintos
pueden ver listas totalmente diferentes.

Además, cada ranking devuelve **solo los 99 primeros** de ese grupo.

**Ejemplo real del 8-dic-2026 (liga C2):**
- El celular sacó C2 a las 21:32 (hora de Ecuador), encabezado por **@alfams2** (93 filas).
- El HTTP sacó C2 a las 21:22, encabezado por **@quiubopos** (99 filas).
- Entre esos dos archivos: **0 usuarios en común**. Eran **dos grupos distintos** de la misma liga C2.
- Ese mismo día, en **C3**, el celular (21:19, 51 filas) y el HTTP (21:18) coincidieron por completo
  (51 de 51, mismo primero @abby_prinss): ahí los dos modos dieron con el mismo grupo.
- En la corrida HTTP de las 22:12 salieron los 2 grupos de C2: el de @quiubopos (0 en común con el celular)
  y el de @alfams2.

Conclusión: para tener **más usuarios de cada liga** hay que juntar varios grupos. Eso es lo que hace el modo HTTP.

### 5. Creadores conocidos (semillas) y cómo busca

El modo HTTP no navega la UI como el celular. Usa **semillas** y, si hace falta, el **feed LIVE**:

1. **`output/http/conocidos.json`**: usuarios por liga vistos en rankings HTTP, extraídos por el modo teléfono (`sam/export.py`), obtenidos en búsqueda rápida híbrida (`collect_seeds`), o cuyo `@` ya estaba visible en pantalla.
2. **`output/http/observados.jsonl`**: historial del modo teléfono mientras busca otra liga (liga + momento). Si en la cabecera del LIVE ya se veía el `@`, también va el username. Si solo se veía el nombre visible, se guarda ese nombre en el campo `visible` y **no** se usa como `@` ni como semilla HTTP.
3. Archivos viejos `output/ranking_*.txt` y `output/respaldo/parcial_*.tsv` (`conocidos.json` manda si hay diferencia).

El teléfono **no toca** al anfitrión ni espera la tarjeta solo para guardar la semilla: lee el árbol que la búsqueda ya tiene. Si el `@` no está en pantalla, no se inventa.

En cada corrida (en este orden, con pausas entre peticiones):
1. Si hay salas encadenadas cuyo anfitrión ya es conocido de una liga **pedida**, pide su ranking sin consulta pública.
2. Prueba primero (sin barajar) las semillas recién vistas en LIVE (`priority_users`, cuando vienen del apoyo híbrido con el celular), y luego elige creadores conocidos de las ligas que faltan para mirar cuáles están en LIVE (consulta pública).
3. Solo cuando ya no quedan conocidos de las ligas pedidas por probar, clasifica de una en una las salas encadenadas: primero las de **liga desconocida** (p. ej. recién venidas del feed) y luego las de otra liga conocida. Así el tope `http_max_ranklist` no se gasta antes en ligas que no pediste.
4. Si no hay semillas, o se agotaron, pide páginas del **feed LIVE** (`webcast/feed`, con sesión). **Este endpoint no se pudo verificar en vivo** (no había sesión real). Si falla o devuelve 0 salas en la página 1, se marca como no disponible en esa corrida para no repetir peticiones inútiles y sigue con semillas y conocidos.
5. Cada ranking dice la liga (`owner_rank`) y trae ~99 usuarios; todos pasan a `conocidos.json`. **Auto-actualización:** si un usuario conocido aparece ahora en otra liga se mueve automáticamente a la nueva liga; si en un ranking válido ya no tiene liga o TikTok informa que la cuenta dejó de existir (`statusCode` `10202`/`10221`), se remueve y se anota en `descartados` para que archivos viejos de `output/` no lo resuciten (y vuelve a entrar si reaparece en una liga válida).
6. Un grupo nuevo de una liga pedida se guarda si comparte menos de la mitad de usuarios con los ya tenidos. Tanto en HTTP puro como en modo híbrido se guardan **todos los usuarios disponibles** devueltos por TikTok (99 por grupo y múltiples grupos sin recorte: 99, 198, 297...).
7. Termina al juntar `http_max_grupos_por_liga` grupos por liga pedida, al llegar a un tope, o al no quedar fuentes.

En una máquina limpia el arranque depende del feed. Correr antes el modo teléfono ayuda solo si en algún LIVE el `@` del anfitrión ya era visible, o si luego se extrajo el ranking (esos `@` sí quedan en `output/`).

#### Apoyo híbrido opcional con celular conectado (sin romper los modos aislados)
Los dos modos siguen funcionando **aislados**:
- **Solo celular** (`extraer.bat` / `main.py run ...`): no usa sesión HTTP ni cambia su flujo.
- **Solo HTTP** (`extraer_http.bat` / `main.py http --liga C5 --sin-cel`, o `"http_usar_cel_semillas": false` en `config.json`): nunca toca el celular ni necesita ADB/`uiautomator2`.
- **Híbrido automático** (`main.py http --liga C5`, por defecto si `"http_usar_cel_semillas": true`): si después de la pasada HTTP alguna liga pedida quedó sin resultados **o con menos de `http_min_usuarios_por_liga` usuarios únicos (por defecto `99`)** **y** hay un celular Android libre conectado por ADB (se respeta el candado `logs/.run.lock`: si el celular está ocupado en una extracción aislada, HTTP no lo toca), el programa usa el teléfono solo para buscar **1 semilla `@username` real en LIVE** por cada liga pendiente (~15–30 s), libera el candado y relanza HTTP pasando los grupos ya obtenidos (`existing_groups`) y dando prioridad a esa semilla para traer **todos los usuarios disponibles** (99 o más, juntando grupos hasta `http_max_grupos_por_liga`).
  - `--sin-cel`: desactiva el apoyo del celular en esa corrida.
  - `--cel`: mantiene el apoyo activo aunque `http_usar_cel_semillas` esté en `false` en `config.json`.

**Validación en vivo (20-dic-2026):** en un Redmi Note 12 Pro (`2209116AG`, sin `sesion.txt`), `collect_seeds()` colapsó el cajón superior *Discover/Hangout*, registró pasivamente `B3` y `C1` en `observados.jsonl` (solo nombre visible), encontró `C5` en el LIVE 15, guardó `@tuchanz58005` en `conocidos.json` y el lookup público HTTP (`api-live/user/room/`) confirmó que estaba en LIVE con `room_id` y `anchor_id` válidos.

### 6. Resultados

En **`output/`**:
- **`ranking_<LIGA>_<AAAA-MM-DD_HHMM>_http.xlsx`** con las columnas:
  **Liga, Puesto, Nombre visible, Username, Puntos, Grupo**.
  - **Grupo** tiene el número de grupo y su primer usuario, por ejemplo `1 (@quiubopos)`, `2 (@alfams2)`.
  - El **Puesto** es el puesto dentro de su grupo (empieza en 1 en cada grupo).
  - **Puntos** es el texto que muestra TikTok (por ejemplo `115.1K`).
- **`ranking_<LIGA>_<AAAA-MM-DD_HHMM>_http.txt`** con un username por línea, sin `@`, sin repetir, grupo por grupo.

Y en **`output/http/conocidos.json`** la lista de conocidos actualizada.

**Log:** cada corrida guarda todo lo que muestra en consola en **`logs/<fecha_hora>_http_liga_<ligas>.log`**.
La sesión no se escribe en el log.

Ejemplo de resumen final:
```
===== Resumen =====
C1: 1 grupo(s), 99 usuarios
C2: 2 grupo(s), 198 usuarios
C3: 2 grupo(s), 198 usuarios
Tambien vi (guardado en output/http/conocidos.json para la proxima): A3 (1 grupo), B2 (1 grupo), B3 (1 grupo)
```
(Prueba real del 8-dic-2026 a las 22:10. Usó 12 rankings y 44 consultas públicas.)

### 7. Configuración (`config.json`)

Si una clave no está en `config.json`, se usa este valor por defecto:

| Clave | Por defecto | Qué hace |
|---|---|---|
| `http_max_ranklist` | `25` | Máximo de rankings de liga pedidos (con sesión) por corrida |
| `http_max_lookups` | `200` | Máximo de consultas públicas "¿está en LIVE?" por corrida |
| `http_max_grupos_por_liga` | `5` | Cuántos grupos distintos juntar de cada liga pedida |
| `http_max_feed` | `3` | Páginas del feed LIVE al arrancar sin semillas o al agotar conocidos (feed no verificado en vivo) |
| `http_delay_lookup_sec` | `0.8` | Pausa entre consultas públicas, con variación de ±50 % |
| `http_delay_ranklist_sec` | `4.0` | Pausa entre rankings, con variación de ±40 % |
| `http_delay_feed_sec` | `3.0` | Pausa entre páginas del feed, con variación de ±40 % |
| `http_usar_cel_semillas` | `true` | Si faltan ligas o tienen menos de `http_min_usuarios_por_liga` tras HTTP y hay celular libre por ADB, busca 1 semilla rápida en LIVE (false = HTTP siempre aislado) |
| `http_cel_semillas_max_lives` | `35` | Tope de LIVEs a revisar al buscar semilla rápida en el celular |
| `http_min_usuarios_por_liga` | `99` | Mínimo de usuarios únicos por liga en HTTP antes de pedir otra semilla rápida al celular (HTTP e híbrido guardan siempre todos los disponibles: 99, 198, 297...) |

Bajar los topes o subir las pausas hace el uso más discreto. Subirlos permite buscar más grupos, pero hace más peticiones.

### 8. Problemas comunes

| Qué pasa | Qué hacer |
|---|---|
| **"No encontre: C4"** en el resumen | No había LIVE de esa liga en el feed ni en semillas, o se alcanzó un tope. Prueba más tarde, deja que el modo teléfono recoja semillas, o usa `extraer.bat`. |
| Muchos *"... es un grupo que ya tenia"* | Se encontraron LIVE de grupos que ya tenías. Es normal: pasa también cuando el anfitrión está en ese grupo pero fuera de los 99 primeros. Sube `http_max_ranklist` un poco si quieres seguir buscando. |
| **"Llegue al tope de rankings / consultas de esta corrida"** | Se acabó el tope. Lo ya encontrado se guarda igual. Se puede subir `http_max_ranklist` / `http_max_lookups` en `config.json`. |
| **"La sesión de TikTok caducó..."** (código `20003`) | Vuelve a copiar el `sessionid` como en §3. |
| `TikTok respondio 10011 Request params error` | TikTok rechazó los parámetros de la petición. Probablemente TikTok cambió algo (ver §10). Avisa y usa el modo celular mientras tanto. |
| `[aviso] El celular esta ocupado en otra extraccion; continuo solo en modo HTTP.` | Ya hay una corrida aislada usando el candado `logs/.run.lock`; el modo HTTP no toca el teléfono para no interferir. |
| `[X] No hay Python` | Ejecuta primero `instalar.bat`. |
| Sin internet | El modo HTTP no puede funcionar sin internet. |

---

## Parte 2 — Técnico

### 9. Archivos

| Archivo | Qué hace |
|---|---|
| `sam/http_liga.py` | Modo HTTP: sesión, feed LIVE, consultas, ranking, conocidos, grupos, `merge_groups` y guardado |
| `sam/semillas.py` | Observaciones del teléfono (`observados.jsonl`) y actualización de `conocidos.json` |
| `sam/ranking.py` | Modo celular y recolector rápido `collect_seeds()` para el apoyo híbrido |
| `sam/device.py` | `has_connected_device()` (ADB sin importar `uiautomator2`), `PATH` portable y respaldo `adb push` de `u2.apk` |
| `sam/export.py` | Exportación `.xlsx`/`.txt` del modo celular y sincronización automática hacia `conocidos.json` |
| `main.py` (`_http`, `_phone_lock`) | Comando `python main.py http --liga ... [--sin-cel \| --cel]`, candado no bloqueante compartido con `run` |
| `extraer_http.bat` | Lanzador de doble clic: detecta Python, pregunta ligas, abre `output` al final |
| `config.example.json` | Claves `http_*` con sus valores por defecto |

El modo celular (`extraer.bat`, `main.py run`) sigue disponible; al buscar liga guarda semillas para el HTTP.

### 10. Endpoints usados

1. **¿Está en LIVE?** (público, sin sesión)
   `GET https://www.tiktok.com/api-live/user/room/?aid=1988&app_name=tiktok_web&device_platform=web_pc&sourceType=54&uniqueId=<usuario>`
   - `data.user.status == 2` significa en LIVE. De ahí salen `data.user.roomId` y `data.user.id` (id del anfitrión).

2. **Feed LIVE** (necesita sesión; arranque sin semillas) — **no verificado en vivo**
   `GET https://webcast.tiktok.com/webcast/feed/?...` con `channel_id=86` y los parámetros web completos.
   - En el entorno de este cambio no había sesión real, así que no se comprobó que TikTok responda ni el formato exacto.
   - El código intenta leer `id_str` (room), `owner.id_str` (anchor) y `owner.display_id` / `unique_id`.
   - Paginación suave con `max_time` del `extra` de la respuesta. Tope: `http_max_feed` páginas.
   - Si el feed falla, la corrida sigue con semillas y conocidos; no se imprime la sesión.

3. **Ranking de liga** (necesita la sesión: cookie `sessionid=<valor>`)
   `GET https://webcast.tiktok.com/webcast/ranklist/list/v2/?...` con `room_id`, `anchor_id`, **`rank_type=16`**
   y un conjunto de parámetros web "completos" (`version_code=180800`, `live_id=12`, `identity=audience`, `region=EC`,
   zona horaria, pantalla, etc., ver `FULL` en `sam/http_liga.py`).
   - Sin esos parámetros responde `status_code 10011 "Request params error"`.
   - Sin sesión responde `status_code 20003 "User doesn't login"`.
   - `rank_type=13` respondió `10002 "Rank League PushIM Error"`: no sirve para la liga.
   - **No hizo falta firmar** la petición (X-Bogus, X-Gnarly, msToken) en las pruebas del 8-dic-2026.
   - `_get()` reutiliza un único contexto SSL cargado con `certifi` (cuando está disponible), y `save_known()` escribe `conocidos.json` de forma atómica (`*.json.tmp` + `os.replace`).

4. **Lectura de la respuesta**
   - Ranking: `data.rank_view.ranks[]`, cada fila con:
     - `rank` → Puesto
     - `rank_user.display_id` → Username
     - `rank_user.nickname` → Nombre visible
     - `score_description` (o `score`) → Puntos
     - `room_id_str` distinto de `0` si ese usuario está en LIVE → se **encadena** (ranking directo, sin lookup).
   - Liga del grupo: se busca en `data.rank_view.owner_rank` un texto como `A1`/`C5` en **`tip_text`** y,
     si no aparece, en `string_value`. Si no se encuentra una liga válida (A1-D5), ese ranking se descarta.

5. **Grupos**
   - Dos rankings son del mismo grupo si comparten al menos el 50 % de los usuarios del más chico (`_same_group`).
   - No se puede pedir una liga o un grupo concreto por parámetro: se pide el ranking del LIVE y sale el grupo del anfitrión.
     En la prueba, pasar `class_type` no cambió el resultado.

**Puede dejar de funcionar** si TikTok cambia la web, los parámetros o exige firma. En ese caso el modo celular
(`extraer.bat`) sigue disponible.
