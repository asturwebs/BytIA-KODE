"""Configurable failover chain, Strata slot and per-turn failover."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from bytia_kode.agent import MAX_CONTEXT_TOKENS, Agent
from bytia_kode.config import AppConfig, ProviderConfig, TelegramConfig
from bytia_kode.providers.manager import ProviderManager

CHAIN_VARS = ("PROVIDER_CHAIN", "TELEGRAM_PROVIDER_CHAIN", "STRATA_BASE_URL",
              "STRATA_MODEL", "STRATA_MAX_CONTEXT", "STRATA_EXTRA_BODY",
              "FALLBACK_MAX_CONTEXT", "LOCAL_COLD_TIMEOUT", "DEEPSEEK_MAX_CONTEXT")


@pytest.fixture(autouse=True)
def all_slots(monkeypatch):
    """Every slot configured, nothing inherited from the operator's .env."""
    for var in CHAIN_VARS:
        monkeypatch.delenv(var, raising=False)
    for slot, port in (("PROVIDER", 1), ("LOCAL", 2), ("UNSLOTH", 3),
                       ("FALLBACK", 4), ("DEEPSEEK", 5), ("STRATA", 6)):
        monkeypatch.setenv(f"{slot}_BASE_URL", f"http://127.0.0.1:{port}/v1")
        monkeypatch.setenv(f"{slot}_API_KEY", "k")
        monkeypatch.setenv(f"{slot}_MODEL", f"{slot.lower()}-model")


def _manager(monkeypatch, chain="", **env):
    monkeypatch.setenv("PROVIDER_CHAIN", chain)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return ProviderManager(ProviderConfig())


class TestChainConfig:
    def test_default_chain_unchanged_without_setting(self, monkeypatch):
        mgr = _manager(monkeypatch)
        assert mgr.chain == ["unsloth", "local", "fallback", "deepseek"]
        assert mgr.startup_warnings == []

    def test_custom_order(self, monkeypatch):
        mgr = _manager(monkeypatch, " Strata, fallback ,deepseek,strata,")
        assert mgr.chain == ["strata", "fallback", "deepseek"]
        assert mgr.get_healthy()[1] == "strata"

    def test_slots_outside_the_chain_stay_pinnable(self, monkeypatch):
        mgr = _manager(monkeypatch, "strata,fallback")
        assert mgr.list_available() == ["strata", "fallback"]
        assert mgr.list_pinnable() == [
            "strata", "fallback", "unsloth", "local", "deepseek", "primary"]

    @pytest.mark.parametrize("bad", ["primary", "stratta"])
    def test_unknown_slot_is_dropped_with_warning(self, monkeypatch, bad):
        mgr = _manager(monkeypatch, f"{bad},fallback")
        assert mgr.chain == ["fallback"]
        assert bad in mgr.startup_warnings[0]

    def test_unconfigured_slot_is_dropped_with_warning(self, monkeypatch):
        mgr = _manager(monkeypatch, "strata,fallback", STRATA_BASE_URL="")
        assert mgr.strata is None
        assert mgr.chain == ["fallback"]
        assert "strata" in mgr.startup_warnings[0]

    def test_unusable_chain_falls_back_to_default(self, monkeypatch):
        mgr = _manager(monkeypatch, "nope")
        assert mgr.chain == ["unsloth", "local", "fallback", "deepseek"]
        assert len(mgr.startup_warnings) == 2


class TestStrataSlot:
    def test_absent_unless_configured(self, monkeypatch):
        monkeypatch.delenv("STRATA_BASE_URL")
        mgr = _manager(monkeypatch)
        assert "strata" not in mgr.list_pinnable()
        with pytest.raises(ValueError, match="No strata provider"):
            mgr.get("strata")

    def test_extra_body_and_context(self, monkeypatch):
        mgr = _manager(monkeypatch, STRATA_MAX_CONTEXT="409600",
                       STRATA_EXTRA_BODY='{"reasoning_effort": "high"}')
        assert mgr.get("strata").extra_body == {"reasoning_effort": "high"}
        assert mgr.get_context_limit("strata") == 409600


class TestFirstChunkTimeout:
    def test_local_slots_wait_longer_than_cloud(self, monkeypatch):
        mgr = _manager(monkeypatch, LOCAL_COLD_TIMEOUT="200")
        for slot in ("strata", "unsloth", "local", "primary"):
            assert mgr.first_chunk_timeout(slot) == 200
        for slot in ("fallback", "deepseek"):
            assert mgr.first_chunk_timeout(slot) == 60
        for slot in ("strata", "unsloth", "local"):
            assert mgr.get(slot).timeout > 200  # httpx nunca corta antes

    @pytest.mark.asyncio
    async def test_only_the_first_chunk_gets_the_long_wait(self):
        async def stream():
            await asyncio.sleep(0.05)
            yield ("text", "a")
            await asyncio.sleep(5)
            yield ("text", "b")

        got = []
        with pytest.raises(TimeoutError):
            async for chunk in Agent._stream_with_timeout(
                None, stream(), timeout=0.02, first_timeout=2
            ):
                got.append(chunk)
        assert got == [("text", "a")]


class TestStartupModelCheck:
    async def _detect(self, mgr, catalog):
        for slot in ("primary", *mgr.LOCAL_SLOTS):
            mgr.get(slot).list_models = AsyncMock(return_value=catalog.get(slot, []))
        return await mgr.auto_detect_model()

    @pytest.mark.asyncio
    async def test_missing_model_is_reported(self, monkeypatch):
        """Incident 2026-12-21: LOCAL_MODEL pointed to a deleted Ollama tag."""
        mgr = _manager(monkeypatch, LOCAL_MODEL="glm-4.7-flash")
        await self._detect(mgr, {"local": ["gemma4:latest"]})
        assert len(mgr.startup_warnings) == 1
        assert "glm-4.7-flash" in mgr.startup_warnings[0]
        assert "gemma4:latest" in mgr.startup_warnings[0]

    @pytest.mark.asyncio
    async def test_equivalent_names_are_accepted(self, monkeypatch):
        mgr = _manager(monkeypatch, LOCAL_MODEL="gemma4", UNSLOTH_MODEL="org/Q:UD-Q4")
        await self._detect(mgr, {"local": ["gemma4:latest"], "unsloth": ["org/Q"]})
        assert mgr.startup_warnings == []

    @pytest.mark.asyncio
    async def test_detected_only_counts_the_chain(self, monkeypatch):
        mgr = _manager(monkeypatch, "fallback,deepseek")
        assert await self._detect(mgr, {"local": ["local-model"]}) is False
        assert mgr.get_healthy()[1] == "fallback"

    @pytest.mark.asyncio
    async def test_strata_auto_model(self, monkeypatch):
        mgr = _manager(monkeypatch, "strata", STRATA_MODEL="auto")
        assert await self._detect(mgr, {"strata": ["swift"]}) is True
        assert mgr.get("strata").model == "swift"


@pytest.fixture
def make_agent(tmp_path, monkeypatch):
    def _make(chain, broken=(), **env):
        monkeypatch.setenv("PROVIDER_CHAIN", chain)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        agent = Agent(AppConfig(data_dir=tmp_path))
        agent._initialized = True
        calls = []
        for slot in agent.providers.CHAIN_SLOTS:
            def _stream(_slot=slot, **kwargs):
                async def gen():
                    calls.append(_slot)
                    if _slot in broken:
                        raise ConnectionError("down")
                    yield ("text", _slot)
                return gen()
            agent.providers.get(slot).chat_stream = _stream
        return agent, calls
    return _make


async def _run(agent):
    return [chunk async for chunk in agent.chat("hola")]


class TestFailoverWithinTurn:
    @pytest.mark.asyncio
    async def test_two_broken_engines_reach_the_third(self, make_agent):
        """Before the fix the turn bounced strata -> fallback -> strata..."""
        agent, calls = make_agent("strata,fallback,deepseek", {"strata", "fallback"})
        out = await _run(agent)
        assert calls == ["strata", "fallback", "deepseek"]
        assert "deepseek" in out

    @pytest.mark.asyncio
    async def test_all_broken_ends_with_error_after_one_try_each(self, make_agent):
        agent, calls = make_agent("strata,fallback", {"strata", "fallback"})
        out = await _run(agent)
        assert calls == ["strata", "fallback"]
        assert out[-1][0] == "error"

    @pytest.mark.asyncio
    async def test_next_turn_starts_again_at_the_head(self, make_agent):
        broken = {"strata"}
        agent, calls = make_agent("strata,fallback", broken)
        await _run(agent)
        broken.clear()
        await _run(agent)
        assert calls == ["strata", "fallback", "strata"]

    @pytest.mark.asyncio
    async def test_context_limit_follows_the_slot(self, make_agent):
        broken = set()
        agent, _ = make_agent("strata,fallback", broken, STRATA_MAX_CONTEXT="409600")
        await _run(agent)
        assert agent._max_context_tokens == 409600
        broken.add("strata")
        await _run(agent)
        assert agent._max_context_tokens == MAX_CONTEXT_TOKENS


class TestTelegramChain:
    def _bot(self, tmp_path):
        from bytia_kode.telegram.bot import TelegramBot

        config = AppConfig(
            data_dir=tmp_path,
            telegram=TelegramConfig(bot_token="1:x", allowed_users=["7"]),
        )
        return TelegramBot(config)

    def test_bot_chain_overrides_the_general_one(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROVIDER_CHAIN", "strata,fallback")
        monkeypatch.setenv("TELEGRAM_PROVIDER_CHAIN", "fallback,deepseek")
        assert self._bot(tmp_path)._get_agent("7").providers.chain == ["fallback", "deepseek"]

    def test_bot_uses_the_general_chain_by_default(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROVIDER_CHAIN", "strata,fallback")
        assert self._bot(tmp_path)._get_agent("7").providers.chain == ["strata", "fallback"]

    @pytest.mark.asyncio
    async def test_model_command_reports_the_engine_in_use(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TELEGRAM_PROVIDER_CHAIN", "fallback,deepseek")
        update = MagicMock()
        update.effective_user.id = 7
        update.message.reply_text = AsyncMock()
        await self._bot(tmp_path)._model(update, MagicMock())
        text = update.message.reply_text.call_args[0][0]
        assert "fallback-model" in text
        assert "fallback → deepseek" in text
