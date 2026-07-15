"""Discord bot configuration loaded from environment variables."""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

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


def get_database_url() -> URL:
    """Build a psycopg connection URL for the configured PostgreSQL database.

    ``DATABASE_URL`` can override the individual ``DB_*`` variables. Password,
    user, and database components are URL-escaped so special characters remain
    valid.

    Returns:
        A parsed SQLAlchemy PostgreSQL URL using the psycopg 3 driver.

    Raises:
        RuntimeError: If one or more required ``DB_*`` variables are missing.
        ValueError: If the port or override URL is invalid.
    """
    database_url = env("DATABASE_URL")
    if database_url:
        try:
            url = make_url(database_url)
        except ArgumentError as error:
            raise ValueError("DATABASE_URL is not a valid SQLAlchemy URL") from error
        if url.drivername == "postgresql":
            url = url.set(drivername="postgresql+psycopg")
        if url.drivername != "postgresql+psycopg":
            raise ValueError("DATABASE_URL must use PostgreSQL with the psycopg driver")
        return url

    values = {
        "DB_NAME": env("DB_NAME"),
        "DB_HOST": env("DB_HOST"),
        "DB_PORT": env("DB_PORT"),
        "DB_USER": env("DB_USER"),
        "DB_PASSWORD": env("DB_PASSWORD"),
    }
    missing = [key for key, value in values.items() if value is None]
    if missing:
        raise RuntimeError("Missing required database variables: " + ", ".join(missing))

    port = int(values["DB_PORT"])
    if not 1 <= port <= 65535:
        raise ValueError("DB_PORT must be between 1 and 65535")

    sslmode = env("DB_SSLMODE", "require")
    if sslmode not in {
        "disable",
        "allow",
        "prefer",
        "require",
        "verify-ca",
        "verify-full",
    }:
        raise ValueError("DB_SSLMODE is not recognized by PostgreSQL")

    return URL.create(
        drivername="postgresql+psycopg",
        username=values["DB_USER"],
        password=values["DB_PASSWORD"],
        host=values["DB_HOST"],
        port=port,
        database=values["DB_NAME"],
        query={"sslmode": sslmode},
    )


DEBUG = parse_bool(env("DS_DEBUG"))
DB_ECHO = parse_bool(env("DB_ECHO"))

DISCORD_TOKEN = env("DISCORD_TOKEN")
_owner_id = env("DISCORD_OWNER_ID")
DISCORD_OWNER_ID = int(_owner_id) if _owner_id else None
YANDEX_CLOUD_CATALOG = env("YANDEX_CLOUD_CATALOG")
YANDEX_API_KEY = env("YANDEX_API_KEY")
YANDEX_GPT_MODEL = env("YANDEX_GPT_MODEL")
DISCORD_GUILD_ID = int(env("DISCORD_GUILD_ID", "720193412485349437"))
EMISSION_CHANNEL_ID = int(env("EMISSION_CHANNEL_ID", "1202743067816362034"))

LOGGING_LEVEL = logging.DEBUG if DEBUG else logging.INFO

PERMISSIONS = {"SYNC": 0, "GIVE_PERMISSION": 1, "REMOVE_PERMISSIONS": 2, "DRUGS": 3}
PERMISSION_LEVELS = {
    0: ("Menzurka", list(PERMISSIONS.values())),
    1: ("Admin", list(PERMISSIONS.values())),
    2: ("Moderator", [0, 3]),
    3: ("Helper", [3]),
}
CHANNEL_TYPES = {"NEW_CHANNEL": 0}
