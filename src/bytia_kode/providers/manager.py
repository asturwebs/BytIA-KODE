"""Provider management - switch between providers at runtime."""
from __future__ import annotations

import json
import logging
import os

from bytia_kode.config import ProviderConfig
from bytia_kode.providers.circuit import CircuitBreaker
from bytia_kode.providers.client import ProviderClient

logger = logging.getLogger(__name__)


def _extra_body(name: str) -> dict:
    """Vendor-specific payload params per slot, JSON in {NAME}_EXTRA_BODY (e.g. FALLBACK_EXTRA_BODY).

    Permite pasar parámetros tipo reasoning_effort / thinking sin acoplar el cliente a un vendor.
    """
    raw = os.environ.get(f"{name}_EXTRA_BODY", "")
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        logger.warning("%s_EXTRA_BODY no es JSON válido — ignorado", name)
        return {}


class ProviderManager:
    """Manages multiple provider clients with fallback + manual pinning."""

    # Orden por defecto (decisión Socio 15-sep). Se cambia con PROVIDER_CHAIN y,
    # solo para el bot, con TELEGRAM_PROVIDER_CHAIN.
    DEFAULT_CHAIN = ("unsloth", "local", "fallback", "deepseek")
    # Slots admitidos en la cadena. El router ('primary') no: es bajo demanda.
    CHAIN_SLOTS = ("strata", *DEFAULT_CHAIN)
    LOCAL_SLOTS = ("strata", "unsloth", "local")
    CLOUD_CHUNK_TIMEOUT = 60.0

    def __init__(self, config: ProviderConfig):
        self.config = config
        self._primary = ProviderClient(config.base_url, config.api_key, config.model, extra_body=_extra_body("PROVIDER"))
        self._fallback: ProviderClient | None = None
        self._deepseek: ProviderClient | None = None
        self._local: ProviderClient | None = None
        self._unsloth: ProviderClient | None = None
        self._strata: ProviderClient | None = None
        self.startup_warnings: list[str] = []

        cold = getattr(config, "local_cold_timeout", None)
        self._local_cold_timeout = float(cold) if isinstance(cold, (int, float)) else 150.0
        # El corte lo pone el agente por chunk; el de httpx va siempre por encima.
        local_timeout = max(120.0, self._local_cold_timeout + 10)

        if config.fallback_url and config.fallback_key:
            self._fallback = ProviderClient(config.fallback_url, config.fallback_key, config.fallback_model, extra_body=_extra_body("FALLBACK"))

        if config.deepseek_url and config.deepseek_key:
            self._deepseek = ProviderClient(config.deepseek_url, config.deepseek_key, config.deepseek_model, extra_body=_extra_body("DEEPSEEK"))

        if config.local_url:
            self._local = ProviderClient(
                config.local_url,
                "not-needed",
                config.local_model,
                timeout=local_timeout,
                extra_body=_extra_body("LOCAL"),
            )

        if config.unsloth_url and config.unsloth_key:
            self._unsloth = ProviderClient(config.unsloth_url, config.unsloth_key, config.unsloth_model, timeout=local_timeout, extra_body=_extra_body("UNSLOTH"))

        if config.strata_url:
            self._strata = ProviderClient(config.strata_url, config.strata_key, config.strata_model, timeout=local_timeout, extra_body=_extra_body("STRATA"))

        self._circuits: dict[str, CircuitBreaker] = {"primary": CircuitBreaker()}
        for name in self.CHAIN_SLOTS:
            if getattr(self, f"_{name}"):
                self._circuits[name] = CircuitBreaker()
        # Cadena AUTO: configurable. El router llama.cpp (:8080) es BAJO DEMANDA:
        # fuera del walk de failover, solo se usa con pin manual (F3) — o como
        # último recurso si TODO está caído.
        self._priority_order = self._resolve_chain(getattr(config, "chain", None))

        self._pinned: str | None = None

    def _resolve_chain(self, requested) -> list[str]:
        """Validate the configured chain; fall back to the default if unusable."""
        default = [n for n in self.DEFAULT_CHAIN if n in self._circuits]
        if not isinstance(requested, (list, tuple)) or not requested:
            return default
        chain: list[str] = []
        for name in requested:
            if name not in self.CHAIN_SLOTS:
                self._warn(
                    f"PROVIDER_CHAIN: slot desconocido '{name}' — ignorado "
                    f"(válidos: {', '.join(self.CHAIN_SLOTS)})"
                )
            elif name not in self._circuits:
                self._warn(f"PROVIDER_CHAIN: slot '{name}' sin configurar — ignorado")
            elif name not in chain:
                chain.append(name)
        if not chain:
            self._warn("PROVIDER_CHAIN sin ningún slot usable — se usa la cadena por defecto")
            return default
        return chain

    def _warn(self, message: str) -> None:
        """Log a config problem and keep it so the UI can show it."""
        logger.warning(message)
        self.startup_warnings.append(message)

    @property
    def chain(self) -> list[str]:
        """Failover order in effect (slot names)."""
        return list(self._priority_order)

    def next_available(self, tried: set[str]) -> str | None:
        """Next slot of the chain not tried yet in this turn, or None.

        Without `tried`, two broken engines bounced the turn between them and
        the rest of the chain was never reached (2026-12-21).
        """
        for name in self._priority_order:
            if name not in tried and self._circuits[name].is_available:
                return name
        return None

    def first_chunk_timeout(self, provider: str) -> float:
        """Seconds to wait for the first chunk: local engines may be cold."""
        if provider == "primary" or provider in self.LOCAL_SLOTS:
            return self._local_cold_timeout
        return self.CLOUD_CHUNK_TIMEOUT

    @staticmethod
    def _model_listed(slot: str, model: str, models: list[str]) -> bool:
        if model in models or f"{model}:latest" in models:
            return True
        # Studio acepta 'repo' y 'repo:cuantización' para el mismo modelo.
        return slot == "unsloth" and str(model).split(":")[0] in {
            m.split(":")[0] for m in models
        }

    @property
    def pinned(self) -> str | None:
        return self._pinned

    def pin(self, provider: str | None) -> None:
        self._pinned = provider

    async def auto_detect_model(self) -> bool:
        """Probe tray/service engines at startup, resolve 'auto' models, open circuits of dead slots.

        Se sondean los motores locales configurados, estén o no en la cadena: los de
        fuera también se ofrecen al pin manual. Si el modelo configurado no está en
        el catálogo, queda aviso en startup_warnings.
        El router (:8080) NO se auto-despierta: se sondea SOLO su catálogo (GET
        /v1/models no carga modelo) para tener el nombre listo si el Socio lo pinea
        a mano — eso es la "demanda". La nube no se sondea: reacciona a la 1ª petición.
        Devuelve True si hay algún local usable en la cadena auto.
        """
        models = await self._primary.list_models()
        if not models:
            logger.info("Router :8080 sin respuesta — quedará fuera hasta demanda manual")
        elif self._primary.model == "auto":
            loaded = await self._primary.detect_loaded_model()
            if loaded or models:
                self._primary.model = loaded or models[0]
                logger.info("Router accesible (sin despertar) — modelo para demanda manual: %s", self._primary.model)

        detected = False
        for name in self.LOCAL_SLOTS:
            client: ProviderClient | None = getattr(self, f"_{name}")
            circuit = self._circuits.get(name)
            if not client or not circuit:
                continue
            models = await client.list_models()
            if models:
                detected = detected or name in self._priority_order
                if client.model == "auto":
                    client.model = models[0]
                    logger.info(
                        "%s model auto-detected: %s (%d disponibles)",
                        name, client.model, len(models),
                    )
                elif not self._model_listed(name, client.model, models):
                    self._warn(
                        f"Slot '{name}': el modelo '{client.model}' no está en "
                        f"{client.base_url} (hay: {', '.join(models[:8])})"
                    )
            else:
                log = logger.warning if name in self._priority_order else logger.info
                log("Slot '%s' sin respuesta — circuito abierto", name)
                circuit.force_open()
        return detected

    @property
    def primary(self) -> ProviderClient:
        return self._primary

    @property
    def fallback(self) -> ProviderClient | None:
        return self._fallback

    @property
    def deepseek(self) -> ProviderClient | None:
        return self._deepseek

    @property
    def local(self) -> ProviderClient | None:
        return self._local

    @property
    def unsloth(self) -> ProviderClient | None:
        return self._unsloth

    @property
    def strata(self) -> ProviderClient | None:
        return self._strata

    def get(self, name: str = "primary") -> ProviderClient:
        """Get provider by name: primary, fallback, deepseek, local, unsloth, strata."""
        match name:
            case "primary":
                return self._primary
            case "fallback":
                if not self._fallback:
                    raise ValueError("No fallback provider configured")
                return self._fallback
            case "deepseek":
                if not self._deepseek:
                    raise ValueError("No deepseek provider configured")
                return self._deepseek
            case "local":
                if not self._local:
                    raise ValueError("No local provider configured")
                return self._local
            case "unsloth":
                if not self._unsloth:
                    raise ValueError("No unsloth provider configured")
                return self._unsloth
            case "strata":
                if not self._strata:
                    raise ValueError("No strata provider configured")
                return self._strata
            case _:
                raise ValueError(f"Unknown provider: {name}")

    async def close_all(self):
        await self._primary.close()
        if self._fallback:
            await self._fallback.close()
        if self._deepseek:
            await self._deepseek.close()
        if self._local:
            await self._local.close()
        if self._unsloth:
            await self._unsloth.close()
        if self._strata:
            await self._strata.close()

    def list_available(self) -> list[str]:
        """Return list of provider names with healthy circuits."""
        return [name for name in self._priority_order if self._circuits[name].is_available]

    def list_pinnable(self) -> list[str]:
        """Motores ofrecidos al pin manual (F3): cadena auto + el resto configurado + router.

        list_available() alimenta el walk de failover y NO incluye 'primary'
        (el router no se despierta solo); el switch manual sí debe ofrecerlo.
        """
        nombres = list(self._priority_order)
        nombres += [n for n in self.CHAIN_SLOTS if n in self._circuits and n not in nombres]
        if "primary" in self._circuits:
            nombres.append("primary")
        return [name for name in nombres if self._circuits[name].is_available]

    def set_model(self, provider: str, model: str):
        """Update model for a provider at runtime."""
        client = self.get(provider)
        client.model = model

    def get_healthy(self, preferred: str = "primary") -> tuple[ProviderClient, str]:
        """Return (client, name) of first available provider.

        If pinned, always return pinned provider (sticky — no auto-fallback).
        When no pin, walks priority order from the top with circuit breaker.
        """
        if self._pinned:
            return self.get(self._pinned), self._pinned

        for name in self._priority_order:
            cb = self._circuits.get(name)
            if cb and cb.is_available:
                return self.get(name), name

        logger.warning("All providers in OPEN state — using %s as last resort", preferred)
        return self.get(preferred), preferred

    def report_success(self, provider: str) -> None:
        cb = self._circuits.get(provider)
        if cb:
            cb.record_success()

    def report_failure(self, provider: str) -> None:
        cb = self._circuits.get(provider)
        if cb:
            cb.record_failure()
            if cb.state == "open":
                logger.warning("Circuit OPEN for provider '%s'", provider)

    def get_status(self) -> dict[str, dict]:
        return {
            name: {"state": cb.state, "failures": cb._failure_count}
            for name, cb in self._circuits.items()
        }

    def get_context_limit(self, provider: str) -> int:
        """Return configured context limit for a provider. 0 = use default/router."""
        match provider:
            case "deepseek":
                return self.config.deepseek_max_context
            case "strata":
                return self.config.strata_max_context
            case "fallback":
                return self.config.fallback_max_context
            case _:
                return 0
