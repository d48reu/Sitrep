#!/bin/bash
# SITREP — Install Script

echo ""
echo " ███████╗██╗████████╗██████╗ ███████╗██████╗ "
echo " ██╔════╝██║╚══██╔══╝██╔══██╗██╔════╝██╔══██╗"
echo " ███████╗██║   ██║   ██████╔╝█████╗  ██████╔╝"
echo " ╚════██║██║   ██║   ██╔══██╗██╔══╝  ██╔═══╝ "
echo " ███████║██║   ██║   ██║  ██║███████╗██║     "
echo " ╚══════╝╚═╝   ╚═╝   ╚═╝  ╚═╝╚══════╝╚═╝     "
echo ""
echo "  INSTALLING SITREP v2.0..."
echo ""

echo "→ Installing dependencies..."
pip3 install rich click requests --break-system-packages --quiet

mkdir -p ~/.sitrep

INSTALL_DIR="$HOME/.local/bin"
mkdir -p "$INSTALL_DIR"
cp sitrep.py "$INSTALL_DIR/sitrep.py"
chmod +x "$INSTALL_DIR/sitrep.py"

cat > "$INSTALL_DIR/sitrep" << 'EOF'
#!/bin/bash
python3 "$HOME/.local/bin/sitrep.py" "$@"
EOF
chmod +x "$INSTALL_DIR/sitrep"

if [[ ":$PATH:" != *":$HOME/.local/bin:"* ]]; then
    echo "→ Adding ~/.local/bin to PATH..."
    if [ -f "$HOME/.zshrc" ]; then
        echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.zshrc"
    elif [ -f "$HOME/.bashrc" ]; then
        echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
    fi
fi

echo ""
echo "═══════════════════════════════════════════════════"
echo "  ✔ SITREP v2.0 INSTALLED"
echo ""
echo "  Auto-reads GSD .planning docs. Zero manual input."
echo ""
echo "  Usage:"
echo "    sitrep              Dashboard (all data live)"
echo "    sitrep show X       Detailed project view"
echo "    sitrep scan ~       Discover repos + .planning"
echo "    sitrep set X -p high   Set priority/tags"
echo "    sitrep --help       All commands"
echo "═══════════════════════════════════════════════════"
echo ""
