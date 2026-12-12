"""Conversation transcript storage for GRID."""

from __future__ import annotations

import re
from typing import Dict, List


class Memory:
    def __init__(self, filename: str):
        self.filename = filename
        self.history: List[Dict[str, str]] = []
        self._load()

    def _load(self) -> None:
        try:
            with open(self.filename, "r", encoding="utf-8") as f:
                content = f.read().strip()
            blocks = re.split(r"\n---\n", content)
            for block in blocks:
                block = block.strip()
                if not block:
                    continue
                match = re.match(
                    r"\[USER\]\s*(.+?)\s*\[ASSISTANT\]\s*(.+)",
                    block,
                    re.DOTALL,
                )
                if match:
                    self.history.append(
                        {"role": "user", "content": match.group(1).strip()}
                    )
                    self.history.append(
                        {
                            "role": "assistant",
                            "content": match.group(2).strip(),
                        }
                    )
        except FileNotFoundError:
            pass

    def save(self) -> None:
        try:
            with open(self.filename, "w", encoding="utf-8") as f:
                entries = []
                for i in range(0, len(self.history), 2):
                    if i + 1 < len(self.history):
                        user, assistant = self.history[i], self.history[i + 1]
                        if (
                            user["role"] == "user"
                            and assistant["role"] == "assistant"
                        ):
                            entries.append(
                                f"[USER] {user['content']}\n"
                                f"[ASSISTANT] {assistant['content']}"
                            )
                f.write("\n---\n".join(entries))
        except PermissionError:
            print(
                f"[x] Permission denied: cannot write to '{self.filename}'"
            )

    def add_turn(self, user_message: str, assistant_message: str) -> None:
        self.history.append({"role": "user", "content": user_message})
        self.history.append(
            {"role": "assistant", "content": assistant_message}
        )

    def get_recent(self, max_pairs: int = 5) -> List[Dict[str, str]]:
        return self.history[-(max_pairs * 2):]
