"""OpenRouter provider — routes to many models, several free ones."""

from __future__ import annotations

from .base import BaseProvider, ChatMessage, CompletionResult


class OpenRouterProvider(BaseProvider):
    """
    OpenRouter: aggregator with multiple free model options.
    Free models end with ':free' suffix.
    """

    FALLBACK_MODELS = [
        "meta-llama/llama-3.3-70b-instruct:free",
        "qwen/qwen-2.5-72b-instruct:free",
        "google/gemma-2-9b-it:free",
        "mistralai/mistral-7b-instruct:free",
    ]

    async def _do_complete(
        self,
        messages: list[ChatMessage],
        max_tokens: int,
        temperature: float,
    ) -> CompletionResult:
        session = await self._get_session()
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/telegram-ai-coder",
            "X-Title": "TelegramAICoder",
        }

        last_error = None
        models_to_try = [self.config.default_model] + [
            m for m in self.FALLBACK_MODELS if m != self.config.default_model
        ]

        for model in models_to_try:
            payload = {
                "model": model,
                "messages": [
                    {"role": m.role, "content": m.content} for m in messages
                ],
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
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
                    choices = body.get("choices", [])
                    if not choices:
                        last_error = "Empty choices"
                        continue
                    text = choices[0]["message"]["content"]
                    return CompletionResult(
                        text=text,
                        provider="openrouter",
                        model=model,
                        tokens_used=body.get("usage", {}).get("total_tokens", 0),
                    )
            except Exception as exc:
                last_error = str(exc)
                continue

        raise RuntimeError(f"OpenRouter: all models failed — {last_error}")
