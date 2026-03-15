# 🤖 Agentic AI Code Generator

Fully autonomous AI coding system that:
- Accepts tasks via **Telegram chat** or **Web IDE**
- Generates complete code using **6 free AI providers** with automatic fallback
- Runs a **self-revision loop** (up to 50 iterations) until code passes internal review
- Handles **massive projects** (250k+ lines) with smart context windowing
- Built-in **code execution sandbox**, git integration, and **VS Code in browser**

All 100% free, open-source resources.

---

## Quick Start

### 1. Install

```bash
cd agentic-ai
bash install.sh
```

### 2. Configure API Keys

```bash
python main.py setup
```

Or edit `.env` manually (copy from `.env.example`).

### 3. Run

```bash
# Telegram bot only
python main.py bot

# Web IDE only (http://localhost:8080)
python main.py ide

# Both at once
python main.py all

# One-shot CLI task (no Telegram needed)
python main.py task "Build a FastAPI REST API with auth and PostgreSQL"
```

---

## Free AI Providers (all have free tiers)

| Provider | Free Tier | Best Model | Speed |
|----------|-----------|------------|-------|
| **Groq** | 14,400 req/day | Llama-3.3-70B | ⚡ Fastest |
| **Google Gemini** | 1,500 req/day | Gemini-1.5-Flash | 1M token context |
| **OpenRouter** | Many free models | DeepSeek-V3, Qwen | Various |
| **Mistral** | Free tier | Codestral | Code-focused |
| **Together AI** | $25 free credit | DeepSeek-Coder-V2 | Fast |
| **HuggingFace** | Free serverless | Qwen2.5-Coder-32B | Unlimited |

Sign up links:
- Groq: https://console.groq.com
- Gemini: https://aistudio.google.com
- OpenRouter: https://openrouter.ai
- Mistral: https://console.mistral.ai
- Together: https://api.together.xyz
- HuggingFace: https://huggingface.co/settings/tokens

---

## Telegram Bot Commands

Just send any message describing what you want built. No command needed.

```
/start          - Welcome + setup info
/new <name>     - Create a new project
/task <desc>    - Submit coding task to current project
/projects       - List all your projects
/switch <name>  - Switch active project
/tree           - Show project file structure
/files          - List all project files
/show <file>    - Show file content
/history        - Git commit history
/run <code>     - Execute a code snippet
/providers      - Show active AI providers
/settings       - Show configuration
/status         - Show running tasks
/help           - Full help
```

**Example Telegram messages:**
```
Build a Python web scraper that extracts product prices from Amazon

Add JWT authentication to the existing FastAPI project

Write comprehensive unit tests for all functions in utils.py

Refactor the database layer to use SQLAlchemy with connection pooling

Create a React dashboard with charts for real-time data visualization

Build a Discord bot that monitors a GitHub repo and posts PR updates
```

---

## How It Works

```
Your message (Telegram/IDE)
        │
        ▼
   Task Planner (AI)
   Determines: project, language, files needed, approach
        │
        ▼
   Context Builder
   Scans existing codebase, selects relevant files (handles 250k+ lines)
        │
        ▼
   Code Generator (AI) ◄──────────────────┐
   Generates complete files                │
        │                                  │ Revision prompt
        ▼                                  │
   Code Executor                           │
   Runs in sandbox, captures output        │
        │                                  │
        ▼                                  │
   Internal Reviewer (AI)                  │
   ├── Functional review (60% weight)     │
   │   - Correctness, bugs, edge cases    │
   │   - Error handling, completeness     │
   └── Design review (40% weight)         │
       - Architecture, patterns           │
       - Maintainability, naming          │
        │                                  │
        ▼                                  │
   Score >= 0.80?                          │
   ├── YES → Git commit → Report back     │
   └── NO  ─────────────────────────────►─┘
              (up to 50 iterations)
```

---

## Web IDE

The built-in Web IDE (`http://localhost:8080`) provides:
- **File browser** — navigate project files
- **Code editor** — edit any file
- **AI task panel** — submit tasks and watch real-time progress
- **Output panel** — run code and see results
- **Terminal** — full bash terminal via WebSocket PTY

### Optional: Full VS Code in Browser

For a complete VS Code experience:

```bash
bash setup_code_server.sh
code-server --bind-addr 0.0.0.0:8443 ./projects
# Open http://localhost:8443 (password: agentic-ai-2024)
```

---

## Configuration (`.env`)

```env
# Telegram
TELEGRAM_BOT_TOKEN=your_token_from_botfather
TELEGRAM_ALLOWED_USERS=123456789,987654321  # your user ID

# AI Providers (add at least one)
GROQ_API_KEY=gsk_...
GOOGLE_API_KEY=AIza...
OPENROUTER_API_KEY=sk-or-...
MISTRAL_API_KEY=...
TOGETHER_API_KEY=...
HF_TOKEN=hf_...

# Quality threshold (80% default - code must score this to be accepted)
REVIEW_THRESHOLD=0.80

# Max revision loops before giving up
MAX_ITERATIONS=50

# Allow running generated code to test it
ENABLE_CODE_EXECUTION=true

# Web IDE
IDE_PORT=8080
```

---

## Architecture

```
agentic-ai/
├── main.py              # CLI entry point
├── config.py            # All settings (pydantic-settings)
├── ai_providers.py      # Multi-provider AI client with fallback
├── orchestrator.py      # Core agentic loop
├── reviewer.py          # AI-powered functional + design reviewer
├── code_executor.py     # Sandboxed code execution
├── project_manager.py   # File management + git + large codebase handling
├── telegram_bot.py      # Telegram interface
├── ide_server.py        # FastAPI web IDE + WebSocket terminal
├── install.sh           # One-shot installer
├── start_all.sh         # Start everything
├── setup_code_server.sh # Install VS Code in browser
├── .env.example         # Config template
├── requirements.txt     # Python dependencies
└── projects/            # Generated projects stored here
```

---

## Supported Languages

Code generation and execution:
- Python ✅
- JavaScript / Node.js ✅
- TypeScript ✅ (via ts-node if installed)
- Bash/Shell ✅
- Go ✅ (if installed)
- Rust ✅ (if installed)

Code generation only (no execution sandbox):
- Java, Kotlin, C/C++, PHP, Ruby, Swift
- HTML, CSS, SCSS
- SQL, YAML, JSON configs
- Terraform, Dockerfile

---

## Free GPU / AI Compute Resources

Beyond API providers, here are free GPU resources for running models locally:

| Resource | What You Get | Link |
|----------|-------------|------|
| Google Colab | Free T4 GPU | colab.research.google.com |
| Kaggle Kernels | 30h/week T4/P100 | kaggle.com/kernels |
| Hugging Face Spaces | Free CPU/GPU inference | huggingface.co/spaces |
| Lightning AI | Free GPU Studio | lightning.ai |
| Vast.ai | Cheap GPU rentals | vast.ai |
| RunPod | Cheap GPU rentals | runpod.io |

For running local models (LM Studio, Ollama):
```bash
# Ollama (run local LLMs free)
curl -fsSL https://ollama.ai/install.sh | sh
ollama run llama3.3

# Add to .env to use with OpenRouter-compatible API:
OPENROUTER_API_KEY=ollama  # uses http://localhost:11434
```
