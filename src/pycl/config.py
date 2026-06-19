from __future__ import annotations

import os
from pathlib import Path

from .defaults import DEFAULT_CHAT_HEIGHT, DEFAULT_LLM_MODEL, DEFAULT_SENTIMENT_WIDTH, SENTIMENT_WIDTH_MAX, SENTIMENT_WIDTH_MIN

_loaded = False


def load_env(env_file: Path | None = None) -> None:
    """Load .env once. Searches CWD, then ~/.config/pycl/.env."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        from dotenv import load_dotenv
    except ImportError:
        return

    if env_file:
        load_dotenv(env_file, override=False)
        return

    # CWD first, then user-level config
    cwd_env = Path.cwd() / ".env"
    if cwd_env.exists():
        load_dotenv(cwd_env, override=False)
        return

    global_env = Path.home() / ".config" / "pycl" / ".env"
    if global_env.exists():
        load_dotenv(global_env, override=False)


def get_api_key() -> str:
    load_env()
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if not key:
        raise EnvironmentError(
            "OPENROUTER_API_KEY is not set.\n"
            "Add it to .env in your working directory or to ~/.config/pycl/.env:\n"
            "  OPENROUTER_API_KEY=sk-or-..."
        )
    return key


def get_model(fallback: str = DEFAULT_LLM_MODEL) -> str:
    load_env()
    return os.environ.get("PYCL_MODEL", fallback)


def get_prompt_file() -> Path | None:
    """Return the path from PYCL_PROMPT_FILE, or None if not set."""
    load_env()
    raw = os.environ.get("PYCL_PROMPT_FILE", "")
    return Path(raw) if raw else None


def get_rules_file() -> Path | None:
    """Return the path from PYCL_RULES_FILE, or None if not set."""
    load_env()
    raw = os.environ.get("PYCL_RULES_FILE", "")
    return Path(raw) if raw else None


def get_sentiment_width(fallback: int = DEFAULT_SENTIMENT_WIDTH) -> int:
    load_env()
    raw = os.environ.get("PYCL_SENTIMENT_WIDTH", "")
    if raw:
        try:
            v = int(raw)
            return max(SENTIMENT_WIDTH_MIN, min(v, SENTIMENT_WIDTH_MAX))
        except ValueError:
            pass
    return fallback


def get_chat_height(fallback: int = DEFAULT_CHAT_HEIGHT) -> int:
    load_env()
    raw = os.environ.get("PYCL_CHAT_HEIGHT", "")
    if raw:
        try:
            v = int(raw)
            return max(6, min(v, 50))
        except ValueError:
            pass
    return fallback
