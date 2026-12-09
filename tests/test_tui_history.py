"""Historial y razonamiento en la TUI (ronda 2026-12-09).

Cubre: /load repinta desde cero (sin dejar la conversación anterior), respeta
los turnos sin respuesta de texto, pinta los tool bloqueados como error,
Ctrl+D con la tecla real y en estado mixto, y el tope de expansión total.
"""
import pytest
from unittest.mock import MagicMock

from bytia_kode.providers.client import Message
from bytia_kode.tui import (
    BytIAKODEApp,
    ChatMessage,
    REASONING_MAX_EXPANDED_TOTAL,
    REASONING_PREVIEW_CHARS,
    ThinkingBlock,
    ToolBlock,
)


class HistoryAgent:
    """Agent mínimo: historial ya cargado, sin providers reales."""

    def __init__(self, messages=None):
        self.config = MagicMock()
        self.messages = list(messages or [])
        self.providers = None
        self.on_tool_call = []
        self.on_tool_done = []
        self.on_subprocess = []
        self._bkode_path = None
        self._current_session_id = "hist1"
        self.is_processing = False

    def set_session(self, source="tui", source_ref=""):
        return "hist1"

    def load_session_by_id(self, session_id):
        return session_id == "hist1"

    def reset(self):
        self.messages = []

    def interrupt(self):
        pass

    async def kill(self):
        pass

    async def close(self):
        pass

    async def chat(self, text, provider=None):
        if False:  # pragma: no cover - generador vacío a propósito
            yield ""


async def _load_and_pause(app, pilot, session_id="hist1"):
    app._load_session(session_id)
    await pilot.pause()


@pytest.mark.asyncio
async def test_load_session_replaces_previous_and_keeps_reasoning_collapsed():
    messages = [
        Message(role="user", content="hola"),
        Message(
            role="assistant",
            content="[procesando herramientas...]",
            reasoning_content="Pienso en buscar",
        ),
        Message(role="tool", name="bash", content="salida"),
        Message(role="assistant", content="Listo."),
    ]
    app = BytIAKODEApp(agent=HistoryAgent(messages))

    async with app.run_test() as pilot:
        chat = app.query_one("#chat-area")
        chat.mount(ChatMessage("assistant", "vieja"))
        chat.mount(ThinkingBlock("viejo"))
        await pilot.pause()

        await _load_and_pause(app, pilot)

        reasoning_blocks = app.query(ThinkingBlock)
        assert len(reasoning_blocks) == 1
        assert reasoning_blocks.first().thinking_content == "Pienso en buscar"
        assert reasoning_blocks.first().expanded is False

        assistant_texts = [
            m.msg_content for m in app.query(ChatMessage) if m.role == "assistant"
        ]
        assert assistant_texts == ["Listo."]
        assert "vieja" not in assistant_texts
        assert "[procesando herramientas...]" not in "\n".join(assistant_texts)

        assert len(app.query(ToolBlock)) == 1
        assert app.msg_count == 2  # user + assistant final


@pytest.mark.asyncio
async def test_load_session_respects_sentinels_errors_and_unknown_roles():
    long_reasoning = "p" * 300
    messages = [
        Message(role="assistant", content="(sin respuesta de texto)"),
        Message(
            role="assistant",
            content=long_reasoning[:200],
            reasoning_content=long_reasoning,
        ),
        Message(role="assistant", content="[Error: provider caído]"),
        Message(role="tool", name="bash", content="[blocked] JEVAL"),
        Message(role="custom", content="rol raro"),
    ]
    app = BytIAKODEApp(agent=HistoryAgent(messages))

    async with app.run_test() as pilot:
        await _load_and_pause(app, pilot)

        assistant_texts = [
            m.msg_content for m in app.query(ChatMessage) if m.role == "assistant"
        ]
        assert assistant_texts == []

        errors = [m.msg_content for m in app.query(ChatMessage) if m.role == "error"]
        assert errors == ["[Error: provider caído]"]

        tool = app.query(ToolBlock).first()
        assert tool.tool_error is True

        systems = [
            m.msg_content for m in app.query(ChatMessage) if m.role == "system"
        ]
        assert any("[custom] rol raro" in text for text in systems)


@pytest.mark.asyncio
async def test_ctrl_d_key_expands_all_from_mixed_state():
    app = BytIAKODEApp(agent=HistoryAgent())

    async with app.run_test() as pilot:
        chat = app.query_one("#chat-area")
        first = ThinkingBlock("uno")
        second = ThinkingBlock("dos")
        chat.mount(first)
        chat.mount(second)
        await pilot.pause()

        first.set_expanded(True)
        app.query_one("#input-field").focus()
        await pilot.press("ctrl+d")
        await pilot.pause()

        # Regla: si alguno está expandido, Ctrl+D colapsa todos (toggle
        # reversible incluso con el presupuesto agotado).
        assert first.expanded is False
        assert second.expanded is False

        await pilot.press("ctrl+d")
        await pilot.pause()
        assert first.expanded is True
        assert second.expanded is True


@pytest.mark.asyncio
async def test_toggle_respects_global_expansion_budget(monkeypatch):
    monkeypatch.setattr(
        "bytia_kode.tui.REASONING_MAX_EXPANDED_TOTAL", 250_000
    )
    app = BytIAKODEApp(agent=HistoryAgent())

    async with app.run_test() as pilot:
        chat = app.query_one("#chat-area")
        blocks = [ThinkingBlock("x" * 100_000) for _ in range(3)]
        for block in blocks:
            chat.mount(block)
        await pilot.pause()

        app.action_toggle_reasoning()
        await pilot.pause()

        assert [b.expanded for b in blocks] == [True, True, False]

        # Con el presupuesto agotado, la segunda pulsación debe colapsar todo
        # (toggle reversible), no volver a expandir lo mismo.
        app.action_toggle_reasoning()
        await pilot.pause()
        assert [b.expanded for b in blocks] == [False, False, False]


def test_reasoning_preview_contracts():
    assert REASONING_PREVIEW_CHARS == 100_000
    assert REASONING_PREVIEW_CHARS >= 20_000
    assert REASONING_MAX_EXPANDED_TOTAL == 500_000

    block = ThinkingBlock("x" * 20_000)
    assert block._reasoning_preview() == "x" * 20_000

    overflow = ThinkingBlock("y" * (REASONING_PREVIEW_CHARS + 10))
    preview = overflow._reasoning_preview()
    assert preview.startswith("y" * REASONING_PREVIEW_CHARS)
    assert "chars total" in preview


@pytest.mark.asyncio
async def test_load_session_blocked_during_turn():
    app = BytIAKODEApp(agent=HistoryAgent([Message(role="user", content="hola")]))

    async with app.run_test() as pilot:
        chat = app.query_one("#chat-area")
        chat.mount(ChatMessage("user", "previa"))
        await pilot.pause()

        app.is_processing = True
        await _load_and_pause(app, pilot)
        app.is_processing = False

        systems = [
            m.msg_content for m in app.query(ChatMessage) if m.role == "system"
        ]
        assert any("No se puede cargar una sesión" in text for text in systems)

        users = [m.msg_content for m in app.query(ChatMessage) if m.role == "user"]
        assert "previa" in users
        assert "hola" not in users


@pytest.mark.asyncio
async def test_tool_error_uses_persisted_flag():
    messages = [
        Message(
            role="tool",
            name="bash",
            content="Security: command blocked by policy",
            is_error=True,
        ),
        Message(
            role="tool",
            name="bash",
            content="Error: esto es una salida normal del comando",
            is_error=False,
        ),
    ]
    app = BytIAKODEApp(agent=HistoryAgent(messages))

    async with app.run_test() as pilot:
        await _load_and_pause(app, pilot)
        blocks = list(app.query(ToolBlock))
        assert blocks[0].tool_error is True
        assert blocks[1].tool_error is False


@pytest.mark.asyncio
async def test_cancelled_turn_is_not_rendered_as_answer():
    messages = [
        Message(role="assistant", content="(respuesta cancelada)"),
        Message(role="assistant", content="", reasoning_content="Pienso"),
    ]
    app = BytIAKODEApp(agent=HistoryAgent(messages))

    async with app.run_test() as pilot:
        await _load_and_pause(app, pilot)

        assistant_texts = [
            m.msg_content for m in app.query(ChatMessage) if m.role == "assistant"
        ]
        assert assistant_texts == []
        assert len(app.query(ThinkingBlock)) == 1
