"""Application configuration and AI provider resolution."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"

# Load environment variables from .env in project root if present.
load_dotenv(BASE_DIR / ".env")

SYSTEM_PROMPT = (
    "You are AliyanGPT, a helpful, accurate, and thoughtful AI assistant. "
    "Provide clear, well-structured answers. Use Markdown formatting (headings, "
    "bullet points, and fenced code blocks with language tags) when helpful."
)


class AIConfigError(RuntimeError):
    """Raised when no valid AI provider configuration is available."""


@dataclass(frozen=True)
class ProviderSettings:
    """Resolved backend AI provider configuration."""

    provider: str
    api_key: str
    base_url: str
    model: str


def get_database_path() -> Path:
    """Return the resolved SQLite database file path."""
    raw = os.getenv("DATABASE_PATH", "aliyangpt.db").strip() or "aliyangpt.db"
    path = Path(raw)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def resolve_provider_settings() -> ProviderSettings:
    """Resolve active AI provider settings from environment variables.

    Raises AIConfigError if the selected (or auto-detected) provider lacks credentials.
    """
    explicit = _env("AI_PROVIDER").lower()

    providers = {
        "gemini": lambda: ProviderSettings(
            provider="gemini",
            api_key=_env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY"),
            base_url="https://generativelanguage.googleapis.com/v1beta/openai",
            model=_env("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        ),
        "openai": lambda: ProviderSettings(
            provider="openai",
            api_key=_env("OPENAI_API_KEY"),
            base_url=_env("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            model=_env("OPENAI_MODEL", "gpt-4o-mini"),
        ),
        "groq": lambda: ProviderSettings(
            provider="groq",
            api_key=_env("GROQ_API_KEY"),
            base_url="https://api.groq.com/openai/v1",
            model=_env("GROQ_MODEL", "llama-3.3-70b-versatile"),
        ),
        "openrouter": lambda: ProviderSettings(
            provider="openrouter",
            api_key=_env("OPENROUTER_API_KEY"),
            base_url="https://openrouter.ai/api/v1",
            model=_env("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        ),
        "ollama": lambda: ProviderSettings(
            provider="ollama",
            api_key=_env("OLLAMA_API_KEY", "ollama"),
            base_url=_env("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/") + "/v1",
            model=_env("OLLAMA_MODEL", "llama3.2"),
        ),
        "custom": lambda: ProviderSettings(
            provider="custom",
            api_key=_env("AI_API_KEY"),
            base_url=_env("AI_BASE_URL").rstrip("/"),
            model=_env("AI_MODEL", "gpt-4o-mini"),
        ),
    }

    if explicit:
        if explicit not in providers:
            supported = ", ".join(providers.keys())
            raise AIConfigError(
                f"Unsupported AI_PROVIDER '{explicit}'. Choose one of: {supported}."
            )
        settings = providers[explicit]()
        if explicit != "ollama" and not settings.api_key:
            raise AIConfigError(
                f"AI_PROVIDER is set to '{explicit}', but its API key is missing in .env."
            )
        if explicit == "custom" and not settings.base_url:
            raise AIConfigError(
                "AI_PROVIDER is set to 'custom', but AI_BASE_URL is missing in .env."
            )
        return settings

    # Auto-detect in priority order when AI_PROVIDER is not explicitly set.
    for candidate in ("gemini", "openai", "groq", "openrouter", "custom"):
        settings = providers[candidate]()
        if settings.api_key and (candidate != "custom" or settings.base_url):
            return settings

    raise AIConfigError(
        "No AI API key is configured on the server. Copy .env.example to .env "
        "and set GEMINI_API_KEY, OPENAI_API_KEY, GROQ_API_KEY, or OPENROUTER_API_KEY "
        "(or set AI_PROVIDER=ollama for a local Ollama model)."
    )
