#!/usr/bin/env python3
"""Fail when a tracked file looks like it contains a live credential."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

SKIP_EXTENSIONS = {
    ".exe", ".dll", ".so", ".dylib", ".bin", ".png", ".jpg", ".jpeg",
    ".gif", ".webp", ".ico", ".zip", ".gz", ".7z", ".duckdb", ".wal",
}
MAX_BYTES = 2_000_000

# Deliberate test fixtures. Keep this list short and specific.
ALLOWLIST = {
    "AKIAABCDEFGHIJKLMNOP",
    "sk-abcdefghijklmnopqrstuvwxyz",
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXRlc3Q",
    "Bearer abcdefghijklmnopqrstuvwxyz",
    "admin@example.com",
    "change-me-password",
    # Public X web-client guest bearer constant vendored in bird-search
    # (third_party/last30days/scripts/lib/vendor/bird-search, MIT).
    # It is a shared client constant, not a user credential.
    "Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs",
}

PATTERNS = {
    "OpenAI/Anthropic/Stripe key": re.compile(
        r"\b(?:sk-ant-|sk-or-v1-|sk-)[A-Za-z0-9_-]{20,}"
    ),
    "GitHub token": re.compile(
        r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"
        r"|\bgithub_pat_[A-Za-z0-9_]{20,}"
    ),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"),
    "Slack token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    "Private key": re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"
    ),
    "JWT": re.compile(
        r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
    ),
    "Literal Bearer token": re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"),
    "Password or secret assignment": re.compile(
        r"(?i)\b(?:password|passwd|secret|api[_-]?key|access[_-]?token|"
        r"client[_-]?secret)\b\s*[:=]\s*[\"']([^\"'\s]{12,})[\"']"
    ),
}


def redact(value: str) -> str:
    value = value.strip()
    if len(value) <= 12:
        return "…"
    return value[:6] + "…" + value[-4:]


def tracked_files() -> list[Path]:
    raw = subprocess.check_output(["git", "ls-files", "-z"])
    return [Path(item.decode("utf-8", "replace")) for item in raw.split(b"\0") if item]


def scan() -> list[tuple[str, int, str, str]]:
    findings: list[tuple[str, int, str, str]] = []
    for path in tracked_files():
        if path.suffix.lower() in SKIP_EXTENSIONS:
            continue
        try:
            if path.stat().st_size > MAX_BYTES:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for name, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                value = match.group(1) if match.lastindex else match.group(0)
                if value in ALLOWLIST:
                    continue
                if any(marker in value for marker in ("example", "<", "${", "your_")):
                    continue
                line = text.count("\n", 0, match.start()) + 1
                findings.append(
                    (str(path).replace("\\", "/"), line, name, redact(value))
                )
    return findings


def main() -> int:
    findings = scan()
    if not findings:
        print("Secret scan: no credential-like values in tracked files.")
        return 0
    print("Secret scan failed:")
    for path, line, name, value in findings:
        print(f"  {path}:{line}  {name}  {value}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
