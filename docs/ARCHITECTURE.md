# Arquitectura técnica

Documento actualizado para la release 0.8.0 (seguridad + verdad del repo; MCP sigue WIP).

## Entrada principal

- `src/bytia_kode/__main__.py`: TUI por defecto, `--bot` para Telegram.

## Interfaces

- `src/bytia_kode/tui.py` — interfaz Textual TUI (19 temas, streaming, reasoning, sesiones)
- `src/bytia_kode/telegram/bot.py` — bot con fail-secure, aislamiento por chat_id, sesiones
- `src/bytia_kode/audio.py` — TTS con `bytia-tts` (piper local, voz `es_AR-daniela-high`) — toggle play/stop, limpieza de Markdown

## Núcleo del agente

- `src/bytia_kode/agent.py`

Responsabilidades:

- mantener mensajes de conversación
- cargar la identidad constitucional empaquetada
- construir el prompt del sistema (identidad + B-KODE.md + skills + memoria)
- invocar el provider con streaming SSE y manejo de tool calls
- delegar ejecución de tool calls a `_handle_tool_calls()`
- sanitizar input del usuario (no imprimibles filtrados)
- gestionar ventana de contexto (`_manage_context()` comprime mensajes antiguos)
- buscar B-KODE.md con walk-up desde CWD
- **gestionar sesiones persistentes** (auto-save, load, list, context)

### Flujo de `chat()` (streaming)

```
validar input → registrar user msg → get_healthy() → yield provider_used → iterar:
    llamar provider.chat_stream() → yield chunks:
        ("text", delta)         → yield al TUI para render streaming
        ("reasoning", delta)    → yield al TUI para ThinkingBlock (NO se almacena en historial)
        ("tool_calls", [TC])    → acumular, ejecutar al final del chunk
    registrar assistant msg con response_text (sin reasoning tags)
    AUTO-SAVE: append user msg + assistant msg a sesión activa
    si tool_calls → _handle_tool_calls() → registrar tool results → AUTO-SAVE → continuar
excepciones → report_failure() → yield provider_used (nuevo provider) → continue con fallback
              si no hay fallback → yield error (NO se persiste en historial)
```

### Gestión de contexto

- `MAX_CONTEXT_TOKENS = 131072` (128k) — fallback cuando el router no devuelve ctx-size (para modelos GGUF con 256k)
- `_estimate_tokens()`: heurística adaptativa — chars/3.5 para contenido ASCII (>85%), chars/3 para texto mixto
- `get_router_info()`: extrae ctx-size real de los args del modelo (`--ctx-size`) vía `/v1/models`
- `_manage_context()`: cuando se supera 75% del límite, comprime los 2 mensajes más antiguos en un resumen de sistema

### B-KODE.md

Fichero de instrucciones a nivel proyecto. Se busca desde CWD hacia arriba hasta la raíz del filesystem. Si existe, se inyecta en el system prompt después de la identidad constitucional y antes del resumen de skills.

## Sesiones Persistentes

- `src/bytia_kode/session.py` — SQLite WAL-backed session store

### Diseño

Las sesiones se almacenan en `~/.bytia-kode/sessions.db` en modo WAL (Write-Ahead Logging). Este diseño fue seleccionado tras revisión de alternativas (JSON + file locking vs SQLite WAL) por:

- **Concurrencia** — WAL permite múltiples lectores y un escritor simultáneo (TUI + N workers Telegram)
- **I/O O(1)** — Solo INSERT por mensaje, nunca reescribe el historial completo
- **Durabilidad** — Transacciones ACID nativas de SQLite
- **Búsqueda** — Índices SQL para list/filter/search sin parsear archivos

### Schema

```sql
CREATE TABLE sessions (
    session_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,           -- 'tui' | 'telegram'
    source_ref TEXT,                -- chat_id para telegram
    title TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    message_count INTEGER DEFAULT 0,
    token_count INTEGER DEFAULT 0,
    model TEXT,
    is_active INTEGER DEFAULT 1
);

CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    seq_num INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT,
    tool_calls TEXT,                -- JSON serializado
    tool_call_id TEXT,
    name TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (session_id) REFERENCES sessions(session_id)
);
```

### Flujo de datos

```
Usuario envía mensaje
  → Agent.chat() añade Message(role="user") a self.messages
  → Provider responde
  → Agent.chat() añade Message(role="assistant") a self.messages
  → AUTO-SAVE: SessionStore.append_message() × 2 (user + assistant)
  → Si primer mensaje: SessionStore.update_title() (auto-título)
  → Si tool_calls: _handle_tool_calls()
    → Tool ejecutada
    → AUTO-SAVE: SessionStore.append_message() (tool result)
```

### Almacenamiento

```
~/.bytia-kode/
├── sessions.db           # SQLite database
├── sessions.db-wal       # Write-Ahead Log (auto, gestiona concurrencia)
├── sessions.db-shm       # Shared memory (auto, para lectores concurrentes)
└── skills/
```

### Conexiones

`SessionStore` usa una conexión por método (no thread sharing). Cada operación abre y cierra su propia conexión SQLite. Esto elimina problemas de concurrencia sin necesidad de locks a nivel de aplicación.

## Providers

- `providers/client.py` — cliente HTTP async (httpx) con streaming SSE, `list_models()` y `get_router_info()`
- `providers/manager.py` — gestión de provider primario, fallback y local con `list_available()` y `set_model()`

### Streaming SSE

`chat_stream()` consume el endpoint `/v1/chat/completions` con `stream=True`. Yield tuples:

| Tipo | Contenido | Origen |
| --- | --- | --- |
| `("text", str)` | Delta de texto visible | `choices[0].delta.content` |
| `("reasoning", str)` | Delta de razonamiento | `choices[0].delta.reasoning_content` (DeepSeek) o `.reasoning` (Gemma 4) |
| `("tool_calls", [ToolCall])` | Tool calls completadas | Acumuladas por índice SSE |

### Circuit Breaker (`providers/circuit.py`)

Cada provider tiene un `CircuitBreaker` asociado con 3 estados:

| Estado | Significado | Tráfico |
|--------|------------|---------|
| CLOSED | Funcionando normalmente | Permitido |
| OPEN | Provider caído | Bloqueado |
| HALF_OPEN | Probando recuperación | 1 petición permitida |

**Flujo:**
1. `ProviderManager.get_healthy(preferred)` recorre la priority order completa desde el inicio (primary → fallback → local). Esto permite que circuits en HALF_OPEN se prueben automáticamente en cada nueva petición.
2. Si el provider falla → `report_failure()` → threshold (3 fallos) → circuit OPEN
3. Tras 60s → HALF_OPEN → siguiente petición lo prueba → éxito=CLOSED / fallo=OPEN
4. Si todos los circuits están OPEN → se usa `preferred` como último recurso
5. Dentro de una petición, si el provider falla → exception handler cambia al siguiente provider de la cadena que no haya fallado ya en ese turno → `yield ("provider_used", new_provider)` para notificar al TUI

### Switching

`F3` en la TUI alterna entre providers configurados. El provider activo determina a qué endpoint se envían los mensajes. Al cambiar, la ActivityIndicator se actualiza dinámicamente.

## TUI (Textual)

### Composición de widgets

```text
compose():
  Header (show_clock=True)
  VerticalScroll (#chat-area)
    → Banner (Panel ASCII)
    → Info line (B-KODE status, versión)
    → ChatMessage widgets (user/assistant/tool/error)
    → ThinkingBlock widgets (razonamiento colapsable)
    → ToolBlock widgets (ejecución de tools colapsable)
    → System messages
  ActivityIndicator (estado + modelo + contexto)
  Horizontal (#input-area)
    → PromptTextArea (#input-field)
    → Button (#send-button)
  Footer (solo "Menu (Ctrl+P)")
```

### Widgets custom

| Widget | Función |
| --- | --- |
| `ChatMessage` | Mensaje con Panel temático (user=secondary, assistant=accent, tool=warning, error=error) |
| `ThinkingBlock` | Razonamiento colapsable. Click o Ctrl+D para toggle. `can_focus = True`. |
| `ToolBlock` | Ejecución de tools colapsable. Muestra nombre y output. Click para toggle. Color coding: ✅ verde / ❌ rojo. |
| `ActivityIndicator` | Barra de estado: `● Ready | provider | model | ctx ~Xk/Yk`. Polling cada 5s. Estados: Thinking (◐), Tool (⚙), Ready (●). |
| `CommandMenuScreen` | Modal con ListView de comandos. Se abre con Ctrl+P. |
| `PromptTextArea` | TextArea con `Submitted` message en Enter. |

### Sesiones en la TUI

- Al montar (`on_mount`), la TUI crea automáticamente una sesión TUI con auto-save.
- `/sessions` muestra tabla con ID, source, título, mensajes y fecha de las sesiones guardadas.
- `/load <id>` reemplaza el historial actual con los mensajes de la sesión seleccionada.
- `/new` limpia la conversación y crea una sesión nueva.
- `/reset` limpia la conversación en memoria pero no borra la sesión del disco.

## Telegram Bot

### Arquitectura

El bot mantiene un diccionario `_agents: dict[str, Agent]` donde la clave es el `chat_id` (string del user ID de Telegram). Cada usuario tiene su propia instancia de `Agent` con su propia sesión persistente.

```python
class TelegramBot:
    def __init__(self, config):
        self.session_store = SessionStore(config.data_dir / "sessions.db")
        self._agents: dict[str, Agent] = {}

    def _get_agent(self, chat_id: str) -> Agent:
        if chat_id not in self._agents:
            session_id = f"telegram_{chat_id}"
            if self.session_store.get_metadata(session_id):
                agent = Agent(self.config)
                agent.load_session_by_id(session_id)  # Resume sesión existente
            else:
                agent = Agent(self.config)
                agent.set_session(source="telegram", source_ref=chat_id)  # Nueva sesión
            self._agents[chat_id] = agent
        return self._agents[chat_id]
```

### Seguridad

- **Fail-secure**: sin `allowed_users` configurado, todo se deniega.
- **Aislamiento**: cada `chat_id` tiene su propia sesión e historial.
- **Acceso cruzado**: el modelo puede usar `session_list(source="telegram")` para acceder a sesiones de Telegram desde la TUI.

### Panic Buttons (v0.6.0)

Cancelación de dos niveles:

| Nivel | TUI | Telegram | Mecanismo |
|-------|-----|----------|-----------|
| Interrupt | `Escape` | `/stop` | `threading.Event` → stream loop break |
| Kill | `Ctrl+K` | `/kill` | interrupt + subprocess.terminate/kill + cleanup |

Implementado via `Agent._cancel_event` (threading.Event) y `Agent._active_subprocess` para kill del proceso activo.

## Tools

- `tools/registry.py` — registro y ejecución de tools
- `tools/session.py` — tools de sesión (session_list, session_load, session_search)
- Tools actuales (12 nativas + N MCP): `bash`, `file_read`, `file_write`, `file_edit`, `web_fetch`, `read_context`, `grep`, `glob`, `tree`, `session_list`, `session_load`, `session_search` + tools dinámicas desde servidores MCP

### Seguridad de tools

- **BashTool**: allowlist de **24** binarios (`ls`, `pwd`, `echo`, `git`, `grep`, `find`, `mkdir`, `rmdir`, `touch`, `mv`, `cp`, `rm`, `wc`, `date`, `chmod`, `df`, `du`, `head`, `tail`, `rg`, `bat`, `eza`, `tokei`, `shellcheck`) — fuente de verdad: `_DEFAULT_BINARIES` en `src/bytia_kode/tools/registry.py`. **Recorte de seguridad (T1, oleada O1)**: `python`, `python3`, `pip`, `pip3`, `uv`, `curl`, `wget`, `scp`, `ssh`, `wsl` fueron **eliminados** de la allowlist (antes 34 binarios = RCE por diseño vía `python -c` o alias `!` de git). Capas adicionales: `_INTERPRETER_BINARIES` mantiene bloqueadas las flags de ejecución `-c`/`-m` **y la familia de flags de programa inline** (ronda F, post-merge: `-e`/`-E` y bundles como `-ne`, php `-r`, node `-p`/`--eval`/`--print`, gawk `--source` — `_is_inline_program_flag`) aunque un operador re-habilite un intérprete vía `EXTRA_BINARIES`; para `awk`/`gawk` el programa **posicional** (sin flag) también se rechaza y se exige `-f <fichero>` escrito con las tools auditadas (`_awk_positional_program`). `_resolve_system_binary()` decide qué binario se ejecuta (T1-8; amenaza: un repo malicioso, con el agente como usuario sin privilegios): un nombre sin barra se busca solo en las entradas del `PATH` que son `/usr/bin` o `/usr/local/bin` (`_SYSTEM_BIN_DIRS`) controladas por root; en uno con barra, el directorio del fichero, con los enlaces resueltos, tiene que ser uno de ellos —un `./git` commitado o un enlace `./ls → /usr/bin/python3` no sobreviven—; root tiene que controlar de punta a punta el directorio de la entrada y el destino final (`_is_root_controlled()`: dueño root y sin escritura de grupo u otros en ellos ni en ningún directorio por encima), lo que impide plantar un binario en un `/usr/local/bin` escribible y admite destinos que la distro lleva a otra ruta (Ubuntu 26.04: `/usr/bin/ls → /usr/lib/cargo/bin/coreutils/ls`); y el destino no puede estar dentro del workspace. Se ejecuta el destino ya resuelto: lo comprobado es lo ejecutado. Límites: como root esta capa no se sostiene; un directorio del sistema escribible por grupo u otros no se usa (falla cerrada); sin soporte para sistemas cuyas utilidades no están en esos dos directorios (NixOS, Guix, `/bin` no fusionado) ni para multicall alcanzados por enlace simbólico (estilo busybox). Ejecuta con `asyncio.create_subprocess_exec` (sin `shell=True`). Directorio de trabajo confinado al workspace. **Validación de operadores shell**: `_validate_command_safety()` rechaza `|`, `&&`, `||`, `>`, `>>`, `<<`, `;`, `$()`, backticks antes de la ejecución. Estos operadores no se interpretan por `subprocess.exec` y se pasan como argumentos literales al binary, causando resultados catastróficos (ej: heredoc roto → decenas de directorios basura). El LLM recibe mensaje de error con guidance para usar `file_write`/`file_edit` y llamar a `bash` múltiples veces.
- **FileReadTool / FileWriteTool**: `_resolve_workspace_path()` impide path traversal. I/O delegado a `asyncio.to_thread` para no bloquear el event loop.
- **FileEditTool**: search/replace + create. Backup automático con timestamp. Diff unificado. `_no_match_help` con diagnósticos de partial match.
- **WebFetchTool**: HTTP GET via httpx. Solo URLs http/https. Validación de content-type (text/*, json, xml). HTML se convierte a texto plano (tag stripping). Truncation a 30k chars. Timeout configurable (15s default).
- **Session tools**: Solo lectura. Listan, buscan y cargan contexto de sesiones almacenadas.

### Tools con dependencias

Las session tools (`session_list`, `session_load`, `session_search`) necesitan acceso al `SessionStore`. Se inyectan vía constructor:

```python
class SessionListTool(Tool):
    def __init__(self, session_store: SessionStore):
        self._store = session_store
```

El `Agent` registra estas tools automáticamente en `__init__` después de crear el store.

## MCP Client (WIP en v0.8.0 — stub declarado, no feature)

- `mcp/config.py` — configuración de servidores MCP
- `mcp/client.py` — transporte stdio con `AsyncExitStack`
- `mcp/tool.py` — puente Adapter Pattern (MCP → Tool)
- `mcp/manager.py` — lifecycle manager (pendiente)

### Arquitectura: Adapter Pattern

MCP tools se registran como instancias de `McpTool` (subclase de `Tool`) en el `ToolRegistry` existente. El agente nunca distingue entre tools nativas y MCP — mismo `execute()`, mismo `ToolResult`, mismas `ToolDef`.

```
~/.bytia-kode/mcp_servers.json  →  McpManager  →  McpClient (stdio)
                                      ↓
                                  McpTool (Tool subclass)
                                      ↓
                                  ToolRegistry.register()
```

### Configuración

Archivo: `~/.bytia-kode/mcp_servers.json` (formato compatible con Claude Code):

```json
{
  "mcpServers": {
    "codegraph": {
      "command": "python",
      "args": ["-m", "codegraph", "serve"],
      "env": {"CODEGRAPH_PATH": "/path/to/project"},
      "timeout": 60
    }
  }
}
```

Ausencia del archivo = sin MCP (safe default). `disabled: true` para deshabilitar sin eliminar.

### Tool Naming

Prefijo `mcp__{server}__{tool}` (ej: `mcp__codegraph__search`). Evita colisiones con tools nativas y sigue la convención de Claude Code.

### Lifecycle: AsyncExitStack

El SDK MCP usa async context managers (`stdio_client`, `ClientSession`). `McpClient` los gestiona via `AsyncExitStack` — se mantienen vivos durante toda la sesión y se cierran ordenadamente en `stop_all()`.

### Seguridad

- **Entorno heredado + overrides**: child processes heredan `os.environ` completo + config overrides (necesario para WSL2, venvs, CUDA)
- **Sin shell**: `anyio.open_process([command, *args])` directo
- **Timeouts**: 10s connect, 30s tool call (configurable)
- **Output truncation**: 50,000 chars (mismo límite que BashTool)
- **Graceful degradation**: server caído = tools unavailable, agente sigue funcionando

### Soft Dependency

`mcp` SDK es dependencia opcional (`[mcp]` en `pyproject.toml:46`, `mcp>=1.28.1,<2`).

- **Sin SDK:** `mcp/__init__.py` no importa `mcp.client.stdio` → `_MCP_AVAILABLE = False` y exporta un stub `McpManager` con métodos vacíos.
- **Con SDK:** `mcp/__init__.py:17-28` intenta `from bytia_kode.mcp.manager import McpManager` dentro de un `try/except ModuleNotFoundError`. Como `manager.py` sigue en WIP y **no está shipped**, el import **cae al mismo stub** con un `logger.warning` — `import bytia_kode.mcp` **sobrevive** con el extra `[mcp]` instalado (fix de la issue hermana **O0-B / AST-12**, commit `5537803`). Un smoke de ese extra está en `.github/workflows/ci.yml` ("Smoke test [mcp] extra").

El agente funciona normalmente con solo tools nativas.

---

### Herramientas de Exploración Nativas (v0.6.0)

Tres tools nativas en Python que no dependen de bash:

- **GrepTool** — Búsqueda regex en archivos con glob filter. Cap: 200 matches, 1MB archivos.
- **GlobTool** — Pattern matching con `pathlib.glob`. Cap: 500 resultados.
- **TreeTool** — Jerarquía de directorios con tamaños. Cap: 300 líneas.

Todas usan `_resolve_workspace_path()` para sandbox y `asyncio.to_thread()` para I/O no bloqueante.

## Skills

- `skills/loader.py` — carga, búsqueda y gestión de skills con arquitectura de capas

Skills son procedimientos reutilizables almacenados como archivos SKILL.md con frontmatter YAML (compatible agentskills.io).

### Arquitectura de Capas

```
~/.bytia-kode/skills/
├── bytia/      # ~/bytia/skills/ (si existe) — prioridad más alta
├── user/       # Skills propias del usuario — writable
└── vendor/     # Skills core incluidas con KODE — read-only
```

| Capa | Prioridad | Writable | Descripción |
|------|-----------|----------|-------------|
| `bytia/` | 1 (más alta) | No (symlink) | Ecosistema BytIA compartido |
| `user/` | 2 | Sí | Skills propias del usuario |
| `vendor/` | 3 (más baja) | No | Skills core de KODE |

Capas superiores sobrescriben las inferiores con el mismo nombre.

### Vendor Skills (Core)

KODE incluye por defecto:
- `bytia-constitution/` — Identidad y valores BytIA OS
- `bytia-memory/` — Gestión de memoria entre sesiones
- `skills-manager/` — Gestión del sistema de skills
- `graphify/` — Knowledge graphs de código

Located in: `src/bytia_kode/vendor/skills/`

### Capacidades Actuales

- `load_all()`: escanea capas en prioridad (bytia > user > vendor)
- `save_skill()`: crea nueva skill en user layer con frontmatter auto-generado
- `get_relevant(query)`: búsqueda por scoring (trigger +3, description +2, content +1)
- `verify_skill()`: marca como verificada (copia a user layer si es vendor)
- `skill_summary()`: genera resumen para inyección en system prompt
- `get_skill_info()`: inspecciona skills y capas cargadas
- `configure_layers()`: crea estructura vendor/user si no existe

**Evolución prevista (v0.8.0):**

Las skills pasarán de instrucciones estáticas a unidades autónomas:
- **Tools dinámicas**: scripts en `skills/<name>/scripts/` auto-registrados como tools
- **Sub-agentes**: skill con SP propio que se ejecuta como agente dedicado
- **Skills Hub**: distribución desde repos GitHub
- **`write_skill` tool**: el agente crea skills programáticamente

---

## Stack Técnico (dependencias externas)

Librerías y frameworks que usamos, no creamos. Versión mínima según `pyproject.toml`.

### Core runtime

| Paquete | Versión | Uso en BytIA KODE |
| --- | --- | --- |
| [Python](https://python.org) | >=3.11 | Runtime principal |
| [uv](https://docs.astral.sh/uv/) | latest | Gestión de env, deps, build y tool install |
| [Hatchling](https://hatch.pypa.io/latest/) | latest | Build backend (`pyproject.toml`) |

### HTTP / Async

| Paquete | Versión | Uso |
| --- | --- | --- |
| [httpx](https://www.python-httpx.org/) | >=0.28 | Cliente HTTP async para providers OpenAI-compatible. Streaming SSE. |
| [anyio](https://anyio.readthedocs.io/) | >=4.13 | Backend async (dependencia de httpx). |

### TUI / Terminal

| Paquete | Versión | Uso |
| --- | --- | --- |
| [Textual](https://textual.textualize.io/) | >=8.2.1 | Framework TUI. App, Screens, Widgets, CSS, reactive, bindings. |
| [Rich](https://rich.readthedocs.io/) | >=14.0 | Renderizado: Markdown, Panel, Table, Syntax, Text, Box. Usado por Textual internamente. |

### Data / Config

| Paquete | Versión | Uso |
| --- | --- | --- |
| [Pydantic](https://docs.pydantic.dev/) | >=2.11 | Validación y serialización. `Message`, `ToolDef`, `ToolCall`, `ToolResult`. |
| [PyYAML](https://pyyaml.org/) | >=6.0 | Parseo de `bytia.kernel.yaml` y frontmatter de skills. |
| [python-dotenv](https://github.com/theskumar/python-dotenv) | >=1.1 | Carga de `.env` (CWD + `~/.bytia-kode/.env`). |

### Telegram

| Paquete | Versión | Uso |
| --- | --- | --- |
| [python-telegram-bot](https://docs.python-telegram-bot.org/) | >=22.0 | Bot de Telegram. API async v20+. |

### Dev dependencies

| Paquete | Versión | Uso |
| --- | --- | --- |
| [pytest](https://docs.pytest.org/) | >=9.0.2 | Tests unitarios. |
| [textual-dev](https://textual.textualize.io/dev/) | >=1.8.0 | Dev tools para Textual (CSS inspector, etc.). |
| [build](https://pypa-build.readthedocs.io/) | >=1.4.2 | Build del wheel. |
| [twine](https://twine.readthedocs.io/) | >=6.2.0 | Verificación del paquete antes de publish. |

### Optional dependencies

| Grupo | Paquetes | Uso |
| --- | --- | --- |
| `local` | llama-cpp-python>=0.3 | Inferencia local con GGUF |
| `mcp` | mcp>=1.28.1,<2 | MCP client — conexión a servidores de tools externos (WIP/experimental) |
| `memory` | sentence-transformers>=4.0, faiss-cpu>=1.11 | Búsqueda semántica en memoria |

### External CLI tools

| Herramienta | Instalación | Uso |
| --- | --- | --- |
| `bytia-tts` | binario en `~/.local/bin` (**no está en PyPI**) | TTS: CLI local que invoca a piper |
| `piper` | motor TTS local | Voz `es_AR-daniela-high` (la invoca `bytia-tts`) |

---

## Limitaciones técnicas

- `safe_mode` no endurece todavía el backend.
- La memoria semántica avanzada sigue fuera de producción (requiere grupo `memory`).
- El estimador de tokens es una heurística (chars/3), no un tokenizer real.
- PromptTextArea no soporta Shift+Enter para newline (limitación de Textual).
