"""
Provider manager — round-robin load balancing with automatic failover
across all configured free-tier AI providers.
"""

from __future__ import annotations

import asyncio
import random
from typing import Optional

from ..config import AppConfig, ProviderConfig
from ..utils.logger import get_logger
from .providers import ALL_PROVIDERS
from .providers.base import BaseProvider, ChatMessage, CompletionResult

logger = get_logger("provider_manager")


class ProviderManager:
    """
    Manages a pool of AI providers. Routes requests across providers
    using round-robin with failover. When one provider fails or is
    rate-limited, automatically falls through to the next.
    """

    def __init__(self, config: AppConfig):
        self.config = config
        self._providers: list[BaseProvider] = []
        self._index = 0
        self._lock = asyncio.Lock()
        self._init_providers()

    def _init_providers(self) -> None:
        for name, pconfig in self.config.providers.items():
            if pconfig.is_available and name in ALL_PROVIDERS:
                provider_cls = ALL_PROVIDERS[name]
                self._providers.append(provider_cls(pconfig))
                logger.info("Initialized provider: %s (%s)", name, pconfig.default_model)

        if not self._providers:
            logger.warning(
                "No AI providers configured! Set API keys as environment variables. "
                "Supported: GROQ_API_KEY, GEMINI_API_KEY, HF_API_KEY, NVIDIA_API_KEY, "
                "OPENROUTER_API_KEY, TOGETHER_API_KEY, MISTRAL_API_KEY"
            )

    @property
    def available_count(self) -> int:
        return sum(1 for p in self._providers if p.is_available)

    @property
    def provider_names(self) -> list[str]:
        return [p.name for p in self._providers if p.is_available]

    async def complete(
        self,
        messages: list[ChatMessage],
        max_tokens: Optional[int] = None,
        temperature: float = 0.3,
        preferred_provider: Optional[str] = None,
    ) -> CompletionResult:
        """
        Send a completion request. Tries preferred_provider first,
        then round-robins through remaining providers.
        """
        providers = self._ordered_providers(preferred_provider)
        if not providers:
            return CompletionResult(
                text="",
                provider="none",
                model="none",
                success=False,
                error="No AI providers available. Configure at least one API key.",
            )

        last_error = ""
        for provider in providers:
            result = await provider.complete(
                messages, max_tokens=max_tokens, temperature=temperature
            )
            if result.success:
                logger.info(
                    "Completed via %s/%s in %.0fms (%d tokens)",
                    result.provider, result.model,
                    result.latency_ms, result.tokens_used,
                )
                return result
            last_error = result.error or "Unknown error"
            logger.warning("Provider %s failed: %s", provider.name, last_error)

        return CompletionResult(
            text="",
            provider="none",
            model="none",
            success=False,
            error=f"All providers failed. Last error: {last_error}",
        )

    async def complete_parallel(
        self,
        messages_list: list[list[ChatMessage]],
        max_tokens: Optional[int] = None,
        temperature: float = 0.3,
    ) -> list[CompletionResult]:
        """
        Send multiple completion requests in parallel, distributing
        across available providers for maximum throughput.
        """
        tasks = []
        providers = [p for p in self._providers if p.is_available]
        if not providers:
            return [
                CompletionResult(
                    text="", provider="none", model="none",
                    success=False, error="No providers",
                )
                for _ in messages_list
            ]

        for i, messages in enumerate(messages_list):
            provider = providers[i % len(providers)]
            tasks.append(
                provider.complete(messages, max_tokens=max_tokens, temperature=temperature)
            )

        return await asyncio.gather(*tasks)

    def _ordered_providers(self, preferred: Optional[str] = None) -> list[BaseProvider]:
        available = [p for p in self._providers if p.is_available]
        if not available:
            return []

        if preferred:
            pref = [p for p in available if p.name == preferred]
            rest = [p for p in available if p.name != preferred]
            return pref + rest

        async def _advance():
            async with self._lock:
                self._index = (self._index + 1) % len(available)

        asyncio.ensure_future(_advance()) if available else None
        idx = self._index % len(available)
        return available[idx:] + available[:idx]

    async def close(self) -> None:
        for p in self._providers:
            await p.close()
