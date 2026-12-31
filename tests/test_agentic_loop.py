"""Tests for agentic loop termination — verifies the loop does not restart infinitely."""
import asyncio
import pytest
from pathlib import Path
from bytia_kode.config import WorkspaceConfig
from unittest.mock import AsyncMock, MagicMock, patch

from bytia_kode.providers.client import Message, ToolCall
from bytia_kode.agent import Agent


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Hermeticidad: load_identity() lee ~/.bytia-kode/prompts/ del $HOME real.
    # Un override del desarrollador cambiaría el SP de los tests (y un override
    # con engine_id fijo anularía los placeholders). Cada test usa su tmp_path.
    monkeypatch.setattr("bytia_kode.agent.USER_PROMPTS_DIR", tmp_path / "prompts")
    cfg = MagicMock()
    cfg.provider = MagicMock()
    # AST-26: el arranque del Agent lee la política de workspace del config
    cfg.workspace = WorkspaceConfig()
    cfg.notes_url = ""
    cfg.data_dir = tmp_path / "data"
    cfg.skills_dir = Path(tmp_path / "skills")
    with patch("bytia_kode.agent.load_system_prompt", return_value="You are BytIA."):
        a = Agent(cfg)
    return a


def _mock_stream_response(text="Hola, soy BytIA.", reasoning="", tool_calls=None):
    """Build a mock chat_stream that yields text, reasoning, and tool_call chunks."""
    chunks = []
    if reasoning:
        chunks.append(("reasoning", reasoning))
    if text:
        chunks.append(("text", text))
    if tool_calls is not None:
        chunks.append(("tool_calls", tool_calls))

    async def _stream(**kwargs):
        for chunk_type, data in chunks:
            yield chunk_type, data

    return _stream


class TestAgenticLoopTermination:
    """Verify the agentic loop exits correctly after a complete response."""

    @pytest.mark.asyncio
    async def test_text_response_exits_loop(self, agent):
        """After a normal text response (no tool calls), the loop must exit immediately."""
        mock_provider = AsyncMock()
        mock_provider.chat_stream = _mock_stream_response(text="Respuesta directa.")

        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        collected = []
        async for chunk in agent.chat("hola"):
            collected.append(chunk)

        assert any("Respuesta directa." in str(c) for c in collected)
        assert len(agent.messages) == 2  # user + assistant
        assert agent.messages[0].role == "user"
        assert agent.messages[1].role == "assistant"
        assert "Respuesta directa." in agent.messages[1].content

    @pytest.mark.asyncio
    async def test_reasoning_response_exits_loop(self, agent):
        """Reasoning + text response must exit loop and store both."""
        mock_provider = AsyncMock()
        mock_provider.chat_stream = _mock_stream_response(
            reasoning="Pensando...", text="Mi respuesta."
        )

        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        collected = []
        async for chunk in agent.chat("test"):
            collected.append(chunk)

        assert len(agent.messages) == 2
        assert "<reasoning>" not in agent.messages[1].content
        assert agent.messages[1].content == "Mi respuesta."

    @pytest.mark.asyncio
    async def test_empty_text_reasoning_only_exits_loop(self, agent):
        """When model returns only reasoning (no text), loop must still exit."""
        mock_provider = AsyncMock()
        mock_provider.chat_stream = _mock_stream_response(
            text="", reasoning="Solo pensando..."
        )

        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        collected = []
        async for chunk in agent.chat("test"):
            collected.append(chunk)

        assert len(agent.messages) == 2
        # El razonamiento va en reasoning_content, no como respuesta falsa.
        assert agent.messages[1].content == ""
        assert agent.messages[1].reasoning_content == "Solo pensando..."

    @pytest.mark.asyncio
    async def test_cancellation_saves_partial_and_exits(self, agent):
        """When user cancels mid-stream, partial response is saved and loop exits."""
        chunks = [
            ("text", "Hola, "),
            ("text", "estaba pens"),
        ]
        chunk_idx = 0

        async def _stream(**kwargs):
            nonlocal chunk_idx
            for ct, data in chunks:
                if chunk_idx >= 1:
                    agent._cancel_event.set()
                    yield ct, data
                    return
                yield ct, data
                chunk_idx += 1

        mock_provider = AsyncMock()
        mock_provider.chat_stream = _stream
        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        collected = []
        async for chunk in agent.chat("test"):
            collected.append(chunk)

        assert len(agent.messages) == 2
        assert agent.messages[1].role == "assistant"
        assert "Hola, " in agent.messages[1].content or "estaba pens" in agent.messages[1].content

    @pytest.mark.asyncio
    async def test_no_infinite_loop_on_normal_response(self, agent):
        """The provider must be called exactly once for a simple text response."""
        call_count = 0

        async def _stream(**kwargs):
            nonlocal call_count
            call_count += 1
            yield "text", f"Respuesta #{call_count}"

        mock_provider = AsyncMock()
        mock_provider.chat_stream = _stream
        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        collected = []
        async for chunk in agent.chat("test"):
            collected.append(chunk)

        assert call_count == 1, f"Provider was called {call_count} times — loop is not terminating!"
        assert len(agent.messages) == 2

    @pytest.mark.asyncio
    async def test_session_persistence_on_normal_response(self, agent):
        """Assistant response is persisted to session store."""
        mock_provider = AsyncMock()
        mock_provider.chat_stream = _mock_stream_response(text="Persisted!")

        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        sid = agent._session_store.create_session("tui")
        agent._current_session_id = sid

        async for chunk in agent.chat("test"):
            pass

        msgs = agent._session_store.load_messages(sid)
        assert len(msgs) == 2
        assert msgs[0]["role"] == "user"
        assert msgs[1]["role"] == "assistant"
        assert "Persisted!" in msgs[1]["content"]


class TestInterruptBetweenIterations:
    """H1: the cancel event is cleared once per turn, not per iteration —
    an interrupt pressed while the tools of an iteration execute must
    survive into the next iteration check."""

    @pytest.mark.asyncio
    async def test_interrupt_during_tool_execution_stops_loop(self, agent):
        """Interrupt set while a tool runs must cut the follow-up iteration
        (the old per-iteration clear() wiped it and streamed a full answer)."""
        from bytia_kode.tools.registry import ToolResult

        call_count = 0

        def _tool_call():
            tc = MagicMock()
            tc.id = "tc_h1"
            tc.function = {"name": "bash", "arguments": '{"command": "true"}'}
            # chat() stores tc.model_dump() into Message.tool_calls (list[dict])
            tc.model_dump = lambda: {
                "id": "tc_h1",
                "function": {"name": "bash", "arguments": '{"command": "true"}'},
            }
            return tc

        async def _stream(**kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                yield "tool_calls", [_tool_call()]
            else:
                yield "text", "respuesta-tras-interrupt"

        mock_provider = AsyncMock()
        mock_provider.chat_stream = _stream
        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        async def _execute(name, args, **kw):
            agent._cancel_event.set()  # the user presses interrupt mid-tool
            return ToolResult(output="ok", error=False)

        agent.tools.execute = _execute

        collected = []
        async for chunk in agent.chat("test"):
            collected.append(chunk)

        assert "respuesta-tras-interrupt" not in [str(c) for c in collected]
        assert any("[interrupted]" in str(c) for c in collected)


class TestKillKeepsCancelEvent:
    """H2: kill() must NOT clear the cancel event — kill() can return before
    the chat loop has observed the set(), and the old final clear() lost it."""

    @pytest.mark.asyncio
    async def test_kill_leaves_event_set(self, agent):
        await agent.kill()
        assert agent._cancel_event.is_set()

    @pytest.mark.asyncio
    async def test_kill_mid_stream_interrupts_output(self, agent):
        """A /kill landing mid-stream cuts the remaining chunks."""

        async def _stream(**kwargs):
            yield "text", "par"
            await agent.kill()
            yield "text", "tial-de-la-respuesta"

        mock_provider = AsyncMock()
        mock_provider.chat_stream = _stream
        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        collected = []
        async for chunk in agent.chat("test"):
            collected.append(chunk)

        assert "tial-de-la-respuesta" not in [str(c) for c in collected]
        assert agent._cancel_event.is_set()


class TestSessionAutoTitle:
    """M4: the session auto-title fires on the FIRST turn — msg_count_before
    counts the just-appended user message, so the first turn is 1, not 0."""

    @pytest.mark.asyncio
    async def test_title_set_on_first_turn_and_kept_on_second(self, agent):
        mock_provider = AsyncMock()
        mock_provider.chat_stream = _mock_stream_response(text="Hola!")
        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        sid = agent._session_store.create_session("tui")
        agent._current_session_id = sid

        async for _ in agent.chat("primer mensaje del turno uno"):
            pass
        assert agent._session_store.get_metadata(sid).title == "primer mensaje del turno uno"

        async for _ in agent.chat("segundo turno"):
            pass
        assert agent._session_store.get_metadata(sid).title == "primer mensaje del turno uno"


class TestProviderFallback:
    """Verify automatic provider fallback when primary fails."""

    @pytest.mark.asyncio
    async def test_fallback_on_primary_failure(self, agent):
        """When primary fails, agent falls back to next available provider."""
        failing_provider = AsyncMock()
        failing_provider.chat_stream = MagicMock(side_effect=ConnectionError("Primary down"))

        working_provider = AsyncMock()
        working_provider.chat_stream = _mock_stream_response(text="Fallback response.")

        agent.providers._primary = failing_provider
        agent.providers._fallback = working_provider
        agent.providers._circuits["primary"]._failure_threshold = 1

        agent.providers.get = MagicMock(side_effect=lambda name: {
            "primary": failing_provider,
            "fallback": working_provider,
        }[name])
        agent.providers.get_healthy = MagicMock(return_value=(failing_provider, "primary"))

        collected = []
        async for chunk in agent.chat("test"):
            collected.append(chunk)

        assert any("Fallback response" in str(c) for c in collected)

    @pytest.mark.asyncio
    async def test_fallback_switch_on_provider_failure(self, agent):
        """Agent retries with next provider when primary fails, no system messages needed."""
        failing_provider = AsyncMock()
        failing_provider.chat_stream = MagicMock(side_effect=ConnectionError("Down"))

        working_provider = AsyncMock()
        working_provider.chat_stream = _mock_stream_response(text="OK from fallback")

        agent.providers._primary = failing_provider
        agent.providers._fallback = working_provider
        agent.providers._circuits["primary"]._failure_threshold = 1

        agent.providers.get = MagicMock(side_effect=lambda name: {
            "primary": failing_provider,
            "fallback": working_provider,
        }[name])
        agent.providers.get_healthy = MagicMock(return_value=(failing_provider, "primary"))

        collected = []
        async for chunk in agent.chat("test"):
            collected.append(chunk)

        assert any("OK from fallback" in str(c) for c in collected)

    @pytest.mark.asyncio
    async def test_all_providers_fail_yields_error(self, agent):
        """When all providers fail, yields ('error', msg)."""
        failing = AsyncMock()
        failing.chat_stream = MagicMock(side_effect=ConnectionError("All down"))

        agent.providers._primary = failing
        agent.providers._fallback = failing
        agent.providers._local = failing
        for cb in agent.providers._circuits.values():
            cb._failure_threshold = 1

        agent.providers.get = MagicMock(return_value=failing)
        agent.providers.get_healthy = MagicMock(return_value=(failing, "primary"))

        collected = []
        async for chunk in agent.chat("test"):
            collected.append(chunk)

        error_msgs = [c for c in collected if isinstance(c, tuple) and c[0] == "error"]
        assert len(error_msgs) >= 1


class TestToolErrorMemory:
    """FIX-3: Tool Error Memory prevents re-executing rejected tool calls."""

    @pytest.mark.asyncio
    async def test_blocked_tool_call_skipped(self, agent):
        """A tool call previously rejected should be skipped with [blocked] message."""
        from bytia_kode.tools.registry import ToolResult

        tool_call = MagicMock()
        tool_call.id = "tc_001"
        tool_call.function = {"name": "bash", "arguments": '{"command": "rm -rf /"}'}

        async def _execute(name, args, **kw):
            return ToolResult(output="Security: command blocked by policy", error=True)

        agent.tools.execute = _execute

        await agent._handle_tool_calls([tool_call])

        error_msgs = [m for m in agent.messages if m.role == "tool" and "[blocked]" in m.content]
        assert len(error_msgs) == 0  # first call executes normally

        await agent._handle_tool_calls([tool_call])

        blocked_msgs = [m for m in agent.messages if m.role == "tool" and "[blocked]" in m.content]
        assert len(blocked_msgs) == 1
        assert "Previously rejected" in blocked_msgs[0].content

    @pytest.mark.asyncio
    async def test_different_command_not_blocked(self, agent):
        """A different command should not be blocked by previous error memory."""
        from bytia_kode.tools.registry import ToolResult

        async def _execute(name, args, **kw):
            return ToolResult(output="Security: blocked", error=True)

        agent.tools.execute = _execute

        tc1 = MagicMock()
        tc1.id = "tc_001"
        tc1.function = {"name": "bash", "arguments": '{"command": "rm -rf /"}'}

        tc2 = MagicMock()
        tc2.id = "tc_002"
        tc2.function = {"name": "bash", "arguments": '{"command": "ls -la"}'}

        await agent._handle_tool_calls([tc1])
        await agent._handle_tool_calls([tc2])

        blocked = [m for m in agent.messages if "[blocked]" in (m.content or "")]
        assert len(blocked) == 0  # tc2 is different, not blocked

    @pytest.mark.asyncio
    async def test_non_dangerous_tool_not_tracked(self, agent):
        """file_read and grep errors should NOT be remembered (safe to retry)."""
        from bytia_kode.tools.registry import ToolResult

        async def _execute(name, args, **kw):
            return ToolResult(output="File not found", error=True)

        agent.tools.execute = _execute

        tc = MagicMock()
        tc.id = "tc_003"
        tc.function = {"name": "file_read", "arguments": '{"path": "/no/existe"}'}

        await agent._handle_tool_calls([tc])
        await agent._handle_tool_calls([tc])

        blocked = [m for m in agent.messages if "[blocked]" in (m.content or "")]
        assert len(blocked) == 0  # file_read is not tracked

    @pytest.mark.asyncio
    async def test_error_memory_hashes_command_only(self, agent):
        """Same command with different workdir/timeout must produce same hash and be blocked."""
        from bytia_kode.tools.registry import ToolResult

        async def _execute(name, args, **kw):
            return ToolResult(output="Security: command chain not allowed", error=True)

        agent.tools.execute = _execute

        tc1 = MagicMock()
        tc1.id = "tc_010"
        tc1.function = {"name": "bash", "arguments": '{"command": "cd /tmp && ls", "workdir": "/home"}'}

        tc2 = MagicMock()
        tc2.id = "tc_011"
        tc2.function = {"name": "bash", "arguments": '{"command": "cd /tmp && ls", "workdir": "/opt"}'}

        await agent._handle_tool_calls([tc1])

        agent.messages.clear()
        await agent._handle_tool_calls([tc2])

        blocked = [m for m in agent.messages if "[blocked]" in (m.content or "")]
        assert len(blocked) == 1, "Same command with different workdir should be blocked by hash"

    @pytest.mark.asyncio
    async def test_error_memory_blocks_security_policy_rejections(self, agent):
        """Security policy rejections (pipe, chain, etc.) must be remembered and blocked."""
        from bytia_kode.tools.registry import ToolResult

        async def _execute(name, args, **kw):
            return ToolResult(output="Security policy: pipe not allowed in bash tool.", error=True)

        agent.tools.execute = _execute

        tc = MagicMock()
        tc.id = "tc_020"
        tc.function = {"name": "bash", "arguments": '{"command": "ls | grep foo"}'}

        await agent._handle_tool_calls([tc])

        agent.messages.clear()
        await agent._handle_tool_calls([tc])

        blocked = [m for m in agent.messages if "[blocked]" in (m.content or "")]
        assert len(blocked) == 1
        assert "pipe not allowed" in blocked[0].content


class TestWorkspaceContextInSystemPrompt:
    """FIX-4: System prompt includes workspace context for sandbox awareness."""

    def test_system_prompt_contains_cwd(self, agent, tmp_path):
        """The system prompt must contain the current working directory."""
        agent._identity_dirty = True
        sp = agent._build_system_prompt()

        assert "Workspace Context" in sp
        assert str(tmp_path) in sp

    def test_system_prompt_contains_sandbox_warning(self, agent, tmp_path):
        """The system prompt must mention sandbox constraints (AST-26: also
        the active mode and the exits named in the block errors)."""
        agent._identity_dirty = True
        sp = agent._build_system_prompt()

        assert "Workspace mode: permissive" in sp
        assert "trusted paths" in sp
        assert "workspace.trusted_paths" in sp

    def test_workspace_context_with_trusted_paths(self, agent, tmp_path):
        """Trusted paths beyond CWD should appear in the system prompt."""
        from bytia_kode.tools.registry import set_trusted_paths

        trusted = tmp_path / "external"
        trusted.mkdir()
        set_trusted_paths([trusted])

        agent._identity_dirty = True
        sp = agent._build_system_prompt()

        assert str(trusted) in sp


class TestActiveEngineInSystemPrompt:
    """2026-12-09, sesión tui_fa3215e8: el SP debe declarar el motor REAL.

    La sesión corría sobre Unsloth/Qwen4-35B-A3B-GGUF, pero el prompt no lo
    decía: el modelo fue a buscarse en el .env y los logs del router y concluyó
    (mal) que era gpt-oss-20b. El runtime ahora recibe el provider pinneado de
    la sesión y sus placeholders se sustituyen en TODO el payload.
    """

    def test_pinned_provider_model_appears_in_sp(self, agent):
        client = agent.providers._unsloth
        assert client is not None
        client.base_url = "http://localhost:8888/v1"
        client.model = "unsloth/Qwen4-35B-A3B-GGUF"
        agent.providers.pin("unsloth")
        try:
            agent._identity_dirty = True
            sp = agent._build_system_prompt()
        finally:
            agent.providers.pin(None)

        assert "unsloth/Qwen4-35B-A3B-GGUF" in sp
        assert "Unsloth Studio" in sp
        assert "auto-detect from models.ini" not in sp

    @pytest.mark.asyncio
    async def test_unpinned_session_reports_effective_provider(self, agent):
        """Sin pin, el SP debe declarar el provider que atiende el turno (walk),
        no el primario. Es el incidente tui_fa3215e8 en modo auto."""
        mock = AsyncMock()
        mock.model = "unsloth/Qwen4-35B-A3B-GGUF"
        mock.base_url = "http://localhost:8888/v1"
        captured = {}

        async def _stream(**kwargs):
            captured.setdefault("messages", kwargs.get("messages", []))
            yield ("text", "ok")

        mock.chat_stream = _stream
        agent.providers.get = MagicMock(return_value=mock)
        agent.providers.get_healthy = MagicMock(return_value=(mock, "unsloth"))
        agent._initialized = True

        async for _ in agent.chat("hola"):
            pass

        system = captured["messages"][0].content
        assert "Unsloth Studio" in system
        assert "unsloth/Qwen4-35B-A3B-GGUF" in system
        assert "llama.cpp router" not in system

    def test_model_change_invalidates_cached_engine(self, agent):
        client = agent.providers._unsloth
        client.base_url = "http://localhost:8888/v1"
        client.model = "unsloth/Qwen3.8-27B-GGUF"
        agent.providers.pin("unsloth")
        try:
            agent._identity_dirty = True
            first = agent._build_system_prompt()
            client.model = "unsloth/Qwen4-35B-A3B-GGUF"
            second = agent._build_system_prompt()
        finally:
            agent.providers.pin(None)

        assert "unsloth/Qwen3.8-27B-GGUF" in first
        assert "unsloth/Qwen4-35B-A3B-GGUF" in second

    def test_session_store_roundtrip_reasoning_and_tool_name(self, agent):
        agent.set_session(source="tui")
        sid = agent._current_session_id
        agent._session_store.append_message(
            sid, "assistant", "", reasoning_content="Pienso", name=None
        )
        agent._session_store.append_message(
            sid, "tool", "[blocked] x", tool_call_id="t1", name="bash"
        )

        assert agent.load_session_by_id(sid) is True
        assert agent.messages[0].reasoning_content == "Pienso"
        assert agent.messages[1].name == "bash"
        assert agent.messages[1].content == "[blocked] x"

    def test_no_unresolved_engine_placeholders(self, agent):
        agent.providers.pin("unsloth")
        try:
            agent._identity_dirty = True
            sp = agent._build_system_prompt()
        finally:
            agent.providers.pin(None)

        for placeholder in (
            "{{environment}}",
            "{{engine_id}}",
            "{{engine_family}}",
            "{{endpoint}}",
            "{{context_limit}}",
            "{{max_output}}",
        ):
            assert placeholder not in sp

    def test_sp_declares_tool_policy(self, agent):
        agent._identity_dirty = True
        sp = agent._build_system_prompt()

        assert "subprocess.exec" in sp
        assert "web_fetch blocks" in sp

    def test_provider_switch_invalidates_cached_engine(self, agent):
        """Cambiar de provider en caliente no puede dejar el engine_id viejo:
        el SP está cacheado y msg_count no cambia al pulsar F4."""
        agent._identity_dirty = True
        first = agent._build_system_prompt()

        client = agent.providers._unsloth
        client.base_url = "http://localhost:8888/v1"
        client.model = "unsloth/Qwen4-35B-A3B-GGUF"
        agent.providers.pin("unsloth")
        try:
            second = agent._build_system_prompt()
        finally:
            agent.providers.pin(None)

        assert "llama.cpp router" in first
        assert "unsloth/Qwen4-35B-A3B-GGUF" in second
        assert "llama.cpp router" not in second

    @pytest.mark.asyncio
    async def test_failover_unpinned_sp_declares_new_provider(self, agent):
        """La condición 1 exige el SP de la iteración POSTERIOR al failover."""
        failing = AsyncMock()
        failing.model = "unsloth/Qwen4-35B-A3B-GGUF"
        failing.base_url = "http://localhost:8888/v1"
        failing.chat_stream = MagicMock(side_effect=ConnectionError("down"))

        working = AsyncMock()
        working.model = "qwen3.8-flash-next"
        working.base_url = "http://localhost:11434/v1"
        captured = []

        async def _stream(**kwargs):
            captured.append(kwargs.get("messages", []))
            yield ("text", "ok")

        working.chat_stream = _stream
        agent.providers.get = MagicMock(
            side_effect=lambda name: {"unsloth": failing, "local": working}.get(
                name, working
            )
        )
        agent.providers.get_healthy = MagicMock(return_value=(failing, "unsloth"))
        agent._initialized = True

        async for _ in agent.chat("hola"):
            pass

        system = captured[-1][0].content
        assert "Ollama" in system
        assert "qwen3.8-flash-next" in system
        assert "Unsloth Studio" not in system
        assert "unsloth/Qwen4-35B-A3B-GGUF" not in system

    def test_cache_invalidates_with_msg_count_model_and_url(self, agent):
        client = agent.providers._unsloth
        client.base_url = "http://localhost:8888/v1"
        client.model = "unsloth/Qwen3.8-27B-GGUF"
        agent.providers.pin("unsloth")
        try:
            agent._identity_dirty = True
            first = agent._build_system_prompt()
            agent.messages.append(Message(role="user", content="x"))
            client.model = "unsloth/Qwen4-35B-A3B-GGUF"
            second = agent._build_system_prompt()
            client.base_url = "http://otra:8888/v1"
            third = agent._build_system_prompt()
        finally:
            agent.providers.pin(None)

        assert "unsloth/Qwen3.8-27B-GGUF" in first
        assert "unsloth/Qwen4-35B-A3B-GGUF" in second
        assert "Qwen3.8" not in second
        assert "http://otra:8888/v1" in third
        assert "http://localhost:8888/v1" not in third

    def test_empty_model_and_url_are_normalized(self, agent):
        client = agent.providers._unsloth
        client.model = ""
        client.base_url = ""
        agent.providers.pin("unsloth")
        try:
            agent._identity_dirty = True
            sp = agent._build_system_prompt()
        finally:
            agent.providers.pin(None)

        assert 'engine_id: ""' not in sp
        assert 'endpoint: ""' not in sp


class TestSessionStorePersistence:
    """El store conserva lo que la recarga necesita (no solo el texto)."""

    def test_roundtrip_is_error_flag(self, agent):
        agent.set_session(source="tui")
        sid = agent._current_session_id
        agent._session_store.append_message(
            sid, "tool", "Security: command blocked", name="bash", is_error=True
        )

        assert agent.load_session_by_id(sid) is True
        assert agent.messages[0].is_error is True

    def test_cancelled_turn_persists_reasoning_without_sentinel(self, agent):
        agent.set_session(source="tui")
        sid = agent._current_session_id
        agent._persist_cancelled_response("", "Pienso")

        assert agent.messages[-1].content == ""
        assert agent.messages[-1].reasoning_content == "Pienso"

        assert agent.load_session_by_id(sid) is True
        assert agent.messages[-1].content == ""
        assert agent.messages[-1].reasoning_content == "Pienso"


class TestEmptyResponse:
    """Un turno sin texto ni herramientas no puede quedar mudo.

    Incidente 2026-11-15: con el prompt por encima de la ventana real del motor,
    el modelo cerraba el stream sin contenido y la UI se quedaba mostrando
    "[procesando herramientas...]" indefinidamente.
    """

    @pytest.mark.asyncio
    async def test_empty_response_emits_error_chunk(self, agent):
        mock_provider = AsyncMock()
        mock_provider.chat_stream = _mock_stream_response(
            text="", reasoning="", tool_calls=None
        )
        mock_provider.model = "unsloth/Qwen3.8-27B-GGUF"

        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        collected = []
        async for chunk in agent.chat("hola"):
            collected.append(chunk)

        errors = [c for c in collected if isinstance(c, tuple) and c[0] == "error"]
        assert errors, "un turno vacío debe emitir un chunk de error visible"
        assert "respuesta vacía" in errors[0][1]

    @pytest.mark.asyncio
    async def test_text_response_emits_no_error_chunk(self, agent):
        mock_provider = AsyncMock()
        mock_provider.chat_stream = _mock_stream_response(text="Hola.")
        mock_provider.model = "unsloth/Qwen3.8-27B-GGUF"

        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        collected = []
        async for chunk in agent.chat("hola"):
            collected.append(chunk)

        errors = [c for c in collected if isinstance(c, tuple) and c[0] == "error"]
        assert not errors


class TestToolResultGuard:
    """El guard de tamaño es el único punto donde se recorta lo que va al modelo."""

    @pytest.mark.asyncio
    async def test_large_tool_result_is_truncated_in_context(self, agent, monkeypatch):
        from bytia_kode.tools.registry import ToolResult

        monkeypatch.setenv("KODE_MAX_TOOL_RESULT_CHARS", "500")
        big = "A" * 5000 + "FINAL"
        calls = {"n": 0}

        async def fake_execute(name, args, on_subprocess=None):
            return ToolResult(output=big, error=False)

        agent.tools.execute = fake_execute

        async def chat_stream(**kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                yield (
                    "tool_calls",
                    [
                        ToolCall(
                            id="tc1",
                            type="function",
                            function={"name": "bash", "arguments": "{}"},
                        )
                    ],
                )
            else:
                yield ("text", "listo")

        mock_provider = AsyncMock()
        mock_provider.chat_stream = chat_stream
        mock_provider.model = "unsloth/Qwen3.8-27B-GGUF"
        agent.providers._primary = mock_provider
        agent.providers.get = MagicMock(return_value=mock_provider)
        agent.providers.get_healthy = MagicMock(return_value=(mock_provider, "primary"))

        async for _chunk in agent.chat("lee algo"):
            pass

        tool_msgs = [m for m in agent.messages if m.role == "tool"]
        assert tool_msgs, "debe existir un mensaje de herramienta"
        assert "resultado truncado" in tool_msgs[0].content
        assert "FINAL" in tool_msgs[0].content  # la cola se conserva
        spills = list((agent.config.data_dir / "tool-results").rglob("*.txt"))
        assert spills, "el original debe quedar en disco"
        assert spills[0].read_text(encoding="utf-8") == big
