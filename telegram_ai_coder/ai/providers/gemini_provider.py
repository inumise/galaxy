"""Google Gemini provider — generous free tier."""

from __future__ import annotations

import json
from typing import Optional

from .base import BaseProvider, ChatMessage, CompletionResult
from ...config import ProviderConfig


class GeminiProvider(BaseProvider):
    """
    Gemini free tier: 15 RPM, 1M tokens/min on Flash models.
    Uses the REST API directly (no SDK dependency).
    """

    FALLBACK_MODELS = [
        "gemini-2.0-flash",
        "gemini-1.5-flash",
        "gemini-1.5-flash-8b",
    ]

    async def _do_complete(
        self,
        messages: list[ChatMessage],
        max_tokens: int,
        temperature: float,
    ) -> CompletionResult:
        session = await self._get_session()

        contents = self._convert_messages(messages)

        last_error = None
        models_to_try = [self.config.default_model] + [
            m for m in self.FALLBACK_MODELS if m != self.config.default_model
        ]

        for model in models_to_try:
            url = (
                f"{self.config.base_url}/models/{model}:generateContent"
                f"?key={self.config.api_key}"
            )
            payload = {
                "contents": contents,
                "generationConfig": {
                    "maxOutputTokens": max_tokens,
                    "temperature": temperature,
                },
            }
            try:
                async with session.post(url, json=payload) as resp:
                    if resp.status == 429:
                        last_error = "Rate limited"
                        continue
                    body = await resp.json()
                    if resp.status != 200:
                        last_error = body.get("error", {}).get("message", str(body))
                        continue

                    candidates = body.get("candidates", [])
                    if not candidates:
                        last_error = "No candidates returned"
                        continue
                    parts = candidates[0].get("content", {}).get("parts", [])
                    text = "".join(p.get("text", "") for p in parts)
                    return CompletionResult(
                        text=text,
                        provider="gemini",
                        model=model,
                        tokens_used=body.get("usageMetadata", {}).get(
                            "totalTokenCount", 0
                        ),
                    )
            except Exception as exc:
                last_error = str(exc)
                continue

        raise RuntimeError(f"Gemini: all models failed — {last_error}")

    @staticmethod
    def _convert_messages(messages: list[ChatMessage]) -> list[dict]:
        """Convert ChatMessage list to Gemini 'contents' format."""
        contents: list[dict] = []
        system_text = ""
        for msg in messages:
            if msg.role == "system":
                system_text += msg.content + "\n"
                continue
            role = "user" if msg.role == "user" else "model"
            text = msg.content
            if system_text and role == "user" and not contents:
                text = f"[System instruction]\n{system_text}\n\n{text}"
                system_text = ""
            contents.append({"role": role, "parts": [{"text": text}]})
        if not contents:
            contents.append(
                {"role": "user", "parts": [{"text": system_text.strip()}]}
            )
        return contents
