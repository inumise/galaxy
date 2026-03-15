"""Abstract base class for all AI providers."""

from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import AsyncIterator, Optional

from ...config import ProviderConfig
from ...utils.logger import get_logger


@dataclass
class ChatMessage:
    role: str  # "system", "user", "assistant"
    content: str


@dataclass
class CompletionResult:
    text: str
    provider: str
    model: str
    tokens_used: int = 0
    latency_ms: float = 0
    success: bool = True
    error: Optional[str] = None


class RateLimiter:
    """Token-bucket style rate limiter."""

    def __init__(self, rpm: int):
        self._rpm = rpm
        self._interval = 60.0 / max(rpm, 1)
        self._last_call = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            wait = self._interval - (now - self._last_call)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = time.monotonic()


class BaseProvider(ABC):
    """Every AI provider must implement this interface."""

    def __init__(self, config: ProviderConfig):
        self.config = config
        self.logger = get_logger(f"provider.{config.name}")
        self._limiter = RateLimiter(config.requests_per_minute)
        self._session = None
        self._consecutive_errors = 0
        self._available = True

    @property
    def name(self) -> str:
        return self.config.name

    @property
    def is_available(self) -> bool:
        return self._available and self.config.is_available

    def mark_error(self) -> None:
        self._consecutive_errors += 1
        if self._consecutive_errors >= 5:
            self._available = False
            self.logger.warning("Provider disabled after 5 consecutive errors")

    def mark_success(self) -> None:
        self._consecutive_errors = 0
        self._available = True

    async def _get_session(self):
        import aiohttp
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=120)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def complete(
        self,
        messages: list[ChatMessage],
        max_tokens: Optional[int] = None,
        temperature: float = 0.3,
    ) -> CompletionResult:
        await self._limiter.acquire()
        start = time.monotonic()
        try:
            result = await self._do_complete(
                messages,
                max_tokens=max_tokens or self.config.max_tokens,
                temperature=temperature,
            )
            result.latency_ms = (time.monotonic() - start) * 1000
            self.mark_success()
            return result
        except Exception as exc:
            self.mark_error()
            self.logger.error("Completion failed: %s", exc)
            return CompletionResult(
                text="",
                provider=self.name,
                model=self.config.default_model,
                success=False,
                error=str(exc),
                latency_ms=(time.monotonic() - start) * 1000,
            )

    @abstractmethod
    async def _do_complete(
        self,
        messages: list[ChatMessage],
        max_tokens: int,
        temperature: float,
    ) -> CompletionResult:
        ...
