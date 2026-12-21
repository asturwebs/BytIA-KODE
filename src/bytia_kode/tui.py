"""BytIA KODE TUI - Theme-aware CLI interface with Textual. v4"""
from __future__ import annotations

import re
import asyncio
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from textual import work, on
from textual.app import App, ComposeResult
from textual import events
from textual.binding import Binding
from textual.containers import VerticalScroll, Horizontal, Vertical
from textual.widgets import Header, Footer, Static, TextArea, Button, ListView, ListItem, Label, Input
from textual.screen import ModalScreen
from textual.reactive import reactive
from textual.message import Message as TextualMessage
from rich.markdown import Markdown as RichMarkdown
from textual.widgets import Markdown
from rich.markup import escape
from rich.panel import Panel
from rich.text import Text
from rich.syntax import Syntax
from rich.table import Table
from bytia_kode import version_label
from rich import box

from bytia_kode.config import load_config
from bytia_kode.agent import Agent, MAX_CONTEXT_TOKENS
from bytia_kode.providers.client import Message
from bytia_kode.audio import play_speech, is_playing, stop
from bytia_kode.herdr import HerdrBridge


logger = logging.getLogger(__name__)


def _info_line(bk_present: bool) -> str:
    """Barra de estado del header: lleva el build id (vX.Y.Z+<commit>)."""
    bk = "[green]B-KODE.md[/]" if bk_present else "[dim]no B-KODE.md[/]"
    return f"  {bk} | v{version_label()} | Ctrl+P menu | Esc stop | Ctrl+K kill | /context"


BANNER_TEMPLATE = """[bold {accent}]██████╗      ██╗  ██╗ ██████╗ ██████╗ ███████╗[/]
[bold {accent}]██╔══██╗      ██║ ██╔╝██╔═══██╗██╔══██╗██╔════╝[/]
[bold {accent}]██████╔╝  ══  █████╔╝ ██║   ██║██║  ██║█████╗  [/]
[bold {accent}]██╔══██╗  ══  ██╔═██╗ ██║   ██║██║  ██║██╔══╝  [/]
[bold {accent}]██████╔╝      ██║  ██╗╚██████╔╝██████╔╝███████╗[/]
[bold {accent}]╚═════╝       ╚═╝  ╚═╝ ╚═════╝ ╚═════╝ ╚══════╝[/]
[dim italic]Identity · Resilience · Extensibility[/]
[dim italic]by AsturWebs & BytIA[/]"""

_THEME_FILE = Path.home() / ".bytia-kode" / "theme.json"
ALL_THEMES = [
    "gruvbox", "monokai", "nord", "dracula", "catppuccin-mocha", "tokyo-night",
    "atom-one-dark", "atom-one-light", "catppuccin-frappe", "catppuccin-latte",
    "catppuccin-macchiato", "flexoki", "rose-pine", "rose-pine-dawn",
    "rose-pine-moon", "solarized-dark", "solarized-light", "textual-dark",
    "textual-light",
]
LIGHT_THEMES = {"atom-one-light", "catppuccin-latte", "flexoki", "rose-pine", "rose-pine-dawn", "solarized-light", "textual-light"}
DEFAULT_THEME = "gruvbox"


def _load_theme() -> str:
    try:
        if _THEME_FILE.exists():
            t = json.loads(_THEME_FILE.read_text()).get("theme", DEFAULT_THEME)
            return t if t in ALL_THEMES else DEFAULT_THEME
    except Exception:
        pass
    return DEFAULT_THEME


def _save_theme(theme: str):
    try:
        _THEME_FILE.parent.mkdir(parents=True, exist_ok=True)
        _THEME_FILE.write_text(json.dumps({"theme": theme}))
    except Exception:
        pass


@dataclass(frozen=True)
class TuiCommand:
    """Un comando de la TUI — fuente única de /help, autocompletado y Ctrl+P."""

    name: str = ""          # token canónico ("/escalate"); "" = fila solo-tecla
    usage: str = ""         # como se muestra en /help ("/escalate <tarea>")
    description: str = ""
    key: str = ""
    menu_label: str = ""    # etiqueta en Ctrl+P (con icono); "" = fuera del menú
    menu_action: str = ""   # acción de la app que dispara el menú

    @property
    def match_text(self) -> str:
        """Prefijo de autocompletado: el usage sin placeholders <...> / [...]."""
        return " ".join(
            token for token in self.usage.split() if not token.startswith(("<", "["))
        )

    @property
    def insert_text(self) -> str:
        """Texto que se escribe al aceptar: nombre + espacio si lleva argumentos."""
        if not self.name:
            return ""
        return f"{self.name} " if self.usage.strip() != self.name else self.name


# Única fuente de comandos: /help, autocompletado y menú Ctrl+P leen de aquí.
# El orden es el del menú; las filas con name="" son atajos de tecla (sin slash).
TUI_COMMANDS: tuple[TuiCommand, ...] = (
    TuiCommand("/quit", "/quit", "Exit", "Ctrl+Q", "\u2630  Quit", "quit"),
    TuiCommand("/reset", "/reset", "Reset conversation", "Ctrl+R",
               "\u21ba  Reset conversation", "reset_conversation"),
    TuiCommand("", "", "Interrupt the running agent", "Esc",
               "\u23f8  Interrupt agent", "interrupt_agent"),
    TuiCommand("", "", "Kill a stuck agent", "Ctrl+K",
               "\U0001f6d1  Kill agent", "kill_agent"),
    TuiCommand("/new", "/new", "New session", "",
               "\U0001f4dd  New session", "new_session"),
    TuiCommand("/sessions", "/sessions", "List saved sessions", "",
               "\U0001f4c3  List sessions", "list_sessions"),
    TuiCommand("/session", "/session", "Show current session info", "",
               "\U0001f3f7  Current session info", "show_current_session"),
    TuiCommand("/load", "/load <id>", "Load session", "",
               "\U0001f4c2  Load session", "load_session"),
    TuiCommand("/escalate", "/escalate <tarea>",
               "Multi-agent orchestration on the repo (F2)"),
    TuiCommand("/verify", "/verify",
               "Verify the repo suite vs the HEAD baseline", "",
               "✅  Verify repo", "verify_repo"),
    TuiCommand("/init", "/init", "Create or update B-KODE.md for this repo", "",
               "📝  Init project (B-KODE.md)", "init_project"),
    TuiCommand("/memory", "/memory", "Edit B-KODE.md in $EDITOR", "",
               "✏️  Edit B-KODE.md", "edit_memory"),
    TuiCommand("/clear", "/clear", "Clear screen", "Ctrl+L",
               "\u2715  Clear screen", "clear_screen"),
    TuiCommand("/tools", "/tools", "List tools", "Ctrl+T",
               "\U0001f527  List tools", "show_tools"),
    TuiCommand("/skills", "/skills", "List skills", "Ctrl+S",
               "\U0001f4da  List skills", "show_skills"),
    TuiCommand("/skills save", "/skills save <name>", "Create skill"),
    TuiCommand("/skills show", "/skills show <name>", "Show skill content"),
    TuiCommand("/skills verify", "/skills verify <name>", "Mark skill verified"),
    TuiCommand("/use", "/use <model>", "Select local model", "",
               "\U0001f504  Select model", "select_model"),
    TuiCommand("/models", "/models", "List local models", "",
               "\U0001f4c1  List available models", "show_models"),
    TuiCommand("/history", "/history", "Show input history", "",
               "\U0001f4ac  Show input history", "show_history"),
    TuiCommand("/safe", "/safe", "Toggle safe mode", "Ctrl+E",
               "\u26a1  Toggle safe mode", "toggle_safe_mode"),
    TuiCommand("", "", "Toggle reasoning view", "Ctrl+D",
               "\U0001f9e0  Toggle reasoning", "toggle_reasoning"),
    TuiCommand("", "", "Cycle theme", "F2",
               "\U0001f3a8  Change theme", "change_theme"),
    TuiCommand("/workspace", "/workspace [mode]", "Show/switch workspace jail mode", "",
               "\U0001f512  Workspace mode", "cycle_workspace_mode"),
    TuiCommand("", "", "Cycle provider", "F3",
               "\u21c4  Switch provider", "switch_provider"),
    TuiCommand("", "", "Copy last code block", "Ctrl+X",
               "\U0001f4cb  Copy last code block", "copy_last_code"),
    TuiCommand("", "", "Copy last full response", "Ctrl+Shift+C",
               "\U0001f4cc  Copy last full response", "copy_last_response"),
    TuiCommand("/model", "/model", "Show model info", "Ctrl+M",
               "\u2139  Show model info", "show_model"),
    TuiCommand("/context", "/context", "Regenerate workspace context", "",
               "\U0001f4c4  Regenerate context", "regenerate_context"),
    TuiCommand("/cwd", "/cwd", "Show current directory"),
    TuiCommand("/help", "/help", "Show this help"),
)


_INIT_SECTIONS = (
    "1. Qué es el proyecto (2-3 frases).\n"
    "2. Stack y dependencias principales.\n"
    "3. Comandos: instalar, ejecutar, tests, lint/build.\n"
    "4. Estructura de directorios (solo lo relevante).\n"
    "5. Convenciones de código y gotchas reales.\n"
)

INIT_PROMPT = (
    "Crea el fichero B-KODE.md en {path}.\n\n"
    "Antes de escribir, analiza el repositorio con las tools: árbol de "
    "directorios, pyproject.toml/package.json, README, tests y CI.\n\n"
    "El fichero debe incluir, en Markdown y en español:\n"
    + _INIT_SECTIONS
    + "\nReglas: no inventes datos que no puedas verificar en el repo; si algo no "
    "está, omítelo. Sé específico y accionable (comandos y rutas exactas, nada "
    "de consejos genéricos); usa bullets bajo headings; no listes todos los "
    "ficheros ni repitas el README; máximo ~200 líneas. No modifiques ningún "
    "otro fichero. Al terminar, di qué has escrito y dónde."
)

INIT_UPDATE_PROMPT = (
    "Actualiza el fichero B-KODE.md existente en {path} (backup en {backup}).\n\n"
    "Analiza el repositorio con las tools (árbol, pyproject.toml/package.json, "
    "README, tests, CI) y lee el B-KODE.md actual antes de escribir.\n\n"
    "Conserva lo que siga siendo correcto —especialmente lo escrito a mano—, "
    "corrige lo obsoleto y añade lo que falte. Mantén las secciones:\n"
    + _INIT_SECTIONS
    + "\nReglas: no inventes datos que no puedas verificar; si algo no está, "
    "omítelo o márcalo como pendiente. Sé específico y accionable (comandos y "
    "rutas exactas, nada de consejos genéricos); usa bullets bajo headings; no "
    "listes todos los ficheros ni repitas el README; máximo ~200 líneas. No "
    "modifiques ningún otro fichero. Al terminar, resume qué has conservado, "
    "corregido y añadido."
)


def filter_commands(prefix: str) -> list[TuiCommand]:
    """Comandos cuyo texto de invocación empieza por lo tecleado.

    Sólo actúa cuando el input empieza por "/" como primer carácter. El
    matching es insensible a mayúsculas y se cierra solo al escribir
    argumentos: "/escalate " ya no casa con el prefijo "/escalate".
    """
    if not prefix or not prefix.startswith("/"):
        return []
    typed = prefix.lower()
    return [
        command
        for command in TUI_COMMANDS
        if command.name and command.match_text.startswith(typed)
    ]


def build_help_table(commands: tuple[TuiCommand, ...] = TUI_COMMANDS) -> Table:
    """Tabla de /help — misma fuente que el autocompletado y el menú Ctrl+P."""
    table = Table(title="BytIA KODE Commands", box=box.SIMPLE_HEAVY,
                  show_lines=False, padding=(0, 1), collapse_padding=True)
    table.add_column("Command", style="bold cyan", min_width=12)
    table.add_column("Description", min_width=20)
    table.add_column("Key", style="dim", min_width=8)
    for command in commands:
        # escape(): "/workspace [mode]" no es markup de Rich.
        table.add_row(escape(command.usage), escape(command.description), escape(command.key))
    return table


class ChatMessage(Static):
    def __init__(self, role: str, content: str, **kwargs):
        self.role = role
        self.msg_content = content
        super().__init__(**kwargs)

    def on_mount(self) -> None:
        self._update_content()
        self.watch(self.app, "theme", self._on_theme_many)

    def _on_theme_many(self, old_theme: str, new_theme: str) -> None:
        self._update_content()

    def _update_content(self):
        c = self.app._get_theme_colors()
        if self.role == "user":
            self.update(Panel(
                Text(self.msg_content, style=f"bold {c['secondary']}"),
                title=f"[bold {c['secondary']}]You[/]",
                title_align="left",
                border_style=c["secondary"],
                padding=(0, 1),
                expand=False,
            ))
        elif self.role == "assistant":
            self.update(Panel(
                RichMarkdown(self.msg_content),
                title=f"[bold {c['accent']}]KODE[/]",
                title_align="left",
                border_style=c["accent"],
                padding=(0, 1),
                expand=False,
            ))
        elif self.role == "tool":
            content = self.msg_content[:10000]
            if len(content) > 50:
                body = Syntax(content, "bash", theme="monokai", line_numbers=False)
            else:
                body = Text(content, style=c["warning"])
            self.update(Panel(
                body,
                title=f"[bold {c['warning']}]Tool[/]",
                title_align="left",
                border_style=c["warning"],
                padding=(0, 1),
                expand=False,
            ))
        elif self.role == "error":
            self.update(Panel(
                Text(self.msg_content, style=f"bold {c['error']}"),
                title=f"[bold {c['error']}]Error[/]",
                title_align="left",
                border_style=c["error"],
                padding=(0, 1),
                expand=False,
            ))
        elif self.role == "system":
            self.update(Text(f"  {self.msg_content}", style="dim italic"))


class CommandSuggestions(Static):
    """Popup inline de autocompletado de comandos, sobre el prompt."""

    MAX_ROWS = 6

    def __init__(self, **kwargs):
        self._matches: list[TuiCommand] = []
        self._index = 0
        super().__init__("", id="command-suggestions", **kwargs)

    def on_mount(self) -> None:
        self.display = False
        self.watch(self.app, "theme", lambda *_: self._refresh_display())

    @property
    def matches(self) -> list[TuiCommand]:
        return list(self._matches)

    @property
    def selected_name(self) -> str:
        if not self._matches:
            return ""
        return self._matches[self._index].name

    def show_matches(self, matches: list[TuiCommand], index: int) -> None:
        self._matches = list(matches)
        self._index = index
        self._refresh_display()

    def hide(self) -> None:
        self._matches = []
        self._index = 0
        self._refresh_display()

    def _refresh_display(self) -> None:
        if not self._matches:
            self.display = False
            self.update("")
            return
        self.display = True
        try:
            accent = self.app._get_theme_colors()["accent"]
        except Exception:
            accent = "#7ee787"

        # Ventana de MAX_ROWS alrededor de la selección: el popup no crece sin límite.
        start = 0
        if len(self._matches) > self.MAX_ROWS:
            start = min(max(0, self._index - self.MAX_ROWS // 2),
                        len(self._matches) - self.MAX_ROWS)
        visible = self._matches[start:start + self.MAX_ROWS]

        text = Text()
        for offset, command in enumerate(visible):
            selected = start + offset == self._index
            style = f"bold {accent}" if selected else ""
            text.append("\u25b8 " if selected else "  ", style=style)
            text.append(command.usage, style=style)
            text.append("  ")
            text.append(command.description, style="dim")
            text.append("\n")
        text.append("  up/down select · Enter/Tab apply · Esc close", style="dim")
        self.update(text)


class PromptTextArea(TextArea):
    class Submitted(TextualMessage):
        def __init__(self, text: str):
            self.text = text
            super().__init__()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._matches: list[TuiCommand] = []
        self._match_index = 0
        self._skip_next_change = False

    @property
    def suggestions_open(self) -> bool:
        return bool(self._matches)

    def _popup(self) -> CommandSuggestions | None:
        try:
            return self.app.query_one(CommandSuggestions)
        except Exception:
            return None

    @on(TextArea.Changed)
    def _on_text_changed(self, event: TextArea.Changed) -> None:
        if self._skip_next_change:
            self._skip_next_change = False
            return
        self.refresh_suggestions()

    def refresh_suggestions(self) -> None:
        """Recalcula la lista a partir del texto actual del prompt."""
        matches = filter_commands(self.text)
        if matches == self._matches:
            return
        self._matches = matches
        self._match_index = 0
        popup = self._popup()
        if popup is not None:
            if matches:
                popup.show_matches(matches, self._match_index)
            else:
                popup.hide()

    def close_suggestions(self) -> None:
        if not self._matches:
            return
        self._matches = []
        self._match_index = 0
        popup = self._popup()
        if popup is not None:
            popup.hide()

    def _move_suggestion(self, delta: int) -> None:
        if not self._matches:
            return
        self._match_index = (self._match_index + delta) % len(self._matches)
        popup = self._popup()
        if popup is not None:
            popup.show_matches(self._matches, self._match_index)

    def accept_suggestion(self) -> None:
        """Escribe el comando seleccionado y cierra la lista (sin ejecutarlo)."""
        if not self._matches:
            return
        command = self._matches[self._match_index]
        insertion = command.insert_text
        self.close_suggestions()
        self._skip_next_change = True
        self.text = insertion
        self.cursor_location = (0, len(insertion))

    def on_key(self, event: events.Key) -> None:
        if self._matches:
            if event.key == "up":
                self._move_suggestion(-1)
                event.prevent_default()
                event.stop()
                return
            if event.key == "down":
                self._move_suggestion(1)
                event.prevent_default()
                event.stop()
                return
            if event.key in ("enter", "tab"):
                self.accept_suggestion()
                event.prevent_default()
                event.stop()
                return
            # Esc lo intercepta el App (binding priority) y cierra la lista allí.
        if event.key == "enter":
            event.prevent_default()
            event.stop()
            self.post_message(self.Submitted(self.text))


class ActivityIndicator(Static):
    """Dynamic status bar showing agent state and context usage."""

    def __init__(self, **kwargs):
        self._status = "ready"
        self._detail = ""
        self._router_ctx_size = 0
        self._router_prompt_tokens = 0
        self._herdr = HerdrBridge(
            session_id_fn=lambda: getattr(getattr(self.app, "agent", None), "_current_session_id", None)
        )
        super().__init__("", id="activity-indicator", **kwargs)

    def on_mount(self) -> None:
        self._refresh()
        # Presentarse en el panel de herdr al arrancar: sin esto, un TUI
        # abierto e idle no aparecía hasta su primer cambio de estado.
        self._herdr.notify_state(self._status)
        self.watch(self.app, "theme", lambda *_: self._refresh())

    def set_status(self, status: str, detail: str = ""):
        self._status = status
        self._detail = detail
        self._herdr.notify_state(status, detail)
        self._refresh()

    def set_router_info(self, ctx_size: int, prompt_tokens: int):
        self._router_ctx_size = ctx_size
        self._router_prompt_tokens = prompt_tokens

    def _refresh(self):
        try:
            c = self.app._get_theme_colors()
        except Exception:
            c = {"accent": "#7ee787", "warning": "#f0883e", "error": "#ff5555"}
        a, w, e = c.get("accent", "#7ee787"), c.get("warning", "#f0883e"), c.get("error", "#ff5555")

        ctx_info = ""
        model_info = ""
        try:
            agent = self.app.agent
            client = agent.providers.get(self.app.active_provider)
            provider = self.app._provider_name()

            if self._router_ctx_size > 0:
                used = agent._estimate_tokens()
                total = self._router_ctx_size
                ctx_info = f" | ctx ~{used // 1000}k/{total // 1000}k"
            else:
                used = agent._estimate_tokens()
                total = agent._max_context_tokens
                ctx_info = f" | ctx ~{used // 1000}k/{total // 1000}k"

            model_info = f" | {provider} | {client.model}"
        except Exception:
            pass

        # AST-26: the active jail mode is always visible in the status bar —
        # green when locked down, amber when half-free, red when open.
        ws_info = ""
        try:
            from bytia_kode.tools.registry import get_workspace_mode

            mode = get_workspace_mode()
            style = {"confined": a, "permissive": w, "open": e}.get(mode, w)
            ws_info = f" | [bold {style}]ws:{mode}[/]"
        except Exception:
            pass

        if self._status == "ready":
            self.update(f"  [bold {a}]\u25cf Ready{model_info}{ctx_info}{ws_info}[/]")
        elif self._status == "thinking":
            self.update(f"  [bold {w}]\u25d0 Thinking...{model_info}{ctx_info}{ws_info}[/]")
        elif self._status == "tool":
            self.update(f"  [bold {a}]\u2699 {self._detail}{model_info}{ctx_info}{ws_info}[/]")
        elif self._status == "error":
            self.update(f"  [bold {e}]\u2717 Error[/]")
        elif self._status == "skill":
            self.update(f"  [bold {w}]\u270e {self._detail}{model_info}{ctx_info}{ws_info}[/]")
        else:
            self.update(f"  [bold {a}]\u25cf Ready{model_info}{ctx_info}{ws_info}[/]")


# Límite de seguridad del preview expandido (colapsado no renderiza texto).
# 10k se quedaba corto: un razonamiento real puede ser mucho mayor y el usuario
# veía "N lines total" sin forma de leerlo entero.
REASONING_PREVIEW_CHARS = 100_000
# Ctrl+D expande todos los bloques; para no maquetar N×100k de golpe, el total
# expandido por acción queda acotado. El resto se abre con clic individual.
REASONING_MAX_EXPANDED_TOTAL = 500_000


class ThinkingBlock(Static):
    """Collapsible reasoning/thinking block. Click to toggle; Ctrl+D = all."""

    can_focus = True

    BINDINGS = [
        Binding("enter", "toggle", "Toggle", show=False),
    ]

    _expanded: reactive[bool] = reactive(False)

    def __init__(self, content: str, **kwargs):
        self.thinking_content = content
        super().__init__("", **kwargs)

    def on_mount(self) -> None:
        self._update_display()
        self.watch(self, "_expanded", lambda *_: self._update_display())

    def on_click(self) -> None:
        self.toggle()

    def action_toggle(self) -> None:
        self.toggle()

    def toggle(self):
        self._expanded = not self._expanded

    @property
    def expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded

    def append(self, delta: str):
        self.thinking_content += delta
        self._update_display()

    def _reasoning_preview(self) -> str:
        if len(self.thinking_content) > REASONING_PREVIEW_CHARS:
            return (
                self.thinking_content[:REASONING_PREVIEW_CHARS]
                + f"\n... ({len(self.thinking_content)} chars total)"
            )
        return self.thinking_content

    def _update_display(self):
        try:
            c = self.app._get_theme_colors()
        except Exception:
            c = {"warning": "#f0883e", "accent": "#7ee787"}
        w = c.get("warning", "#f0883e")
        lines = self.thinking_content.strip().split("\n")
        n_lines = len(lines)
        if self._expanded:
            self.update(Panel(
                Text(self._reasoning_preview(), style=f"italic {w}"),
                title=f"[bold {w}]\U0001f4ad Reasoning ({n_lines} lines)[/] [dim]click collapse · Ctrl+D all[/]",
                title_align="left",
                border_style=w,
                padding=(0, 1),
                expand=False,
            ))
        else:
            self.update(Panel(
                Text(f"  {n_lines} lines of reasoning", style=f"dim italic {w}"),
                title=f"[bold {w}]\U0001f4ad Reasoning[/] [dim]click expand · Ctrl+D all[/]",
                title_align="left",
                border_style=w,
                padding=(0, 1),
                expand=False,
            ))


class ToolBlock(Static):
    """Collapsible tool execution block. Click to toggle."""

    can_focus = True

    BINDINGS = [
        Binding("enter", "toggle", "Toggle", show=False),
    ]

    _expanded: reactive[bool] = reactive(False)

    def __init__(self, tool_name: str, output: str, error: bool = False, **kwargs):
        self.tool_name = tool_name
        self.tool_output = output
        self.tool_error = error
        super().__init__("", **kwargs)

    def on_mount(self) -> None:
        self._update_display()
        self.watch(self, "_expanded", lambda *_: self._update_display())

    def on_click(self) -> None:
        self.toggle()

    def action_toggle(self) -> None:
        self.toggle()

    def toggle(self):
        self._expanded = not self._expanded

    def _update_display(self):
        try:
            c = self.app._get_theme_colors()
        except Exception:
            c = {"warning": "#f0883e", "accent": "#7ee787", "error": "#ff5555"}
        a = c.get("accent", "#7ee787")
        e = c.get("error", "#ff5555")
        color = e if self.tool_error else a
        icon = "\u274c" if self.tool_error else "\u2705"
        lines = self.tool_output.strip().split("\n")
        n_lines = len(lines)
        if self._expanded:
            preview = self.tool_output[:5000]
            if n_lines > 200:
                preview = "\n".join(lines[:200])
                preview += f"\n... ({n_lines} lines total)"
            body = Syntax(preview, "bash", theme="monokai", line_numbers=False)
        else:
            body = Text(f"  {n_lines} lines of output", style=f"dim italic {color}")
        self.update(Panel(
            body,
            title=f"[bold {color}]{icon} {self.tool_name}[/] [dim]click expand[/]",
            title_align="left",
            border_style=color,
            padding=(0, 1),
            expand=False,
        ))


class InputScreen(ModalScreen):
    """Simple modal that prompts for a single line of text."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
    ]

    def __init__(self, title: str, placeholder: str = "") -> None:
        super().__init__()
        self._title = title
        self._placeholder = placeholder

    def compose(self) -> ComposeResult:
        yield Label(self._title, id="prompt-label")
        yield Input(placeholder=self._placeholder, id="prompt-input")

    def on_mount(self) -> None:
        self.query_one("#prompt-input", Input).focus()

    @on(Input.Submitted, "#prompt-input")
    def _on_submit(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())

    def action_cancel(self) -> None:
        self.dismiss("")


class ConfirmScreen(ModalScreen):
    """Yes/No confirmation modal (AST-26)."""

    BINDINGS = [
        Binding("escape", "no", "Cancel", show=False),
        Binding("y", "yes", "Yes", show=False),
        Binding("n", "no", "No", show=False),
    ]

    def __init__(self, title: str, **kwargs):
        super().__init__(**kwargs)
        self._title = title

    def compose(self) -> ComposeResult:
        yield Label(self._title, id="confirm-label")
        yield Label("[dim]y = confirm · n / Esc = cancel[/]", id="confirm-hint")

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class CommandMenuScreen(ModalScreen):
    """Ctrl+P popup with available commands (derived from TUI_COMMANDS)."""

    BINDINGS = [
        Binding("escape", "dismiss", "Close", show=False),
        Binding("up", "cursor_up", "", show=False),
        Binding("down", "cursor_down", "", show=False),
        Binding("enter", "select", "", show=False),
    ]

    COMMANDS = [
        (command.menu_label, command.menu_action)
        for command in TUI_COMMANDS
        if command.menu_action
    ]

    def compose(self) -> ComposeResult:
        yield ListView(
            *[ListItem(Label(cmd), id=f"cmd-{i}") for i, (cmd, _) in enumerate(self.COMMANDS)],
            id="command-list",
            initial_index=0,
        )

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        try:
            idx = self.query_one("#command-list", ListView).index
            _, action = self.COMMANDS[idx]
            self.dismiss(action)
        except Exception:
            self.dismiss(None)


class BytIAKODEApp(App):
    TITLE = "BytIA KODE"
    SUB_TITLE = "Agentic Coding Assistant"
    CSS_PATH = "tui.css"
    COMMAND_PALETTE_BINDING = ""

    BINDINGS = [
        Binding("ctrl+p", "show_command_menu", "Menu", show=True),
        Binding("ctrl+q", "quit", "Quit", show=False),
        Binding("ctrl+r", "reset_conversation", "Reset", show=False),
        Binding("ctrl+l", "clear_screen", "Clear", show=False),
        Binding("ctrl+m", "show_model", "Model info", show=False),
        Binding("ctrl+t", "show_tools", "List tools", show=False),
        Binding("ctrl+s", "show_skills", "List skills", show=False),
        Binding("ctrl+d", "toggle_reasoning", "Reasoning", show=False, priority=True),
        Binding("ctrl+e", "toggle_safe_mode", "Safe mode", show=False),
        Binding("ctrl+x", "copy_last_code", "Copy code", show=False),
        Binding("ctrl+shift+c", "copy_last_response", "Copy response", show=False),
        Binding("f2", "change_theme", "Theme", show=False, priority=True),
        Binding("f3", "switch_provider", "Provider", show=False, priority=True),
        Binding("f1", "select_provider('auto')", "Auto", show=False, priority=True),
        Binding("f4", "select_provider('unsloth')", "Studio", show=False, priority=True),
        Binding("f5", "select_provider('local')", "Ollama", show=False, priority=True),
        Binding("f6", "select_provider('fallback')", "Z.ai", show=False, priority=True),
        Binding("f7", "select_provider('deepseek')", "DeepSeek", show=False, priority=True),
        Binding("f8", "select_provider('primary')", "Router", show=False, priority=True),
        Binding("f11", "select_provider('strata')", "Strata", show=False, priority=True),
        Binding("up", "history_up", "History prev", show=False),
        Binding("down", "history_down", "History next", show=False),
        Binding("escape", "interrupt_agent", "Interrupt", show=True, priority=True),
        Binding("ctrl+k", "kill_agent", "Kill agent", show=True, priority=True),
    ]

    is_processing: reactive[bool] = reactive(False)
    msg_count: reactive[int] = reactive(0)
    safe_mode: reactive[bool] = reactive(True)
    active_provider: reactive[str] = reactive("primary")
    # Guard: sincroniza el reactive con el motor real (failover) SIN disparar pin —
    # el pin solo cambia con acción manual del usuario (F3). Ver _on_provider_changed.
    _provider_sync: bool = False

    def __init__(self, agent: Agent | None = None, **kwargs):
        super().__init__(**kwargs)
        self.theme = _load_theme()
        # Inyección para tests de interrupción (AST-24): un agent falso con
        # chat/interrupt/kill controlados permite pilotar el comportamiento
        # de la TUI sin arrancar providers reales.
        self.agent = agent if agent is not None else Agent(load_config())
        self.config = self.agent.config
        self.agent.on_tool_call.append(self._on_agent_tool_call)
        self.agent.on_tool_done.append(self._on_agent_tool_done)
        self.agent.on_subprocess.append(self._on_agent_subprocess)
        self._history: list[str] = []
        self._history_pos = -1
        self._spinner_timer = None
        self._audio_content: dict[str, str] = {}

    def _on_agent_tool_call(self, tool_name: str):
        self.query_one(ActivityIndicator).set_status("tool", detail=f"tool:{tool_name}")

    def _on_agent_tool_done(self, tool_name: str, output: str, error: bool = False):
        chat = self.query_one("#chat-area", VerticalScroll)
        chat.mount(ToolBlock(tool_name, output, error=error))
        chat.scroll_end(animate=False)
        self.set_timer(0.5, lambda: self.query_one(ActivityIndicator).set_status("thinking"))

    def _on_agent_subprocess(self, process):
        self.agent._active_subprocess = process

    async def _play_and_update(self, btn_id: str, button: Button) -> None:
        task = await play_speech(self._audio_content.get(btn_id, ""))
        if task is not None:
            await task  # espera al fin REAL del habla, no solo al lanzamiento
        button.label = "🔊 Escuchar"

    def _get_theme_colors(self) -> dict[str, str]:
        t = self.current_theme
        return {
            "accent": t.accent or t.primary or "#7ee787",
            "secondary": t.secondary or "#58a6ff",
            "warning": t.warning or "#f0883e",
            "error": t.error or "#ff5555",
            "success": t.success or "#7ee787",
            "text": t.foreground or "#c9d1d9",
        }

    def _render_banner(self) -> str:
        c = self._get_theme_colors()
        return BANNER_TEMPLATE.replace("{accent}", c["accent"])

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield VerticalScroll(id="chat-area")
        yield ActivityIndicator()
        with Vertical(id="input-stack"):
            yield CommandSuggestions()
            with Horizontal(id="input-area"):
                yield PromptTextArea(id="input-field", show_line_numbers=False, language="markdown")
                yield Button("\u25b6", id="send-button")
        yield Footer()

    def on_mount(self) -> None:
        logger.info("TUI start | BytIA KODE v%s", version_label())
        self.query_one("#input-field", TextArea).focus()
        self.watch(self, "active_provider", self._on_provider_changed)

        self.agent.set_session(source="tui")

        self.run_worker(self._auto_detect_model, exclusive=True, group="model_detect")
        self.run_worker(self._poll_router_info, exclusive=True, group="router_poll")
        self._poll_interval = 5.0
        self._poll_timer = self.set_interval(self._poll_interval, self._poll_router_info)

        activity = self.query_one(ActivityIndicator)
        activity.set_status("ready")

        chat = self.query_one("#chat-area", VerticalScroll)
        c = self._get_theme_colors()
        chat.mount(Static(Panel(
            Text.from_markup(self._render_banner()),
            border_style=c["accent"],
            padding=(1, 2),
            expand=False,
        ), id="banner-panel"))

        chat.mount(Static(
            Text.from_markup(_info_line(bool(self.agent._bkode_path))),
            id="info-line",
        ))

        chat.mount(Static(""))
        chat.scroll_end(animate=False)

        if self.safe_mode:
            t = Text("Safe mode ON (dangerous cmds require confirmation)")
            t.stylize("dim italic")
            chat.mount(Static(t))

    def _on_provider_changed(self, old_provider: str, new_provider: str) -> None:
        self.query_one(ActivityIndicator)._refresh()
        if old_provider == new_provider:
            # Fire inmediato de watch() al registrarlo en el mount (old==new):
            # no es acción del usuario — pinear aquí dejaba el router fijado al arranque.
            return
        if self._provider_sync:
            return  # sync display-only (failover del walk / auto-detect): el pin solo cambia en F1/F3/F4-F8
        # Pin manual (F3). 'primary' = demanda explícita del router (bajo demanda):
        # se pinea como cualquier otro slot — get_healthy lo sirve por pin y, si el
        # router está caído, el error es honesto (sin failover: el usuario mandó).
        self.agent.providers.pin(new_provider)
        limit = self.agent.providers.get_context_limit(new_provider)
        if limit > 0:
            self.agent.update_context_limit(limit)
        else:
            self.agent.update_context_limit(MAX_CONTEXT_TOKENS)

    async def _auto_detect_model(self) -> None:
        """Auto-detect models at startup and inform the effective engine.

        NO reasigna active_provider: el reactive dispara _on_provider_changed,
        que pinea — y un pin en el arranque mata el failover de la cadena auto
        (agent.chat corta por pinned). El motor efectivo lo decide el walk de
        failover en cada chat; aquí solo se informa del primero disponible.
        """
        try:
            detected = await self.agent.providers.auto_detect_model()
            if detected:
                self.query_one(ActivityIndicator)._refresh()
            for warning in self.agent.providers.startup_warnings:
                self._add_system_message(f"⚠ {warning}")
            self.agent.providers.startup_warnings.clear()
            available = self.agent.providers.list_available()
            if available and self.active_provider not in available:
                # Sync display-only: el reactive sigue al motor efectivo SIN pin
                # (la status bar lee active_provider; el pin solo cambia en F3)
                self._provider_sync = True
                try:
                    self.active_provider = available[0]
                finally:
                    self._provider_sync = False
                self._add_system_message(
                    f"Cadena auto operativa — motor inicial: {self._provider_display_name(available[0])}"
                    " (F1=Auto · F4 Studio · F5 Ollama · F6 Z.ai · F7 DeepSeek · F8 Router · F11 Strata · F3 cicla)"
                )
        except Exception as exc:
            logger.debug("Auto-detect model failed: %s", exc)

    _poll_failures: reactive[int] = reactive(0)
    _min_poll_interval: float = 5.0
    _max_poll_interval: float = 60.0

    async def _poll_router_info(self) -> None:
        """Poll router every 5s for model changes and real ctx metrics. Backoff on failures.

        Only polls local providers (llama.cpp router). Cloud APIs (DeepSeek, Z.ai)
        are skipped — their /v1/models endpoint returns model lists, not router metrics.
        """
        if self.is_processing:
            return
        try:
            client = self.agent.providers.get(self.active_provider)
            if not client.is_local:
                return
            info = await client.get_router_info()
            if info.get("model") and info["model"] != client.model:
                client.model = info["model"]
            if info.get("ctx_size"):
                self.agent.update_context_limit(info["ctx_size"])
            activity = self.query_one(ActivityIndicator)
            activity.set_router_info(
                ctx_size=info.get("ctx_size", 0),
                prompt_tokens=info.get("prompt_tokens", 0),
            )
            activity._refresh()
            self._poll_failures = 0
            if self._poll_interval > self._min_poll_interval:
                self._poll_timer.stop()
                self._poll_interval = self._min_poll_interval
                self._poll_timer = self.set_interval(self._poll_interval, self._poll_router_info)
        except Exception as exc:
            self._poll_failures += 1
            logger.debug("Router poll failed (%d): %s", self._poll_failures, exc)
            new_interval = min(
                self._min_poll_interval * (2 ** (self._poll_failures - 1)),
                self._max_poll_interval,
            )
            if self._poll_interval < new_interval:
                self._poll_timer.stop()
                self._poll_interval = new_interval
                self._poll_timer = self.set_interval(self._poll_interval, self._poll_router_info)
                logger.info("Router poll backoff: %.0fs (failures: %d)", new_interval, self._poll_failures)
            if self._poll_failures == 3:
                activity = self.query_one(ActivityIndicator)
                activity.set_status("error")
                self._add_system_message(f"Router unreachable ({self._poll_failures} consecutive failures)")

    def watch_theme(self, theme_name: str) -> None:
        _save_theme(theme_name)
        try:
            self.query_one(ActivityIndicator)._refresh()
        except Exception:
            pass
        try:
            c = self._get_theme_colors()
            self.query_one("#banner-panel", Static).update(Panel(
                Text.from_markup(self._render_banner()),
                border_style=c["accent"],
                padding=(1, 2),
                expand=False,
            ))
        except Exception:
            pass

    def action_change_theme(self) -> None:
        current = self.theme
        try:
            idx = ALL_THEMES.index(current)
            next_idx = (idx + 1) % len(ALL_THEMES)
        except ValueError:
            next_idx = 0
        self.theme = ALL_THEMES[next_idx]
        self._add_system_message(f"Theme: {self.theme}")

    def _provider_name(self) -> str:
        try:
            client = self.agent.providers.get(self.active_provider)
            url = client.base_url
        except Exception:
            url = self.config.provider.base_url
        if "z.ai" in url:
            return "Z.AI"
        if ":11434" in url:
            return "Ollama"
        if ":8080" in url:
            return "Llama"
        if ":8888" in url:
            return "Unsloth Studio"
        if "localhost" in url or "127.0.0.1" in url:
            return "Local"
        if "openrouter" in url:
            return "OpenRouter"
        return url.split("//")[1].split("/")[0] if "//" in url else url

    def _add_system_message(self, text: str):
        chat = self.query_one("#chat-area", VerticalScroll)
        chat.mount(ChatMessage("system", text))
        chat.scroll_end(animate=False)

    def _add_rich_message(self, rich_content):
        chat = self.query_one("#chat-area", VerticalScroll)
        chat.mount(Static(rich_content))
        chat.scroll_end(animate=False)

    def _add_message(self, role: str, content: str):
        chat = self.query_one("#chat-area", VerticalScroll)
        msg_widget = ChatMessage(role, content)
        chat.mount(msg_widget)
        if role == "assistant":
            btn_id = f"audio_btn_{id(msg_widget)}"
            self._audio_content[btn_id] = content
            audio_btn = Button("🔊 Escuchar", id=btn_id)
            audio_btn.styles.margin = (0, 0, 1, 0)
            chat.mount(audio_btn)
        chat.scroll_end(animate=False)
        if role in ("user", "assistant"):
            self.msg_count += 1

    def _start_spinner(self):
        self.query_one(ActivityIndicator).set_status("thinking")
        self._spinner_timer = self.set_interval(0.1, self._tick_spinner)

    def _stop_spinner(self):
        if self._spinner_timer:
            self._spinner_timer.stop()
            self._spinner_timer = None
        self.query_one(ActivityIndicator).set_status("ready")

    def _tick_spinner(self):
        pass  # ActivityIndicator handles its own refresh

    def _count_tokens(self) -> tuple[int, int]:
        tokens_in = 0
        tokens_out = 0
        for m in self.agent.messages:
            if m.content:
                t = Agent.estimate_tokens(m.content)
                if m.role == "user":
                    tokens_in += t
                elif m.role == "assistant":
                    tokens_out += t
                elif m.role == "tool":
                    tokens_in += t
        return tokens_in, tokens_out

    def on_prompt_text_area_submitted(self, event: PromptTextArea.Submitted) -> None:
        self._submit_prompt(event.text)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "send-button":
            self._submit_prompt(self.query_one("#input-field", TextArea).text)
        elif event.button.id and event.button.id in self._audio_content:
            if is_playing():
                stop()
                event.button.label = "🔊 Escuchar"
            else:
                event.button.label = "⏹ Parar"
                asyncio.create_task(self._play_and_update(event.button.id, event.button))

    def _submit_prompt(self, raw_text: str) -> None:
        if self.is_processing:
            return
        text = (raw_text or "").strip()
        self.query_one("#input-field", TextArea).text = ""
        # Skill capture mode: accumulate lines until empty line
        if getattr(self, "_skill_capturing", False):
            if not text:
                # Empty line → finalize skill
                self._finalize_skill_capture()
            else:
                self._skill_save_lines.append(text)
            return
        if not text:
            return
        self._history.append(text)
        self._history_pos = len(self._history)
        if text.startswith("/"):
            self._handle_command(text)
            return
        self._add_message("user", text)
        self.is_processing = True
        self._start_spinner()
        self._process_message(text)

    def _handle_command(self, cmd: str):
        cmd_raw = cmd
        cmd = cmd.lower().strip()
        if cmd in ("/quit", "/exit", "/q"):
            self.exit()
        elif cmd == "/help":
            self._show_help()
        elif cmd == "/reset":
            self.agent.reset()
            self._add_system_message("Conversation reset.")
        elif cmd == "/clear":
            chat = self.query_one("#chat-area", VerticalScroll)
            chat.remove_children()
            self._add_system_message("Screen cleared.")
        elif cmd in ("/model", "/provider"):
            self._show_model_info()
        elif cmd == "/tools":
            self._show_tools()
        elif cmd == "/skills":
            self._show_skills()
        elif cmd.startswith("/skills save "):
            parts = cmd_raw[13:].strip().split(maxsplit=1)
            if not parts or not parts[0]:
                self._add_system_message("Usage: /skills save <name> [description]")
                return
            name = parts[0]
            description = parts[1] if len(parts) > 1 else ""
            self._skill_save_name = name
            self._skill_save_desc = description
            self._skill_save_lines: list[str] = []
            self._skill_capturing = True
            self._add_system_message(f"Writing skill '{name}' — type content (empty line to finish):")
        elif cmd.startswith("/skills show "):
            name = cmd_raw[13:].strip()
            skill = self.agent.skills.get(name)
            if skill:
                from rich.panel import Panel
                chat = self.query_one("#chat-area", VerticalScroll)
                chat.mount(Static(Panel(skill.instructions, title=f"Skill: {name}", border_style="cyan")))
                chat.scroll_end(animate=False)
            else:
                self._add_system_message(f"Skill not found: {name}")
        elif cmd.startswith("/skills verify "):
            name = cmd_raw[15:].strip()
            if self.agent.skills.verify_skill(name):
                self._add_system_message(f"Skill verified: {name}")
            else:
                self._add_system_message(f"Skill not found: {name}")
        elif cmd == "/sessions":
            self._show_sessions()
        elif cmd.startswith("/load "):
            sid = cmd_raw[6:].strip()
            self._load_session(sid)
        elif cmd == "/new":
            self._new_session()
        elif cmd == "/history":
            lines = self._history[-20:]
            self._add_system_message(
                "\n".join(f"  {i+1}. {h}" for i, h in enumerate(lines))
                or "No history."
            )
        elif cmd == "/safe":
            self.action_toggle_safe_mode()
        elif cmd.startswith("/workspace"):
            arg = cmd_raw.split(None, 1)[1].strip() if len(cmd_raw.split(None, 1)) > 1 else ""
            if arg:
                self._request_workspace_mode(arg)
            else:
                self._show_workspace()
        elif cmd == "/session":
            sid = self.agent._current_session_id or "No active session"
            n_msgs = len(self.agent.messages)
            self._add_system_message(f"Session: {sid}\nMessages: {n_msgs}")
        elif cmd == "/cwd":
            self._add_system_message(f"CWD: {os.getcwd()}")
        elif cmd == "/context":
            self._regenerate_context()
        elif cmd == "/models":
            self._show_models()
        elif cmd.lower().startswith("/use "):
            model_name = cmd_raw[5:].strip()
            self._use_model(model_name)
        elif cmd.startswith("/escalate"):
            task = cmd_raw[len("/escalate") :].strip()
            if not task:
                self._add_system_message("Usage: /escalate <tarea>")
            else:
                self.run_worker(
                    self._run_escalation(task), exclusive=True, group="escalate"
                )
        elif cmd == "/verify":
            self.action_verify_repo()
        elif cmd == "/init":
            self._run_init()
        elif cmd == "/memory":
            self.action_edit_memory()
        else:
            self._add_system_message(f"Unknown command: {cmd_raw}  |  /help for list")

    def _run_init(self, target=None):
        """Crea o actualiza B-KODE.md (si existe, backup + análisis + update)."""
        from pathlib import Path

        from bytia_kode.agent import backup_bkode_file, find_bkode

        target = Path(target or (Path.cwd() / "B-KODE.md")).resolve()
        existing = find_bkode()
        if existing is not None and existing.resolve() != target:
            self._add_system_message(
                f"B-KODE.md encontrado en {existing} (fuera del cwd). /init solo "
                f"crea/actualiza {target}; edita aquel a mano si quieres."
            )
            return
        if target.exists():
            backup = backup_bkode_file(target)
            self._add_system_message(
                f"B-KODE.md existente; backup en {backup}. Actualizando…"
            )
            prompt = INIT_UPDATE_PROMPT.format(path=target, backup=backup)
        else:
            self._add_system_message("Generating B-KODE.md (analizando el repo)…")
            prompt = INIT_PROMPT.format(path=target)
        self.is_processing = True
        self._start_spinner()
        self._process_message(prompt)

    async def _run_verify(self):
        """Suite real del árbol de trabajo vs baseline del HEAD (worktree)."""
        import asyncio
        from pathlib import Path

        from bytia_kode.orchestrator.verify_service import VerifyService

        self._add_system_message("Verifying repo (baseline HEAD vs working tree)…")
        service = VerifyService(repo=Path.cwd())
        try:
            outcome = await asyncio.to_thread(service.run)
        except Exception as exc:  # noqa: BLE001 - la TUI reporta, no tumba
            self._add_message("error", f"Verify failed: {exc}")
            return
        if outcome.ok:
            self._add_system_message(
                f"VERIFY OK · baseline {outcome.baseline_failures} fallos "
                f"preexistentes · {outcome.current.passed} passed"
            )
        else:
            nuevos = ", ".join(outcome.current.new_failures) or outcome.current.error or "error"
            self._add_system_message(f"VERIFY FALLO · nuevos: {nuevos}")
            if outcome.current.output_tail:
                self._add_system_message(outcome.current.output_tail[:3000])

    async def _run_escalation(self, task: str):
        """F2: ciclo multi-agente sobre el repo del cwd (worktree desechable)."""
        import asyncio
        from pathlib import Path

        from bytia_kode.orchestrator.service import EscalationService

        self._add_system_message(f"Escalating: {task}")

        def progress(message: str) -> None:
            self.call_from_thread(self._add_system_message, f"[escalate] {message}")

        service = EscalationService(
            config=self.agent.config,
            repo=Path.cwd(),
            task=task,
            progress=progress,
        )
        try:
            outcome = await asyncio.to_thread(service.run)
        except Exception as exc:  # noqa: BLE001 - la TUI reporta, no tumba
            self._add_message("error", f"Escalation failed: {exc}")
            return
        self._add_system_message(
            f"Escalation {outcome.result.status} · rondas "
            f"{outcome.result.rounds} · tokens {outcome.result.tokens}"
        )
        if outcome.result.detail:
            self._add_system_message(f"Detalle: {outcome.result.detail}")
        if outcome.patch:
            self._add_system_message(outcome.patch[:6000])

    def _show_workspace(self):
        """AST-26: /workspace — muestra la política de jail activa."""
        from bytia_kode.tools.registry import workspace_policy_state

        state = workspace_policy_state()
        table = Table(title="Workspace policy", box=box.SIMPLE_HEAVY, padding=(0, 1))
        table.add_column("Key", style="bold cyan", min_width=14)
        table.add_column("Value", min_width=30)
        meanings = {
            "confined": "file tools AND bash jailed to workspace + trusted",
            "permissive": "file tools jailed, bash free (default)",
            "open": "nothing jailed",
        }
        table.add_row("mode", f"{state['mode']} — {meanings.get(state['mode'], '?')}")
        table.add_row("workspace", state["workspace"])
        trusted = "\n".join(f"  {p}" for p in state["trusted"]) or "  (none)"
        table.add_row("trusted_paths", trusted)
        chat = self.query_one("#chat-area", VerticalScroll)
        chat.mount(Static(table))
        chat.scroll_end(animate=False)
        self._add_system_message(
            "Switch: /workspace <confined|permissive|open> · cycle: Ctrl+P → Workspace mode.\n"
            "Session-scoped: the switch applies now and reverts on restart. To persist, set "
            "workspace.mode in ~/.bytia-kode/config.yaml (operator-owned; the agent cannot write it)."
        )

    def _request_workspace_mode(self, mode: str):
        """AST-26: conmuta el modo de workspace con confirmación explícita."""
        from bytia_kode.tools.registry import (
            WORKSPACE_MODES,
            get_workspace_mode,
            set_workspace_mode,
        )

        mode = mode.strip().lower()
        if mode not in WORKSPACE_MODES:
            self._add_system_message(
                f"Unknown workspace mode: {mode!r}. Valid: {', '.join(WORKSPACE_MODES)}."
            )
            return
        current = get_workspace_mode()
        if mode == current:
            self._add_system_message(f"Workspace mode is already '{mode}'.")
            return

        def on_confirm(confirmed):
            if not confirmed:
                self._add_system_message(f"Cancelled — workspace mode stays '{current}'.")
                return
            set_workspace_mode(mode)
            self.query_one(ActivityIndicator)._refresh()
            self._add_system_message(
                f"Workspace mode: {current} → {mode} (this session only; not persisted — "
                "edit workspace.mode in ~/.bytia-kode/config.yaml to make it permanent)."
            )

        self.push_screen(
            ConfirmScreen(
                f"Switch workspace mode '{current}' → '{mode}'?\n"
                f"This changes what the agent may touch for the REST of the session."
            ),
            on_confirm,
        )

    def action_cycle_workspace_mode(self):
        """Ctrl+P entry: confined → permissive → open → confined (AST-26)."""
        from bytia_kode.tools.registry import WORKSPACE_MODES, get_workspace_mode

        current = get_workspace_mode()
        idx = WORKSPACE_MODES.index(current)
        self._request_workspace_mode(WORKSPACE_MODES[(idx + 1) % len(WORKSPACE_MODES)])

    def _regenerate_context(self):
        from bytia_kode.context import context_path, generate_context, CONTEXTS_DIR
        CONTEXTS_DIR.mkdir(parents=True, exist_ok=True)
        path = context_path(os.getcwd())
        content = generate_context(Path(os.getcwd()))
        path.write_text(content, encoding="utf-8")
        self._add_system_message(f"Context regenerated: {path.name}")

    def _show_help(self):
        chat = self.query_one("#chat-area", VerticalScroll)
        chat.mount(Static(build_help_table()))
        chat.scroll_end(animate=False)

    def _show_model_info(self):
        table = Table(title="Providers", box=box.SIMPLE_HEAVY,
                      padding=(0, 1), collapse_padding=True)
        table.add_column("Type", style="bold", min_width=10)
        table.add_column("URL", style="cyan", min_width=30)
        table.add_column("Model", style="green")
        table.add_row("Primary", self.config.provider.base_url, self.config.provider.model)
        if self.config.provider.fallback_url:
            table.add_row("Fallback", self.config.provider.fallback_url, self.config.provider.fallback_model)
        if self.config.provider.deepseek_url and self.config.provider.deepseek_key:
            table.add_row("DeepSeek", self.config.provider.deepseek_url, self.config.provider.deepseek_model)
        if self.config.provider.local_url:
            table.add_row("Local", self.config.provider.local_url, self.config.provider.local_model or "-")
        if self.config.provider.unsloth_url and self.config.provider.unsloth_key:
            table.add_row("Unsloth", self.config.provider.unsloth_url, self.config.provider.unsloth_model or "-")
        if self.config.provider.strata_url:
            table.add_row("Strata", self.config.provider.strata_url, self.config.provider.strata_model or "-")
        table.caption = "Auto: " + " → ".join(self.agent.providers.chain)
        chat = self.query_one("#chat-area", VerticalScroll)
        chat.mount(Static(table))
        chat.scroll_end(animate=False)

    def _show_tools(self):
        tools = self.agent.tools.list_tools()
        self._add_system_message(f"Tools: {', '.join(tools)}")

    def _show_sessions(self):
        sessions = self.agent.list_sessions()
        if not sessions:
            self._add_system_message("No saved sessions.")
            return
        table = Table(title="Sessions", box=box.SIMPLE_HEAVY,
                      padding=(0, 1), collapse_padding=True)
        table.add_column("ID", style="bold cyan", min_width=14)
        table.add_column("Source", min_width=8)
        table.add_column("Title", min_width=20)
        table.add_column("Msgs", style="dim", min_width=4)
        table.add_column("Updated", style="dim", min_width=16)
        for s in sessions[:15]:
            table.add_row(
                s.get("session_id", "?"),
                s.get("source", "?"),
                (s.get("title", "") or "Untitled")[:40],
                str(s.get("message_count", 0)),
                (s.get("updated_at", "") or "")[:16],
            )
        chat = self.query_one("#chat-area", VerticalScroll)
        chat.mount(Static(table))
        chat.scroll_end(animate=False)
        self._add_system_message("Use /load <session_id> to switch.")

    def _load_session(self, session_id: str):
        if not session_id:
            self._add_system_message("Usage: /load <session_id>")
            return
        if getattr(self, "is_processing", False):
            self._add_system_message(
                "No se puede cargar una sesión durante un turno en curso; espera o pulsa Esc."
            )
            return
        if self.agent.load_session_by_id(session_id):
            self._render_session_history()
            self._add_system_message(f"Session loaded: {session_id}")
            self.query_one(ActivityIndicator)._herdr.notify_session(session_id)
            self.query_one(ActivityIndicator)._refresh()
        else:
            self._add_system_message(f"Session not found: {session_id}")

    def _render_session_history(self):
        """Repinta el historial cargado: texto, razonamiento y tool results.

        /load restauraba el contexto del agente pero la TUI seguía mostrando
        la conversación anterior (o vacía): ni el texto ni el razonamiento
        guardado en `reasoning_content` volvían a la pantalla. El razonamiento
        se monta colapsado (ThinkingBlock) y se omite el placeholder
        "[procesando herramientas...]" de los turnos con tool calls.
        """
        chat = self.query_one("#chat-area", VerticalScroll)
        chat.remove_children()
        self.msg_count = 0
        for msg in getattr(self.agent, "messages", []):
            role = getattr(msg, "role", "")
            content = getattr(msg, "content", "") or ""
            reasoning = getattr(msg, "reasoning_content", None) or ""
            if role == "assistant":
                if reasoning:
                    chat.mount(ThinkingBlock(reasoning))
                # Turnos sin respuesta de texto: ni los centinelas antiguos ni
                # los primeros 200 chars del razonamiento son una respuesta.
                is_sentinel = content in (
                    "(sin respuesta de texto)",
                    "(respuesta cancelada)",
                ) or (reasoning and content == reasoning[:200])
                if not content or content == "[procesando herramientas...]" or is_sentinel:
                    continue
                if content.startswith("[Error: "):
                    chat.mount(ChatMessage("error", content))
                else:
                    chat.mount(ChatMessage("assistant", content))
                    self.msg_count += 1
            elif role == "tool":
                error = getattr(msg, "is_error", None)
                if error is None:
                    # Compatibilidad con sesiones previas a la columna is_error.
                    error = content.startswith(
                        (
                            "Error:",
                            "[blocked]",
                            "[cancelled by user]",
                            "Invalid tool call:",
                            "Security ",
                        )
                    )
                chat.mount(
                    ToolBlock(getattr(msg, "name", None) or "tool", content, error=error)
                )
            elif role in ("user", "system", "error"):
                chat.mount(ChatMessage(role, content))
                if role == "user":
                    self.msg_count += 1
            else:
                chat.mount(ChatMessage("system", f"[{role}] {content}".strip()))
        chat.scroll_end(animate=False)

    def _new_session(self):
        self.agent.reset()
        self.agent.set_session(source="tui")
        self.query_one(ActivityIndicator)._herdr.notify_session(self.agent._current_session_id)
        self._add_system_message("New session started. Auto-save enabled.")

    def _show_skills(self):
        names = self.agent.skills.list_skill_names()
        if names:
            for name in names:
                skill = self.agent.skills.get(name)
                verified = " [verified]" if skill and skill.verified else ""
                desc = f": {skill.description}" if skill and skill.description else ""
                self._add_system_message(f"  {name}{verified}{desc}")
        else:
            self._add_system_message("No skills saved. Use /skills save <name> to create one.")

    def _finalize_skill_capture(self):
        content = "\n".join(self._skill_save_lines)
        name = self._skill_save_name or ""
        description = self._skill_save_desc or ""
        self._skill_capturing = False
        try:
            path = self.agent.skills.save_skill(name, content, description)
            self._add_system_message(f"Skill saved: {path}")
        except Exception as e:
            self._add_system_message(f"Error saving skill: {e}")
        self._skill_save_name = None
        self._skill_save_desc = None
        self._skill_save_lines = []

    def _provider_display_name(self, provider: str) -> str:
        names = {"primary": "Primary", "fallback": "Fallback", "deepseek": "DeepSeek", "local": "Local", "unsloth": "Unsloth", "strata": "Strata"}
        return names.get(provider, provider)

    def action_select_provider(self, name: str) -> None:
        """Selección directa de provider (F1 auto · F4-F8 y F11 slots).

        'auto' = sin pin: el walk de failover decide en cada chat (F1 restaura
        el modo auto desde cualquier pin). El resto = pin manual explícito.
        """
        providers = self.agent.providers
        if name == "auto":
            providers.pin(None)
            self.agent.update_context_limit(MAX_CONTEXT_TOKENS)
            available = providers.list_available()
            if available and self.active_provider != available[0]:
                # Sync display-only: el reactive sigue al motor efectivo SIN pin
                self._provider_sync = True
                try:
                    self.active_provider = available[0]
                finally:
                    self._provider_sync = False
            self.run_worker(self._auto_detect_model, exclusive=True)
            chain = " → ".join(self._provider_display_name(n) for n in providers.chain)
            self._add_system_message(f"Modo AUTO — failover {chain} (router bajo demanda)")
            return
        if name not in providers.get_status():
            self._add_system_message(f"{self._provider_display_name(name)} no está configurado")
            return
        # Slot real: pin manual explícito. Se pina SIEMPRE (aunque el reactive ya
        # valga ese slot — p. ej. volver a pinear tras estar en modo auto).
        providers.pin(name)
        limit = providers.get_context_limit(name)
        self.agent.update_context_limit(limit if limit > 0 else MAX_CONTEXT_TOKENS)
        if self.active_provider != name:
            self._provider_sync = True
            try:
                self.active_provider = name
            finally:
                self._provider_sync = False
        state = providers.get_status().get(name, {}).get("state", "closed")
        aviso = " ⚠ circuito abierto" if state == "open" else ""
        client = providers.get(name)
        self._add_system_message(
            f"Provider: {self._provider_display_name(name)} ({client.model}) — pin manual{aviso}"
        )

    def action_switch_provider(self) -> None:
        available = self.agent.providers.list_pinnable()
        try:
            idx = available.index(self.active_provider)
            next_idx = (idx + 1) % len(available)
        except ValueError:
            next_idx = 0
        self.active_provider = available[next_idx]
        provider_client = self.agent.providers.get(self.active_provider)
        name = self._provider_display_name(self.active_provider)
        self._add_system_message(f"Switched to: {name} ({provider_client.model})")

    def _use_model(self, model_name: str):
        if not model_name:
            return
        self.agent.providers.set_model(self.active_provider, model_name)
        self._add_system_message(f"Model set to: {model_name}")

    @work(exclusive=True)
    async def _show_models(self):
        provider = self._provider_display_name(self.active_provider)
        self._add_system_message(f"Fetching models from {provider}...")
        try:
            client = self.agent.providers.get(self.active_provider)
            models = await client.list_models()
        except Exception as e:
            self._add_system_message(f"Error: {e}")
            return
        if not models:
            self._add_system_message(f"No models found on {provider}. Try F3 to switch to Local (Ollama).")
            return
        table = Table(title=f"Models ({provider})",
                      box=box.SIMPLE_HEAVY, padding=(0, 1), collapse_padding=True)
        table.add_column("#", style="dim", min_width=3)
        table.add_column("Model", style="cyan")
        for i, m in enumerate(models, 1):
            table.add_row(str(i), m)
        chat = self.query_one("#chat-area", VerticalScroll)
        chat.mount(Static(table))
        chat.scroll_end(animate=False)
        self._add_system_message("Use /use <model_name> to select.")

    @work(exclusive=True)
    async def _process_message(self, text: str):
        try:
            response_text = ""
            reasoning_text = ""
            thinking_block: ThinkingBlock | None = None
            stream_widget: Static | None = None
            chat = self.query_one("#chat-area", VerticalScroll)
            async for chunk in self.agent.chat(text, provider=self.active_provider):
                if isinstance(chunk, tuple) and chunk[0] == "reasoning":
                    reasoning_text += chunk[1]
                    if thinking_block is None:
                        thinking_block = ThinkingBlock("")
                        await chat.mount(thinking_block)
                    thinking_block.append(chunk[1])
                    chat.scroll_end(animate=False)
                elif isinstance(chunk, str):
                    response_text += chunk
                    if stream_widget is None:
                        stream_widget = Static("", id="streaming-output")
                        await chat.mount(stream_widget)
                    stream_widget.update(RichMarkdown(response_text))
                    chat.scroll_end(animate=False)
                elif isinstance(chunk, tuple) and chunk[0] == "provider_used":
                    if chunk[1] != self.active_provider:
                        # Failover del walk: sincroniza display SIN pin (el pin solo cambia en F3)
                        self._provider_sync = True
                        try:
                            self.active_provider = chunk[1]
                        finally:
                            self._provider_sync = False
                        self._add_system_message(f"Failover → {self._provider_display_name(chunk[1])}")
                elif isinstance(chunk, tuple) and chunk[0] == "system":
                    self._add_message("system", chunk[1])
                elif isinstance(chunk, tuple) and chunk[0] == "error":
                    if stream_widget and stream_widget.is_mounted:
                        stream_widget.remove()
                    self._add_message("error", chunk[1])
            # Finalize: remove streaming widget, add formatted message
            if stream_widget and stream_widget.is_mounted:
                stream_widget.remove()
            if response_text:
                self._add_message("assistant", response_text)
            chat.scroll_end(animate=False)

        except Exception as e:
            logger.error(f"Chat error: {e}")
            self._add_message("error", str(e))
        finally:
            self._stop_spinner()
            self.is_processing = False

    def action_show_command_menu(self) -> None:
        def on_dismiss(action: str | None):
            if action:
                handler = getattr(self, f"action_{action}", None)
                if handler:
                    handler()
        self.push_screen(CommandMenuScreen(), on_dismiss)

    def action_reset_conversation(self):
        self.agent.reset()
        self._add_system_message("Conversation reset.")

    def action_interrupt_agent(self):
        # Primero el autocompletado: Esc cierra la lista, no corta al agente.
        try:
            prompt = self.query_one("#input-field", PromptTextArea)
        except Exception:
            prompt = None
        if prompt is not None and prompt.suggestions_open:
            prompt.close_suggestions()
            return
        if self.is_processing:
            self.agent.interrupt()
            self._add_system_message("Interrupting...")

    async def action_kill_agent(self):
        if self.is_processing:
            await self.agent.kill()
            self._add_system_message("Killed. Session preserved.")
            chat = self.query_one("#chat-area", VerticalScroll)
            for child in chat.children:
                if isinstance(child, Static) and getattr(child, "id", None) == "streaming-output":
                    child.remove()
                    break
            self.is_processing = False
            self._stop_spinner()

    def action_clear_screen(self):
        chat = self.query_one("#chat-area", VerticalScroll)
        chat.remove_children()
        self._add_system_message("Screen cleared.")

    def action_show_model(self):
        self._show_model_info()

    def action_verify_repo(self):
        self.run_worker(self._run_verify(), exclusive=True, group="verify")

    def action_init_project(self):
        self._run_init()

    def action_edit_memory(self):
        self._edit_memory()

    def _run_editor(self, cmd: list[str]) -> None:
        import subprocess

        subprocess.run(cmd, check=False)

    def _edit_memory(self):
        """Abre B-KODE.md en $EDITOR y recarga el contexto al volver."""
        import os
        from pathlib import Path

        from bytia_kode.agent import find_bkode

        target = find_bkode() or (Path.cwd() / "B-KODE.md")
        editor = os.environ.get("EDITOR") or os.environ.get("VISUAL") or "nano"
        try:
            with self.suspend():
                self._run_editor([editor, str(target)])
        except Exception as exc:  # noqa: BLE001 - la TUI reporta, no tumba
            self._add_message("error", f"No se pudo abrir el editor: {exc}")
            return
        self.agent.reload_bkode()
        self._add_system_message(f"Editado {target}; contexto recargado.")

    def action_show_models(self):
        self._show_models()

    def action_regenerate_context(self):
        self._regenerate_context()

    def action_show_tools(self):
        self._show_tools()

    def action_show_skills(self):
        self._show_skills()

    def action_toggle_safe_mode(self):
        self.safe_mode = not self.safe_mode
        if self.safe_mode:
            self._add_rich_message(Text("Safe mode: ON", style="bold green"))
        else:
            self._add_rich_message(Text("Safe mode: OFF", style="bold yellow"))

    def action_toggle_reasoning(self):
        """Ctrl+D alterna TODOS los bloques de razonamiento, no solo el último.

        Si alguno está expandido, colapsa todos; si ninguno lo está, expande
        hasta el presupuesto total (REASONING_MAX_EXPANDED_TOTAL). Así el atajo
        siempre alterna y el resto se abre con clic individual.
        """
        blocks = self.query(ThinkingBlock)
        if not blocks:
            return
        if any(block.expanded for block in blocks):
            for block in blocks:
                block.set_expanded(False)
            return
        budget = REASONING_MAX_EXPANDED_TOTAL
        for block in blocks:
            cost = len(block.thinking_content)
            if cost <= budget:
                block.set_expanded(True)
                budget -= cost
            else:
                block.set_expanded(False)

    def action_new_session(self):
        self._new_session()

    def action_list_sessions(self):
        self._show_sessions()

    def action_show_current_session(self):
        sid = self.agent._current_session_id or "No active session"
        n_msgs = len(self.agent.messages)
        self._add_system_message(f"Session: {sid}\nMessages: {n_msgs}")

    def action_load_session(self):
        self._prompt_session_id()

    def action_select_model(self):
        self._prompt_model_name()

    def action_show_history(self):
        lines = self._history[-20:]
        self._add_system_message(
            "\n".join(f"  {i+1}. {h}" for i, h in enumerate(lines))
            or "No history."
        )

    def _prompt_session_id(self) -> None:
        def on_dismiss(value: str | None):
            if value:
                self._load_session(value)
        self.push_screen(InputScreen("Session ID:", "tui_abc12345"), on_dismiss)

    def _prompt_model_name(self) -> None:
        def on_dismiss(value: str | None):
            if value:
                self._use_model(value)
        self.push_screen(InputScreen("Model name:", "gemma-4-26b"), on_dismiss)

    def action_copy_last_code(self):
        if not self.agent.messages:
            return
        last_msg = None
        for msg in reversed(self.agent.messages):
            if msg.role in ("assistant", "tool"):
                last_msg = msg
                break
        if last_msg and last_msg.content:
            import re
            code_blocks = re.findall(r"```[a-zA-Z0-9_+-]*\n?(.*?)```", last_msg.content, re.DOTALL)
            if code_blocks:
                self.copy_to_clipboard(code_blocks[-1].strip())
                self.notify("Code copied to clipboard!")
            else:
                self.copy_to_clipboard(last_msg.content.strip())
                self.notify("Message copied to clipboard!")

    def action_copy_last_response(self):
        if not self.agent.messages:
            return
        last_msg = None
        for msg in reversed(self.agent.messages):
            if msg.role == "assistant" and msg.content:
                last_msg = msg
                break
        if last_msg:
            self.copy_to_clipboard(last_msg.content.strip())
            self.notify("Last response copied to clipboard!")
        else:
            self.notify("No response to copy", severity="warning")

    def action_history_up(self):
        if self._history and self._history_pos > 0:
            self._history_pos -= 1
            self.query_one("#input-field", TextArea).text = self._history[self._history_pos]

    def action_history_down(self):
        if self._history_pos < len(self._history) - 1:
            self._history_pos += 1
            self.query_one("#input-field", TextArea).text = self._history[self._history_pos]
        else:
            self._history_pos = len(self._history)
            self.query_one("#input-field", TextArea).text = ""

    async def on_shutdown(self) -> None:
        self._stop_spinner()
        await self.agent.close()


def run_tui():
    app = BytIAKODEApp()
    app.run()


if __name__ == "__main__":
    run_tui()
