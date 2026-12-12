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
if [ -z "${GRID_WORKDIR:-}" ]; then
    GRID_WORKDIR=$(pwd)
    export GRID_WORKDIR
fi
cd -- "$DIR"

if [ -x "$DIR/.venv/bin/python" ]; then
    PYTHON="$DIR/.venv/bin/python"
else
    PYTHON=python3
fi

exec "$PYTHON" "$DIR/grid_tui.py" "$@"
