# Agentic AI Coder

**Write what you need in Telegram (or terminal) – AI builds it using free APIs.**

Uses only **legitimate free tiers**:
- **Groq** – 14k requests/day, ultra-fast Llama 3.3 70B
- **OpenRouter** – 25+ free models, 200k context
- **Telegram** – Free bot API

## Features

- **Agentic loop** – Keeps working until task is done
- **Revision check** – Internal verification before finishing
- **Design check** – Final design review step
- **Tools** – Read/write files, run terminal, list/search
- **Async** – Non-blocking, handles large projects
- **Multi-provider fallback** – If one API fails, tries next

## Setup

1. **Install**
   ```bash
   cd agentic-ai-coder
   pip install -r requirements.txt
   ```

2. **Get free API keys**
   - **Telegram**: Message [@BotFather](https://t.me/BotFather), create bot, copy token
   - **Groq**: [console.groq.com](https://console.groq.com) – free, no card
   - **OpenRouter**: [openrouter.ai](https://openrouter.ai) – free models

3. **Configure**
   ```bash
   cp config.example.env .env
   # Edit .env with your keys
   ```

## Run

**Telegram bot** (write in chat, get code):
```bash
python bot.py
```

**Standalone** (terminal, no Telegram):
```bash
python run_standalone.py "Create a Python script that prints hello world"
```

## How it works

1. You send a task (Telegram or CLI)
2. AI plans and uses tools (read_file, write_file, run_terminal, etc.)
3. Loop continues until AI says `DONE:` after passing revision + design check
4. Max 10 revisions by default (configurable)

## Workspace

All file/terminal operations are scoped to `WORKSPACE_PATH` (default: `/workspace`). Set in `.env` to your project root.
