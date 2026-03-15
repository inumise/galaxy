"""
Telegram Bot - Receive coding requests, run agentic AI, reply with results
Write what you need in Telegram, get it done.
"""
import asyncio
import logging
import os

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from agent import run_agent_loop

load_dotenv("config.example.env")
load_dotenv(".env")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Agentic AI Coder ready. Send me any coding task:\n"
        "- 'Create a Python script that does X'\n"
        "- 'Fix the bug in file X'\n"
        "- 'Add feature Y to project Z'\n"
        "I'll use free AI APIs and keep working until it's done."
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_text = update.message.text
    if not user_text or len(user_text.strip()) < 3:
        await update.message.reply_text("Send a coding task (e.g. 'Create a hello world script')")
        return

    status_msg = await update.message.reply_text("Working on it... (this may take a while)")

    async def on_update(msg: str):
        try:
            await status_msg.edit_text(msg[:4000])
        except Exception:
            pass

    try:
        result = await run_agent_loop(user_text, on_update=on_update)
        await status_msg.edit_text(result[:4000])
    except Exception as e:
        logger.exception("Agent error")
        await status_msg.edit_text(f"Error: {e}")


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        print("Set TELEGRAM_BOT_TOKEN in .env (create bot via @BotFather)")
        return

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("Bot running. Send /start in Telegram.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
