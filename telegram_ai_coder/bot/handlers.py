"""
Telegram bot message handlers for all commands and interactions.
"""

from __future__ import annotations

import asyncio
import html
import traceback
from pathlib import Path
from typing import Optional

from telegram import Update
from telegram.ext import ContextTypes

from ..ai.orchestrator import Orchestrator, BuildResult
from ..ide.workspace import WorkspaceManager
from ..utils.logger import get_logger

logger = get_logger("handlers")

MAX_MSG_LEN = 4000


def _truncate(text: str, limit: int = MAX_MSG_LEN) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 20] + "\n... (truncated)"


class BotHandlers:
    """All Telegram bot command & message handlers."""

    def __init__(self, orchestrator: Orchestrator):
        self.orchestrator = orchestrator
        self._active_builds: dict[int, asyncio.Task] = {}

    # ── /start ──
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        welcome = (
            "<b>AI Code Generator Bot</b>\n\n"
            "Send me a project description and I'll build it for you!\n\n"
            "<b>Commands:</b>\n"
            "/build &lt;description&gt; — Build a full project\n"
            "/status — Check build status\n"
            "/files &lt;project&gt; — List project files\n"
            "/read &lt;project&gt; &lt;file&gt; — Read a file\n"
            "/edit &lt;project&gt; &lt;file&gt; &lt;instruction&gt; — Edit a file\n"
            "/run &lt;project&gt; &lt;command&gt; — Run a terminal command\n"
            "/tree &lt;project&gt; — Show project structure\n"
            "/download &lt;project&gt; — Download project as zip\n"
            "/providers — Show available AI providers\n"
            "/cancel — Cancel current build\n"
            "/help — Show this help message"
        )
        await update.message.reply_text(welcome, parse_mode="HTML")

    # ── /help ──
    async def help_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.start(update, context)

    # ── /providers ──
    async def providers(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        pm = self.orchestrator.provider_manager
        lines = [f"<b>AI Providers ({pm.available_count} active):</b>\n"]
        for name in pm.provider_names:
            lines.append(f"  • {name}")
        if not pm.provider_names:
            lines.append("  No providers configured! Set API keys as env vars.")
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")

    # ── /build ──
    async def build(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not context.args:
            await update.message.reply_text(
                "Usage: /build <project description>\n\n"
                "Example: /build Create a FastAPI REST API for a todo list with "
                "SQLite database, user auth, and React frontend"
            )
            return

        chat_id = update.effective_chat.id
        description = " ".join(context.args)

        if chat_id in self._active_builds:
            await update.message.reply_text(
                "A build is already running. Use /cancel to stop it first."
            )
            return

        await update.message.reply_text(
            f"Starting build...\n\n<i>{html.escape(description[:500])}</i>",
            parse_mode="HTML",
        )

        async def progress_callback(msg: str) -> None:
            try:
                await context.bot.send_message(
                    chat_id=chat_id, text=_truncate(msg)
                )
            except Exception:
                pass

        async def run_build() -> None:
            try:
                result = await self.orchestrator.build_project(
                    description, progress_cb=progress_callback
                )
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=f"<b>Build Complete!</b>\n\n<pre>{html.escape(result.summary())}</pre>",
                    parse_mode="HTML",
                )
            except asyncio.CancelledError:
                await context.bot.send_message(
                    chat_id=chat_id, text="Build cancelled."
                )
            except Exception as exc:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=f"Build error: {html.escape(str(exc)[:1000])}",
                )
            finally:
                self._active_builds.pop(chat_id, None)

        task = asyncio.create_task(run_build())
        self._active_builds[chat_id] = task

    # ── /cancel ──
    async def cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        task = self._active_builds.get(chat_id)
        if task:
            task.cancel()
            await update.message.reply_text("Cancelling build...")
        else:
            await update.message.reply_text("No active build to cancel.")

    # ── /status ──
    async def status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        if chat_id in self._active_builds:
            await update.message.reply_text("Build is currently running...")
        else:
            projects = self.orchestrator.workspace.list_projects()
            if projects:
                await update.message.reply_text(
                    f"No active build.\nProjects: {', '.join(projects)}"
                )
            else:
                await update.message.reply_text("No active builds or projects.")

    # ── /files ──
    async def files(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not context.args:
            await update.message.reply_text("Usage: /files <project_name>")
            return

        project = context.args[0]
        file_list = self.orchestrator.workspace.list_files(project)
        if not file_list:
            await update.message.reply_text(f"No files found in project '{project}'.")
            return

        lines = [f"<b>Files in {project}:</b>\n"]
        total_lines = 0
        for f in file_list:
            lines.append(f"  {f.path} ({f.lines} lines, {f.size}B)")
            total_lines += f.lines
        lines.append(f"\n<b>Total: {len(file_list)} files, {total_lines} lines</b>")
        await update.message.reply_text(
            _truncate("\n".join(lines)), parse_mode="HTML"
        )

    # ── /read ──
    async def read(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if len(context.args) < 2:
            await update.message.reply_text("Usage: /read <project> <file_path>")
            return

        project = context.args[0]
        file_path = context.args[1]
        content = self.orchestrator.workspace.read_file(project, file_path)
        if content is None:
            await update.message.reply_text(f"File not found: {file_path}")
            return

        await update.message.reply_text(
            f"<b>{file_path}:</b>\n<pre>{html.escape(_truncate(content, 3500))}</pre>",
            parse_mode="HTML",
        )

    # ── /edit ──
    async def edit(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if len(context.args) < 3:
            await update.message.reply_text(
                "Usage: /edit <project> <file_path> <instruction>"
            )
            return

        project = context.args[0]
        file_path = context.args[1]
        instruction = " ".join(context.args[2:])

        await update.message.reply_text(f"Editing {file_path}...")

        async def progress_cb(msg: str) -> None:
            await update.message.reply_text(msg)

        result = await self.orchestrator.modify_file(
            project, file_path, instruction, progress_cb=progress_cb
        )
        await update.message.reply_text(
            f"<b>Updated {file_path}</b>\n"
            f"<pre>{html.escape(_truncate(result, 3000))}</pre>",
            parse_mode="HTML",
        )

    # ── /run ──
    async def run_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if len(context.args) < 2:
            await update.message.reply_text("Usage: /run <project> <command>")
            return

        project = context.args[0]
        command = " ".join(context.args[1:])

        await update.message.reply_text(f"Running: {command}")
        output = await self.orchestrator.run_command(project, command)
        await update.message.reply_text(
            f"<pre>{html.escape(_truncate(output, 3500))}</pre>",
            parse_mode="HTML",
        )

    # ── /tree ──
    async def tree(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not context.args:
            await update.message.reply_text("Usage: /tree <project_name>")
            return

        project = context.args[0]
        tree_str = self.orchestrator.workspace.get_tree(project)
        await update.message.reply_text(
            f"<pre>{html.escape(_truncate(tree_str, 3500))}</pre>",
            parse_mode="HTML",
        )

    # ── /download ──
    async def download(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not context.args:
            await update.message.reply_text("Usage: /download <project_name>")
            return

        project = context.args[0]
        archive = self.orchestrator.workspace.archive_project(project)
        if archive and archive.exists():
            await update.message.reply_document(
                document=open(archive, "rb"),
                filename=f"{project}.zip",
                caption=f"Project: {project}",
            )
        else:
            await update.message.reply_text(f"Could not create archive for '{project}'.")

    # ── Plain messages (auto-build) ──
    async def handle_message(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        """Treat plain text messages as build requests."""
        text = update.message.text
        if not text or text.startswith("/"):
            return

        context.args = text.split()
        await self.build(update, context)
