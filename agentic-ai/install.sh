#!/bin/bash
# ═══════════════════════════════════════════════════════════════════
# Agentic AI Code Generator - One-shot installer
# Run: bash install.sh
# ═══════════════════════════════════════════════════════════════════

set -e

RED='\033[0;31m'; GREEN='\033[0;32m'; CYAN='\033[0;36m'
YELLOW='\033[1;33m'; BOLD='\033[1m'; NC='\033[0m'

log() { echo -e "${CYAN}[install]${NC} $1"; }
ok()  { echo -e "${GREEN}✓${NC} $1"; }
warn(){ echo -e "${YELLOW}⚠${NC} $1"; }
err() { echo -e "${RED}✗${NC} $1"; }

echo -e "${BOLD}${CYAN}"
echo "╔══════════════════════════════════════╗"
echo "║   Agentic AI Code Generator Setup   ║"
echo "╚══════════════════════════════════════╝"
echo -e "${NC}"

# ── Python ──────────────────────────────────────────────────────────
log "Checking Python..."
PYTHON=$(command -v python3 || command -v python || echo "")
if [ -z "$PYTHON" ]; then
    err "Python 3 not found. Install from https://python.org"
    exit 1
fi
PYVER=$($PYTHON --version 2>&1 | grep -oP '\d+\.\d+')
ok "Python $PYVER"

# ── Virtual environment ─────────────────────────────────────────────
log "Creating virtual environment..."
if [ ! -d ".venv" ]; then
    $PYTHON -m venv .venv
    ok "Virtual environment created at .venv/"
else
    ok "Virtual environment already exists"
fi

source .venv/bin/activate

# ── Pip upgrade ─────────────────────────────────────────────────────
log "Upgrading pip..."
pip install --upgrade pip --quiet
ok "pip upgraded"

# ── Install dependencies ────────────────────────────────────────────
log "Installing Python dependencies (this may take a few minutes)..."
pip install -r requirements.txt --quiet
ok "Dependencies installed"

# ── Node.js check ───────────────────────────────────────────────────
if command -v node &> /dev/null; then
    ok "Node.js $(node --version) available (TypeScript/JS execution enabled)"
else
    warn "Node.js not found. JavaScript/TypeScript execution disabled."
    warn "Install from https://nodejs.org if you need JS/TS support"
fi

# ── .env setup ──────────────────────────────────────────────────────
if [ ! -f ".env" ]; then
    log "Creating .env from template..."
    cp .env.example .env
    warn "Please edit .env and add your API keys before starting!"
    warn "Run: python main.py setup  (interactive wizard)"
else
    ok ".env already exists"
fi

# ── Projects dir ────────────────────────────────────────────────────
mkdir -p projects
ok "Projects directory ready"

# ── Done ─────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}${BOLD}Installation complete!${NC}"
echo ""
echo -e "${BOLD}Quick start:${NC}"
echo -e "  ${CYAN}source .venv/bin/activate${NC}"
echo -e "  ${CYAN}python main.py setup${NC}      # configure API keys"
echo -e "  ${CYAN}python main.py bot${NC}        # start Telegram bot"
echo -e "  ${CYAN}python main.py ide${NC}        # start web IDE at http://localhost:8080"
echo -e "  ${CYAN}python main.py all${NC}        # start everything"
echo ""
echo -e "${BOLD}Free API keys to get:${NC}"
echo -e "  • ${CYAN}Groq${NC} (fastest): https://console.groq.com"
echo -e "  • ${CYAN}Gemini${NC} (1M ctx): https://aistudio.google.com"
echo -e "  • ${CYAN}OpenRouter${NC} (free models): https://openrouter.ai"
echo -e "  • ${CYAN}Mistral${NC} (Codestral): https://console.mistral.ai"
echo ""
