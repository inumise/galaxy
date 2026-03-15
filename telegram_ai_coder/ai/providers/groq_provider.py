"""Groq provider — free tier, extremely fast inference (LPU)."""

from __future__ import annotations

import json
from typing import Optional

from .base import BaseProvider, ChatMessage, CompletionResult
from ...config import ProviderConfig


class GroqProvider(BaseProvider):
    """
    Groq free tier: ~30 RPM, 6000 tokens/min on large models.
    Models: llama-3.3-70b-versatile, llama-3.1-8b-instant,
            mixtral-8x7b-32768, gemma2-9b-it
    """

    FALLBACK_MODELS = [
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
        "mixtral-8x7b-32768",
        "gemma2-9b-it",
    ]

    async def _do_complete(
        self,
        messages: list[ChatMessage],
        max_tokens: int,
        temperature: float,
    ) -> CompletionResult:
        session = await self._get_session()
        payload = {
            "model": self.config.default_model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }

        last_error = None
        models_to_try = [self.config.default_model] + [
            m for m in self.FALLBACK_MODELS if m != self.config.default_model
        ]

        for model in models_to_try:
            payload["model"] = model
            try:
                async with session.post(
                    f"{self.config.base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                ) as resp:
                    if resp.status == 429:
                        last_error = "Rate limited"
                        continue
                    body = await resp.json()
                    if resp.status != 200:
                        last_error = body.get("error", {}).get("message", str(body))
                        continue
                    text = body["choices"][0]["message"]["content"]
                    usage = body.get("usage", {})
                    return CompletionResult(
                        text=text,
                        provider="groq",
                        model=model,
                        tokens_used=usage.get("total_tokens", 0),
                    )
            except Exception as exc:
                last_error = str(exc)
                continue

        raise RuntimeError(f"Groq: all models failed — {last_error}")
