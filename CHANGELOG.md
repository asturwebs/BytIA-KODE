# Changelog

## [Unreleased]

### Added — `search_notes`: buscar en las notas propias con QMD (2026-12-31)

- Herramienta de solo lectura que busca y lee en un servidor local de [QMD](https://github.com/tobi/qmd). **Apagada de serie**: solo existe si el operador pone `notes.qmd_url` en `~/.bytia-kode/config.yaml`, que el agente no puede escribir. Llega a notas de fuera del workspace, y por eso se pide a propósito.
- Solo admite `http://` a la propia máquina, no sigue redirecciones, ignora los proxies del entorno y limita el tamaño de la respuesta.
- Tests: `tests/test_search_notes.py`.

### Added — cadenas de failover configurables (2026-12-21)

- **`PROVIDER_CHAIN` y `TELEGRAM_PROVIDER_CHAIN`** fijan el orden de failover, y el bot puede llevar uno distinto. Sin ellas, el orden no cambia. Los motores configurados fuera de la cadena siguen disponibles a mano (F3-F8, F11). Un slot desconocido o sin configurar se ignora con aviso.
- **Slot `strata`** (`STRATA_BASE_URL`, `STRATA_MODEL`, `STRATA_MAX_CONTEXT`, `STRATA_EXTRA_BODY`), con pin en F11. Solo existe si se configura.
- **Espera en frío**: el primer token de un motor local tiene 150 s (`LOCAL_COLD_TIMEOUT`); el resto, y la nube, siguen en 60 s.
- **Aviso al arrancar si el modelo configurado no está en el motor**: en el log y en la TUI.
- La ventana de contexto sigue al slot que atiende el turno cuando está configurada.

### Fixed — failover

- **Con dos motores caídos, el turno rebotaba entre ellos y no llegaba al resto de la cadena** hasta que saltaban sus circuitos. Ahora cada motor se prueba una vez por turno y el salto siempre avanza.
- `/model` en Telegram mostraba siempre el router; ahora, el motor en uso y la cadena.
- Pulsar la tecla de un motor sin configurar avisa en vez de fijarlo.
- Tests: `tests/test_provider_chain.py`.

### Security — dependencias (2026-12-28)

- **Tres vulnerabilidades corregidas en `uv.lock`**: docutils 0.22.4 → 0.23.2 (GHSA-c3cf-rq9c-2hg9 y GHSA-v94f-35v7-v735) y transformers 5.17.0 → 5.25.0 (GHSA-p9cj-vqc4-6qf6), que arrastra huggingface-hub 2.8.0; las usan herramientas de desarrollo y el extra `[memory]`. También pyyaml 6.0.5. Sustituye a los PR #19, #21 y #22, que por separado no pasaban la auditoría.

### Security — dependencias (2026-12-10)

- **`uv.lock` sin vulnerabilidades conocidas** (antes, 31 alertas de Dependabot y 32 avisos de `uv audit`). `msgpack` 1.2.2 → 1.2.4 (GHSA-j586-36cw-2gc2, alta: fuga de memoria en la extensión C cuando falla `strict_map_key`). Solo llega con `textual-dev`, así que afecta al entorno de desarrollo, no al paquete instalado desde PyPI. `filelock` 4.2.4 → 4.4.2 (30 avisos, 5 medios y 25 bajos). Llega por `huggingface-hub` y `torch`, solo con el extra `[memory]`. El resto del lock no cambia.
- **La CI audita el lock en cada push** (job `audit`: `uv audit --locked` contra OSV, extras y grupos incluidos). Un aviso con arreglo disponible, o un lock desfasado respecto a `pyproject.toml`, pone la CI en rojo. Antes las alertas solo avisaban, y el PR de seguridad de msgpack (#13) llevaba abierto desde el 2026-11-02. Excepción documentada: PYSEC-2026-2447 (`diskcache`, sin versión corregida), que solo entra con `llama-cpp-python` del extra `[local]`; KODE no importa `llama_cpp`. `--ignore-until-fixed` la retira sola en cuanto haya arreglo. uv va fijado a 0.13.13 en ese job porque `uv audit` es experimental.
- **Dependabot vigila `uv.lock`**: el ecosistema pasa de `pip`, que solo tocaba los rangos de `pyproject.toml`, a `uv`. Las versiones menores y los parches llegan en un PR semanal agrupado. El primer PR agrupado (#14) llevaba escondida una **bajada** de python-telegram-bot de 22.8 a 22.1: la 22.8 exige `httpx<0.29`, y para subir httpx el resolvedor retrocedía ptb. Por eso se ignora `httpx>=0.29` hasta que una ptb publicada lo admita. También se ignoran las mayores de `mcp`, por el tope deliberado del extra (decisión del 2026-10-26, PR #11). Además se quita la etiqueta `security`, que no existe en el repo; Dependabot lo avisaba en cada PR.
- **Lock al día (2026-12-11)**. Grupo menor/parche (#18): pydantic 2.14.4, pyyaml 6.0.4, edge-tts 7.4.2; en desarrollo, pytest 9.2.0 y pytest-asyncio 1.5.0; en extras, faiss-cpu 1.16.1 y llama-cpp-python 0.3.38. Mayores: **twine 7.0.0** (#17, dev), porque el 6.2.0 del lock no podía validar nuestra propia rueda (`twine check`: «'2.5' is not a valid metadata version»), y **sentence-transformers 6.3.0** (#15, extra `[memory]`), con la condición de AST-37 cumplida (smoke del extra, abajo). Cada lock se probó en local con sus versiones exactas antes de fusionar: la CI instala con pip y no lee `uv.lock`, así que su verde no cubre el lock.
- **Smoke del extra `[memory]` en la CI** (`extras-smoke.yml` + `scripts/smoke_extra_memory.py`). KODE aún no importa sentence-transformers ni faiss, así que la suite no los cargaba y un salto de major pasaba sin que nada los tocara. El smoke instala el extra desde `uv.lock`, genera al vuelo un BERT diminuto (sin red), codifica con sentence-transformers y busca con faiss. Solo corre cuando cambian `uv.lock`, `pyproject.toml` o el propio smoke, porque torch con CUDA pesa varios GB.

### Security — higiene de procesos (2026-12-16, cerrada el 2026-12-21)

- **La tool `bash` rechaza terminar procesos por patrón o nombre**: `pkill` y `killall` siempre, y `kill` con opciones, sin argumentos o con los PIDs 0 y 1 (el 0 señala a todo el grupo de procesos, KODE incluido). `kill` solo admite PIDs numéricos exactos. Los tres están fuera de la allowlist por defecto; esta comprobación actúa si alguien los añade con `EXTRA_BINARIES`. Tests: `TestProcessHygiene`.

### Security — guardarraíl JEVAL

- **`JEVAL_ON_ERROR=block`: `enforce` puede fallar cerrado** para las ejecuciones desatendidas. Hasta ahora, si Jev no respondía (caída, timeout o respuesta inválida), la llamada a la tool se ejecutaba: valía con el operador delante, pero no cuando no hay nadie para notar la caída. Con `block`, sin veredicto la tool no se ejecuta y el modelo recibe `[blocked] JEVAL: fail-closed …`. También se cierran los fallos de configuración que dejaban pasar: sin `TYPESAFE_API_KEY`, `enforce` sigue activo y bloquea todo (sin enviar la petición), y un `JEVAL_MODE` inválido cuenta como `enforce`. Un valor inválido de `JEVAL_ON_ERROR` cuenta como `block`. El valor por defecto sigue siendo `allow`: sin la variable, nada cambia. `shadow` sigue sin bloquear nunca. El log JSONL registra `on_error` y `blocked` también en los errores.
- **Una respuesta de Jev sin veredicto ya no cuenta como «segura».** Si faltaba `is_risky.noul`, se tomaba `0.0`, y con `noul = NaN` ninguna comparación con el umbral bloqueaba. Ahora las dos cosas son respuesta inválida: con `block` se bloquea la llamada; con `allow` se ejecuta como antes, pero el log lo registra como error en vez de como veredicto.
- Tests: `TestFailClosed` (15) y la integración con el agente (Jev caído en `enforce` + `block` → la tool no se ejecuta). Con el `guardrail.py` anterior fallan 11 de los 16; los otros 5 comprueban que lo de siempre no cambia.

### Fixed — identidad del motor

- **El system prompt declara el motor real de la sesión** (hallazgo en `tui_fa3215e8`, 2026-12-09). `_apply_template_vars` leía `providers._primary` y solo sustituía placeholders dentro de `runtime_profile` —que el runtime no tiene—, así que una sesión pinneada en Unsloth no sabía qué modelo la ejecutaba y lo deducía de `.env` y del log del router (conclusión errónea: `gpt-oss-20b`). Ahora usa el provider activo (`pinned`), sustituye los `{{…}}` de todo el payload y `runtime.default.yaml` v1.0.1 publica `engine_id`, `environment`, `engine_family` y `endpoint` reales.
- **Cambiar de provider en caliente invalida el SP cacheado**: el `engine_id` del runtime sigue al pin (F3/F4-F8) aunque `msg_count` no cambie.
- **El Workspace Context auto-inyectado declara `Active engine`** y resume la política real de `bash` (subprocess.exec sin shell, `curl` fuera de allowlist, `web_fetch` bloquea localhost) para no gastar llamadas descubriéndola.
- **Conducta**: al recibir un dato del Socio, repetirlo literal antes de parafrasearlo (incidente: «Qwen v4» transcrito como «Qwen 3.5»).
- Tests: `TestActiveEngineInSystemPrompt` (identidad, failover y caché) y `TestSessionStorePersistence`.

### Fixed — TUI (historial y razonamiento)

- **`/load` repinta el historial**: texto, `ThinkingBlock` (colapsado) y `ToolBlock` de la sesión cargada; el placeholder `[procesando herramientas...]` no se pinta. Antes el contexto se restauraba pero la pantalla seguía mostrando la conversación anterior.
- **Ctrl+D alterna todos los bloques de razonamiento**, no solo el último: si alguno está expandido colapsa todos; si ninguno lo está, expande hasta el presupuesto de 500k (`REASONING_MAX_EXPANDED_TOTAL`); el resto se abre con clic.
- **El preview expandido sube de 10k a 100k chars** (`REASONING_PREVIEW_CHARS`). El razonamiento se guardaba entero en `reasoning_content`, pero la vista lo cortaba a 10k.
- Tests: `tests/test_tui_history.py`.

### Fixed — ronda adversarial D (2026-12-09)

- **El SP declara el provider que atiende el turno también sin pin**: `_used_provider` se fija con el resultado de `get_healthy` y en cada failover; `_active_provider` = pin → usado → primario. Antes, en modo auto, el SP decía «llama.cpp router» aunque respondiera Unsloth (el mismo incidente, por el camino de arranque).
- **La caché del SP invalida por provider + modelo + URL**, no solo por nombre: `/use` y el poll del router ya no dejan un `engine_id` viejo conviviendo con un `Active engine` nuevo.
- **Turnos sin texto**: no se guarda el razonamiento ni un centinela como `content`; al recargar no se pintan como respuesta. Los `[Error: …]` se pintan como error y los tool `[blocked]`/`[cancelled]` con ❌.
- **Ctrl+D con `priority=True`**: llega aunque el foco esté en el prompt. Tope de expansión total 500k (`REASONING_MAX_EXPANDED_TOTAL`).
- **`/load` bloqueado durante un turno**; los roles desconocidos ya no se descartan en silencio.
- **El flag de error de tool se persiste** (`messages.is_error`, migración `ALTER TABLE`): la recarga ya no adivina por prefijos; una salida con `Error:` pero `is_error=False` no se pinta como fallo.
- **Cancelación sin respuesta falsa**: el turno cancelado guarda `content=""` y el razonamiento en `reasoning_content`; `(respuesta cancelada)` de sesiones antiguas no se pinta como respuesta.
- **Ctrl+D reversible con presupuesto**: si alguno está expandido, colapsa todos; si ninguno, expande hasta 500k.
- Tests: round-trip real del `SessionStore` (reasoning + name + is_error), failover sin pin (SP posterior), caché por `msg_count`/modelo/URL, tecla real, presupuesto con segunda pulsación, errores de tool y cancelación.

## [0.9.2] - 2026-12-09

### Security — bash

- **Un enlace del repo ya no puede colarse como binario permitido** (T1-8, hallazgo del 2026-12-09). La comprobación miraba solo dónde vivía el **destino** final, así que un enlace commitado `./ls → /usr/bin/python3` pasaba la allowlist como `ls` y ejecutaba Python. Ahora, si `argv[0]` lleva barra, el directorio del fichero, con los enlaces ya resueltos, tiene que ser `/usr/bin` o `/usr/local/bin` (`_resolve_system_binary`): un enlace del repo a uno de ellos solo alcanza el binario del sistema.
- **El agente ya no puede plantar su propio binario en un directorio del sistema escribible.** Donde el usuario es dueño de `/usr/local/bin` (Homebrew en macOS Intel, imágenes Docker con `chown`), `cp /usr/bin/python3 /usr/local/bin/ls` y después `ls -c …` ejecutaba Python. Ahora root tiene que controlar de punta a punta el directorio de la entrada y el destino final: dueño root y sin escritura de grupo ni de otros en ellos ni en ningún directorio por encima (`_is_root_controlled`). En Debian 13, Ubuntu 26.04, Fedora 43 y Arch, `/usr/local/bin` es `root:root 755` y nada cambia. Si `/usr/bin` o `/usr/local/bin` (o un directorio por encima) admite escritura de grupo u otros —también por una ACL POSIX, que se ve en los bits de grupo—, `bash` no ejecuta nada de ese directorio: falla cerrada a propósito y el mensaje dice por qué.
- **Compatibilidad**: un nombre sin barra se busca solo en las entradas del `PATH` que son `/usr/bin` o `/usr/local/bin` controlados por root, respetando su orden. Un shim o un enlace en `~/.local/bin` o en el repo ya no tapa al binario del sistema (se ignora en vez de ejecutarse o de provocar un rechazo). Un binario que solo exista fuera de esos dos directorios sigue sin ejecutarse, como antes.

### Fixed — bash

- **La tool `bash` vuelve a funcionar en Ubuntu 26.04.** Allí `/usr/bin/ls` es un enlace a `/usr/lib/cargo/bin/coreutils/ls` (coreutils en Rust) y la política rechazaba todo destino fuera de `/usr/bin` y `/usr/local/bin`: `bash` no podía ejecutar ni `ls`, y la CI, que corre en `ubuntu-latest` (hoy 26.04), estaba en rojo con 18 tests. Ahora un destino en otra ruta se acepta si root lo controla de punta a punta y no está en el workspace. Alcance: distros cuya entrada de `/usr/bin` lleva a un fichero con el nombre de la utilidad (Ubuntu 26.04 usa un enlace físico por utilidad). Sin soporte (tampoco lo estaban antes): sistemas cuyas utilidades no están en `/usr/bin` ni en `/usr/local/bin` (NixOS, Guix, o un `/bin` no fusionado con `/usr/bin`); y, nuevo, binarios multicall alcanzados por enlace simbólico (estilo busybox), que recibirían su propio nombre.

### Security — log

- El token del bot de Telegram ya no se escribe en `~/.bytia-kode/logs/bytia-kode.log` (hallazgo del 2026-11-26). La API de Telegram lleva el token en la URL y `httpx` registraba cada petición con la URL completa: con el log en INFO entraba el token entero en cada sondeo. Ahora `httpx` y `httpcore` pasan a WARNING y el manejador del log lleva un filtro que tapa el token del bot en cualquier línea y en cualquier traza, tanto dentro de una URL como suelto. Si el log raíz ya estaba montado al cargar el paquete, el filtro se añade a sus manejadores.

### Added — límite central de tamaño para los resultados de herramientas

- Un `file_read` de 201 KB agotaba la ventana del motor y el modelo respondía vacío (2026-11-15): `file_read` limitaba líneas, no bytes. Ahora todo resultado de herramienta pasa por un único límite (`tools/output_guard.py`, 48 000 caracteres por defecto, `KODE_MAX_TOOL_RESULT_CHARS`) que conserva el principio y el final con un marcador hacia el original, guardado en `tool-results/<sesión>/` dentro del directorio de datos (permisos 0600, tope 5 MB, purga a los 7 días). La TUI sigue mostrando el resultado entero y `bash` deja de recortar por su cuenta.

### Fixed — contexto

- **Se detecta la ventana real del servidor.** Con Unsloth Studio el límite se quedaba en 262 144 tokens porque solo se leía `--ctx-size`, y la compactación no llegaba a saltar. Ahora se leen `context_length`, `max_context_length` y `vram_fit_context_length` de `/v1/models` (Studio solo los publica con el modelo cargado; `native_context_length` no se usa, porque es el máximo del modelo y no la ventana servida).
- **Un turno sin texto ni llamadas a herramientas ya no deja la UI colgada** en «[procesando herramientas...]»: se muestra como error en la TUI y en Telegram, y el orquestador lo eleva.

### Fixed — panel de agentes de herdr

- Una TUI reiniciada ya no desaparece del panel. herdr descarta en silencio los reportes cuyo `--seq` no supera al último aceptado, y el contador volvía a 1 en cada arranque. Ahora `--seq` es un timestamp en milisegundos con guarda para el mismo milisegundo, también en `report-agent-session`.

### Cambiado — tests y limpieza

- La suite es hermética frente al entorno del desarrollador: no escribe en el log real del guardarraíl JEVAL (cada test arranca con `JEVAL_MODE=off` y el log en un directorio temporal) y la allowlist de `bash` arranca con los valores por defecto aunque `~/.bytia-kode/.env` defina `EXTRA_BINARIES`. En local la suite corría con binarios de más que la CI no tiene.
- Fuera `_DANGEROUS_PATTERNS` de `registry.py`: no lo usaba nadie; las reglas vigentes están en `_validate_command_safety`.

### Cambiado — docs

- Docstring del cliente OpenAI-compatible sin referencias a MiniMax (slot eliminado el 2026-09-15, `66d7b28`); ejemplos alineados con los providers en uso.

## [0.9.1] - 2026-10-26

### Fixed — README y CI

- README: cadena real de providers (Unsloth → Ollama → nube; el router `:8080` es bajo demanda), pin F1 auto / F3 cicla / F4–F8, árbol `orchestrator/` y **enlaces absolutos** (`LICENSE` y `docs/` ya funcionan en la ficha de PyPI).
- CI: `actions/setup-python` y `astral-sh/setup-uv` a v7; `release.yml` corregido (`setup-uv@v10` inexistente y `fetch-depth` en la acción equivocada).

## [0.9.0] - 2026-10-26

### Added — autocompletado de comandos en la TUI

Al teclear `/` como primer carácter del prompt aparece una lista filtrable
de comandos (`/esc` → `/escalate`), con navegación ↑/↓, Enter/Tab para
completar y Esc para cerrar. La fuente es única (`TUI_COMMANDS`): la usan
el autocompletado, `/help` y el menú Ctrl+P.

### Added — orquestación multi-agente (`/escalate`)

Modo opt-in de escalación (F1+F2): núcleo (`orchestrator/protocol.py`,
`ledger.py`, `specs.py`, `prompts.py`, `runner.py`), verificación real
(`verify.py`), scratch git-worktree con anti-tamper (`workspace.py`), worker
agéntico confinado (`agent_worker.py`, `jail.py`), providers (`providers.py`),
servicio y comando `/escalate` en TUI y Telegram (`service.py`), `patch.diff`
y claves `KODE_ESCALATION_*`.

Requiere `KODE_ESCALATION_ENABLED=true`. Guía: [docs/ESCALATION.md](docs/ESCALATION.md).
E2E real: `done` en 1 ronda, 5.870 tokens, 163,6 s. 647 tests.

### Added — contexto de proyecto (`/init`, `/memory`)

`/init` crea **o actualiza** `B-KODE.md` a partir del análisis real (stack,
comandos de setup/test/build, estructura, convenciones y gotchas). Si ya
existe, deja backup en `~/.bytia-kode/backups/`, conserva lo válido y corrige
lo obsoleto. Admite **imports `@ruta`** (profundidad 5, como CLAUDE.md).
`/memory` abre el fichero en tu `$EDITOR` y recarga el contexto al volver.
Disponibles en TUI (y Ctrl+P).

### Added — verificación real (`/verify`)

Corre la suite del **árbol de trabajo** y la compara con un **baseline del
HEAD** obtenido en un `git worktree` desechable: solo los fallos **nuevos**
invalidan. Disponible en TUI (`/verify`, también en Ctrl+P) y Telegram.
Es la pieza práctica de F2 sin orquestación.

### Fixed — panel de agentes de herdr

La TUI se presenta en el panel al arrancar (idle + sesión), sin esperar al
primer cambio de estado. Antes, un TUI abierto e idle no aparecía.

### Security — dependencias y escáner

- aiohttp 3.14.5, certifi 2026.10.23, filelock 4.2.4, setuptools 84.2.1 (9 alertas Dependabot cerradas).
- El escáner de secretos ya no marca nombres de configuración `KODE_*` con valor corto (falso positivo del propio plan).

## [0.8.6] - 2026-10-03

### Security — 17 alertas Dependabot cerradas (2 críticas, 7 altas, 8 moderadas)

Parcheo dirigido de las tres dependencias afectadas en `uv.lock` (diff
quirúrgico: solo 3 versiones, nada más del árbol se movió):

- **pyjwt 2.13.0 → 2.15.1** — 13 advisories (PEM detection bypass con
  whitespace mutado, claves públicas DER aceptadas como secretos HMAC,
  claves HMAC vacías en `PyJWK`, BOM bypass, ReDoS en `is_pem_format`,
  recursion DoS en `jwt.decode()`…). Llega vía `mcp[crypto]` (extra `mcp`).
- **urllib3 2.7.0 → 2.8.0** — 3 advisories (chunk-size sin límite en
  streaming, configuración TLS de proxy HTTPS ignorada, loop infinito en
  Deflate chunked). Vía `twine` (grupo dev) — sin exposición para usuarios.
- **sentence-transformers 5.3.0 → 5.6.1** — 1 critical: la carga de
  modelos locales bypassea `trust_remote_code`. Vía extra `memory`. Salto
  mínimo dentro del major 5 (existe 6.1.0, pero cambia major).

Además, **suelos de seguridad explícitos en los extras** para que los
usuarios no hereden versiones vulnerables por resolución transitiva: el
extra `mcp` añade `pyjwt>=2.15.1` y `memory` sube su suelo de
`sentence-transformers>=4.0` a `>=5.6.1`. El paquete base (`pip install
bytia-kode`) no depende de ninguno de los tres: la exposición era solo
vía extras opcionales y tooling de desarrollo.

Supera y cierra el PR #7 de Dependabot (pyjwt→2.15.0, incompleto).

## [0.8.5] - 2026-10-03

Mantenimiento corto para cerrar el último ❌ del anexo de auditoría DevOps
(§5, consistencia versión ↔ docs): el último recurso de la versión
devolvía un número muerto que acababa impreso en el header del TUI y en el
menú del bot, mintiendo sobre la versión real. Con esto **la §5 entera
queda cerrada** — README, ROADMAP, tags y `pyproject` ya estaban alineados,
y el fallback era el único hallazgo vivo que quedaba en esa tabla.

### Fixed — la versión nunca se inventa (anexo DEVOPS §5)

- **`_read_pyproject_version()`** (`src/bytia_kode/__init__.py`): el fallback
de último recurso devolvía `"0.3.0"`, un valor muerto de la era 0.3. Ahora
degrada a **`"unknown"`**: honesto y detectable. La rama sólo se alcanza sin
`dist-info` y sin `pyproject`, pero su salida entra directa en
`version_label()` → header del TUI y menú del bot.
- **Docstrings del build id** (`hatch_build.py`, `src/bytia_kode/_build_info.py`):
los dos afirmaban que un wheel de PyPI sale **sin** sufijo de commit. Es falso
— el hook re-incluye la estampa heredada pese al VCS-ignore, y el wheel
publicado la lleva (`0.8.4+91fb426`). Lo que degrada es el build sin repo
**y** sin estampa. Verificado construyendo el wheel: `_commit.txt` =
`91fb426`.

### Added — tests

- **`tests/test_version_fallback.py`** (+5): `pyproject` ausente, sin línea de
versión, ilegible (directorio) y con versión, más un caso que fija que el
entorno instalado nunca pasa por el fallback.

## [0.8.4] - 2026-09-29

El README ya no puede mentirte sin que se note: lo que dice se comprueba
en cada integración continua. Esta release estrena el **gate de verdad
ejecutable del README** y embarca el fix del bot de Telegram (arranque
mudo, apagado sucio con Ctrl+C) y el endpoint configurable del Bot API.

### Added — gate CI de verdad ejecutable del README (AST-33)

- **`scripts/check_readme_claims.py`**: un gate que LEE el README y
  verifica lo que puede **de verdad, sin credenciales** — comandos con
  `--version` del paquete real, rutas y ficheros citados, defaults de
  configuración contra el código, tablas de comandos/temas/tools contra
  las fuentes, y paquetes citados contra PyPI (incluida la AUSENCIA:
  `bytia-tts` debe dar 404, como dice el README). Única red permitida:
  la API de pypi.org.
- **Fail cerrado**: una claim del README que no verifique o que no case
  con ninguna cobertura (comando nuevo, variable nueva, enlace roto) rompe
  la CI citando la claim exacta. No hay warnings.
- **Nada de credenciales ni fingimientos**: lo interactivo o con
  credenciales (TUI, bot contra Telegram, install.sh end-to-end,
  fork→PR…) queda en una lista EXPLÍCITA de no-verificables con su causa,
  impresa en la salida del gate. Lo no verificado se declara, no se
  disimula.
- **Cableado**: paso nuevo en `ci.yml` y en los gates de `release.yml`
  (tras `validate_metadata`), y en el hook pre-commit en modo offline.
  La semilla es la tabla de verdad sección-por-sección de AST-32: todo
  lo verificado a mano allí quedó cubierto por el script.
- De paso, el gate ya cazó su primera mentirilla: `LOG_FILE` documentado
  en el README pero ausente de `.env.example` — añadido.

### Fixed — `bytia-kode --bot` ya no arranca mudo ni muere con traceback (AST-32)

- El arranque anunciaba el polling con `logger.info` — sin handler, INFO no
  llegaba a ningún sitio: el bot estaba vivo pero parecía muerto. Ahora
  imprime por stdout `Bot de Telegram activo · token <máscara> · usuarios
  permitidos: N · esperando mensajes (Ctrl+C para parar)` antes de empezar
  a escuchar, con el token enmascarado (`123456789:AAF…x7Q`).
- Un Ctrl+C (o SIGTERM) detiene el bot limpio, sin traceback: las señales
  las gestiona un handler propio idempotente (`stop_signals=None` +
  `Application.stop_running()`), de modo que un segundo Ctrl+C durante el
  apagado es no-op en vez de interrumpir el teardown de python-telegram-bot
  (la carrera que escupía "Event loop is closed").
- Sin `TELEGRAM_ALLOWED_USERS`, el banner avisa del fail-secure.

### Added — `TELEGRAM_API_BASE`

- Variable para apuntar el bot a un endpoint alternativo del Bot API
  (servidor `telegram-bot-api` auto-alojado, o stubs de test). Vacío =
  `api.telegram.org`.

### Docs — verdad ejecutable del README (AST-32)

- Cada claim del README se ejecutó y verificó; correcciones donde mentía:
  identidad YAML (los empaquetados son `kernel.default.yaml` +
  `runtime.default.yaml`; `bytia.*` son los overrides de usuario en
  `~/.bytia-kode/prompts/`, sin reconstruir el wheel), estimador de tokens
  (chars/3–3.5), benchmark 4.90x atribuido a su medición histórica, badge
  SQLite sin versión inventada, y la tabla de comandos del bot completa
  (`/stop` y `/kill` existían en el código y no estaban documentados).
- El gate nuevo entra en la sección Validación del README, en
  CONTRIBUTING y en RELEASING; `.env.example` gana `LOG_FILE` para
  cumplir el "todas las variables" del README.

## [0.8.3] - 2026-09-28

Tu agente no puede salir de su workspace sin permiso — y ahora tampoco
escondiendo rutas dentro de ficheros. Dos entregas en una release: la
política de workspace configurable (AST-26) y el blindaje content-plane
de la denylist T4 sobre el plano bash (AST-27, H1–H4 + R4 — hallazgos de
Seguridad & Auditoría).

Política de workspace configurable (AST-26): poder BLINDAR el workspace o
PERMITIR salir, conmutable. La política era asimétrica por accidente — file
tools jailed al cwd y bash tocando lo que quisiera (la sesión real
tui_32e522c5: `file_read` bloqueó `~/bytia` mientras bash con bat/ls lo leía
sin problema). Ahora hay un solo jail con tres modos y el modo se ve, se
configura y se conmuta.

### Added — `~/.bytia-kode/config.yaml` con `workspace.mode`

- **Tres modos, un jail**: `confined` (file tools Y bash jailed a
  workspace+trusted), `permissive` (file tools jailed, bash libre — el
  comportamiento histórico, ahora explícito y documentado; default) y `open`
  (todo libre). Sin config (o malformada) el arranque es `permissive`; un
  modo desconocido cae a `permissive` con warning.
- **`workspace.trusted_paths`**: la válvula de precisión del operador
  (`~/Projects`, `~/bytia`…) — amplía el jail para file tools y bash-confined.
  El arranque cablea config → jail (`set_workspace_root` +
  `set_trusted_paths`, idempotente) en vez de dejar los globals a
  cwd-por-defecto.
- **Bash confined valida argumentos-que-parecen-rutas** con el MISMO
  resolver que los file tools (expanduser, `Path.resolve()` — canonicaliza
  saltos por symlink — y contención workspace ∪ trusted), resueltos contra el
  workdir efectivo; también la forma `--flag=/ruta/fuera`. **Política de
  intención, no sandbox de kernel**: rechaza lo que el agente pide por
  nombre; un binario que recorra el árbol por su cuenta queda fuera (familias
  residuales documentadas en el docstring de `_validate_argv_workspace`).

### Added — TUI: `/workspace`, Ctrl+P y barra de estado

- **`/workspace`** muestra modo, workspace y trusted; **`/workspace <modo>`**
  conmuta con confirmación explícita (modal y/n). Entrada *Workspace mode* en
  Ctrl+P que cicla confined→permissive→open.
- **El modo activo vive en la barra de estado**: `ws:confined` (verde),
  `ws:permissive` (ámbar), `ws:open` (rojo).
- **Decisión de persistencia**: el toggle es **sólo sesión en curso** y no
  escribe `config.yaml` — la fuente persistente es el operador editando el
  fichero (así el agent nunca muta su propia política; ver el punto de
  seguridad). Documentado en la TUI, el README y el docstring.

### Changed — errores accionables en vez de adivinar

- **Todo bloqueo nombra el modo activo, los límites y las dos salidas**
  ("amplía `workspace.trusted_paths` en config.yaml o conmuta el modo con
  `/workspace`") — en la sesión real el agente recibía un "path escapes
  workspace" seco sin forma de saber por qué bash sí podía.
- El bloque de Workspace Context del system prompt ahora lleva el modo
  activo y las salidas, para que el modelo siga el mensaje de bloqueo en vez
  de reintentar a ciegas.

### Security — el nuevo fichero de política se blinda solo

- **`~/.bytia-kode/config.yaml` se une al denylist T4 de auto-escritura**:
  es una primitiva de persistencia nueva (una sesión inyectada podría
  escribir `mode: open` y desactivar su propio jail en el siguiente arranque)
  y vive en un trusted path — el denylist era la única barrera. Lectura
  sigue permitida, como en el resto del denylist.
- **`open` NO levanta el denylist**: liberar el workspace jail no libera la
  superficie de persistencia propia del agente (`.env`, `mcp_servers.json`,
  skills, y ahora `config.yaml`) — pinado con tests en los tres modos.

### Security — la denylist T4 también ata el plano bash; los flags pegados no escapan (AST-27, H1+H2)

Dos hallazgos de la revisión de Seguridad & Auditoría sobre el
commit inicial de AST-26, ambos remediados:

- **H1 (alta) — la denylist T4 no existía en el plano bash**: el chequeo
  vivía sólo en `file_write`/`file_edit`, así que `cp payload
  ~/.bytia-kode/config.yaml` ejecutaba en TODOS los modos (confined
  incluido: el data dir es trusted) y una sesión inyectada podía plantar
  `mode: open` o `EXTRA_BINARIES` para el siguiente arranque. Ahora
  `_validate_argv_agent_writes` aplica el denylist a los binarios de
  familia escritura (`cp`, `mv`, `rm`, `touch`, `mkdir`, `rmdir`, `chmod`,
  `install`, `tee`, `ln`, `sed`, `truncate`; `find` sólo con flags
  destructivos `-delete`/`-fprint*` — barrido caso-por-caso de la allowlist
  documentado en `_is_write_family_command`) en TODOS los modos: todo
  token-ruta del comando (fuentes
  incluidas — `mv` destruye su origen y parsear posiciones de operandos es
  donde nacen los bypass) se resuelve y pasa por `_check_agent_write_allowed`.
  Lecturas con binarios no-escritura intactas (`head config.yaml` sigue
  permitido); para copiar configuración FUERA, file_read + file_write.
- **H2 (media) — valor PEGADO a un flag corto escapaba al jail**: GNU
  getopt acepta `cp -tDIR src` / `touch -rFILE dst`, y el validador saltaba
  todo token con `-` salvo la forma `--flag=valor` — `cp -t<dir-fuera> src`
  escribía fuera del jail en confined. Ahora `_argv_path_candidates` extrae
  el valor pegado (desde la primera `/`, `~` o componente `.`) y lo pasa por
  el mismo resolver (jail de confined Y denylist T4). Residual documentado:
  un valor pegado RELATIVO con `/` (`-tsub/dir`) produce un candidato
  absoluto — sobre-bloqueo aceptado, improbable (los flags rara vez
  contienen `/`); el fix del usuario es despegar el flag.
- **Menor — fallback non-string de `workspace.mode` ahora avisa**: era el
  único silencioso de la tabla de fallbacks (ficha ausente, YAML malformado,
  modo desconocido, no-mapping ya avisaban).

### Security — ni un parche ni el listing de find escriben donde no deben (AST-27, H3+H4)

Tres hallazgos de la segunda pasada de Seguridad & Auditoría sobre la
remediación H1+H2, remediados:

- **H3 (alta) — `git apply -p0 --unsafe-paths` plantaba `mode: open` en los
  tres modos**: el destino de un parche viaja en su CONTENIDO, no en argv,
  así que ni el jail confined ni la T4 del plano bash tenían nada que
  inspeccionar; con ambos flags git aceptaba headers `../fuera` y escribía
  la superficie de persistencia propia del agente (y fuera del jail en
  confined). Ahora `_validate_argv_safety` rechaza todo flag `--unsafe*` de
  `git apply` (por prefijo: git acepta abreviaturas únicas como `--unsafe`),
  en todos los modos. `-p0` queda PERMITIDO: sin `--unsafe-paths` el propio
  git rechaza targets `..`/absolutos y roots `--directory` absolutos o con
  `..` ("invalid path", verificado 2×2) — matar el habilitador cierra la
  clase, y `-p0` es la forma normal de aplicar `diff -u` plano. Clase
  documentada en los docstrings: ninguna familia-escritura de argv puede
  cerrar escrituras cuyo path no viaja en argv (parches; `--work-tree` con
  repo craftado queda como residual documentado).
- **H4 (media-baja) — `-fls` falta en `_FIND_WRITE_FLAGS`**: `find <ws>
  -fls ~/.bytia-kode/mcp_servers.json` ejecutaba y escribía el listing
  dentro del path denegado (corrupción de superficie T4, no escalación).
  `-fls` se une al frozenset; `-ok`/`-okdir` también — hoy los mata el gate
  de string del `;`, pero por accidente de sintaxis de find, no por
  política.
- **Nota (baja) cerrada de paso — `git config -f FILE`**: sobre un denegado
  AUSENTE lo crea en INI y dotenv tolera la línea de sección (plantado
  verificado); el único freno era la gramática de claves de git (defensa
  prestada). Ahora `git config` con `-f`/`--file` es familia-escritura: el
  destino viaja en argv y enfrenta la denylist T4 en todos los modos.

### Security — los subcomandos de git que escriben ficheros también enfrentan la denylist (AST-27, R4)

El análisis de clase sobre H3 ("que no se parchee sólo el síntoma")
encontró un hermano argv-visible: el barrido inicial dejaba a git fuera de la
familia-escritura como "lector/reportero" salvo `config -f`, pero tres
subcomandos ESCRIBEN en paths que sí viajan en argv (antes del fix, los tres
ejecutaban en los tres modos):

- **`git clone <repo> <dst>` y `git worktree add <path>` plantan un árbol
  CRUDO en el destino** — un `SKILL.md` válido bajo `skills/` es
  persistencia que el loader carga (mismo impacto que H1/H3).
- **`git archive -o <file>` (y `bundle create <file>`)** escriben un
  binario en un path nombrado — destrucción de la superficie T4 (falla
  cerrado al parsear, pero rompe la invariante "T4 en todos los modos").

Esos subcomandos (más `checkout-index --prefix` y `fast-import
--export-marks`) entran en la familia-escritura por SUBCOMANDO completo, no
por flag: las formas separada/pegada/`=` del flag de salida quedan cubiertas
de una vez y no hay whack-a-mole de formas. Controles: clonar o archivar a
destinos ordinarios dentro del workspace sigue permitido (`git worktree
list` o `git archive` a stdout también matchean, sin tokens-ruta que
inspeccionar — no-op). La clase content-plane que el análisis del Socio
nombró (`rsync --files-from`, `tar -f`, `patch -p0`, `cpio`) sigue cerrada
por ausencia: ninguno está en la allowlist; sólo una reintroducción vía
`EXTRA_BINARIES` la reabriría (amenaza documentada, igual que los belt
members). `git init <dir>` queda fuera: sólo crea un esqueleto `.git` sin
contenido plantable.

## [0.8.2] - 2026-09-28

Blindaje de cancelación (AST-24, commit `13ccac7`, de GitHub issue #3): los
botones del pánico se comportan como se espera incluso en los casos que daban
miedo. Interrumpir o matar al agente a mitad de tarea no deja subprocess vivos
ni estado sucio: lo que ya se generó se conserva, lo que no llegó a correr no
corre, y el turno siguiente nace limpio.

### Fixed — interrumpir en mitad de la generación conserva lo parcial

- **Escape (`/stop` en Telegram) ya no pierde el turno**: la parte de la respuesta que ya llegó al cortar se conserva en la conversación y queda persistida en la sesión en disco — al recargar la sesión, el turno cancelado sigue ahí. Un turno cortado antes de llegar el primer texto ahora deja `(respuesta cancelada)` en la transcripción; antes no dejaba nada.

### Fixed — un kill durante un lote de herramientas aborta el resto

- **Ctrl+K (`/kill`) mientras corre la herramienta 1 de N ya no ejecuta las herramientas 2..N** sobre un agente que el usuario mató: el lote restante se aborta y cada herramienta que no llegó a correr queda respondida `[cancelled by user]`, en memoria y en sesión — sin tool calls colgados en la transcripción.

### Fixed — el kill termina el comando de bash en curso, con escalado

- **Matar durante un comando largo de bash termina el subprocess**: primero `terminate`, y si el proceso ignora la señal, **escalado a SIGKILL**. El registro del subprocess vivo ya no depende de que cada interfaz (TUI, Telegram) lo conecte a mano — vive en el propio Agent y funciona en cualquier embedding.

### Changed — cleanup estructurado de la cancelación

- **`AgentCancelledError`** (`bytia_kode.errors`): excepción propia que señala "el usuario canceló aquí". El cleanup vive en un solo sitio: persistir la respuesta parcial y responder los tool calls pendientes. Detalle deliberado: NO hereda de `RuntimeError` — `chat()` trata esa familia como fallo de provider con failover, y una cancelación no es un fallo.
- **El turno siguiente nace limpio**: el estado de cancelación se limpia al entrar en cada turno; las invariantes del agente (limpieza una vez por turno; `kill()` no limpia el evento, porque puede retornar antes de que el loop lo observe) quedan blindadas por tests.

### Added — primeros tests de la TUI

- **Tests de interrupción de la TUI** con el Pilot integrado de Textual (`App.run_test()`, sin dependencia nueva): Escape llama a interrupt, Ctrl+K a kill, sin widgets de streaming colgados y con el flujo de mensaje cortado a mitad. El 100% de cobertura de `tui.py` sigue siendo deuda declarada.

## [0.8.1] - 2026-09-27

Cierre de la 0.8.x: **estreno real del flujo OIDC de publicación** y saneado de la documentación. Publica el fix `--bot` que quedó en main tras v0.8.0 (AST-22) y añade `--version`, el auto-reseed real de skills vendor y la GitHub Release automática.

### Fixed — el console script despacha `--bot` (AST-22, publicado aquí)

- **`bytia-kode --bot` arranca el bot**: `bytia-kode = bytia_kode.__main__:main` (antes `tui:run_tui`). En 0.8.0, `bytia-kode --bot` arrancaba la TUI en silencio — el flag sólo funcionaba vía `python -m bytia_kode`. El fix estaba en main desde AST-22; esta release lo publica.

### Fixed — skills vendor se actualizan en instalaciones de PyPI (AST-23)

- **`.vendor-version` con la versión real**: `_get_package_version()` lee `importlib.metadata` (dist-info) antes que el `pyproject.toml` del checkout. En site-packages no hay pyproject: el sello decía `"unknown"` en TODA instalación de PyPI, así que `installed_version == current_version` se cumplía siempre y el auto-reseed por upgrade nunca disparaba — las skills vendor actualizadas no llegaban al usuario. Orden: dist-info → pyproject del checkout → `"unknown"`.

### Added — `--version` (AST-23)

- **Cortesía para usuarios de pip**: `bytia-kode --version` imprime `versión (+ build id si existe)` y sale 0 — nunca arranca la TUI ni el bot. Gana el primer flag (`--version --bot` imprime la versión igual).

### Added — GitHub Release automática con notas del CHANGELOG (AST-23)

- **Job `github-release`** en `release.yml` (`needs: build + publish`): tras publicar en PyPI crea la GitHub Release del tag con las notas **extraídas de `CHANGELOG.md`** — fuente única de verdad, nada de notas a mano ni PR-lists de GitHub. Fail-closed: tag sin entrada en el CHANGELOG → job rojo, nunca una Release vacía. Contexto: v0.7.8 siguió de "Latest" cinco horas después de publicar 0.8.0 porque la Release se creaba a mano. Permiso `contents: write` sólo en ese job.

### Added — RELEASING.md: el proceso real (AST-23)

- **El flujo de publicación vive en el repo**: preparación (CHANGELOG + pyproject + `uv.lock` bumpados juntos), tag `v*`, gates CI, PROD GATE (environment `pypi`, aprobación del Socio por UI), intercambio OIDC → PyPI, verificación post-publish (wheel en venv limpio, `--version`, `.vendor-version`, ficha de PyPI), camino manual de emergencia (el de v0.8.0, con rotación de token) y las reglas (publish aprobado por el Socio, CHANGELOG como única fuente de notas, un tag se publica una vez).

### Changed — README profesional (AST-23)

- **Fuera las 16 secciones "Novedades en vX.Y.Z"** (v0.5.0→v0.7.8, ~110 líneas) que duplicaban el CHANGELOG (= drift) — sustituidas por una línea: "Historial completo: CHANGELOG.md". También fuera el disclaimer ⚠️ sobre ellas.
- **Reestructura**: qué es/para qué → badges → instalación (canónica PyPI) → quickstart → características → arquitectura → bot Telegram → desarrollo → docs.
- **Badges dinámicos** (PyPI, CI) en vez del conteo de tests hardcodeado; **capturas con URL absoluta** (PyPI no resuelve rutas relativas del long_description); `--version`/`--bot` documentados como modos; fix de un fence huérfano que se tragaba la sección Validación.
- **Guard tests**: cero secciones novedades, línea de historial al CHANGELOG, ninguna imagen con ruta relativa.

### Changed — instalación canónica desde PyPI (AST-22)

- **`install.sh` reescrito**: bootstrap de uv → `uv tool install bytia-kode` (PyPI) → configuración de `~/.bytia-kode/.env` (preservado si existe) + skills dirs. **Ya no clona el repo** ni genera wrapper: el binario `bytia-kode` es el console script del paquete. El clone queda solo para desarrollo (`docs/DEVELOPMENT.md`).
- **README/docs alineados**: sección Instalación = PyPI (`pip install bytia-kode` / `uv tool install bytia-kode`), badge PyPI, clone marcado como camino de desarrollo. `scripts/validate_metadata.py` ahora exige el camino PyPI como reflejo de la instalación oficial (antes exigía `uv run bytia-kode`).

### Added — release por Trusted Publishers, el workflow (AST-22)

- **`.github/workflows/release.yml`**: push de tag `v*` → gates (secret scan + metadata + suite) → `uv build` → `twine check` → `pypa/gh-action-pypi-publish` **por OIDC** (`permissions: id-token: write`), **cero secretos en el repo**.
- **PROD GATE en forma GitHub**: el job publish corre en el environment `pypi` con required reviewer — cada release la aprueba el Socio con un clic en la UI. **Fail-closed por diseño**: sin el Trusted Publisher registrado en PyPI, el publish falla en el intercambio OIDC y no publica nada.
- **Tests de guarda**: `tests/test_canonical_install.py` (install.sh sin git, README refleja PyPI, entry point + despacho `--bot`) y `tests/test_release_workflow.py` (trigger solo tags `v*`, environment `pypi`, OIDC sin secretos, gates antes de build, GitHub Release tras publish con notas del CHANGELOG).

## [0.8.0] - 2026-09-27

Release centrada en **seguridad y verdad del repo** (revisión AST: oleadas O0–O2 + ronda F de endurecimiento). Lo que contiene de verdad:

### Security — perímetro de ejecución (T1/T2/T4/T8)

- **T1 — allowlist de bash recortada a 24 binarios** (`src/bytia_kode/tools/registry.py`): fuera `python`/`pip`/`uv`/`ssh`/`scp`/`curl`/`wget` y familia (RCE/exfiltración por diseño). `EXTRA_BINARIES` sigue siendo la válvula manual del operador. Guards de argv sobre shlex.split: `-c`/`-m` en intérpretes (aunque el operador los re-habilite), `git -c alias.*`, `--exec` genérico. Resolución `shutil.which()` + exigencia de `/usr/bin` o `/usr/local/bin` (mata el vector `./git` commiteado). (AST-14)
- **T1 capa 2 — programas inline y posicionales**: rechazo de flags de ejecución de código en intérpretes reintroducidos (`-e`/`-E`/bundles con `e`, `-r` de php, `-p` de node, `--eval`, `--source` — F1/AST-18) y de programas posicionales de `awk`/`gawk` (`-f fichero` obligatorio — F2/AST-19). Fail-closed deliberado en bundles (`sh -e` se rechaza igual).
- **T2 — SSRF cerrada en `web_fetch`** (AST-15): `_assert_public_host` resuelve el host y rechaza privados/loopback/link-local/reserved para **todas** las IPs antes de conectar; redirects manuales máx. 3 saltos re-validando cada destino; límite de descarga 1 MiB en streaming.
- **T4 — denylist de escritura en trusted paths** (AST-15): `file_write`/`file_edit` rechazan escribir sobre `~/.bytia-kode/.env`, `mcp_servers.json` y `skills/**` (reads permitidos, decisión documentada). El `.env` global se carga con `override=False` y el del proyecto tiene precedencia.
- **T8 — secretos**: redacción de argumentos en logs de tool calls (claves + valores hasheados, `sha256:` de prefijo corto) y **scan de secretos full-tree en CI** (`scripts/check_secrets.py --all`), además del hook pre-commit staged. (AST-16)

### Suite — hermética, 331 tests

- Gate JEVAL sin `TYPESAFE_API_KEY`, fin de la basura `MagicMock/` (O0-A/AST-11): la suite corre hermética en CI y en venv limpio.
- +147 tests de regresión sobre los 184 herméticos: perímetro T1/T2/T4 (incl. F1/F2), redacción T8, escáner de secretos, extras `[mcp]` y build id (AST-20). Total: **331 passed** (`pytest -q`).

### Docs — una sola verdad (D1–D22)

- README/ROADMAP/CHANGELOG/HANDOFF/ARCHITECTURE sincronizados con `pyproject.toml` (parche documental D1–D22): versión, conteo de tests, allowlist, estado real de MCP. `scripts/validate_metadata.py` hace fail en CI si CHANGELOG y versión divergan.

### Added — build id en el header: `v0.8.0+<commit>` (2026-09-27, AST-20)

- **Header y arranque**: la barra de estado de la TUI y el log de arranque muestran `v0.8.0+<hash>` (`src/bytia_kode/_build_info.py`); el banner `/start` de Telegram igual. Residuo del hallazgo C6: dos builds eran indistinguibles entre bumps de versión.
- **Tres modos**: editable lee `git rev-parse --short HEAD` en runtime; wheel/sdist estampan `_commit.txt` en build time (hook `hatch_build.py`); sin estampa ni git (p.ej. PyPI) degrada a `v0.8.0` a secas — nunca falla. En site-packages jamás se consulta git (un venv dentro de un repo ajeno no hereda su hash).
- **Coste**: resolución única por proceso (`lru_cache`), ni git ni disco en cada render.

### MCP Client — WIP declarado, NO feature de esta release

> **⚠️ Experimental (WIP), no anunciar como capacidad terminada.** El cliente MCP está a medio construir: **`McpTool.execute()` sigue siendo `NotImplementedError`** (`src/bytia_kode/mcp/tool.py`), no existe `mcp/manager.py` (lifecycle) ni wiring en `agent.py`/`tui.py`. El extra `[mcp]` (`pyproject.toml`) es **experimental**: instalarlo habilita el paquete `bytia_kode.mcp`, que degrada a stubs no-op (soft-import guard en `mcp/__init__.py` — verificado en CI y en venv limpio). Sin el extra, B-KODE funciona igual con solo tools nativas.

Código base presente (sin ejecución real todavía):

- **`src/bytia_kode/mcp/config.py`**: `McpServerConfig` dataclass + `load_mcp_config()` desde `~/.bytia-kode/mcp_servers.json`. Formato compatible con Claude Code.
- **`src/bytia_kode/mcp/__init__.py`**: Public API + soft-import guard. Si el SDK `mcp` no está instalado (o `manager.py` sigue en WIP), exporta stub no-op.
- **`src/bytia_kode/mcp/client.py`**: `McpClient` con transporte stdio + `AsyncExitStack` para lifecycle de context managers del SDK. Handshake (`initialize`), descubrimiento (`tools/list`), ejecución (`tools/call`) con timeouts.
- **`src/bytia_kode/mcp/tool.py`**: `McpTool` (subclase de `Tool`) — puente Adapter Pattern. Naming: `mcp__{server}__{tool}`. **`execute()` pendiente** (`NotImplementedError`).

#### Architecture Decisions (MCP)

- **Adapter Pattern**: MCP tools extienden `Tool`, se registran en `ToolRegistry` existente. Zero cambios en dispatch.
- **AsyncExitStack**: Los context managers del SDK MCP (`stdio_client`, `ClientSession`) se mantienen vivos durante toda la sesión.
- **Entorno heredado + overrides**: Child processes heredan el entorno completo del padre (necesario para WSL2/venvs/CUDA), con overrides desde config.
- **Soft dependency**: `mcp` SDK como `[mcp]` optional. Sin él, B-KODE funciona con solo tools nativas.

### Added — selección directa de providers (2026-09-16)

- **F1 = modo AUTO** (`pin(None)`): failover Studio→Ollama→nube; reversible desde cualquier pin.
- **F4 Studio · F5 Ollama · F6 Z.ai · F7 DeepSeek · F8 Router**: pin manual directo con aviso de circuito abierto. F3 sigue ciclando.
- Fix: el fire inmediato de `watch()` en el mount pineaba `primary` al arranque (regresión del hotfix anterior) — el watcher ignora `old == new`.

### Fixed — failover vivo (2026-09-16)

Dos bugs HIGH detectados por OpenCodeReview (`ocr` · deepseek-flash) revisando la cadena auto v3 (`ae97b37`):

- **Pin implícito mataba el failover**: reasignar `active_provider` (reactivo) en `_auto_detect_model` y en el handler `provider_used` disparaba `_on_provider_changed` → `pin()` implícito → `agent.chat` cortaba por `pinned`. El walk Studio→Ollama→nube quedaba desactivado de facto (en el arranque y en cada failover). Fix: guard `_provider_sync` — el reactive se sincroniza display-only; el pin solo cambia con acción manual (F3).
- **Router no pineable**: `primary` fuera de `_priority_order` → `list_available()` nunca lo devolvía → F3 no ofrecía el router. Fix: `ProviderManager.list_pinnable()` (cadena auto + primary); seleccionar `primary` en F3 ahora **pina el router** (demanda manual real: `get_healthy` lo sirve por pin, error honesto si está caído).

Re-review con `ocr` del propio fix: 0 HIGH; hardening aplicado (sync con `try/finally`, `active_provider` sigue al motor efectivo, rename `list_pinnable`). La vía de vuelta a modo AUTO llegó con F1 (selección directa, mismo día).

Tests: 173 passed (2 nuevos). Auditoría posterior (mismo día): la "limitación conocida" del failover era fantasma — el auto-sanado vía half-open está verificado con `test_self_heal_returns_to_chain_head_after_recovery` (174 passed).

### Pending — MCP (siguiente release; nada de esto bloquea v0.8.0)

- `mcp/manager.py` — lifecycle manager
- `agent.py` + `tui.py` wiring — bootstrap integration
- Tests — `test_mcp_config.py`, `test_mcp_tool.py`
- `McpTool.execute()` — implementación del puente (TODO(human))

### Added — Puente herdr (integración con multiplexor)

Cuando B-KODE corre dentro de un pane de herdr (env `HERDR_PANE_ID`), se
reporta al panel de agentes del multiplexor con su nombre y ciclo de vida
(working/idle/blocked), igual que los agentes nativos soportados (claude,
codex, opencode…).

- **`src/bytia_kode/herdr.py`**: `HerdrBridge` — thread daemon con cola
  (fire-and-forget, nunca bloquea la TUI), de-dup de estados repetidos,
  `--seq` monotónico y kill-switch `BYTIA_KODE_HERDR=0`. Fuera de herdr:
  inactivo (cero overhead).
- **`src/bytia_kode/tui.py`**: `ActivityIndicator.set_status` notifica el
  bridge — choke point único: `ready→idle`, `thinking/tool/skill→working`.
  Además pasa un `session_id_fn` (lee `agent._current_session_id`) y notifica
  cambios de sesión en `/load` y `/new`.
- **Sesión activa**: el bridge ancla el id de sesión (`--agent-session-id`)
  al identificarse y lo re-ancla cuando cambia (inmediato en /load //new,
  lag de un ciclo de estado en el resto).
- **`tests/test_herdr.py`**: 21 tests (activación, mapeo, dedup, seq,
  sintaxis CLI, robustez, sesión).

### Architecture Decisions (herdr)

- **CLI sobre socket**: el bridge invoca `herdr pane report-agent*` (interfaz
  pública estable) en vez del protocolo interno del socket.
- **Orden de args canónico**: `<PANE_ID>` antes que las opciones — el parser
  del CLI 0.8.2 rechaza valores espaciados si las opciones van primero
  (verificado empíricamente 2026-09-15 contra herdr real).
- **Degradación silenciosa**: fallos del CLI (herdr cerrado, timeout) → log
  debug; jamás afectan al funcionamiento del agente.
- **Sesión forward-compatible**: herdr 0.8.2 acepta `report-agent-session` de
  agentes self-reported (exit 0) pero aún no expone ni persiste visiblemente
  la sesión (verificado: agent get/list, api snapshot, estado en disco). Se
  envía igualmente — el día que herdr lo consuma, B-KODE ya lo reporta.

## [0.7.8] - 2026-04-30

### Fixed

- **BashTool allowlist incompleta**: Añadidos `rg` (ripgrep), `bat`, `eza`, `tokei`, `shellcheck` a `_DEFAULT_BINARIES`. Antes, el agente recurría a `python -c` como workaround. Binarios `z`, `tmux`, `gh` excluidos deliberadamente (sin valor para agente no-interactivo o superficie de seguridad excesiva).
- **Race condition en kill()**: `_active_subprocess` capturado en variable local antes del check de `returncode`. Elimina ventana teórica donde el callback `on_subprocess` podría sobrescribir la referencia durante terminate/kill.

### Added

- **Test: system message preservation**: Verifica que mensajes `role="system"` en cualquier posición de `self.messages` sobreviven a `_manage_context()`. El enforcement ya existía (filtro `non_system` en `agent.py:538`), pero el test protege contra regresiones futuras. 145 tests total.
- **Session metadata persistence**: `update_metadata()` en `SessionStore` persiste `model` y `token_count` por sesión. Hook en `Agent.chat()` actualiza ambos campos tras cada turno. SQL parametrizado con allowlist de campos.
- **Code review document**: `docs/CODE-REVIEW.md` con análisis triple (Hermes + Peke + Claude). 11 patrones buenos, 5 flags analizados, priorización para v0.7.8.

### Changed

- **ROADMAP.md**: Corregido allowlist marcada como completada cuando no lo estaba, binarios sin valor eliminados, threshold arbitrario TUI eliminado, cabecera actualizada.
- **CODE-REVIEW.md**: Flag #5 corregido (no era bug, enforcement existía), idiomas mezclados corregidos, tamaño TUI precisado.

## [0.7.7] - 2026-04-29

### Fixed

- **Tool Error Memory hash normalization**: `_get_tool_error_key()` now hashes only the `command` field (bash) or `path` field (file_write/file_edit) instead of the full JSON arguments. Previously, same command with different `workdir`/`timeout` produced different hashes, bypassing the error memory and allowing repeated blocked commands.
- **BashTool allowlist missing `df`**: Added `df` to `_DEFAULT_BINARIES` for disk diagnostics. Previously required `python -c` workarounds.
- **BashTool allowlist missing `du`, `head`, `tail`**: Added read-only diagnostic/filtering binaries. `du` for disk usage, `head`/`tail` for file inspection.
- **BashTool error messages lack hints**: Binary rejection messages now include the list of allowed commands and contextual hints (e.g., `cd` → "use workdir parameter"). Reduces agent retry loops from 7+ to 1.
- **Flaky test `test_file_write_tool_handles_relative_path`**: Test now calls `set_workspace_root()` to reset the global `_WORKSPACE_ROOT`, preventing contamination from earlier tests.
- **pytest `testpaths` missing**: Added `[tool.pytest.ini_options]` with `testpaths = ["tests", "src/tests"]`. Previously `uv run pytest -q` collected only 116 of 142 tests.

### Added

- **2 tests**: `test_error_memory_hashes_command_only` (hash stability with different workdir), `test_error_memory_blocks_security_policy_rejections` (pipe/chain commands remembered). Total: 144.

## [0.7.6] - 2026-04-29

### Fixed

- **YAML multiline description parser**: `_parse_skill()` now correctly handles `description: >` folded scalars by accumulating indented continuation lines. Previously, descriptions using agentskills.io format resulted in literal `>` string.
- **sync-vendor-skills.sh Python heredoc**: Script passed arguments via `python3 - "$args" << 'PYEOF'` instead of bare heredoc without sys.argv.
- **Secret scanner false positive**: Added `src/bytia_kode/vendor/skills/` to skip dirs (MCP tool names trigger 30-char entropy check).

### Added

- **FIX-3: Tool Error Memory** — `_tool_error_memory` dict (previously declared but unused) now stores MD5 hashes of rejected bash/file_write/file_edit arguments. Same command is skipped with `[blocked]` message on retry. Safe tools (file_read, grep) are not tracked.
- **FIX-4: Workspace Context Awareness** — `_workspace_context_block()` injects CWD, sandbox constraints, and trusted paths into the dynamic system prompt so the agent knows its boundaries before attempting operations.
- **sync-vendor-skills.sh** — New script that syncs skills from `~/bytia/skills/` to vendor/ with automatic agentskills.io → flat format transformation. Supports `--list`, `--sync`, and per-skill sync.
- **Vendor skills auto-update**: `_ensure_vendor_skills()` checks `.vendor-version` file and only reinstalls when package version changes.
- **9 tests**: 3 loader YAML multiline edge cases, 3 FIX-3 tool error memory, 3 FIX-4 workspace context.

### Changed

- **Vendor skills format**: Restored to flat format after agentskills.io sync corruption. All 4 vendor skills (bytia-constitution, bytia-memory, graphify, skills-manager) now use flat frontmatter compatible with KODE parser.

## [0.7.5] - 2026-04-29

### Changed

- **Skills System Architecture**: Migrated from flat `~/.bytia-kode/skills/` to layered structure with vendor/user/bytia priorities. Skills are now organized in layers: `bytia/` (ecosystem, highest priority) → `user/` (custom, writable) → `vendor/` (bundled, lowest priority).

### Added

- **Vendor Skills**: Core skills (bytia-constitution, bytia-memory, skills-manager, graphify) are now bundled in `src/bytia_kode/vendor/skills/` and installed automatically.
- **SkillLoader Layer Support**: `SkillLoader` now supports layered directory scanning with priority-based override (bytia > user > vendor).
- **Auto-installation of Vendor Skills**: `AppConfig._ensure_vendor_skills()` copies vendor skills on first run or update.
- **install.sh BytIA Integration**: Installer detects `~/bytia/` ecosystem and offers to create symlink for shared skills.
- **`get_skill_info()`**: New method to inspect loaded skills and layers.

### Fixed

- **SKILL.md Constant**: Corrected typo `SKILL_FILE = "SKILL_FILE"` → `SKILL_FILE = "SKILL.md"`.

### Security

- **Vendor skills are read-only**: User cannot modify vendor skills directly. Verification copies to user layer first.

## [0.7.4] - 2026-04-28

### Fixed

- **DeepSeek V4 error 400**: `reasoning_content` ahora se incluye en todos los mensajes `assistant` posteriores a un tool call cuando se usa DeepSeek en thinking mode. El flag `_has_had_tool_calls` (antes muerto) se activa correctamente y `_ensure_deepseek_reasoning()` parchea los mensajes antes de enviarlos a la API.
- **Streaming timeout (silent hang)**: `_stream_with_timeout()` envuelve el iterador SSE con `asyncio.wait_for()` por chunk (60s). Si el provider deja de emitir datos sin cerrar la conexión, se lanza `TimeoutError` en lugar de colgarse indefinidamente.
- **Cloud API polling storm**: `_poll_router_info()` ahora verifica `client.is_local` antes de llamar a `get_router_info()`. Solo el router local (localhost) recibe polling cada 5s. APIs cloud (DeepSeek, MiniMax, Z.ai) se saltan — su endpoint `/v1/models` no expone métricas de llama.cpp.

### Added

- `ProviderClient.is_local`: nueva propiedad que detecta si el provider es un servidor local (localhost/127.0.0.1).
- `Agent._stream_with_timeout()`: wrapper de iterador async con timeout por chunk.
- `Agent._ensure_deepseek_reasoning()`: parchea mensajes para cumplir requisitos de DeepSeek thinking mode.

## [0.7.3] - 2026-04-27

### Changed

- **SP cache**: system prompt cached per message count, avoids double rebuild per iteration (~500ms/iter saved).
- **Router polling**: paused during agent processing to eliminate unnecessary HTTP requests.
- **Placeholder**: reasoning text used as fallback instead of literal `(sin respuesta de texto)`, reducing history pollution.
- **Batch compression**: 5 messages at once (was 2), last 4 non-system messages always preserved, truncation for very old history.

### Tests

- 130 passed — no regressions

---


## [0.7.2] - 2026-04-26

### Added

- **DeepSeek V4 provider**: 5th provider slot with OpenAI-compatible endpoint (`api.deepseek.com`). Models: `deepseek-v4-flash` (default, fast MoE) and `deepseek-v4-pro` (thinking/reasoning). Configurable context limit via `DEEPSEEK_MAX_CONTEXT` env var (default 1M tokens). Priority 4 in chain: primary → fallback → minimax → deepseek → local.
- **Provider pinning (sticky)**: F3 manual provider selection now pins to the chosen provider. Agent uses pinned provider exclusively — no auto-fallback on failure. Unpin by switching back to Primary with F3. Auto-fallback (circuit breaker + priority walk) still works when no pin is set.
- **Context-aware provider switching**: Context limit updates on every F3 provider switch. DeepSeek gets configured limit (1M), others get agent default (262k), primary delegates to router polling.

### Fixed

- **`/model` table missing providers**: Hardcoded provider list in `_show_model_info()` now includes DeepSeek.
- **`_provider_display_name` missing**: Added "deepseek" → "DeepSeek" mapping.
- **Stale context on provider switch**: Switching from DeepSeek (1M ctx) to another provider no longer keeps the 1M limit. Each provider properly resets ctx.
- **Claude Code settings.json model override conflict**: `ANTHROPIC_DEFAULT_{SONNET,OPUS,HAIKU}_MODEL` GLM overrides in settings.json were overriding process env vars from provider aliases. Moved GLM model vars to `claude-zai` and `claude-zai-yolo` aliases explicitly. Each alias now controls its own models.
- **DeepSeek 400 Bad Request after tool calls**: `reasoning_content` from DeepSeek responses is now stored in `Message` and passed back in subsequent requests. Without this, DeepSeek rejects requests where the previous assistant turn included tool calls but `reasoning_content` was missing. Affects `ProviderResponse`, `Message`, `SessionStore` schema, and agent message persistence.

### Changed

- **Agent error handling**: Pinned provider failures now yield error and stop (user switches manually). Non-pinned failures still auto-fallback via circuit breaker (unchanged behavior).
- **`get_healthy()`**: Returns pinned provider unconditionally when set. Priority walk only used when no pin.
- **`.zshrc` aliases**: `claude-ds` added (DeepSeek Anthropic-compatible endpoint). `claude-zai` and `claude-zai-yolo` now carry explicit GLM model vars. `~/.bytia-banner` updated with new provider.

### Tests

- 130 passed — no regressions.

---

## [0.7.1] - 2026-04-15

### Fixed

- **Reasoning tag leak**: `<reasoning>` tags no longer stored in message history. Prevents tag pollution in subsequent model turns. Reasoning is still displayed in TUI ThinkingBlock but not persisted.
- **Fallback notification missing**: `provider_used` chunk now emitted in exception handler path, not just initial provider selection. User sees "Switched to: Fallback" on within-request provider changes.
- **Circuit breaker recovery**: `get_healthy()` always walks full priority order. Primary circuit naturally retried after HALF_OPEN recovery (60s), regardless of previously active provider.
- **Security bypass**: Added `rmdir` to BashTool allowlist. Model no longer needs `file_write` + `python script.py` workaround for removing empty directories.
- **Duplicate system messages**: Removed `_add_system_message()` from reactive watcher `_on_provider_changed`. Notification now comes exclusively from chunk handler — no duplicates.
- **Stale venv**: Removed orphaned `uv tool install` (v0.5.3) from `~/.local/share/uv/tools/`. Single installation via project's editable `.venv`.

### Changed

- `(sin respuesta de texto)` replaces `[razonamiento sin respuesta de texto]` as empty response fallback.
- `get_healthy()` refactored: always evaluates from top of priority order, `preferred` parameter only used as last resort when all circuits are OPEN.

### Tests

- 110 passed — assertions updated for new reasoning storage behavior.

---

## [0.7.0] - 2026-04-15

### Added

- **Circuit Breaker**: CLOSED/OPEN/HALF_OPEN state machine for provider resilience. 3-failure threshold, 60s recovery timeout. `force_open()` for immediate circuit breaking on startup.
- **Auto-fallback**: Provider chain (primary → fallback → local) with automatic switching on failure. Loop-internal `continue` for seamless retry.
- **Provider signaling**: `("provider_used", name)` chunk type for agent→TUI provider communication.
- **Status line updates**: ActivityIndicator reflects active provider and model on switch.

---

## [0.6.1] - 2026-04-12

### Fixed

- Agentic loop infinite restart after tool execution.
- ToolRegistry.execute() accepts `on_subprocess` callback from Agent.

---

## [0.6.0] - 2026-04-11

### Added

- **Panic Buttons**: Escape (interrupt stream) + Ctrl+K (kill agent + subprocess).
- **Native exploration tools**: GrepTool, GlobTool, TreeTool.
- **Sandbox**: `_validate_command_safety()` blocks shell operators (pipes, redirects, heredocs, subshells).
- **Reasoning persistence**: Assistant messages store reasoning alongside text.
- **106 tests** passing.

---

## [0.5.0] - 2026-04-10

### Added

- 19 TUI themes with CSS.
- Streaming rendering with RichMarkdown.
- ThinkingBlock (collapsible reasoning).
- ToolBlock (color-coded execution output).
- Session management: /sessions, /load, /new, /reset.

---

## [0.4.0] - 2026-04-09

### Added

- Telegram bot with fail-secure authentication.
- Skills system (load, save, search, verify).
- Memory directories (contexto, decisiones, procedimientos, tecnologia).

---

## [0.3.0] - 2026-04-08

### Added

- BashTool, FileReadTool, FileWriteTool, FileEditTool, WebFetchTool.
- SQLite WAL session store.
- Session tools (list, load, search).

---

## [0.2.0] - 2026-04-07

### Added

- Multi-provider support (primary/fallback/local).
- httpx SSE streaming.
- OpenAI-compatible endpoint integration.

---

## [0.1.0] - 2026-04-06

### Added

- Basic Textual TUI.
- Agent with agentic loop.
- Tool call handling.
- B-KODE.md project instructions.
