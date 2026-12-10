"""Telegram bot configuration loaded from environment variables."""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT_DOTENV = Path(__file__).resolve().parents[1] / ".env"
if ROOT_DOTENV.exists():
    load_dotenv(ROOT_DOTENV)


def env(key: str, default: str | None = None) -> str | None:
    """Read a non-empty environment variable.

    Args:
        key: Environment variable name.
        default: Value returned when the variable is absent or empty.

    Returns:
        The configured value or ``default``.
    """
    return os.getenv(key) or default


def parse_bool(value: str | None, default: bool = False) -> bool:
    """Convert a conventional environment value to a boolean.

    Args:
        value: Text such as ``true``, ``false``, ``1``, or ``0``.
        default: Value used when ``value`` is missing.

    Returns:
        Parsed boolean value.

    Raises:
        ValueError: If the supplied text is not a recognized boolean.
    """
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Invalid boolean value: {value!r}")


DEBUG = parse_bool(env("TG_DEBUG"))

API_HASH = env("API_HASH")
API_ID = env("API_ID")
API_TOKEN = env("API_TOKEN")
TAGS_FILE = env("TAGS_FILE", "data/tags.json")
PERMA_MESSAGES_FILE = env("PERMA_MESSAGES_FILE", "data/perma_messages.json")

LOGGING_LEVEL = logging.DEBUG if DEBUG else logging.INFO
