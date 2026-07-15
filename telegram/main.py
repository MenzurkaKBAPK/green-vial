"""Telegram bot entry point and tag-command handlers."""

import json
import logging
import logging.handlers
import os
from pathlib import Path
from typing import Any

from config import API_HASH, API_ID, API_TOKEN, LOGGING_LEVEL, TAGS_FILE
from telethon import TelegramClient, events

TagStore = dict[int, dict[str, list[str]]]
tags: TagStore = {}


def configure_logging() -> None:
    """Configure console and rotating UTF-8 file logs for the application."""
    log_dir = Path("logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=LOGGING_LEVEL)
    root_logger = logging.getLogger()
    root_logger.setLevel(LOGGING_LEVEL)
    logging.getLogger("telethon").setLevel(LOGGING_LEVEL)
    log_file = (log_dir / "telegram.log").resolve()
    if any(
        isinstance(handler, logging.handlers.RotatingFileHandler)
        and Path(handler.baseFilename).resolve() == log_file
        for handler in root_logger.handlers
    ):
        return
    handler = logging.handlers.RotatingFileHandler(
        filename=log_file,
        encoding="utf-8",
        maxBytes=32 * 1024 * 1024,
        backupCount=5,
    )
    handler.setFormatter(
        logging.Formatter(
            "[{asctime}] [{levelname:<8}] {name}: {message}",
            "%Y-%m-%d %H:%M:%S",
            style="{",
        )
    )
    root_logger.addHandler(handler)


configure_logging()
logger = logging.getLogger(__name__)


def create_bot() -> TelegramClient:
    """Create a configured Telegram client without connecting during import.

    Returns:
        Telegram client with every command handler registered.

    Raises:
        RuntimeError: If one or more Telegram credentials are missing.
        ValueError: If ``API_ID`` is not an integer.
    """
    if not all([API_HASH, API_ID, API_TOKEN]):
        raise RuntimeError("API_HASH, API_ID and API_TOKEN are required")
    client = TelegramClient("data/Vial", int(API_ID), API_HASH)
    client.add_event_handler(all_command, events.NewMessage(pattern=r"^/all(?:@\w+)?$"))
    client.add_event_handler(
        tag_handler, events.NewMessage(pattern=r"^/tag(?:@\w+)?(?:\s|$)")
    )
    client.add_event_handler(
        ping_handler, events.NewMessage(pattern=r"^/ping(?:@\w+)?(?:\s|$)")
    )
    client.add_event_handler(
        list_tags_handler, events.NewMessage(pattern=r"^/tags(?:@\w+)?$")
    )
    client.add_event_handler(
        untag_handler, events.NewMessage(pattern=r"^/untag(?:@\w+)?(?:\s|$)")
    )
    return client


async def all_command(event: Any) -> None:
    """Mention every non-bot participant that has a public username.

    Args:
        event: Telethon new-message event.
    """
    usernames = []
    async for user in event.client.iter_participants(event.chat):
        if not user.bot and user.username:
            usernames.append(f"@{user.username}")
    message = "\n".join(usernames) or "В чате нет пользователей с username."
    if event.is_reply:
        await event.respond(message, reply_to=event.reply_to_msg_id)
    else:
        await event.respond(message)
    logger.info("/all received from %s", event.sender_id)


def _parse_tag_arguments(raw_text: str) -> tuple[str, str] | None:
    """Extract and normalize a username and tag from command text.

    Args:
        raw_text: Full Telegram message text.

    Returns:
        A ``(username, tag)`` pair without ``@``, or ``None`` if invalid.
    """
    arguments = raw_text.split()
    if len(arguments) != 3 or not arguments[1].startswith("@"):
        return None
    username = arguments[1][1:].strip()
    tag = arguments[2].strip().lower()
    if not username or not tag:
        return None
    return username, tag


async def tag_handler(event: Any) -> None:
    """Add a Telegram username to a chat-local tag.

    Args:
        event: Telethon new-message event.
    """
    parsed = _parse_tag_arguments(event.raw_text)
    if parsed is None:
        await event.reply("Использование: /tag @user <tag>")
        return
    username, tag = parsed
    chat_created = event.chat_id not in tags
    chat_tags = tags.setdefault(event.chat_id, {})
    tag_created = tag not in chat_tags
    tagged_users = chat_tags.setdefault(tag, [])
    if username in tagged_users:
        await event.reply(f"Пользователь @{username} уже есть в теге '{tag}'")
        return
    tagged_users.append(username)
    saved, save_error = save_tags()
    if not saved:
        tagged_users.pop()
        if tag_created:
            chat_tags.pop(tag, None)
        if chat_created:
            tags.pop(event.chat_id, None)
        logger.error("Unable to persist /tag change: %s", save_error)
        await event.reply("Не удалось сохранить тег. Попробуйте ещё раз.")
        return
    await event.reply(f"Пользователь @{username} добавлен в тег '{tag}'")
    logger.info("/tag @%s %s received from %s", username, tag, event.sender_id)


async def ping_handler(event: Any) -> None:
    """Reply with pong or mention all users assigned to a requested tag.

    Args:
        event: Telethon new-message event.
    """
    arguments = event.raw_text.split()
    if len(arguments) == 1:
        await event.reply("pong!")
        logger.info("/ping received from %s", event.sender_id)
        return
    if len(arguments) != 2:
        await event.reply("Использование: /ping [tag]")
        return
    tag = arguments[1].lower()
    tagged_users = tags.get(event.chat_id, {}).get(tag, [])
    if not tagged_users:
        await event.reply(f"Тег '{tag}' не найден или пуст в этом чате")
        return
    message = f"Пинг по тегу '{tag}':\n" + "\n".join(
        f"@{username}" for username in tagged_users
    )
    if event.is_reply:
        await event.respond(message, reply_to=event.reply_to_msg_id)
    else:
        await event.respond(message)
    logger.info("/ping %s received from %s", tag, event.sender_id)


async def list_tags_handler(event: Any) -> None:
    """List every tag and linked username configured for the current chat.

    Args:
        event: Telethon new-message event.
    """
    chat_tags = tags.get(event.chat_id, {})
    if not chat_tags:
        await event.reply("В этом чате ещё нет тегов")
        return
    sections = []
    for tag, tagged_users in sorted(chat_tags.items()):
        links = "\n".join(
            f"[{username}](https://t.me/{username})" for username in tagged_users
        )
        sections.append(f"• {tag}: {len(tagged_users)} пользователей\n{links}")
    await event.reply("Теги в этом чате:\n" + "\n\n".join(sections), parse_mode="md")
    logger.info("/tags received from %s", event.sender_id)


async def untag_handler(event: Any) -> None:
    """Remove a Telegram username from a chat-local tag.

    Args:
        event: Telethon new-message event.
    """
    parsed = _parse_tag_arguments(event.raw_text)
    if parsed is None:
        await event.reply("Использование: /untag @user <tag>")
        return
    username, tag = parsed
    chat_tags = tags.get(event.chat_id, {})
    tagged_users = chat_tags.get(tag, [])
    if username not in tagged_users:
        await event.reply(f"Пользователь @{username} не найден в теге '{tag}'")
        return
    username_index = tagged_users.index(username)
    tagged_users.pop(username_index)
    tag_removed = False
    chat_removed = False
    if not tagged_users:
        chat_tags.pop(tag, None)
        tag_removed = True
    if not chat_tags:
        tags.pop(event.chat_id, None)
        chat_removed = True
    saved, save_error = save_tags()
    if not saved:
        if chat_removed:
            tags[event.chat_id] = chat_tags
        if tag_removed:
            chat_tags[tag] = tagged_users
        tagged_users.insert(username_index, username)
        logger.error("Unable to persist /untag change: %s", save_error)
        await event.reply("Не удалось сохранить изменения. Попробуйте ещё раз.")
        return
    await event.reply(f"Пользователь @{username} удалён из тега '{tag}'")
    logger.info("/untag @%s %s received from %s", username, tag, event.sender_id)


def save_tags(
    filename: str | os.PathLike[str] = TAGS_FILE,
) -> tuple[bool, Exception | None]:
    """Atomically save the in-memory tag store as UTF-8 JSON.

    Args:
        filename: Destination JSON path.

    Returns:
        ``(True, None)`` on success or ``(False, exception)`` on failure.
    """
    temporary: Path | None = None
    try:
        destination = Path(filename)
        temporary = destination.with_suffix(destination.suffix + ".tmp")
        destination.parent.mkdir(parents=True, exist_ok=True)
        serialized = {str(chat_id): chat_tags for chat_id, chat_tags in tags.items()}
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(serialized, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, destination)
        return True, None
    except (OSError, TypeError, ValueError) as error:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        return False, error


def load_tags(
    filename: str | os.PathLike[str] = TAGS_FILE,
) -> tuple[bool, Exception | None]:
    """Load a UTF-8 JSON tag store, treating a missing file as empty state.

    Args:
        filename: Source JSON path.

    Returns:
        ``(True, None)`` on success or ``(False, exception)`` for invalid data.
    """
    global tags
    source = Path(filename)
    if not source.exists():
        tags = {}
        return True, None
    try:
        with source.open("r", encoding="utf-8") as stream:
            raw_data = json.load(stream)
        if not isinstance(raw_data, dict):
            raise ValueError("Tag file root must be an object")
        loaded: TagStore = {}
        for raw_chat_id, chat_tags in raw_data.items():
            if not isinstance(chat_tags, dict):
                raise ValueError("Each chat entry must be an object")
            loaded[int(raw_chat_id)] = {
                str(tag): [str(username) for username in usernames]
                for tag, usernames in chat_tags.items()
                if isinstance(usernames, list)
            }
        tags = loaded
        return True, None
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as error:
        return False, error


def main() -> None:
    """Load persistent state, run the Telegram client, and save on shutdown."""
    loaded, load_error = load_tags()
    if not loaded:
        logger.error("Unable to load tags: %s", load_error)
    client = create_bot()
    try:
        client.start(bot_token=API_TOKEN)
        client.run_until_disconnected()
    finally:
        saved, save_error = save_tags()
        if not saved:
            logger.error("Unable to save tags: %s", save_error)
        client.disconnect()


if __name__ == "__main__":
    main()
