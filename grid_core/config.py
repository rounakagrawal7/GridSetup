"""Configuration file helpers shared by the CLI and the tool runtime."""

from __future__ import annotations

import json

CONFIG_FILE = "config.json"
MEMORY_FILE = "memory.md"
PERSONA_FILE = "grid_persona.md"


def load_config() -> dict:
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
