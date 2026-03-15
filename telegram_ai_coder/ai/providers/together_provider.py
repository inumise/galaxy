"""Together AI provider — free tier with $1 credit, OpenAI-compatible."""

from __future__ import annotations

from .base import BaseProvider, ChatMessage, CompletionResult


class TogetherProvider(BaseProvider):
    """
    Together AI: free $1 trial credit, excellent Llama inference.
    OpenAI-compatible endpoint.
    """

    FALLBACK_MODELS = [
        "meta-llama/Meta-Llama-3.1-70B-Instruct-Turbo",
        "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo",
        "mistralai/Mixtral-8x7B-Instruct-v0.1",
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
                    return CompletionResult(
                        text=text,
                        provider="together",
                        model=model,
                        tokens_used=body.get("usage", {}).get("total_tokens", 0),
                    )
            except Exception as exc:
                last_error = str(exc)
                continue

        raise RuntimeError(f"Together: all models failed — {last_error}")
