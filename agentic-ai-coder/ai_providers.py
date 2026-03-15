"""
Multi-Provider Free AI API - Uses all legitimate free tiers
OpenRouter (free models), Groq, Hugging Face Inference
"""
import asyncio
import json
import os
from abc import ABC, abstractmethod
from typing import AsyncGenerator, Optional

# OpenAI-compatible for OpenRouter
from openai import AsyncOpenAI

# Groq native
try:
    from groq import AsyncGroq
except ImportError:
    AsyncGroq = None


class AIProvider(ABC):
    """Base class for AI providers"""
    
    @abstractmethod
    async def complete(self, messages: list, **kwargs) -> str:
        pass
    
    @abstractmethod
    async def stream_complete(self, messages: list, **kwargs) -> AsyncGenerator[str, None]:
        pass


class OpenRouterProvider(AIProvider):
    """OpenRouter - 25+ free models, openrouter/free for random free model"""
    
    def __init__(self):
        self.client = AsyncOpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=os.getenv("OPENROUTER_API_KEY", "")
        )
        self.model = "openrouter/free"  # Free models router
    
    async def complete(self, messages: list, **kwargs) -> str:
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                **kwargs
            )
            return response.choices[0].message.content or ""
        except Exception as e:
            return f"[OpenRouter Error: {e}]"
    
    async def stream_complete(self, messages: list, **kwargs) -> AsyncGenerator[str, None]:
        try:
            stream = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                stream=True,
                **kwargs
            )
            async for chunk in stream:
                if chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except Exception as e:
            yield f"[OpenRouter Error: {e}]"


class GroqProvider(AIProvider):
    """Groq - Ultra-fast free tier, 14k requests/day"""
    
    def __init__(self):
        if AsyncGroq:
            self.client = AsyncGroq(api_key=os.getenv("GROQ_API_KEY", ""))
        else:
            self.client = None
        self.model = "llama-3.3-70b-versatile"
    
    async def complete(self, messages: list, **kwargs) -> str:
        if not self.client:
            return "[Groq not installed]"
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                **kwargs
            )
            return response.choices[0].message.content or ""
        except Exception as e:
            return f"[Groq Error: {e}]"
    
    async def stream_complete(self, messages: list, **kwargs) -> AsyncGenerator[str, None]:
        if not self.client:
            yield "[Groq not installed]"
            return
        try:
            stream = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                stream=True,
                **kwargs
            )
            async for chunk in stream:
                if chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except Exception as e:
            yield f"[Groq Error: {e}]"


class FallbackAI:
    """Tries providers in order until one works"""
    
    def __init__(self):
        self.providers = [
            GroqProvider(),   # Fastest, try first
            OpenRouterProvider(),
        ]
    
    async def complete(self, messages: list, **kwargs) -> str:
        for provider in self.providers:
            result = await provider.complete(messages, **kwargs)
            if not result.startswith("["):
                return result
        return "All AI providers failed. Add API keys to config.example.env"
    
    async def stream_complete(self, messages: list, **kwargs) -> AsyncGenerator[str, None]:
        for provider in self.providers:
            try:
                async for chunk in provider.stream_complete(messages, **kwargs):
                    if not chunk.startswith("["):
                        yield chunk
                return
            except Exception:
                continue
        yield "All AI providers failed. Add API keys."
