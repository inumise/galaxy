"""Tests for the base provider and rate limiter."""

import pytest
import asyncio
import time

from telegram_ai_coder.ai.providers.base import (
    BaseProvider,
    ChatMessage,
    CompletionResult,
    RateLimiter,
)
from telegram_ai_coder.config import ProviderConfig


class MockProvider(BaseProvider):
    """Test provider that returns canned responses."""

    def __init__(self, response: str = "mock response", should_fail: bool = False):
        config = ProviderConfig(
            name="mock",
            api_key_env="MOCK_KEY",
            base_url="http://localhost",
            default_model="mock-model",
            requests_per_minute=600,
        )
        super().__init__(config)
        self._response = response
        self._should_fail = should_fail
        self._call_count = 0

    async def _do_complete(self, messages, max_tokens, temperature):
        self._call_count += 1
        if self._should_fail:
            raise RuntimeError("Mock failure")
        return CompletionResult(
            text=self._response,
            provider="mock",
            model="mock-model",
            tokens_used=10,
        )


@pytest.mark.asyncio
async def test_rate_limiter():
    limiter = RateLimiter(rpm=600)
    start = time.monotonic()
    for _ in range(5):
        await limiter.acquire()
    elapsed = time.monotonic() - start
    assert elapsed < 2.0


@pytest.mark.asyncio
async def test_mock_provider_success(monkeypatch):
    monkeypatch.setenv("MOCK_KEY", "test")
    provider = MockProvider(response="hello world")
    result = await provider.complete([ChatMessage(role="user", content="test")])
    assert result.success
    assert result.text == "hello world"
    assert provider._call_count == 1


@pytest.mark.asyncio
async def test_mock_provider_failure(monkeypatch):
    monkeypatch.setenv("MOCK_KEY", "test")
    provider = MockProvider(should_fail=True)
    result = await provider.complete([ChatMessage(role="user", content="test")])
    assert not result.success
    assert "Mock failure" in result.error


@pytest.mark.asyncio
async def test_mark_error_disables_after_5(monkeypatch):
    monkeypatch.setenv("MOCK_KEY", "test")
    provider = MockProvider(should_fail=True)
    for _ in range(4):
        await provider.complete([ChatMessage(role="user", content="test")])
    assert provider.is_available
    await provider.complete([ChatMessage(role="user", content="test")])
    assert not provider.is_available
