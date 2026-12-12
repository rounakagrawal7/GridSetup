#!/usr/bin/env sh
# One-command Unix setup for GRID.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd -- "$HERE"

PYTHON=${PYTHON:-python3}
if [ ! -x ".venv/bin/python" ]; then
    echo "Creating .venv..."
    "$PYTHON" -m venv .venv
fi

PY=".venv/bin/python"
PIP=".venv/bin/pip"
echo "Installing Python dependencies..."
"$PY" -m pip install --upgrade pip
"$PIP" install -r requirements.txt

if [ ! -f config.json ]; then
    cp config.example.json config.json
    echo "Created config.json"
fi

echo "Installing the grid command and desktop entry..."
./install_launchers.sh

echo
echo "GRID is ready. Run: grid"
if [ "${1:-}" != "--no-launch" ]; then
    exec ./grid.sh
fi
