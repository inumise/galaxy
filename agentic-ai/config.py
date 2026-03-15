"""Central configuration - all settings come from environment variables."""
from pydantic_settings import BaseSettings
from pydantic import Field
from typing import Optional
import os


class Settings(BaseSettings):
    # ── Telegram ──────────────────────────────────────────────────────────────
    TELEGRAM_BOT_TOKEN: str = Field(default="", description="BotFather token")
    TELEGRAM_ALLOWED_USERS: str = Field(
        default="",
        description="Comma-separated Telegram user IDs allowed to use the bot",
    )

    # ── Free AI provider API keys ─────────────────────────────────────────────
    # Groq  : https://console.groq.com  (free, very fast)
    GROQ_API_KEY: str = Field(default="")
    # Google Gemini : https://aistudio.google.com (free)
    GOOGLE_API_KEY: str = Field(default="")
    # Mistral : https://console.mistral.ai (free tier)
    MISTRAL_API_KEY: str = Field(default="")
    # HuggingFace : https://huggingface.co/settings/tokens (free)
    HF_TOKEN: str = Field(default="")
    # Together AI : https://api.together.xyz (free $25 credit)
    TOGETHER_API_KEY: str = Field(default="")
    # OpenRouter : https://openrouter.ai (free models available)
    OPENROUTER_API_KEY: str = Field(default="")
    # Cohere : https://dashboard.cohere.com (free trial)
    COHERE_API_KEY: str = Field(default="")

    # ── Provider priority (first available wins) ──────────────────────────────
    PROVIDER_PRIORITY: str = Field(
        default="groq,gemini,mistral,together,openrouter,huggingface",
        description="Comma-separated list of providers to try in order",
    )

    # ── Project workspace ─────────────────────────────────────────────────────
    PROJECTS_DIR: str = Field(default="/workspace/agentic-ai/projects")
    MAX_FILE_TOKENS: int = Field(default=8000)
    MAX_CONTEXT_FILES: int = Field(default=20)

    # ── Code generation ───────────────────────────────────────────────────────
    MAX_ITERATIONS: int = Field(default=50, description="Max revision loops")
    REVIEW_THRESHOLD: float = Field(
        default=0.80, description="Min quality score (0-1) to accept code"
    )
    ENABLE_CODE_EXECUTION: bool = Field(
        default=True, description="Allow running generated code in sandbox"
    )

    # ── Web IDE ───────────────────────────────────────────────────────────────
    IDE_HOST: str = Field(default="0.0.0.0")
    IDE_PORT: int = Field(default=8080)
    IDE_SECRET: str = Field(default="changeme-please")

    # ── Redis (optional, for job queues) ─────────────────────────────────────
    REDIS_URL: str = Field(default="redis://localhost:6379/0")

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}

    @property
    def allowed_user_ids(self) -> list[int]:
        if not self.TELEGRAM_ALLOWED_USERS:
            return []
        return [int(x.strip()) for x in self.TELEGRAM_ALLOWED_USERS.split(",") if x.strip()]

    @property
    def provider_list(self) -> list[str]:
        return [p.strip() for p in self.PROVIDER_PRIORITY.split(",") if p.strip()]


settings = Settings()
