#!/bin/bash
# ═══════════════════════════════════════════════════════════════════
# Start everything: Telegram bot + Web IDE + optional code-server
# ═══════════════════════════════════════════════════════════════════

CYAN='\033[0;36m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'

# Activate virtualenv if present
[ -f ".venv/bin/activate" ] && source .venv/bin/activate

echo -e "${CYAN}Starting Agentic AI Code Generator...${NC}"
echo ""

# Check for .env
if [ ! -f ".env" ]; then
    echo -e "${YELLOW}⚠ No .env file found. Run 'python main.py setup' first.${NC}"
    exit 1
fi

# Optional: start code-server in background
if command -v code-server &> /dev/null; then
    PROJECTS_DIR=$(grep PROJECTS_DIR .env | cut -d= -f2 | tr -d ' ')
    PROJECTS_DIR=${PROJECTS_DIR:-./projects}
    mkdir -p "$PROJECTS_DIR"
    code-server --bind-addr 0.0.0.0:8443 "$PROJECTS_DIR" &
    CODE_SERVER_PID=$!
    echo -e "${GREEN}✓ code-server started at http://localhost:8443${NC}"
fi

# Start bot + IDE
echo -e "${GREEN}✓ Starting bot + IDE...${NC}"
python main.py all

# Cleanup
[ -n "$CODE_SERVER_PID" ] && kill $CODE_SERVER_PID 2>/dev/null || true
