"""
Telegram bot interface for the agentic AI code generator.

Commands:
  /start        – welcome message + help
  /new <desc>   – start a new project
  /task <desc>  – add a task to current project
  /status       – show running tasks
  /projects     – list all projects
  /tree         – show current project structure
  /files        – list files in current project
  /show <file>  – show content of a file
  /history      – show git log
  /run <code>   – run a code snippet
  /providers    – show available AI providers
  /settings     – show current config
  /cancel       – cancel current task
  /help         – show all commands

Just send a message without a command to submit a coding task.
"""

from __future__ import annotations

import asyncio
import os
import re
from typing import Optional

from loguru import logger
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)
from telegram.constants import ParseMode

from config import settings
from orchestrator import Orchestrator, TaskResult, orchestrator
from project_manager import project_manager, ProjectState
from ai_providers import ai_client
from code_executor import executor


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def md_escape(text: str) -> str:
    """Escape MarkdownV2 special characters."""
    special = r"\_*[]()~`>#+-=|{}.!"
    return re.sub(f"([{re.escape(special)}])", r"\\\1", text)


def is_allowed(user_id: int) -> bool:
    allowed = settings.allowed_user_ids
    if not allowed:  # if list is empty, allow everyone
        return True
    return user_id in allowed


def get_user_project(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> Optional[str]:
    return context.user_data.get("current_project")


def set_user_project(context: ContextTypes.DEFAULT_TYPE, user_id: int, name: str):
    context.user_data["current_project"] = name


async def safe_send(update: Update, text: str, parse_mode: str = None, **kwargs):
    """Send message, splitting if too long."""
    MAX_LEN = 4000
    if len(text) <= MAX_LEN:
        await update.message.reply_text(text, parse_mode=parse_mode, **kwargs)
        return
    # Split into chunks
    chunks = [text[i:i+MAX_LEN] for i in range(0, len(text), MAX_LEN)]
    for chunk in chunks:
        await update.message.reply_text(chunk, parse_mode=parse_mode, **kwargs)
        await asyncio.sleep(0.2)


# ─────────────────────────────────────────────────────────────────────────────
# Command handlers
# ─────────────────────────────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        await update.message.reply_text("⛔ Not authorized.")
        return

    text = (
        "🤖 *Agentic AI Code Generator* - Online!\n\n"
        "I can build entire projects from your descriptions.\n"
        "I keep revising until code passes quality review.\n\n"
        "*Quick start:*\n"
        "Just type what you want built! Example:\n"
        "`Build a FastAPI REST API for a todo app with SQLite`\n\n"
        "*Commands:*\n"
        "/new \\<name\\> \\<desc\\> \\- Start a new project\n"
        "/task \\<description\\> \\- Add task to current project\n"
        "/projects \\- List all projects\n"
        "/tree \\- Show project file structure\n"
        "/show \\<file\\> \\- Show file content\n"
        "/providers \\- Check AI provider status\n"
        "/help \\- Full help\n\n"
        f"*Available providers:* {', '.join(ai_client.available_providers()) or 'none configured'}"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN_V2)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    text = """🤖 *Agentic AI Code Generator - Help*

*Task submission (no command needed):*
Just type your request in plain English\\.
Examples:
• `Build a Python web scraper with BeautifulSoup`
• `Add authentication to the existing FastAPI app`
• `Fix the bug in user\\.py where login fails`
• `Write unit tests for all functions in utils\\.py`
• `Refactor the database layer to use SQLAlchemy`

*Project commands:*
/new \\<name\\> \\- Create new project
/projects \\- List all projects  
/switch \\<name\\> \\- Switch active project
/tree \\- Show file structure
/files \\- List all files
/show \\<filepath\\> \\- Show file content
/history \\- Git commit history

*Task commands:*
/task \\<desc\\> \\- Submit task to current project
/status \\- Show running tasks
/cancel \\- Cancel current task

*Code commands:*
/run \\<code\\> \\- Execute a code snippet
/providers \\- Show AI provider status

*Settings:*
/settings \\- Show current configuration
"""
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN_V2)


async def cmd_providers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    providers = ai_client.available_providers()
    if providers:
        text = f"✅ *Active AI providers:*\n" + "\n".join(f"  • {p}" for p in providers)
    else:
        text = (
            "❌ *No AI providers configured!*\n\n"
            "Add at least one to your `.env` file:\n"
            "```\n"
            "GROQ_API_KEY=gsk_...\n"
            "GOOGLE_API_KEY=AI...\n"
            "MISTRAL_API_KEY=...\n"
            "TOGETHER_API_KEY=...\n"
            "OPENROUTER_API_KEY=...\n"
            "HF_TOKEN=hf_...\n"
            "```\n"
            "All these services have free tiers!"
        )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


async def cmd_projects(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    projects = project_manager.list_projects()
    current = get_user_project(context, update.effective_user.id)
    if not projects:
        await update.message.reply_text("No projects yet. Send me a coding task to create one!")
        return
    lines = ["📁 *Your projects:*\n"]
    for p in sorted(projects):
        prefix = "▶️" if p == current else "  "
        lines.append(f"{prefix} `{p}`")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)


async def cmd_new(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    args = context.args
    if not args:
        await update.message.reply_text("Usage: /new <project_name> [description]")
        return
    name = args[0]
    desc = " ".join(args[1:]) if len(args) > 1 else ""
    project = project_manager.create_project(name, desc)
    set_user_project(context, update.effective_user.id, project.name)
    await update.message.reply_text(
        f"✅ Created project `{project.name}`\nSend me a task to start building!",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_switch(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    args = context.args
    if not args:
        await update.message.reply_text("Usage: /switch <project_name>")
        return
    name = args[0]
    projects = project_manager.list_projects()
    if name not in projects:
        await update.message.reply_text(f"Project `{name}` not found. Use /projects to list all.")
        return
    set_user_project(context, update.effective_user.id, name)
    project_manager.load_project(name)
    await update.message.reply_text(f"✅ Switched to project `{name}`", parse_mode=ParseMode.MARKDOWN)


async def cmd_tree(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    proj_name = get_user_project(context, update.effective_user.id)
    if not proj_name:
        await update.message.reply_text("No active project. Use /new or /switch.")
        return
    project = project_manager.load_project(proj_name)
    tree = project_manager.get_project_tree(project)
    await safe_send(update, f"```\n{tree}\n```", parse_mode=ParseMode.MARKDOWN)


async def cmd_files(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    proj_name = get_user_project(context, update.effective_user.id)
    if not proj_name:
        await update.message.reply_text("No active project.")
        return
    project = project_manager.load_project(proj_name)
    files = project_manager.scan_project(project)
    if not files:
        await update.message.reply_text("No files in project yet.")
        return
    lines = [f"📄 *{proj_name}* — {len(files)} files:\n"]
    for path in sorted(files.keys()):
        pf = files[path]
        lines.append(f"  `{path}` ({pf.tokens_estimate} tokens)")
    await safe_send(update, "\n".join(lines), parse_mode=ParseMode.MARKDOWN)


async def cmd_show(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    args = context.args
    if not args:
        await update.message.reply_text("Usage: /show <filepath>")
        return
    filepath = args[0]
    proj_name = get_user_project(context, update.effective_user.id)
    if not proj_name:
        await update.message.reply_text("No active project.")
        return
    project = project_manager.load_project(proj_name)
    content = await project_manager.read_file(project, filepath)
    if content is None:
        await update.message.reply_text(f"File `{filepath}` not found.")
        return
    lang = filepath.rsplit(".", 1)[-1] if "." in filepath else ""
    await safe_send(update, f"*{filepath}*\n```{lang}\n{content[:3500]}\n```",
                    parse_mode=ParseMode.MARKDOWN)


async def cmd_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    proj_name = get_user_project(context, update.effective_user.id)
    if not proj_name:
        await update.message.reply_text("No active project.")
        return
    project = project_manager.load_project(proj_name)
    log = project_manager.git_log(project)
    if not log:
        await update.message.reply_text("No commits yet.")
        return
    await update.message.reply_text(f"```\n{log}\n```", parse_mode=ParseMode.MARKDOWN)


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    running = orchestrator.get_running_tasks()
    if not running:
        await update.message.reply_text("No tasks currently running.")
    else:
        await update.message.reply_text(
            f"⏳ Running tasks ({len(running)}):\n" +
            "\n".join(f"  • `{t}`" for t in running),
            parse_mode=ParseMode.MARKDOWN,
        )


async def cmd_run(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    if not context.args:
        await update.message.reply_text(
            "Usage: /run <code>\nOr send a code block with language tag."
        )
        return
    code = " ".join(context.args)
    await update.message.reply_text("🚀 Running...")
    result = await executor.execute(code, "python")
    await safe_send(update, f"```\n{result.summary()}\n```", parse_mode=ParseMode.MARKDOWN)


async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        return
    text = (
        f"⚙️ *Current Settings*\n"
        f"Review threshold: `{settings.REVIEW_THRESHOLD:.0%}`\n"
        f"Max iterations: `{settings.MAX_ITERATIONS}`\n"
        f"Code execution: `{'on' if settings.ENABLE_CODE_EXECUTION else 'off'}`\n"
        f"Projects dir: `{settings.PROJECTS_DIR}`\n"
        f"Providers: `{', '.join(ai_client.available_providers()) or 'none'}`\n"
        f"Provider priority: `{settings.PROVIDER_PRIORITY}`"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


# ─────────────────────────────────────────────────────────────────────────────
# Main message handler (task submission)
# ─────────────────────────────────────────────────────────────────────────────

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.effective_user.id):
        await update.message.reply_text("⛔ Not authorized.")
        return

    text = update.message.text.strip()
    if not text:
        return

    # Check if it's a code block to run
    if text.startswith("```") and text.endswith("```"):
        lang_match = re.match(r"```(\w+)\n", text)
        lang = lang_match.group(1) if lang_match else "python"
        code = re.sub(r"```\w*\n?", "", text).strip()
        msg = await update.message.reply_text("🚀 Executing code snippet...")
        result = await executor.execute(code, lang)
        await msg.edit_text(f"```\n{result.summary()}\n```", parse_mode=ParseMode.MARKDOWN)
        return

    proj_name = get_user_project(context, update.effective_user.id)

    # Show thinking indicator
    thinking_msg = await update.message.reply_text(
        f"🤖 Starting task...\n"
        f"Project: `{proj_name or 'auto'}`\n"
        f"Providers: {', '.join(ai_client.available_providers()) or '❌ none configured'}",
        parse_mode=ParseMode.MARKDOWN,
    )

    if not ai_client.available_providers():
        await thinking_msg.edit_text(
            "❌ No AI providers configured!\n\n"
            "Add API keys to `.env` file:\n"
            "• GROQ_API_KEY (groq.com - free)\n"
            "• GOOGLE_API_KEY (aistudio.google.com - free)\n"
            "• OPENROUTER_API_KEY (openrouter.ai - free models)\n"
            "• MISTRAL_API_KEY (mistral.ai - free tier)\n"
            "• HF_TOKEN (huggingface.co - free)"
        )
        return

    updates_buffer = []
    last_edit_time = [0.0]

    async def progress_callback(msg: str):
        updates_buffer.append(msg)
        import time
        now = time.monotonic()
        # Throttle Telegram edits to avoid rate limiting (max 1/sec)
        if now - last_edit_time[0] > 1.5:
            combined = "\n".join(updates_buffer[-10:])  # last 10 updates
            try:
                await thinking_msg.edit_text(
                    f"⏳ *Working...*\n\n{combined}",
                    parse_mode=ParseMode.MARKDOWN,
                )
                last_edit_time[0] = now
            except Exception:
                pass

    try:
        result = await orchestrator.run_task(
            task_id=str(update.message.message_id),
            raw_task=text,
            project_name=proj_name,
            progress_callback=progress_callback,
        )

        # Update active project
        set_user_project(context, update.effective_user.id, result.project_name)

        # Send final result
        await thinking_msg.edit_text(
            result.to_telegram_message(),
            parse_mode=ParseMode.MARKDOWN,
        )

    except Exception as e:
        logger.exception(f"Task failed: {e}")
        await thinking_msg.edit_text(
            f"❌ Task failed: {e}\n\nCheck logs for details.",
        )


# ─────────────────────────────────────────────────────────────────────────────
# Bot setup
# ─────────────────────────────────────────────────────────────────────────────

def build_app() -> Application:
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        raise ValueError(
            "TELEGRAM_BOT_TOKEN not set! "
            "Get a token from @BotFather on Telegram and add it to .env"
        )

    app = Application.builder().token(token).build()

    # Register handlers
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("providers", cmd_providers))
    app.add_handler(CommandHandler("projects", cmd_projects))
    app.add_handler(CommandHandler("new", cmd_new))
    app.add_handler(CommandHandler("switch", cmd_switch))
    app.add_handler(CommandHandler("tree", cmd_tree))
    app.add_handler(CommandHandler("files", cmd_files))
    app.add_handler(CommandHandler("show", cmd_show))
    app.add_handler(CommandHandler("history", cmd_history))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("run", cmd_run))
    app.add_handler(CommandHandler("settings", cmd_settings))
    app.add_handler(CommandHandler("task", handle_message))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    return app


async def run_bot():
    app = build_app()
    logger.info("Starting Telegram bot...")
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)
    logger.info("Bot is running! Send a message to your bot on Telegram.")
    # Keep running
    try:
        await asyncio.Event().wait()
    finally:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()


if __name__ == "__main__":
    asyncio.run(run_bot())
