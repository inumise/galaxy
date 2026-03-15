"""
Telegram bot setup and launch.
"""

from __future__ import annotations

from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
)

from ..config import AppConfig
from ..ai.orchestrator import Orchestrator
from ..utils.logger import get_logger
from .handlers import BotHandlers

logger = get_logger("telegram_bot")


def create_bot(config: AppConfig) -> Application:
    """Create and configure the Telegram bot application."""
    if not config.telegram_token:
        raise ValueError(
            "TELEGRAM_BOT_TOKEN not set. "
            "Create a bot via @BotFather on Telegram and set the token."
        )

    orchestrator = Orchestrator(config)
    handlers = BotHandlers(orchestrator)

    app = Application.builder().token(config.telegram_token).build()

    app.add_handler(CommandHandler("start", handlers.start))
    app.add_handler(CommandHandler("help", handlers.help_cmd))
    app.add_handler(CommandHandler("build", handlers.build))
    app.add_handler(CommandHandler("cancel", handlers.cancel))
    app.add_handler(CommandHandler("status", handlers.status))
    app.add_handler(CommandHandler("files", handlers.files))
    app.add_handler(CommandHandler("read", handlers.read))
    app.add_handler(CommandHandler("edit", handlers.edit))
    app.add_handler(CommandHandler("run", handlers.run_cmd))
    app.add_handler(CommandHandler("tree", handlers.tree))
    app.add_handler(CommandHandler("download", handlers.download))
    app.add_handler(CommandHandler("providers", handlers.providers))

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.handle_message)
    )

    logger.info("Telegram bot configured with %d handlers", len(app.handlers[0]))
    return app


async def run_bot(config: AppConfig) -> None:
    """Run the bot (async entry point)."""
    app = create_bot(config)
    logger.info("Starting Telegram bot polling...")
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)

    import asyncio
    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()
