#!/bin/bash
# ═══════════════════════════════════════════════════════════════════
# Install code-server (VS Code in browser) - 100% free, open source
# Provides a full VS Code IDE accessible from any browser.
# ═══════════════════════════════════════════════════════════════════

set -e

CYAN='\033[0;36m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'

echo -e "${CYAN}Installing code-server (VS Code in browser)...${NC}"

# Install code-server via official install script
if ! command -v code-server &> /dev/null; then
    curl -fsSL https://code-server.dev/install.sh | sh
    echo -e "${GREEN}✓ code-server installed${NC}"
else
    echo -e "${GREEN}✓ code-server already installed: $(code-server --version)${NC}"
fi

# Create config
mkdir -p ~/.config/code-server
cat > ~/.config/code-server/config.yaml << 'EOF'
bind-addr: 0.0.0.0:8443
auth: password
password: agentic-ai-2024
cert: false
EOF

# Install useful VS Code extensions
echo -e "${CYAN}Installing VS Code extensions...${NC}"
code-server --install-extension ms-python.python 2>/dev/null || true
code-server --install-extension ms-python.black-formatter 2>/dev/null || true
code-server --install-extension esbenp.prettier-vscode 2>/dev/null || true
code-server --install-extension ms-vscode.vscode-typescript-next 2>/dev/null || true
code-server --install-extension golang.go 2>/dev/null || true
code-server --install-extension rust-lang.rust-analyzer 2>/dev/null || true
code-server --install-extension github.copilot 2>/dev/null || true
code-server --install-extension GitHub.github-vscode-theme 2>/dev/null || true
code-server --install-extension PKief.material-icon-theme 2>/dev/null || true

echo ""
echo -e "${GREEN}code-server is ready!${NC}"
echo ""
echo -e "Start: ${CYAN}code-server --bind-addr 0.0.0.0:8443 ./projects${NC}"
echo -e "URL:   ${CYAN}http://localhost:8443${NC}"
echo -e "Pass:  ${CYAN}agentic-ai-2024${NC}"
echo ""
echo -e "${YELLOW}Change password in ~/.config/code-server/config.yaml${NC}"
