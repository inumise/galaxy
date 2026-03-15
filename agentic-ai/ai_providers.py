"""
Multi-provider AI client with automatic fallback across free-tier APIs.

Priority order (configurable):
  1. Groq          – fastest, Llama-3.3-70B, Mixtral  (free)
  2. Google Gemini – large context 1M tokens           (free)
  3. Mistral       – codestral, mistral-large           (free trial)
  4. Together AI   – Llama-3, DeepSeek-Coder           ($25 free credit)
  5. OpenRouter    – many free models                  (free models)
  6. HuggingFace   – Serverless inference               (free)

Add any new key and it automatically becomes available.
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, field
from typing import AsyncIterator, Optional

from loguru import logger
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from config import settings


# ─────────────────────────────────────────────────────────────────────────────
# Data classes
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Message:
    role: str   # "system" | "user" | "assistant"
    content: str


@dataclass
class AIResponse:
    content: str
    provider: str
    model: str
    tokens_used: int = 0
    latency_ms: float = 0.0


# ─────────────────────────────────────────────────────────────────────────────
# Base provider
# ─────────────────────────────────────────────────────────────────────────────

class BaseProvider:
    name: str = "base"
    available: bool = False

    async def chat(
        self,
        messages: list[Message],
        max_tokens: int = 4096,
        temperature: float = 0.2,
        stream: bool = False,
    ) -> AIResponse:
        raise NotImplementedError

    async def stream_chat(
        self,
        messages: list[Message],
        max_tokens: int = 4096,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        raise NotImplementedError


# ─────────────────────────────────────────────────────────────────────────────
# Groq provider  (free, very fast – llama-3.3-70b, mixtral-8x7b)
# ─────────────────────────────────────────────────────────────────────────────

class GroqProvider(BaseProvider):
    name = "groq"
    MODELS = [
        "llama-3.3-70b-versatile",
        "llama-3.1-70b-versatile",
        "mixtral-8x7b-32768",
        "llama3-70b-8192",
        "gemma2-9b-it",
    ]

    def __init__(self):
        self.available = bool(settings.GROQ_API_KEY)
        self._client = None
        self._model = self.MODELS[0]

    def _get_client(self):
        if self._client is None:
            from groq import AsyncGroq
            self._client = AsyncGroq(api_key=settings.GROQ_API_KEY)
        return self._client

    async def chat(self, messages, max_tokens=4096, temperature=0.2, stream=False):
        client = self._get_client()
        t0 = time.monotonic()
        msgs = [{"role": m.role, "content": m.content} for m in messages]
        for model in self.MODELS:
            try:
                resp = await client.chat.completions.create(
                    model=model,
                    messages=msgs,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
                self._model = model
                return AIResponse(
                    content=resp.choices[0].message.content,
                    provider=self.name,
                    model=model,
                    tokens_used=resp.usage.total_tokens if resp.usage else 0,
                    latency_ms=(time.monotonic() - t0) * 1000,
                )
            except Exception as e:
                logger.warning(f"Groq model {model} failed: {e}")
                continue
        raise RuntimeError("All Groq models failed")

    async def stream_chat(self, messages, max_tokens=4096, temperature=0.2):
        client = self._get_client()
        msgs = [{"role": m.role, "content": m.content} for m in messages]
        async with await client.chat.completions.create(
            model=self._model,
            messages=msgs,
            max_tokens=max_tokens,
            temperature=temperature,
            stream=True,
        ) as stream:
            async for chunk in stream:
                if chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content


# ─────────────────────────────────────────────────────────────────────────────
# Google Gemini provider  (free, 1M token context)
# ─────────────────────────────────────────────────────────────────────────────

class GeminiProvider(BaseProvider):
    name = "gemini"
    MODELS = [
        "gemini-1.5-flash",
        "gemini-1.5-flash-8b",
        "gemini-1.0-pro",
    ]

    def __init__(self):
        self.available = bool(settings.GOOGLE_API_KEY)
        self._model = self.MODELS[0]

    async def chat(self, messages, max_tokens=4096, temperature=0.2, stream=False):
        import google.generativeai as genai
        genai.configure(api_key=settings.GOOGLE_API_KEY)
        t0 = time.monotonic()

        system_prompt = ""
        chat_messages = []
        for m in messages:
            if m.role == "system":
                system_prompt = m.content
            elif m.role == "user":
                chat_messages.append({"role": "user", "parts": [m.content]})
            else:
                chat_messages.append({"role": "model", "parts": [m.content]})

        for model_name in self.MODELS:
            try:
                model = genai.GenerativeModel(
                    model_name=model_name,
                    system_instruction=system_prompt if system_prompt else None,
                    generation_config=genai.GenerationConfig(
                        max_output_tokens=max_tokens,
                        temperature=temperature,
                    ),
                )
                chat = model.start_chat(history=chat_messages[:-1] if len(chat_messages) > 1 else [])
                last_user = chat_messages[-1]["parts"][0] if chat_messages else ""
                resp = await asyncio.to_thread(chat.send_message, last_user)
                self._model = model_name
                return AIResponse(
                    content=resp.text,
                    provider=self.name,
                    model=model_name,
                    latency_ms=(time.monotonic() - t0) * 1000,
                )
            except Exception as e:
                logger.warning(f"Gemini model {model_name} failed: {e}")
                continue
        raise RuntimeError("All Gemini models failed")

    async def stream_chat(self, messages, max_tokens=4096, temperature=0.2):
        resp = await self.chat(messages, max_tokens, temperature)
        for chunk in resp.content.split(" "):
            yield chunk + " "


# ─────────────────────────────────────────────────────────────────────────────
# Mistral provider  (free tier + codestral)
# ─────────────────────────────────────────────────────────────────────────────

class MistralProvider(BaseProvider):
    name = "mistral"
    MODELS = [
        "codestral-latest",
        "mistral-large-latest",
        "mistral-small-latest",
        "open-mistral-nemo",
        "open-codestral-mamba",
    ]

    def __init__(self):
        self.available = bool(settings.MISTRAL_API_KEY)
        self._client = None
        self._model = self.MODELS[0]

    def _get_client(self):
        if self._client is None:
            from mistralai import Mistral
            self._client = Mistral(api_key=settings.MISTRAL_API_KEY)
        return self._client

    async def chat(self, messages, max_tokens=4096, temperature=0.2, stream=False):
        client = self._get_client()
        t0 = time.monotonic()
        msgs = [{"role": m.role, "content": m.content} for m in messages]
        for model in self.MODELS:
            try:
                resp = await client.chat.complete_async(
                    model=model,
                    messages=msgs,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
                self._model = model
                return AIResponse(
                    content=resp.choices[0].message.content,
                    provider=self.name,
                    model=model,
                    tokens_used=resp.usage.total_tokens if resp.usage else 0,
                    latency_ms=(time.monotonic() - t0) * 1000,
                )
            except Exception as e:
                logger.warning(f"Mistral model {model} failed: {e}")
                continue
        raise RuntimeError("All Mistral models failed")

    async def stream_chat(self, messages, max_tokens=4096, temperature=0.2):
        resp = await self.chat(messages, max_tokens, temperature)
        yield resp.content


# ─────────────────────────────────────────────────────────────────────────────
# Together AI provider  (free $25 credit, DeepSeek-Coder, Llama)
# ─────────────────────────────────────────────────────────────────────────────

class TogetherProvider(BaseProvider):
    name = "together"
    MODELS = [
        "deepseek-ai/DeepSeek-Coder-V2-Instruct",
        "Qwen/Qwen2.5-Coder-32B-Instruct",
        "meta-llama/Meta-Llama-3.1-70B-Instruct-Turbo",
        "mistralai/Mixtral-8x22B-Instruct-v0.1",
        "NovaSky-AI/Sky-T1-32B-Preview",
    ]

    def __init__(self):
        self.available = bool(settings.TOGETHER_API_KEY)
        self._client = None
        self._model = self.MODELS[0]

    def _get_client(self):
        if self._client is None:
            from together import AsyncTogether
            self._client = AsyncTogether(api_key=settings.TOGETHER_API_KEY)
        return self._client

    async def chat(self, messages, max_tokens=4096, temperature=0.2, stream=False):
        client = self._get_client()
        t0 = time.monotonic()
        msgs = [{"role": m.role, "content": m.content} for m in messages]
        for model in self.MODELS:
            try:
                resp = await client.chat.completions.create(
                    model=model,
                    messages=msgs,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
                self._model = model
                return AIResponse(
                    content=resp.choices[0].message.content,
                    provider=self.name,
                    model=model,
                    tokens_used=resp.usage.total_tokens if resp.usage else 0,
                    latency_ms=(time.monotonic() - t0) * 1000,
                )
            except Exception as e:
                logger.warning(f"Together model {model} failed: {e}")
                continue
        raise RuntimeError("All Together models failed")

    async def stream_chat(self, messages, max_tokens=4096, temperature=0.2):
        resp = await self.chat(messages, max_tokens, temperature)
        yield resp.content


# ─────────────────────────────────────────────────────────────────────────────
# OpenRouter provider  (free models: deepseek, llama, qwen, etc.)
# ─────────────────────────────────────────────────────────────────────────────

class OpenRouterProvider(BaseProvider):
    name = "openrouter"
    # These are free on OpenRouter (no cost models)
    MODELS = [
        "deepseek/deepseek-chat-v3-0324:free",
        "deepseek/deepseek-r1:free",
        "meta-llama/llama-3.3-70b-instruct:free",
        "qwen/qwen-2.5-coder-32b-instruct:free",
        "google/gemma-3-27b-it:free",
        "mistralai/mistral-7b-instruct:free",
        "nousresearch/hermes-3-llama-3.1-405b:free",
    ]

    def __init__(self):
        self.available = bool(settings.OPENROUTER_API_KEY)
        self._client = None
        self._model = self.MODELS[0]

    def _get_client(self):
        if self._client is None:
            import httpx
            from openai import AsyncOpenAI
            self._client = AsyncOpenAI(
                api_key=settings.OPENROUTER_API_KEY,
                base_url="https://openrouter.ai/api/v1",
                default_headers={
                    "HTTP-Referer": "https://github.com/agentic-ai-codegen",
                    "X-Title": "Agentic AI Code Generator",
                },
                http_client=httpx.AsyncClient(
                    headers={
                        "HTTP-Referer": "https://github.com/agentic-ai-codegen",
                        "X-Title": "Agentic AI Code Generator",
                    }
                ),
            )
        return self._client

    async def chat(self, messages, max_tokens=4096, temperature=0.2, stream=False):
        client = self._get_client()
        t0 = time.monotonic()
        msgs = [{"role": m.role, "content": m.content} for m in messages]
        for model in self.MODELS:
            try:
                resp = await client.chat.completions.create(
                    model=model,
                    messages=msgs,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
                self._model = model
                return AIResponse(
                    content=resp.choices[0].message.content,
                    provider=self.name,
                    model=model,
                    tokens_used=resp.usage.total_tokens if resp.usage else 0,
                    latency_ms=(time.monotonic() - t0) * 1000,
                )
            except Exception as e:
                logger.warning(f"OpenRouter model {model} failed: {e}")
                continue
        raise RuntimeError("All OpenRouter models failed")

    async def stream_chat(self, messages, max_tokens=4096, temperature=0.2):
        client = self._get_client()
        msgs = [{"role": m.role, "content": m.content} for m in messages]
        stream = await client.chat.completions.create(
            model=self._model,
            messages=msgs,
            max_tokens=max_tokens,
            temperature=temperature,
            stream=True,
        )
        async for chunk in stream:
            if chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


# ─────────────────────────────────────────────────────────────────────────────
# HuggingFace Serverless Inference  (free)
# ─────────────────────────────────────────────────────────────────────────────

class HuggingFaceProvider(BaseProvider):
    name = "huggingface"
    MODELS = [
        "Qwen/Qwen2.5-Coder-32B-Instruct",
        "meta-llama/Llama-3.3-70B-Instruct",
        "deepseek-ai/DeepSeek-Coder-V2-Instruct",
        "mistralai/Mistral-7B-Instruct-v0.3",
    ]

    def __init__(self):
        self.available = bool(settings.HF_TOKEN)
        self._model = self.MODELS[0]

    async def chat(self, messages, max_tokens=4096, temperature=0.2, stream=False):
        import httpx
        t0 = time.monotonic()
        prompt = self._build_prompt(messages)
        for model in self.MODELS:
            try:
                async with httpx.AsyncClient(timeout=120) as client:
                    resp = await client.post(
                        f"https://api-inference.huggingface.co/models/{model}/v1/chat/completions",
                        headers={"Authorization": f"Bearer {settings.HF_TOKEN}"},
                        json={
                            "messages": [{"role": m.role, "content": m.content} for m in messages],
                            "max_tokens": max_tokens,
                            "temperature": temperature,
                        },
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    self._model = model
                    return AIResponse(
                        content=data["choices"][0]["message"]["content"],
                        provider=self.name,
                        model=model,
                        latency_ms=(time.monotonic() - t0) * 1000,
                    )
            except Exception as e:
                logger.warning(f"HuggingFace model {model} failed: {e}")
                continue
        raise RuntimeError("All HuggingFace models failed")

    def _build_prompt(self, messages: list[Message]) -> str:
        parts = []
        for m in messages:
            if m.role == "system":
                parts.append(f"<|system|>\n{m.content}</s>")
            elif m.role == "user":
                parts.append(f"<|user|>\n{m.content}</s>")
            else:
                parts.append(f"<|assistant|>\n{m.content}</s>")
        parts.append("<|assistant|>")
        return "\n".join(parts)

    async def stream_chat(self, messages, max_tokens=4096, temperature=0.2):
        resp = await self.chat(messages, max_tokens, temperature)
        yield resp.content


# ─────────────────────────────────────────────────────────────────────────────
# Master multi-provider client
# ─────────────────────────────────────────────────────────────────────────────

PROVIDER_MAP: dict[str, type[BaseProvider]] = {
    "groq": GroqProvider,
    "gemini": GeminiProvider,
    "mistral": MistralProvider,
    "together": TogetherProvider,
    "openrouter": OpenRouterProvider,
    "huggingface": HuggingFaceProvider,
}


class AIClient:
    """
    Automatically selects the best available provider and falls back
    to the next one on rate-limit or error.
    """

    def __init__(self):
        self._providers: list[BaseProvider] = []
        self._build_provider_list()

    def _build_provider_list(self):
        for name in settings.provider_list:
            cls = PROVIDER_MAP.get(name)
            if cls:
                provider = cls()
                if provider.available:
                    self._providers.append(provider)
                    logger.info(f"AI provider enabled: {name}")
                else:
                    logger.debug(f"AI provider skipped (no key): {name}")

        if not self._providers:
            logger.warning(
                "No AI providers configured! Add at least one API key to .env"
            )

    def available_providers(self) -> list[str]:
        return [p.name for p in self._providers]

    async def chat(
        self,
        messages: list[Message],
        max_tokens: int = 4096,
        temperature: float = 0.2,
        prefer_provider: Optional[str] = None,
    ) -> AIResponse:
        providers = self._providers.copy()
        if prefer_provider:
            providers.sort(key=lambda p: 0 if p.name == prefer_provider else 1)

        last_error = None
        for provider in providers:
            try:
                logger.debug(f"Trying provider: {provider.name}")
                response = await provider.chat(messages, max_tokens, temperature)
                logger.info(
                    f"Provider {provider.name}/{response.model} | "
                    f"{response.tokens_used} tokens | {response.latency_ms:.0f}ms"
                )
                return response
            except Exception as e:
                logger.warning(f"Provider {provider.name} failed: {e}")
                last_error = e
                continue

        raise RuntimeError(
            f"All AI providers failed. Last error: {last_error}\n"
            f"Please add at least one API key to your .env file.\n"
            f"Tried: {[p.name for p in providers]}"
        )

    async def stream_chat(
        self,
        messages: list[Message],
        max_tokens: int = 4096,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        for provider in self._providers:
            try:
                async for chunk in provider.stream_chat(messages, max_tokens, temperature):
                    yield chunk
                return
            except Exception as e:
                logger.warning(f"Streaming provider {provider.name} failed: {e}")
                continue
        raise RuntimeError("All streaming providers failed")

    async def code_chat(
        self,
        task: str,
        context: str = "",
        max_tokens: int = 8192,
    ) -> AIResponse:
        """Specialized call for code generation tasks."""
        system = (
            "You are an elite software engineer and architect. "
            "You write clean, production-quality, well-documented code. "
            "You follow best practices, add proper error handling, write tests when asked, "
            "and structure large projects professionally. "
            "Always return complete, runnable code. "
            "Never truncate code with '...' or 'rest of code here'. "
            "Use modern patterns and idioms for the language being used."
        )
        messages = [Message(role="system", content=system)]
        if context:
            messages.append(Message(role="user", content=f"Context:\n{context}"))
            messages.append(Message(role="assistant", content="I have reviewed the context."))
        messages.append(Message(role="user", content=task))
        return await self.chat(messages, max_tokens=max_tokens, temperature=0.15)


# Singleton
ai_client = AIClient()
