#!/usr/bin/env sh
set -eu

SCRIPT=$0
if command -v readlink >/dev/null 2>&1; then
    RESOLVED=$(readlink -f "$SCRIPT" 2>/dev/null || true)
    if [ -n "$RESOLVED" ]; then
        SCRIPT=$RESOLVED
    fi
fi
DIR=$(CDPATH= cd -- "$(dirname -- "$SCRIPT")" && pwd)

BIN="${XDG_BIN_HOME:-$HOME/.local/bin}"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$BIN" "$APPS"

chmod +x "$DIR/grid.sh"
ln -sf "$DIR/grid.sh" "$BIN/grid"
ln -sf "$DIR/grid.sh" "$BIN/grid-tui"
printf 'Installed: %s\n' "$BIN/grid" "$BIN/grid-tui"

DESKTOP="$APPS/grid-tui.desktop"
cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=GRID TUI
Comment=GRID terminal workspace
Exec="$DIR/grid.sh"
Path=$DIR
Terminal=true
Categories=Development;Utility;
EOF
chmod +x "$DESKTOP"
printf 'Installed: %s\n' "$DESKTOP"

case ":$PATH:" in
    *":$BIN:"*) ;;
    *) printf 'Add %s to PATH to run grid from anywhere.\n' "$BIN" ;;
esac
printf 'Run: grid\n'
