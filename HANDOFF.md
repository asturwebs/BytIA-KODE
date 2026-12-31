# HANDOFF — BytIA-KODE (B-KODE)

> Memoria transferible del repo. Leer ANTES de asumir contexto. Actualizar al cerrar sesión significativa.
> Última actualización: 2026-12-21 (**cadenas de failover configurables** y slot Strata: TUI `strata → fallback → deepseek`, bot `fallback → deepseek`; la configuración vive solo en `~/.bytia-kode/.env`, el `.env` del repo se retiró porque pisaba al global con valores viejos; Ollama fuera de la cadena: el prompt no cabe en su ventana. También `3c7b7e3`: la tool `bash` rechaza `pkill`/`killall` y `kill` con opciones o PID 0/1; 800 tests; en `[Unreleased]`). Antes: 2026-12-11 (**0 alertas de Dependabot**; PR #18, #17 twine 7 y #15 sentence-transformers 6 fusionados tras probar cada lock en local; **smoke del extra `[memory]`** en la CI; **el bot de Telegram falla cerrado** con JEVAL; 788 tests; todo en `[Unreleased]`, sin release). Antes: 2026-12-10 (**`uv.lock` sin avisos** + job `audit` en la CI + Dependabot sobre `uv`; **`JEVAL_ON_ERROR=block`** para fallar cerrado; **788 tests**; todo en `[Unreleased]`, sin release). Antes: 2026-12-09 (**v0.9.2 publicada** en PyPI: T1-8 reforzada y CI verde en Ubuntu 26.04, token del bot fuera del log; **752 tests**). Antes: 2026-10-25 (S40 — plan escalation-orchestrator revisado y commiteado en `9850bc9`; aiohttp 3.14.5 + certifi 2026.10.23, 9 alertas resueltas por versión; **503/503 tests**). Antes: 2026-10-03 (v0.8.6 — parcheo de seguridad: 17 alertas Dependabot cerradas + suelos en extras. Antes: v0.8.5 — anexo DEVOPS §5: la versión nunca se inventa. Antes: v0.8.4 — AST-33: gate CI de verdad ejecutable del README + fix `--bot` y `TELEGRAM_API_BASE` de AST-32; antes: v0.8.3 — AST-30: política de workspace de AST-26 y blindaje content-plane de AST-27, **publicada en PyPI** 2026-09-28 desde main `2521890`; v0.8.2 — AST-25: blindaje de cancelación de AST-24; v0.8.1 — AST-23: README profesional + estreno del flujo OIDC + `--version` + `.vendor-version` real)
>
> Cambios del **2026-11-26** incorporados: **el token del bot ya no llega al log** — `httpx` y `httpcore` pasan a WARNING y el manejador del log lleva `_RedactBotTokenFilter` (lo monta `_build_log_handler`; tapa el token en una URL o suelto, en el mensaje y en la traza, y nunca lanza); la API de Telegram lleva el token en la URL y cada sondeo lo escribía en claro en `~/.bytia-kode/logs/` (21.473 líneas medidas). Tests en `tests/test_log_token_filter.py`; suite en **728/728**.
> Cambios del **2026-09-21** incorporados: guardarraíl **JEVAL** (`cf66bec`, modos `off`/`shadow`/`enforce`, default `off`), modo **shadow** fire-and-forget (`ab6554b`), TTS local vía **`bytia-tts` + piper** — sustituye al TTS en la nube de la era WSL (`4b12ca7`), y botón de audio que vuelve a "Escuchar" al terminar (`768d3ff`). Sesiones anteriores a esta oleada: ver `docs/devlog/` y `reports/`.

## Qué es

Agente CLI propio (Python 3.11+ / Textual): agente + skills + terminal.
"Efectividad > Coste. Zero Hype. Truth > Comfort."

## Estado

- **`search_notes` (2026-12-31)**: busca en las notas del operador por un QMD local (`src/bytia_kode/tools/notes.py`). Solo existe con `notes.qmd_url` en `~/.bytia-kode/config.yaml`; en esta máquina está puesto. No es el cliente MCP general, que sigue a medias: habla con un único servidor, de esta máquina y de solo lectura.
- **Versión**: `0.9.2` (publicada 2026-12-09 por OIDC con aprobación del Socio; verificada en venv limpio → `0.9.2+7c95986`). Historial de versiones: `CHANGELOG.md`.
- **Rewrite de historia (2026-10-03, post-v0.8.6)**: 151 trailers `Co-Authored-By` no canónicos (Claude Code/Opus/Paperclip y BytIA con emails no canónicos) + 4 trailers `Paperclip-Issue` normalizados a `BytIA <bytia@bytia.es>` / eliminados con `git filter-repo` (2 pasadas: la primera se saltó los `Co-authored-by:` en minúscula). ⚠️ **Todos los SHAs pre-rewrite quedaron huérfanos** — los citados en CHANGELOG/ROADMAP/HANDOFF escritos antes de esta fecha (`7ee7b88`, `91fb426`, `64ce5c9`, `38f2053`, `2521890`…) ya no resuelven en el repo: son referencias de época. Lo mismo aplica a las estampas `_commit.txt` de los wheels 0.8.1–0.8.6 publicados. Backup completo pre-rewrite: `~/Backups/bytia-kode-pre-rewrite-20261003.bundle` (`--all`, 2 MB). Tags v0.5.3–v0.8.6 reescritos y force-pusheados; ruleset `protect-main` desactivado/reactivado alrededor del force-push. Desglose causal de las citas de `reports/` (solo 7 son huérfanas-por-rewrite; 12 son hashes del workspace de Paperclip que nunca fueron commits de main) y tabla de traducción old→new verificada por patch-id: `reports/CTO-addendum-rewrite-20261003.md` (AST-34).
- **Gotcha del clon compartido** (2026-10-03): en checkouts compartidos entre terminales/agentes, verificar `git branch --show-current` (y `git rev-parse HEAD`) ANTES de cualquier `git am`/push — operar sobre la rama equivocada costó un `git am` fallido y un push no-op entre terminales durante el ciclo AST-34.
- **Gate de citas SHA en `reports/` (2026-10-04, AST-35)**: `scripts/check_report_citations.py` + `tests/test_check_report_citations.py` + paso en `ci.yml`/`release.yml` — **2 criterios**: toda cita con forma de SHA (fail cerrado: hex 7..40, incl. decimales) debe **resolver** (`git cat-file`) o estar **anotada** (sufijo `@ws`/`@bundle`/`@nocommit` o entrada en `DECLARED_CITATIONS` con clase/causa). `checkout` con `fetch-depth: 0` (la historia completa es precondición del gate). Entregado por el rol DevOps desde el workspace de Paperclip (rama `paperclip/review-2026-09-25`, rango `7d29844..9fb57bd`), integrado en main con resolución de conflicto contra el bump de actions (`checkout@v7` + `fetch-depth: 0`), trailer del primer commit normalizado a `BytIA <bytia@bytia.es>` al aplicar. CI verde sobre `5e19f12`. El gate es **número-cero**: jamás titular numérico por regex — inventario por clase/causa (regla de método de AST-34).
- **Tests**: **757/757 ✅** (2026-12-09, `pytest` global —incluye `src/tests/`—; `pytest tests/` = 731; Arch y contenedor `ubuntu:26.04` sin root; CI `ubuntu-26.04` verde). Suite hermética: no toca el log real del guardarraíl ni hereda `JEVAL_MODE`/`EXTRA_BINARIES` del `~/.bytia-kode/.env` local (fixtures autouse en `tests/conftest.py`).
- **Hotfix 2026-09-16** (`3a1b9ee`): failover vivo — pin solo en F3 (guard `_provider_sync`), router pineable de nuevo (`list_pinnable()`; F3→primary pina el router). 2 bugs HIGH hallados por OpenCodeReview revisando `ae97b37`. Detalle: `docs/devlog/2026-09-16.md`
- **Auto-sanado verificado (16-sep, auditoría)**: sin pin, cada chat camina desde la cabeza (`get_healthy`) y el half-open del breaker reintenta el Studio a los 60 s — se recupera solo, sin F3 ni reinicio (`test_self_heal_returns_to_chain_head_after_recovery`). Residual real: el reintento half-open puede costar un arranque en frío del Studio; el failover en-chat continúa y el mensaje no se pierde.
- **Selección directa de providers (2026-09-16)**: **F1 = modo AUTO** (pin(None), reversible desde cualquier pin) · F4 Studio · F5 Ollama · F6 Z.ai · F7 DeepSeek · F8 Router (pin manual, aviso de circuito) · F3 cicla. Resuelve el "slot Auto" pendiente del re-review ocr.
- **CI**: `.github/workflows/ci.yml` — job `audit` (`uv audit --locked` sobre todo el lock, desde 2026-12-10) + validación (metadata + tests + wheel + twine). Push a main NO deploya.
- **Release**: `.github/workflows/release.yml` (AST-22) — push de tag `v*` → gates + `uv build` → `pypa/gh-action-pypi-publish` por **OIDC/Trusted Publishers** en el environment `pypi` (required reviewer = PROD GATE del Socio) → **GitHub Release automática** con notas extraídas del CHANGELOG (job `github-release`, AST-23). Cero secretos en el repo. **Fail-closed**: hasta que el Socio registre el Trusted Publisher en PyPI (owner `asturwebs`, repo `BytIA-KODE`, workflow `release.yml`, environment `pypi`), el job publish falla en el intercambio OIDC — eso es por diseño. El proceso completo, paso a paso: `RELEASING.md` (AST-23).
- **Instalación canónica (AST-22)**: `pip install bytia-kode` / `uv tool install bytia-kode` (PyPI). `install.sh` hace bootstrap de uv → instala desde PyPI → configura `~/.bytia-kode/.env`. El clone es SOLO desarrollo.
- **Lanzador**: `~/.local/bin/bytia-kode` — en **esta máquina** sigue siendo el **wrapper bash de la era clone** (143 B, 15-sep): `exec ~/Projects/BytIA-KODE/.venv/bin/bytia-kode`, y ese venv tiene el paquete en **editable** (`direct_url.json` → `"editable": true`), así que `--version` sale con SHA git (`0.8.4+91fb426`) en vez de versión pelada. Es el camino de **desarrollo**, no el canónico: en una instalación de PyPI el lanzador es el console script real (entry `bytia_kode.__main__:main`, AST-22: despacha `--bot`; AST-23: `--version` imprime `versión (+ build id)` y sale 0). Verificado 2026-10-03 — hasta hoy esta doc afirmaba que el wrapper "ya no existe", inexacto para esta máquina. Las skills vendor se re-siembran solas cuando cambia la versión instalada (`importlib.metadata`, AST-23 — antes el sello decía "unknown" en installs de PyPI y el reseed nunca disparaba).
- **Cerebro**: `~/.bytia-kode/` (config, sesiones SQLite, temas, `mcp_servers.json`)

## Sesión 2026-10-25 (S40) — plan de escalation

- **Plan**: `docs/PLAN-escalation-orchestrator-B-KODE.md` (commit `9850bc9`) — orquestación por escalamiento inspirada en GVS5H, adaptada a KODE. Incluye **Anexo C** (revisión adversarial: C1 integridad de tests, C2 privacidad manager cloud, C3 worker agéntico, C4 baseline+checkpoints, C5 F0/F5, C6 conformidad de protocolo), **C7** (orden detección→restore→verify→checkpoint, `WORKER_MAX_ITER=12`) y **C8** (tareas test-targeted no elegibles).
- **Decisiones cerradas**: worker agéntico con tools (opción B, `### CODE` fuera); manager `local` por defecto, cloud solo opt-in; F5 pareado (McNemar/bootstrap) con coste ≤3×; verificación real con tests restaurados desde el SHA base.
- **Seguridad (mismo día)**: `e6843cc` aiohttp 3.14.5 + certifi 2026.10.23 (9 alertas Dependabot resueltas por versión, pendiente re-escaneo de GitHub) + `.github/dependabot.yml`; `3e4a169` el escáner de secretos ya no marca nombres `KODE_*` de configuración (con control negativo en tests).
- **F0 completado (2026-10-25)**: 2 pasadas × 3 tareas = 30 llamadas, **30/30 conformidad** (Wilson 95% inferior **88,6%** → hacen falta **≥35** para certificar ≥90%), peor ciclo **9,72 min**, peor **19.494 tokens**, 6/6 ejecuciones 5/5 tests → **Go provisional**. **79,8% del output son `<think>`** (coste real). VRAM 21,7/24,5 GB (workers secuenciales). Informe: `~/Projects/lab/gvs5h-spike/REPORT.md`. Anexo D: R1-R9 del CTO incorporadas y cuerpo sincronizado. **Gate F1: (a) números F0 ✅, (b) R1-R9 ✅** — abierto a decisión del Socio.
- **Pendiente**: re-escaneo Dependabot · Paperclip **AST-39** (`in_review`, CTO) · decisión F1.

### F1 — escalation core (mergeado en main)

- Rama **`f1-escalation-core`** mergeada en `main` con **`--no-ff`** → merge commit **`4f7990f`** (2026-10-25), **594/594 tests**, CI verde. Tag de retorno **`pre-f1-merge`** en `6937990`.
- Módulos: `src/bytia_kode/orchestrator/{protocol,ledger,specs,prompts,runner}.py` + `EscalationConfig` en `config.py`.
- Revisiones: revisor independiente (1 Critical + 10 Important, corregidos), **Engineer** (`AST-40`: 4 Important + 8 Minor, corregidos) y **CTO APROBADO** (`AST-41`, `f9adb32`, 594/594 en venv virgen, 2026-10-25). **Mergeado en main (`4f7990f`, CI verde)**.
- **NO hay comando `/escalate`** (es F2) y el CLI de la máquina corre el venv editable de `main` → F1 no cambia el runtime actual.
- Secuencia: Engineer → fixes → CTO → tag + merge **hechos**. Siguiente: **F2** (verify real, worktree, Agent async, TUI/Telegram, jail, `patch.diff`) con los requisitos **M1-M4** del CTO (Anexo D). Sin release en PyPI hasta F2.

### F2 — integración real (mergeado en main)

- Rama **`f2-integration`** mergeada en `main` con **`--no-ff`** → merge commit **`2f68fed`** (2026-10-26), **647/647 tests**, CI verde. Tag de retorno **`pre-f2-merge`** en `578d300`.
- **`/escalate` ya disponible en el CLI** (TUI y Telegram). Requiere `KODE_ESCALATION_ENABLED=true` y, para usar el router, `LOCAL_BASE_URL=http://localhost:8080/v1` + `LOCAL_MODEL=qwen38-160k` (el default `local` apunta a Ollama/gemma4).
- **Guía de la feature**: `docs/ESCALATION.md` (requisitos, uso, estados, seguridad, config, límites, troubleshooting). README y CHANGELOG actualizados; gate de claims verde.
- T6 scratch git-worktree (R3/R4/R6/R2, fixes H1-H7 + H1 de AST-43) · T7 `verify.py` (baseline, timeout, exit 2/3/4/5 = no-ok) · T8 worker agéntico + **jail save/restore (R5)** · T9 providers + circuit → infra · T10 `/escalate` en TUI y Telegram · T11 `patch.diff` · T12 M1-M4 del CTO · T13 e2e.
- **E2E real ✅ FINAL**: repo con bug (`add` restaba) → **`done` en 1 ronda**, 5.870 tokens, 163,6 s, **patch limpio** (solo `src/calc.py`). Cierre por ground truth (tests verdes + worker solved) tras detectar 4 rondas `budget` con el patch ya correcto.
- Revisiones del Engineer (AST-43): 2 rondas, NO APROBADO → **H1-H4 + R2-1 + R2-M1 cerrados** (`f4fc6a8`, `dde5947`). Pendiente su re-revisión del HEAD.
- **Mergeado y release `0.9.0`** (tag `v0.9.0`): F1+F2, `/verify`, `/init`+`/memory`, autocompletado, imports `@ruta` y fix del panel de herdr. **Publicado en PyPI** (OIDC, aprobación del Socio) + GitHub Release. Worktrees `kode-f1`, `kode-f2` y `kode-tui` limpiados; ramas de trabajo borradas (los commits viven en `main` y en los tags `pre-f1-merge`/`pre-f2-merge`).

### Cierre de sesión — 2026-12-09

- **CI en rojo desde ≥2-nov, arreglada** (`1307cf6`): el runner pasó a Ubuntu 26.04, donde `/usr/bin/ls` → `/usr/lib/cargo/bin/coreutils/ls`, y T1-8 solo admitía destinos bajo `/usr/bin`/`/usr/local/bin` → 18 tests rojos. Reescrita por **propiedad de root** (`_resolve_system_binary`, `_is_root_controlled`); cierra además dos agujeros que había en `main` (enlace `./ls → python3` del repo y binario plantado en un `/usr/local/bin` del usuario). Revisión adversarial D en dos rondas (DeepSeek + MiMo): actas en `~/Work/kode-t18-binarios-20261209{,-r2}/`.
- **Limpieza** (`33352f3`): fuera `_DANGEROUS_PATTERNS` (código muerto) y suite hermética frente a `EXTRA_BINARIES`.
- **Release 0.9.2** (`7c95986`, tag `v0.9.2`): publicada con aprobación del Socio; GitHub Release con las notas del CHANGELOG (que ahora recoge también las 3 entradas del 15-nov que faltaban).

### Sesión 2026-12-09 — TUI: el system prompt declara el motor real

- **Hallazgo** (revisión de `tui_fa3215e8`, Unsloth/Qwen4-35B-A3B): el agente no sabía qué motor lo ejecutaba y dedujo `gpt-oss-20b` del log del router. Causa: `_apply_template_vars` leía `providers._primary` y sustituía placeholders solo en `runtime_profile` (bloque inexistente en el runtime), mientras el SP empaquetado no publicaba `engine_id`.
- **Fix**: provider activo (`pinned`) + sustitución recursiva de TODO el payload; `runtime.default.yaml` v1.0.1 con `engine.*` por placeholders; línea `Active engine` y política de tools en el Workspace Context auto-inyectado; invalidación del SP cacheado al cambiar de provider; nota de eco literal de datos del Socio.
- **Verificación**: `pytest` global **757/757** (5 tests nuevos de identidad del motor; `pytest tests/` = 731). SP real con `load_config()`: `environment: Unsloth Studio`, `engine_id: unsloth/Qwen3.8-27B-GGUF`, `endpoint: :8888`, cero placeholders.
- **Ronda 2 — historial y razonamiento**: `/load` repinta historial (texto + `ThinkingBlock` colapsado + `ToolBlock`, sin el placeholder de herramientas); `Ctrl+D` alterna TODOS los bloques; preview del reasoning de 10k → 100k chars (`REASONING_PREVIEW_CHARS`); `.env` de Unsloth pasa a `unsloth/Qwen4-35B-A3B-GGUF` (local, no versionado; backup previo del 8-dic). Tests: `tests/test_tui_history.py` (4 casos).
- **Verificación ronda 2**: `pytest` global **761/761** (`pytest tests/` = 735); SP real → `engine_id: unsloth/Qwen4-35B-A3B-GGUF`.
- **Ronda adversarial D (2026-12-09)**: revisores **Anthropic Opus 5.5** y **Z.ai glm-5.4** (autor DeepSeek; ninguno es KODE/Qwen4). Informes en `~/Work/kode-tui-20261209-r2/reports/`. Veredicto **NO-GO** en ambos: 1 blocker real (sin pin, el SP declaraba el primario aunque respondiera otro provider) + majors (caché por modelo, centinelas en `/load`, Ctrl+D sin `priority`, tool errors, presupuesto de expansión, tests no herméticos). Todo corregido; delta en `~/Work/kode-tui-20261209-r2/delta.md`.
- **Re-auditoría D r3** (sesiones nuevas, modelos elegidos por el Socio: Anthropic Opus 5.5 + Z.ai glm-5.4): **NO-GO por evidencia** en ambos — faltaban tests del failover sin pin y de la caché por modelo/URL, Ctrl+D se atascaba al agotar el presupuesto, el flag de error de tool no se persistía y la cancelación se pintaba como respuesta. Informes en `~/Work/kode-tui-20261209-r3/reports/`; delta en `~/Work/kode-tui-20261209-r3/delta.md`.
- **Correcciones r3**: `is_error` persistido (columna + migración), cancelación sin centinela (razonamiento en `reasoning_content`), Ctrl+D reversible con presupuesto, normalización de model/URL vacíos, `KeyError` capturado, reset de `_used_provider`, docstrings y cadena de fallback del runtime.
- **Verificación post-r3**: `pytest` global **772/772**; `check_secrets.py --all` limpio. Commit **f6b5b65** en `main`, CI verde.
- **Release aplazada** (decisión del Socio, 2026-12-09): los cambios se acumulan en `[Unreleased]`; sin bump, tag ni publish hasta nueva orden.

### Pendientes próxima tanda (2026-12-10)

1. Verificar `save_current_session`: ¿pierde `reasoning_content`/`is_error` al re-guardar mensajes no persistidos? Es el más serio si se confirma.
2. Unificar el mapeo rol→widget entre la vista en vivo y `_render_session_history`; de paso, devolver el botón «Escuchar» al historial recargado.
3. `load_system_prompt()` es un segundo renderizador del SP sin `_apply_template_vars`: unificar o eliminar.
4. Medir el rendimiento real de la TUI (500 mensajes, 2.000 deltas) y fijar un umbral, no solo el tope teórico de 500k.
5. `msg_count`: sin lector y sin reset en `/new`, `/reset` y `/clear`.
6. Probar el `content=""` en el payload al provider (turno solo-razonamiento seguido de otro mensaje: ¿400?).
7. ~~**Decisión del Socio — JEVAL con Jev caído.**~~ **Mecanismo hecho (2026-12-10)**: `JEVAL_ON_ERROR=block` hace que `enforce` falle cerrado (Jev caído, timeout, respuesta sin `noul` válido o sin clave → la tool no se ejecuta). Por defecto sigue `allow`: con el Socio delante nada cambia. ~~Queda del Socio solo la activación~~ **Activado (2026-12-11, GO del Socio) en el bot de Telegram**, que es el KODE que ejecuta herramientas sin que nadie vea cada llamada: drop-in `~/.config/systemd/user/bytia-kode-telegram.service.d/20-jeval-fail-closed.conf` (`JEVAL_MODE=enforce` + `JEVAL_ON_ERROR=block`, solo ese proceso; el entorno del proceso gana al `.env` por `override=False`). La TUI sigue con el `.env` global (`enforce` + `allow`). Probado en real: llamada normal → pasa (noul 0,05); Jev forzado a timeout → bloqueada. Si algún día Paperclip lanza KODE, el mismo par de variables va en el entorno de esa ejecución. Origen: regla 4 de `agent-security-hardening` 1.1, a partir del post de Anthropic sobre equipos de agentes (claude.dev, 9-nov-2026).
8. **Antes de la 0.9.3**: ronda D sobre el cambio de `guardrail.py` (falla cerrado = cambio de seguridad), con los modelos que elija el Socio. Brief: `git diff 4f61d0d -- src/bytia_kode/guardrail.py tests/test_jeval_guardrail.py`.
9. **Decisión del Socio — extras sin código.** `[memory]` (sentence-transformers, faiss → torch con CUDA) y `[local]` (llama-cpp-python, que compila en cada instalación) no tienen ningún uso en `src/` (la memoria vectorial y la inferencia embebida siguen en el ROADMAP). Aun así traían 30 de las 31 alertas y el único aviso sin arreglo (diskcache). Opciones: mantenerlos (hoy los cubre el smoke y el audit) o quitarlos de `pyproject.toml` hasta que exista la función que los use. Quitarlos cambia lo que se publica en PyPI (`pip install bytia-kode[memory]` dejaría de instalar nada extra), por eso no se ha tocado.

### Sesión 2026-12-11 — PRs de Dependabot, smoke de `[memory]` y JEVAL activado en el bot (GO del Socio: «fusiona, revisa, activa y soluciona»)

- **#18 (grupo menor/parche)** fusionado: solo `uv.lock`; 10 versiones suben y ninguna baja. Probado con su lock exacto en un worktree aparte: 788 tests. Al fusionarlo, `Dependency Graph` corrió y las 31 alertas quedaron en `fixed` (22:56Z). **0 alertas abiertas.**
- **llama-cpp-python 0.3.19 → 0.3.38 llegó con #18**, aunque AST-37 decía «APLAZAR». No lo vi antes de fusionar. Impacto nulo: el extra `[local]` no tiene ningún uso en el código, y las dos versiones solo publican sdist (el mismo perfil de instalación, según el propio AST-37). Se acepta. La re-evaluación del 2027-01-06 sigue en pie para decidir CUDA o CPU cuando exista la función.
- **Smoke del extra `[memory]`** (`725aa8f`, condición de AST-37 para saltar a sentence-transformers 6): `scripts/smoke_extra_memory.py` + `.github/workflows/extras-smoke.yml`. Probado verde con st 5.6.1 y con 6.3.0, rojo sin el extra. En la CI, la instalación tarda unos 30 s.
- **#17 twine 7 y #15 sentence-transformers 6** fusionados. Dependabot no respondió a `@dependabot rebase` (15 min sin job), así que junté los dos sobre `main` en un worktree: 788 tests, `uv audit` limpio, smoke `[memory]` verde con st 6.3.0 + faiss 1.16.1, y `twine check` de la rueda con twine 7 PASSED. Con el twine 6.2.0 de antes daba **ERROR** (Metadata 2.5). El `uv.lock` de `main` tras fusionar es byte a byte el que se probó.
- **Bot de Telegram**: JEVAL falla cerrado (ver pendiente 7). Además, el drop-in `30-graceful-stop.conf` sube `TimeoutStopSec` a 30 s, porque Omarchy pone 2 s a todos los servicios de usuario (`/etc/systemd/user.conf.d/10-faster-shutdown.conf`). El primer restart mató el bot con SIGKILL a mitad del apagado. python-telegram-bot confirma a Telegram los mensajes procesados con una última llamada al parar (`_updater.py`, `_get_updates_cleanup`); si lo matan antes, el último mensaje puede volver a entrar. El segundo stop, ya con margen, tardó 1,1 s. Los drop-ins no van en dotfiles: el whitelist no cubre `.config/systemd`; los cubre el backup del home.
- **Avisos de pytest que quedan, a propósito**: (1) pytest-asyncio 1.5 pide fijar la opción de ámbito del bucle de eventos de los fixtures async (`asyncio_default_…_loop_scope`; aquí abreviada por la misma razón). La suite no tiene fixtures async, así que no cambia nada, y el nombre de la opción (más de 30 caracteres) dispara el escáner de secretos de la CI: no compensa aflojar el gate. (2) `anyio` usa `CallSpec2`, que desaparece en pytest 10: es de anyio, no nuestro.

### Sesión 2026-12-10 — dependencias y JEVAL fail-closed (GO del Socio: «solucionar definitivamente y profesionalmente»)

- **Origen**: al hacer push, GitHub avisó de 31 alertas de Dependabot (1 alta msgpack, 30 filelock). `uv audit` encontró 32: la de más es diskcache, sin versión corregida. **Causa de proceso**: el PR de seguridad #13 (msgpack) llevaba abierto desde el 2026-11-02, y `dependabot.yml` usaba el ecosistema `pip`, que no toca `uv.lock`.
- **Corrección de lo dicho en la sesión anterior**: msgpack **no es de runtime**. Llega solo con `textual-dev` (dev). filelock llega solo con el extra `[memory]`. Dependabot etiqueta todo el `uv.lock` como «runtime».
- **Lock**: msgpack 1.2.2 → 1.2.4 y filelock 4.2.4 → 4.4.2. Nada más cambia (`uv lock --upgrade-package`). filelock 4.4.2 probado con el `WeakFileLock` de huggingface-hub 1.8.0 en Python 3.11.
- **CI**: job `audit` → `uv audit --locked` (uv 0.13.13 fijo; el comando es experimental). **Probado en los dos sentidos**: con el lock viejo, rc=1 y 31 avisos; con el nuevo, rc=0. Excepción `--ignore-until-fixed PYSEC-2026-2447` (diskcache vía `llama-cpp-python` del extra `[local]`; KODE no importa `llama_cpp`): caduca sola cuando haya arreglo.
- **Dependabot**: `pip` → `uv`, con menores y parches agrupados en un PR semanal. Al primer pase abrió los PR #14-#17. El **#14 bajaba ptb de 22.8 a 22.1** para poder subir `httpx` a 0.29 (ptb 22.8 exige `httpx<0.29`), así que se ignora `httpx>=0.29` hasta que una ptb lo admita. **Revisar ese `ignore` cuando llegue un PR de ptb.** También se ignoran las mayores de `mcp` (tope deliberado, PR #11) y se quita la etiqueta `security`, que no existía. Mayores pendientes de revisión: #15 sentence-transformers 6 (extra `[memory]`) y #17 twine 7 (dev).
- **JEVAL**: `JEVAL_ON_ERROR` (ver pendiente 7). Además, una respuesta sin `noul` o con `NaN` ya no cuenta como «segura»: lo encontré en la revisión en frío de mi propio cambio. 16 tests nuevos; con el `guardrail.py` anterior fallan 11.
- **Verificación**: `pytest` global **788/788**; los 5 gates de la CI en verde en local; `check_secrets.py --all` limpio.
- **Las 31 alertas siguen «open» en GitHub, pero están corregidas** (comprobado a las 21:3x). El job de seguridad de Dependabot (21:26, `4f98f8a`) dice «No update needed for filelock 4.4.2 / msgpack 1.2.4». Las alertas salen del grafo de dependencias, y el job interno que lo actualiza (`Dependency Graph`, «Graph Update: uv in /») **no se ejecutó** en este push; el último fue el 9-dic. Antes se ejecutaba en cada push que cambiaba el lock; la diferencia esta vez es que el mismo push cambió `dependabot.yml`. **Se cierran con el próximo push que cambie `uv.lock`** (por ejemplo, fusionar el #18): comprobarlo entonces con `gh api 'repos/asturwebs/BytIA-KODE/dependabot/alerts?state=open' --jq length` = 0. No rehacer la corrección. El PR #13, ya sin objeto, se cerró con comentario. **Confirmado (2026-12-10 22:56Z)**: el push de #18, que solo cambiaba `uv.lock`, sí lanzó `Dependency Graph` y las 31 alertas pasaron a `fixed` en un minuto.
- **Pendiente**: el botón "Escuchar" no se recrea en el historial recargado (deliberado, para no duplicar audio).
- **Reproducir la CI en local**: kit en `~/Work/kode-t18-binarios-20261209/ci-u2604/` (Dockerfile + `LEEME.md`).
- **Sin soporte, documentado**: agente como root, `/usr/bin` escribible por grupo (falla cerrada), NixOS/Guix/`/bin` no fusionado, multicall por enlace simbólico.
- **Decidido (Socio, 9-dic)**: `422a368` y `a6f165e` se quedan con su trailer `Claude Code <noreply@anthropic.com>` — no merece un force-push a `main`. No reproponerlo.

### Cierre de sesión — 2026-10-26

- **PyPI 0.9.0 y 0.9.1 publicados** (OIDC + aprobación del Socio). `0.9.1` verificado en venv limpio: `bytia-kode --version` → `0.9.1+394779c`. La ficha de PyPI 0.9.1 lleva el README corregido.
- **Release 0.9.1** (`394779c`): README verdadero (cadena, pin, árbol, enlaces absolutos) + CI con `setup-python`/`setup-uv` v7 y `release.yml` arreglado. PR #11 (mcp `<3`) cerrado con motivo: cap deliberado.
- **README corregido** (`bd8a9ad`): cadena real (Unsloth → Ollama → nube; router bajo demanda), pin F1/F3/F4-F8, árbol `orchestrator/` y enlaces absolutos para PyPI.
- **GitHub**: `SECURITY.md` añadido; topics + homepage; PR #8 (aiohttp) cerrado por obsoleto; #9 (setup-python v7) y #10 (setup-uv v7) mergeados; **#11 (mcp `<3`) abierto** — el cap `<2` es deliberado, no mergear sin tests del extra.
- **Lección (ruleset)**: `required_status_checks` en un ruleset bloquea **también los pushes directos** a main (el check solo existe después del push: huevo y gallina). Añadido y **revertido**; `protect-main` queda en `deletion` + `non_fast_forward`.
- **Secret scanning**: `non-provider patterns` y `validity checks` **no configurables por API en este repo** (el PATCH los ignora); push protection ya activo. Si se quieren, se activan desde Settings → Code security (requiere GHAS).
- Suite: **688/688**. Gates del release: verdes.

## Arquitectura en 30 segundos

```
src/bytia_kode/
├── tui.py        # BytIAKODEApp (Textual). ActivityIndicator.set_status = choke point de estados
├── agent.py      # loop agéntico
├── providers/    # multi-provider + failover local-first + circuit breaker
├── mcp/          # cliente MCP (Adapter sobre Tool registry)
├── herdr.py      # puente herdr: auto-reporte al panel de agentes del multiplexor
├── session.py    # persistencia SQLite de sesiones
├── skills/       # loader de skills
└── telegram/     # bot (--bot)
```

## Integración herdr (2026-09-15, commit bc24e04)

Si corre en un pane de herdr (`HERDR_PANE_ID`), el TUI se auto-reporta al panel
de agentes del multiplexor (label `bytia-kode`, estados working/idle/blocked).
También ancla el id de sesión activa (`--agent-session-id`, re-ancla en /load
y /new) — herdr 0.8.2 lo acepta pero aún no lo expone (forward-compatible).
Kill-switch: `BYTIA_KODE_HERDR=0`. Detalles y gotcha del parser CLI 0.8.2
(positional antes que opciones): docstring de `src/bytia_kode/herdr.py`.

## Decisiones vivas

- **Cadena auto v3 (2026-09-15 noche, `ae97b37`)**: `unsloth(Studio bandeja) →
  local(ollama) → fallback(z.ai) → deepseek`. El ROUTER (:8080) es **BAJO DEMANDA**:
  fuera del walk de failover — no se auto-despierta nunca; solo pin manual (F3) o
  último recurso si TODO caído. El sondeo lee su catálogo (GET /v1/models no carga
  modelo) para tener el preset listo en la demanda. Evolución: v2 (`27934dc`) puso
  primary primero; el Socio migró a Studio-en-bandeja (autostart + idle-unload 300s)
  y pidió que el router no cargue solo. `active_provider` inicial = 1º de la cadena.
- **Estados → herdr**: `ready→idle`, `thinking/tool/skill→working`. Aún no hay
  prompt de aprobación nativo → `blocked` soportado en el mapa pero sin emisor.
- **CLI de herdr, no socket**: interfaz pública estable > protocolo interno.
- venv con `uv`; tests con pytest; estilo: docstrings/comentarios en español.

## Pendiente (próxima sesión)

- MCP (v0.8.0) — **WIP / experimental, NO feature de la release** (decisión del Socio, 2026-09-27):
  la optional dep **`[mcp]` YA existe** en `pyproject.toml` (`mcp>=1.28.1,<2`),
  y con ella instalada `import bytia_kode.mcp` **cae al stub** en lugar de romper
  (fix de la issue hermana **O0-B / AST-12**, commit `5537803`, cerrada +
  smoke de extras `[mcp]` en CI). Quedan pendientes `mcp/manager.py` lifecycle,
  wiring bootstrap en agent+tui y `McpTool.execute()` (`TODO(human)`).
  La TUI no depende del paquete mcp.
- Dependabot: ✅ **36 vulns cerradas (2026-09-15)** y **9 cerradas por versión (2026-10-25: aiohttp 3.14.5, certifi 2026.10.23)** — verificar el re-escaneo de GitHub (la API aún marcaba `open` con rangos `<3.14.4` / `<2026.10.19`, ya satisfechos). Automatizado desde hoy con `.github/dependabot.yml`.
- **Registro de deuda de dependencias (AST-37, 2026-10-06)** — evaluación formal de
  los mayores abiertos, sin tocar deps; informe completo con fuentes en
  `reports/AST-37-majors-deps-20261006.md`. Recomendaciones: **twine 7.0.0 SUBIR**
  (6.2.0 rompe `twine check` contra Metadata 2.5 — verificado sobre la wheel 0.8.4;
  CI ya usa 7 vía `uvx`), **sentence-transformers 6.1.0 SUBIR** en el mismo re-lock
  (floors ya satisfechos por el lock: transformers 5.17/hub 1.8/torch 2.14; extra
  sin uso hoy — cap 5.x interino por línea sin smoke del extra `memory`),
  **faiss-cpu 1.15.1 SUBIR** (wheels cp310-abi3, sin knock-on),
  **llama-cpp-python 0.3.36 APLAZAR** (sdist-only, compila cada install; renombres
  C API del vendor ggml-org; re-evaluar al abrir la feature de inferencia embebida
  o 2027-01-06). `mcp<2` cap deliberado intacto (motivo en el bloque Dependabot de
  arriba). Ejecución, si procede: issue única de re-lock decidida por el Socio.
- Emisor de estado `blocked` cuando exista flujo de aprobación de tools
- Upstream herdr: que exponga/persista sesiones self-reported (hoy las traga)

## Telegram bot (2026-09-15, servicio activado por el Socio)

- **Servicio**: `bytia-kode-telegram.service` (systemd USER, enabled — arranca al
  boot vía Linger). Activo y polleando (`api.telegram.org` ESTABLISHED, 0 restarts).
- **Invocación correcta**: `.venv/bin/python -m bytia_kode --bot` — el binario del
  venv (`bytia-kode`) apunta a `tui:run_tui` e IGNORA argv (por eso `--help` lanza
  la TUI). Un solo poller: lanzar `--bot` a mano en otra máquina/proceso da 409.
- Token + allowed_users en `~/.bytia-kode/.env` (600). PATH del unit incluye shims
  mise + `~/.local/bin` (tools del agente).

## Gotchas

- **Bump de versión en el clon editable ⇒ `uv sync` obligatorio**: `--version` lee la versión del `dist-info` **instalado**, no del `pyproject.toml` del árbol. Si bumpeas y no re-sincronizas el venv, el gate de claims del README se pone rojo (`--version` imprime la vieja) y bloquea el commit. Pasó al preparar v0.8.5 (2026-10-03). En CI no ocurre porque reinstala el paquete en cada corrida. Si `uv sync` no basta, el síntoma es siempre el mismo: `ls .venv/lib/python3.*/site-packages/bytia_kode-*.dist-info`.
- `git pull` antes de trabajar: otras sesiones de Claude pueden commitear en paralelo (ha pasado).
- El parser del CLI `herdr` 0.8.2 exige `<PANE_ID>` antes que las `--opciones`.
- `scripts/check_secrets.py` escanea el árbol completo en CI: los nombres de config `KODE_*` con valor corto están exentos (`CONFIG_VAR_PATTERN`); un valor de alta entropía sigue marcándose aunque vaya tras un nombre `KODE_`.
