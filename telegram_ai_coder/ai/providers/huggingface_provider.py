"""HuggingFace Inference API provider — free tier."""

from __future__ import annotations

from .base import BaseProvider, ChatMessage, CompletionResult


class HuggingFaceProvider(BaseProvider):
    """
    HF Inference API: free for many models (rate-limited).
    Uses the /v1/chat/completions serverless endpoint.
    """

    FALLBACK_MODELS = [
        "mistralai/Mistral-7B-Instruct-v0.3",
        "meta-llama/Meta-Llama-3-8B-Instruct",
        "HuggingFaceH4/zephyr-7b-beta",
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
        msg_list = [{"role": m.role, "content": m.content} for m in messages]

        last_error = None
        models_to_try = [self.config.default_model] + [
            m for m in self.FALLBACK_MODELS if m != self.config.default_model
        ]

        for model in models_to_try:
            url = f"https://api-inference.huggingface.co/models/{model}/v1/chat/completions"
            payload = {
                "model": model,
                "messages": msg_list,
                "max_tokens": min(max_tokens, 2048),
                "temperature": temperature,
            }
            try:
                async with session.post(url, json=payload, headers=headers) as resp:
                    if resp.status == 429:
                        last_error = "Rate limited"
                        continue
                    if resp.status == 503:
                        last_error = "Model loading"
                        continue
                    body = await resp.json()
                    if resp.status != 200:
                        last_error = str(body)
                        continue
                    text = body["choices"][0]["message"]["content"]
                    return CompletionResult(
                        text=text,
                        provider="huggingface",
                        model=model,
                        tokens_used=body.get("usage", {}).get("total_tokens", 0),
                    )
            except Exception as exc:
                last_error = str(exc)
                continue

        raise RuntimeError(f"HuggingFace: all models failed — {last_error}")
