"""NVIDIA NIM / NGC provider — free tier credits."""

from __future__ import annotations

from .base import BaseProvider, ChatMessage, CompletionResult


class NvidiaProvider(BaseProvider):
    """
    NVIDIA NIM API: free 1000 credits on sign-up, OpenAI-compatible.
    Great for Llama and Nemotron models.
    """

    FALLBACK_MODELS = [
        "meta/llama-3.1-70b-instruct",
        "meta/llama-3.1-8b-instruct",
        "nvidia/nemotron-4-340b-instruct",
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
                        last_error = str(body)
                        continue
                    text = body["choices"][0]["message"]["content"]
                    usage = body.get("usage", {})
                    return CompletionResult(
                        text=text,
                        provider="nvidia",
                        model=model,
                        tokens_used=usage.get("total_tokens", 0),
                    )
            except Exception as exc:
                last_error = str(exc)
                continue

        raise RuntimeError(f"NVIDIA: all models failed — {last_error}")
