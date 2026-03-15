# Telegram AI Coder

**Agentic async AI code generation system** that builds entire projects from Telegram chat messages using free-tier AI APIs.

Send a message to your Telegram bot describing what you want built, and the system will:
1. Architect the project (plan files, dependencies, tech stack)
2. Generate code in dependency order (parallel across providers)
3. Run internal AI code review with automatic fix loops
4. Run design review on the complete project
5. Assemble everything to disk with proper directory structure
6. Install dependencies, run build steps, lint the code
7. Send you the result (with download as zip)

Handles projects of any size — including 250,000+ line codebases — by chunking generation and continuing until complete.

## Architecture

```
telegram_ai_coder/
├── main.py                    # Entry point
├── config.py                  # Configuration (env vars, provider configs)
├── ai/
│   ├── providers/             # 7 free-tier AI provider implementations
│   │   ├── groq_provider.py       # Groq (LPU, ultra-fast, 30 RPM free)
│   │   ├── gemini_provider.py     # Google Gemini (15 RPM free, 1M tokens)
│   │   ├── huggingface_provider.py # HuggingFace Inference (free)
│   │   ├── nvidia_provider.py     # NVIDIA NIM (1000 free credits)
│   │   ├── openrouter_provider.py # OpenRouter (free models)
│   │   ├── together_provider.py   # Together AI ($1 free credit)
│   │   └── mistral_provider.py    # Mistral (free tier)
│   ├── provider_manager.py    # Round-robin load balancing + failover
│   ├── orchestrator.py        # Full pipeline orchestration
│   └── reviewer.py            # AI code review + design review + fix loops
├── pipeline/
│   ├── planner.py             # AI project planning & decomposition
│   ├── generator.py           # Code generation with chunked continuation
│   ├── assembler.py           # File assembly to disk
│   └── validator.py           # Syntax, structure, and compile validation
├── ide/
│   ├── workspace.py           # Project file management & state
│   ├── terminal.py            # Async shell command execution
│   └── linter.py              # Multi-language linting (ruff, flake8, eslint)
├── bot/
│   ├── telegram_bot.py        # Telegram bot setup
│   └── handlers.py            # All command handlers
└── utils/
    ├── logger.py              # Structured logging
    └── chunker.py             # Text/code chunking utilities
```

## Quick Start

### 1. Get Free API Keys

Sign up for free tiers (you need at least ONE, more = better throughput):

| Provider | Sign Up | Free Tier |
|----------|---------|-----------|
| **Groq** | https://console.groq.com | 30 RPM, 6000 tokens/min |
| **Google Gemini** | https://aistudio.google.com/apikey | 15 RPM, 1M tokens/min |
| **HuggingFace** | https://huggingface.co/settings/tokens | Free inference API |
| **NVIDIA NIM** | https://build.nvidia.com | 1000 free credits |
| **OpenRouter** | https://openrouter.ai/keys | Free models available |
| **Together AI** | https://api.together.xyz | $1 free credit |
| **Mistral** | https://console.mistral.ai | Free tier available |

### 2. Create a Telegram Bot

1. Open Telegram, search for `@BotFather`
2. Send `/newbot` and follow the prompts
3. Copy the bot token

### 3. Set Environment Variables

```bash
# Required
export TELEGRAM_BOT_TOKEN=your_telegram_bot_token

# AI Providers (set at least one, ideally all for best throughput)
export GROQ_API_KEY=your_groq_key
export GEMINI_API_KEY=your_gemini_key
export HF_API_KEY=your_huggingface_token
export NVIDIA_API_KEY=your_nvidia_key
export OPENROUTER_API_KEY=your_openrouter_key
export TOGETHER_API_KEY=your_together_key
export MISTRAL_API_KEY=your_mistral_key

# Optional
export WORKSPACE_ROOT=/path/to/workspace  # default: /tmp/ai_coder_workspace
export LOG_LEVEL=INFO
```

### 4. Install & Run

```bash
pip install -r telegram_ai_coder/requirements.txt
python -m telegram_ai_coder
```

### 5. Use the Bot

Open your bot on Telegram and send a message like:

> Build a FastAPI REST API for a task management app with SQLite database,
> JWT authentication, CRUD endpoints for tasks and users, and a React frontend
> with Tailwind CSS

The bot will plan, generate, review, fix, and deliver the complete project.

## Telegram Commands

| Command | Description |
|---------|-------------|
| `/build <description>` | Build a full project from description |
| `/status` | Check current build status |
| `/files <project>` | List all files in a project |
| `/read <project> <file>` | Read a specific file |
| `/edit <project> <file> <instruction>` | AI-edit a file |
| `/run <project> <command>` | Run a shell command in project dir |
| `/tree <project>` | Show project directory tree |
| `/download <project>` | Download project as .zip |
| `/providers` | Show active AI providers |
| `/cancel` | Cancel current build |

Or just send a plain text message — it's treated as a build request.

## How It Handles Large Projects (250K+ lines)

1. **AI Planning**: Decomposes the project into individual files with dependency graph
2. **Priority-Based Generation**: Files generated in dependency order (deps first)
3. **Parallel Generation**: Multiple files generated simultaneously across different AI providers
4. **Chunked Continuation**: Large files are generated in chunks with continuation prompts
5. **Multi-Provider Load Balancing**: Requests distributed across all available providers
6. **Automatic Failover**: If one provider hits rate limits, falls through to the next
7. **Review-Fix Loop**: Each file reviewed and fixed up to 5 rounds until score >= 7/10
8. **Design Review**: Full-project architectural review after all files pass

## Provider Load Balancing

The system distributes AI calls across all configured providers using round-robin with automatic failover:

- If Groq is rate-limited → falls through to Gemini
- If Gemini fails → falls through to HuggingFace
- And so on through all 7 providers
- Each provider has internal model fallbacks too (e.g., if llama-70b fails, tries 8b)
- Providers that accumulate 5 consecutive errors are temporarily disabled

**More providers = more throughput = faster builds.**

## Quality Assurance Pipeline

Every generated file goes through:

1. **Syntax Validation** — AST parsing (Python), bracket balancing (JS/TS), JSON validation
2. **Structure Checks** — Missing `__init__.py`, empty files, generation failures
3. **AI Code Review** — Correctness, completeness, security, best practices, performance
4. **Automatic Fixing** — AI applies fixes based on review feedback
5. **Re-Review Loop** — Continues until score >= 7/10 or max rounds
6. **Design Review** — Architecture, consistency, scalability, completeness
7. **External Linting** — ruff/flake8/pyflakes (Python), eslint (JS/TS)

## License

MIT
