#!/usr/bin/env sh
set -eu

BIN="${XDG_BIN_HOME:-$HOME/.local/bin}"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"

for path in "$BIN/grid" "$BIN/grid-tui" "$APPS/grid-tui.desktop"; do
    if [ -e "$path" ] || [ -L "$path" ]; then
        rm -f "$path"
        printf 'Removed: %s\n' "$path"
    fi
done
