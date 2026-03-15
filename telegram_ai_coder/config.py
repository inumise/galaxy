"""
Configuration management. All API keys come from environment variables.
Free-tier API keys for: Groq, Google Gemini, HuggingFace, NVIDIA NIM,
OpenRouter, Together AI, Mistral.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class ProviderConfig:
    name: str
    api_key_env: str
    base_url: str
    default_model: str
    max_tokens: int = 4096
    requests_per_minute: int = 30
    enabled: bool = True
    supports_streaming: bool = True

    @property
    def api_key(self) -> Optional[str]:
        return os.environ.get(self.api_key_env)

    @property
    def is_available(self) -> bool:
        return self.enabled and self.api_key is not None


# ---------------------------------------------------------------------------
# Free-tier provider configurations
# ---------------------------------------------------------------------------

PROVIDERS: dict[str, ProviderConfig] = {
    "groq": ProviderConfig(
        name="groq",
        api_key_env="GROQ_API_KEY",
        base_url="https://api.groq.com/openai/v1",
        default_model="llama-3.3-70b-versatile",
        max_tokens=8192,
        requests_per_minute=30,
    ),
    "gemini": ProviderConfig(
        name="gemini",
        api_key_env="GEMINI_API_KEY",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        default_model="gemini-2.0-flash",
        max_tokens=8192,
        requests_per_minute=15,
    ),
    "huggingface": ProviderConfig(
        name="huggingface",
        api_key_env="HF_API_KEY",
        base_url="https://api-inference.huggingface.co/models",
        default_model="mistralai/Mistral-7B-Instruct-v0.3",
        max_tokens=4096,
        requests_per_minute=20,
    ),
    "nvidia": ProviderConfig(
        name="nvidia",
        api_key_env="NVIDIA_API_KEY",
        base_url="https://integrate.api.nvidia.com/v1",
        default_model="meta/llama-3.1-70b-instruct",
        max_tokens=4096,
        requests_per_minute=10,
    ),
    "openrouter": ProviderConfig(
        name="openrouter",
        api_key_env="OPENROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1",
        default_model="meta-llama/llama-3.3-70b-instruct:free",
        max_tokens=4096,
        requests_per_minute=20,
    ),
    "together": ProviderConfig(
        name="together",
        api_key_env="TOGETHER_API_KEY",
        base_url="https://api.together.xyz/v1",
        default_model="meta-llama/Meta-Llama-3.1-70B-Instruct-Turbo",
        max_tokens=4096,
        requests_per_minute=10,
    ),
    "mistral": ProviderConfig(
        name="mistral",
        api_key_env="MISTRAL_API_KEY",
        base_url="https://api.mistral.ai/v1",
        default_model="mistral-small-latest",
        max_tokens=4096,
        requests_per_minute=10,
    ),
}


@dataclass
class AppConfig:
    telegram_token: str = field(
        default_factory=lambda: os.environ.get("TELEGRAM_BOT_TOKEN", "")
    )
    workspace_root: Path = field(
        default_factory=lambda: Path(
            os.environ.get("WORKSPACE_ROOT", "/tmp/ai_coder_workspace")
        )
    )
    max_revision_rounds: int = 5
    max_concurrent_generators: int = 4
    chunk_size_lines: int = 300
    log_level: str = field(
        default_factory=lambda: os.environ.get("LOG_LEVEL", "INFO")
    )
    providers: dict[str, ProviderConfig] = field(
        default_factory=lambda: PROVIDERS
    )

    @property
    def available_providers(self) -> list[ProviderConfig]:
        return [p for p in self.providers.values() if p.is_available]


def load_config() -> AppConfig:
    return AppConfig()
