#!/usr/bin/env python3
"""
Telegram AI Coder — Entry Point

Launches the Telegram bot that accepts natural language project descriptions
and builds complete codebases using free-tier AI APIs.

Usage:
  python -m telegram_ai_coder.main

Environment variables required:
  TELEGRAM_BOT_TOKEN  — From @BotFather
  + At least one AI provider key (see README)
"""

from __future__ import annotations

import asyncio
import sys

from .config import load_config
from .bot.telegram_bot import run_bot
from .utils.logger import get_logger


def main() -> None:
    config = load_config()
    logger = get_logger("main", config.log_level)

    logger.info("=" * 60)
    logger.info("  Telegram AI Coder v1.0.0")
    logger.info("=" * 60)
    logger.info("Workspace: %s", config.workspace_root)

    available = config.available_providers
    if available:
        logger.info(
            "AI Providers (%d): %s",
            len(available),
            ", ".join(p.name for p in available),
        )
    else:
        logger.warning(
            "No AI providers configured! Set at least one API key:\n"
            "  GROQ_API_KEY, GEMINI_API_KEY, HF_API_KEY, NVIDIA_API_KEY,\n"
            "  OPENROUTER_API_KEY, TOGETHER_API_KEY, MISTRAL_API_KEY"
        )

    if not config.telegram_token:
        logger.error(
            "TELEGRAM_BOT_TOKEN not set!\n"
            "  1. Talk to @BotFather on Telegram\n"
            "  2. Create a bot and copy the token\n"
            "  3. Set: export TELEGRAM_BOT_TOKEN=your_token"
        )
        sys.exit(1)

    logger.info("Starting bot...")
    asyncio.run(run_bot(config))


if __name__ == "__main__":
    main()
