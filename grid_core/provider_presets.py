"""Canonical provider presets shared by the CLI, host API and tests.

OpenAI-compatible providers are listed explicitly so UI catalogs, key status,
CLI setup and backend construction cannot drift apart.
"""

from __future__ import annotations

from typing import Any, Dict, Tuple

MAGNITUDE_PORT = 10100
MAGNITUDE_DEFAULT_URL = "http://127.0.0.1:10100/inference/v1"

PROVIDERS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "ollama",
        "name": "Ollama",
        "description": "Local models on this machine",
        "default_url": "http://localhost:11434",
        "needs_key": False,
        "package": "ollama",
    },
    {
        "id": "lm_studio",
        "name": "LM Studio",
        "description": "Local OpenAI-compatible server",
        "default_url": "http://localhost:1234/v1",
        "needs_key": False,
        "package": "openai",
    },
    {
        "id": "magnitude",
        "name": "Magnitude",
        "description": "Optional local server (run `magnitude serve`)",
        "default_url": MAGNITUDE_DEFAULT_URL,
        "needs_key": False,
        "key_optional": True,
        "package": "openai",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "description": "Cloud models via openrouter.ai",
        "default_url": "https://openrouter.ai/api/v1",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "description": "OpenAI or OpenAI-compatible API",
        "default_url": "https://api.openai.com/v1",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "gemini",
        "name": "Gemini",
        "description": "Google Gemini via OpenAI-compatible API",
        "default_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "groq",
        "name": "Groq",
        "description": "Fast cloud inference via Groq",
        "default_url": "https://api.groq.com/openai/v1",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "description": "DeepSeek cloud models",
        "default_url": "https://api.deepseek.com/v1",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "xai",
        "name": "xAI",
        "description": "Grok models via xAI",
        "default_url": "https://api.x.ai/v1",
        "needs_key": True,
        "package": "openai",
    },
    {
        "id": "mistral",
        "name": "Mistral",
        "description": "Mistral cloud models",
        "default_url": "https://api.mistral.ai/v1",
        "needs_key": True,
        "package": "openai",
    },
)

PROVIDER_KEY_FIELDS: Dict[str, str] = {
    "openrouter": "openrouter_api_key",
    "openai": "openai_api_key",
    "magnitude": "magnitude_api_key",
    "gemini": "gemini_api_key",
    "groq": "groq_api_key",
    "deepseek": "deepseek_api_key",
    "xai": "xai_api_key",
    "mistral": "mistral_api_key",
}

PROVIDER_REQUIRED_KEYS = {
    "openrouter", "openai", "gemini", "groq", "deepseek", "xai", "mistral",
}

API_KEY_FIELDS: Dict[str, str] = {
    "openrouter_api_key": "OpenRouter cloud models",
    "openai_api_key": "OpenAI cloud models",
    "gemini_api_key": "Google Gemini cloud models",
    "groq_api_key": "Groq cloud models",
    "deepseek_api_key": "DeepSeek cloud models",
    "xai_api_key": "xAI Grok cloud models",
    "mistral_api_key": "Mistral cloud models",
    "magnitude_api_key": "Magnitude remote server (optional; only for network-enabled servers)",
    "youtube_api_key": "YouTube comments and metadata",
    "shodan_api_key": "Shodan device search",
    "virustotal_api_key": "VirusTotal reputation",
    "github_api_key": "GitHub OSINT",
    "twitter_api_key": "Twitter/X API",
    "telegram_bot_token": "Telegram notifications",
    "hunter_api_key": "Hunter.io email discovery",
    "ipinfo_api_key": "IPinfo geolocation",
    "abuseipdb_api_key": "AbuseIPDB reputation",
}

OPENAI_COMPATIBLE_BACKENDS = (
    "lm_studio", "magnitude", "openrouter", "openai",
    "gemini", "groq", "deepseek", "xai", "mistral",
)
OPENAI_PROVIDER_KEY_FIELDS: Dict[str, str] = {
    "openrouter": "openrouter_api_key",
    "openai": "openai_api_key",
    "gemini": "gemini_api_key",
    "groq": "groq_api_key",
    "deepseek": "deepseek_api_key",
    "xai": "xai_api_key",
    "mistral": "mistral_api_key",
}
OPENAI_PROVIDER_DEFAULT_URLS: Dict[str, str] = {
    "lm_studio": "http://localhost:1234/v1",
    "magnitude": MAGNITUDE_DEFAULT_URL,
    "openrouter": "https://openrouter.ai/api/v1",
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "xai": "https://api.x.ai/v1",
    "mistral": "https://api.mistral.ai/v1",
}
OPENAI_PROVIDER_LABELS: Dict[str, str] = {
    "openrouter": "OpenRouter",
    "openai": "OpenAI",
    "gemini": "Gemini",
    "groq": "Groq",
    "deepseek": "DeepSeek",
    "xai": "xAI",
    "mistral": "Mistral",
}
OPENAI_PROVIDER_KEY_URLS: Dict[str, str] = {
    "openrouter": "https://openrouter.ai/keys",
    "openai": "https://platform.openai.com/api-keys",
    "gemini": "https://aistudio.google.com/app/apikey",
    "groq": "https://console.groq.com/keys",
    "deepseek": "https://platform.deepseek.com/api_keys",
    "xai": "https://console.x.ai/",
    "mistral": "https://console.mistral.ai/api-keys",
}
