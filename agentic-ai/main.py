"""
Main entry point.

Usage:
  python main.py bot          # Start Telegram bot
  python main.py ide          # Start web IDE server
  python main.py all          # Start both concurrently
  python main.py task "..."   # Run a one-shot task (no Telegram needed)
  python main.py setup        # Interactive setup wizard
"""

from __future__ import annotations

import asyncio
import sys
import os
from pathlib import Path

from loguru import logger
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import print as rprint

console = Console()


def show_banner():
    console.print(Panel.fit(
        "[bold cyan]Agentic AI Code Generator[/bold cyan]\n"
        "[dim]Free APIs · Auto-review · Telegram + Web IDE[/dim]",
        border_style="cyan",
    ))


def show_provider_status():
    from ai_providers import ai_client
    from config import settings

    table = Table(title="AI Providers", show_header=True)
    table.add_column("Provider", style="cyan")
    table.add_column("Status")
    table.add_column("Best Model")

    provider_models = {
        "groq": "llama-3.3-70b-versatile (fast!)",
        "gemini": "gemini-1.5-flash (1M ctx)",
        "mistral": "codestral-latest",
        "together": "DeepSeek-Coder-V2",
        "openrouter": "deepseek-chat-v3 (free)",
        "huggingface": "Qwen2.5-Coder-32B",
    }

    available = ai_client.available_providers()
    all_providers = ["groq", "gemini", "mistral", "together", "openrouter", "huggingface"]

    for p in all_providers:
        status = "✅ Active" if p in available else "❌ No API key"
        table.add_row(p.capitalize(), status, provider_models.get(p, ""))

    console.print(table)
    if not available:
        console.print(
            "\n[bold red]⚠ No providers configured![/bold red]\n"
            "Run [cyan]python main.py setup[/cyan] to configure API keys.\n"
            "All providers have [bold]free tiers[/bold]!"
        )
    else:
        console.print(f"\n[green]Active providers:[/green] {', '.join(available)}")


async def run_bot():
    from telegram_bot import run_bot as _run_bot
    await _run_bot()


async def run_ide():
    import uvicorn
    from config import settings
    config = uvicorn.Config(
        "ide_server:app",
        host=settings.IDE_HOST,
        port=settings.IDE_PORT,
        log_level="info",
        workers=1,
    )
    server = uvicorn.Server(config)
    console.print(f"\n[cyan]Web IDE running at:[/cyan] http://localhost:{settings.IDE_PORT}")
    await server.serve()


async def run_all():
    """Run Telegram bot + Web IDE concurrently."""
    from config import settings
    console.print("[cyan]Starting Telegram bot + Web IDE...[/cyan]")
    console.print(f"Web IDE: [link]http://localhost:{settings.IDE_PORT}[/link]")
    await asyncio.gather(
        run_bot(),
        run_ide(),
        return_exceptions=True,
    )


async def run_task(task_text: str):
    """One-shot task mode: run a task without Telegram."""
    from orchestrator import orchestrator
    from rich.progress import Progress, SpinnerColumn, TextColumn

    console.print(f"\n[bold cyan]Task:[/bold cyan] {task_text}\n")

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        transient=True,
    ) as progress:
        prog_task = progress.add_task("Working...", total=None)

        async def on_progress(msg: str):
            progress.update(prog_task, description=msg)
            console.log(msg)

        result = await orchestrator.run_task(
            task_id="cli-task",
            raw_task=task_text,
            progress_callback=on_progress,
        )

    console.print(Panel(
        f"[bold]{'✅ Done' if result.status.value == 'done' else '❌ Failed'}[/bold]\n"
        f"Project: [cyan]{result.project_name}[/cyan]\n"
        f"Score: [green]{result.final_score:.0%}[/green] | "
        f"Iterations: {result.iterations} | "
        f"Time: {result.total_time_s:.1f}s\n\n"
        f"Files: {', '.join(result.files_created[:10])}\n\n"
        f"{result.summary}",
        title="Result",
        border_style="green" if result.status.value == "done" else "red",
    ))


def run_setup():
    """Interactive setup wizard."""
    console.print(Panel.fit(
        "[bold cyan]Setup Wizard[/bold cyan]\n"
        "Configure free AI API keys",
        border_style="cyan",
    ))

    env_path = Path(".env")
    existing = {}
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                existing[k.strip()] = v.strip()

    providers = [
        ("GROQ_API_KEY", "Groq (fastest free API)", "https://console.groq.com"),
        ("GOOGLE_API_KEY", "Google Gemini (1M context, free)", "https://aistudio.google.com"),
        ("OPENROUTER_API_KEY", "OpenRouter (many free models)", "https://openrouter.ai"),
        ("MISTRAL_API_KEY", "Mistral / Codestral (free tier)", "https://console.mistral.ai"),
        ("TOGETHER_API_KEY", "Together AI ($25 free credit)", "https://api.together.xyz"),
        ("HF_TOKEN", "HuggingFace (free inference)", "https://huggingface.co/settings/tokens"),
    ]

    console.print("\n[bold]Telegram Setup[/bold]")
    console.print("1. Open Telegram → @BotFather → /newbot")
    console.print("2. Copy the token\n")

    telegram_token = input(
        f"Telegram Bot Token [{existing.get('TELEGRAM_BOT_TOKEN', 'skip')}]: "
    ).strip() or existing.get("TELEGRAM_BOT_TOKEN", "")

    telegram_users = input(
        f"Your Telegram User ID (leave empty to allow all) [{existing.get('TELEGRAM_ALLOWED_USERS', '')}]: "
    ).strip() or existing.get("TELEGRAM_ALLOWED_USERS", "")

    console.print("\n[bold]AI Provider API Keys[/bold]")
    console.print("(Press Enter to skip any provider)\n")

    keys = {}
    for env_var, name, url in providers:
        console.print(f"[cyan]{name}[/cyan] → {url}")
        val = input(f"  {env_var} [{existing.get(env_var, 'skip')}]: ").strip()
        keys[env_var] = val or existing.get(env_var, "")

    # Write .env
    lines = [
        "# Agentic AI Code Generator Configuration",
        f"TELEGRAM_BOT_TOKEN={telegram_token}",
        f"TELEGRAM_ALLOWED_USERS={telegram_users}",
        "",
        "# AI Providers (free tiers)",
    ]
    for k, v in keys.items():
        lines.append(f"{k}={v}")

    lines += [
        "",
        "# Settings",
        f"REVIEW_THRESHOLD=0.80",
        f"MAX_ITERATIONS=50",
        f"ENABLE_CODE_EXECUTION=true",
        f"PROJECTS_DIR=./projects",
        f"IDE_PORT=8080",
        f"IDE_SECRET=changeme-please",
    ]

    env_path.write_text("\n".join(lines))
    console.print(f"\n[green]✅ Configuration saved to {env_path}[/green]")

    configured = [k for k, v in keys.items() if v]
    if configured:
        console.print(f"[green]Providers configured: {', '.join(configured)}[/green]")
    else:
        console.print("[yellow]⚠ No AI providers configured. Add at least one key.[/yellow]")

    if telegram_token:
        console.print("[green]✅ Telegram bot configured[/green]")
    else:
        console.print("[yellow]⚠ No Telegram token. Only CLI/IDE mode available.[/yellow]")

    console.print("\n[bold]Next steps:[/bold]")
    console.print("  python main.py bot    # Start Telegram bot")
    console.print("  python main.py ide    # Start web IDE")
    console.print("  python main.py all    # Start everything")


def main():
    show_banner()

    if len(sys.argv) < 2:
        show_provider_status()
        console.print(
            "\n[bold]Usage:[/bold]\n"
            "  python main.py setup          # Configure API keys\n"
            "  python main.py bot            # Telegram bot\n"
            "  python main.py ide            # Web IDE (http://localhost:8080)\n"
            "  python main.py all            # Both\n"
            '  python main.py task "..."     # One-shot task\n'
        )
        return

    cmd = sys.argv[1].lower()

    if cmd == "setup":
        run_setup()

    elif cmd == "bot":
        show_provider_status()
        asyncio.run(run_bot())

    elif cmd == "ide":
        show_provider_status()
        asyncio.run(run_ide())

    elif cmd == "all":
        show_provider_status()
        asyncio.run(run_all())

    elif cmd == "task":
        if len(sys.argv) < 3:
            console.print("[red]Usage: python main.py task \"your task description\"[/red]")
            return
        show_provider_status()
        task_text = " ".join(sys.argv[2:])
        asyncio.run(run_task(task_text))

    elif cmd == "status":
        show_provider_status()

    else:
        console.print(f"[red]Unknown command: {cmd}[/red]")


if __name__ == "__main__":
    main()
