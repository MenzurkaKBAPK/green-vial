"""Telegram bot entry point and tag-command handlers."""

import asyncio
import json
import logging
import logging.handlers
import os
import re
from contextlib import suppress
from pathlib import Path
from typing import Any

from config import (
    API_HASH,
    API_ID,
    API_TOKEN,
    LOGGING_LEVEL,
    PERMA_MESSAGES_FILE,
    TAGS_FILE,
)
from telethon import TelegramClient, events, types, utils

TagStore = dict[int, dict[str, list[str]]]
tags: TagStore = {}
perma_messages: dict[str, dict[str, Any]] = {}
pending_perma_messages: dict[int, dict[str, Any]] = {}
PERMA_CHECK_INTERVAL = 15 * 60
MESSAGE_LINK = re.compile(
    r"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/"
    r"(?:c/(?P<private_id>\d+)|(?P<username>[A-Za-z][A-Za-z0-9_]{4,31}))/"
    r"(?:\d+/)?(?P<message_id>\d+)(?:\?[^#]*)?(?:#.*)?",
    re.IGNORECASE,
)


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
    client.add_event_handler(
        perma_command_handler,
        events.NewMessage(pattern=r"^/perma-msg(?:@\w+)?(?:\s|$)", incoming=True),
    )
    client.add_event_handler(
        perma_text_handler,
        events.NewMessage(incoming=True, func=lambda event: event.is_private),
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


def _parse_message_link(raw_text: str) -> tuple[str | int, int] | None:
    """Return the chat reference and message ID from a Telegram message link.

    Args:
        raw_text: Telegram message URL.
    """
    match = MESSAGE_LINK.fullmatch(raw_text)
    if match is None:
        return None
    chat = (
        int(f"-100{match['private_id']}")
        if match['private_id']
        else match['username']
    )
    message_id = int(match['message_id'])
    return (chat, message_id) if message_id > 0 else None


def _encode_entities(entities: Any) -> list[dict[str, Any]]:
    """Keep Telegram's formatting entities in a JSON-compatible form.

    Args:
        entities: Formatting entities from a Telegram message.
    """
    return [entity.to_dict() for entity in entities or []]


def _decode_entities(entities: list[dict[str, Any]]) -> list[Any]:
    """Recreate Telegram formatting entities from the persistent record.

    Args:
        entities: JSON-compatible Telegram entity records.
    """
    decoded = []
    for data in entities:
        kind = data.get("_")
        if not isinstance(kind, str) or not kind.startswith("MessageEntity"):
            raise ValueError("Invalid Telegram message entity")
        entity_type = getattr(types, kind, None)
        if entity_type is None:
            raise ValueError(f"Unsupported Telegram message entity: {kind}")
        fields = {key: value for key, value in data.items() if key != "_"}
        decoded.append(entity_type(**fields))
    return decoded


def _message_present(message: Any) -> bool:
    """Recognize a fetched message rather than an absent or empty result.

    Args:
        message: Result of a Telegram message lookup.
    """
    return message is not None and not isinstance(message, types.MessageEmpty)


async def perma_command_handler(event: Any) -> None:
    """Validate a linked message and wait for text in a private bot conversation.

    Args:
        event: Incoming Telegram command event.
    """
    if not event.is_private:
        return
    arguments = event.raw_text.split()
    if len(arguments) != 2 or (parsed := _parse_message_link(arguments[1])) is None:
        await event.reply("Использование: /perma-msg <message-link>")
        return
    chat_reference, source_id = parsed
    try:
        chat = await event.client.get_input_entity(chat_reference)
        original = await event.client.get_messages(chat, ids=source_id)
    except Exception:
        logger.exception("Unable to access message for /perma-msg")
        await event.reply(
            "Не удалось получить сообщение по ссылке. Проверьте доступ бота."
        )
        return
    if not _message_present(original):
        await event.reply("Сообщение по ссылке не найдено или недоступно боту.")
        return
    sender = getattr(original, "sender", None)
    if sender is None:
        try:
            sender = await original.get_sender()
        except Exception:
            logger.exception("Unable to resolve source message sender")
    pending_perma_messages[event.sender_id] = {
        "chat_id": utils.get_peer_id(chat),
        "source_id": source_id,
        "sender_id": getattr(original, "sender_id", None),
        "sender_username": getattr(sender, "username", None),
        "sender_name": (
            getattr(sender, "first_name", None)
            or getattr(sender, "title", None)
            or "Пользователь"
        ),
        "command_id": event.message.id,
    }
    await event.reply("Сообщение доступно. Жду текст для постоянного сообщения.")


async def perma_text_handler(event: Any) -> None:
    """Send the next private text unchanged and persist its sent message ID.

    Args:
        event: Incoming Telegram text event.
    """
    pending = pending_perma_messages.get(event.sender_id)
    if pending is None or event.message.id == pending["command_id"]:
        return
    if re.match(r"^/perma-msg(?:@\w+)?(?:\s|$)", event.raw_text):
        return
    media = event.message.media
    if not event.message.message or (
        media is not None and not isinstance(media, types.MessageMediaWebPage)
    ):
        await event.reply("Пришлите текстовое сообщение без вложений.")
        return
    pending_perma_messages.pop(event.sender_id, None)
    try:
        original = await event.client.get_messages(
            pending["chat_id"], ids=pending["source_id"]
        )
        if not _message_present(original):
            await event.reply(
                "Исходное сообщение уже недоступно. Укажите новую ссылку."
            )
            return
        content = event.message.message
        entities = _encode_entities(event.message.entities)
        link_preview = isinstance(media, types.MessageMediaWebPage)
        sent = await event.client.send_message(
            pending["chat_id"],
            content,
            reply_to=pending["source_id"],
            parse_mode=None,
            formatting_entities=event.message.entities or [],
            link_preview=link_preview,
        )
    except Exception:
        logger.exception("Unable to create /perma-msg reply")
        await event.reply("Не удалось отправить сообщение. Повторите команду.")
        return
    record = {
        "chat_id": pending["chat_id"],
        "source_id": pending["source_id"],
        "sent_id": sent.id,
        "text": content,
        "entities": entities,
        "link_preview": link_preview,
        "sender_id": pending["sender_id"],
        "sender_username": pending["sender_username"],
        "sender_name": pending["sender_name"],
    }
    key = f"{record['chat_id']}:{sent.id}"
    perma_messages[key] = record
    saved, error = save_perma_messages()
    if not saved:
        perma_messages.pop(key, None)
        logger.error("Unable to persist /perma-msg: %s", error)
        try:
            await event.client.delete_messages(record["chat_id"], [sent.id])
        except Exception:
            logger.exception("Unable to remove untracked /perma-msg reply")
        await event.reply("Не удалось сохранить сообщение. Повторите команду.")
        return
    await event.reply(
        "Постоянное сообщение создано. Проверка выполняется каждые 15 минут."
    )


def _restoration_content(
    record: dict[str, Any], reply_exists: bool
) -> tuple[str, list[Any]]:
    """Add a sender reference when the original reply target was deleted.

    Args:
        record: Persistent message record.
        reply_exists: Whether the original message is still available.
    """
    content = record["text"]
    entities = _decode_entities(record["entities"])
    if reply_exists:
        return content, entities
    username = record.get("sender_username")
    sender_id = record.get("sender_id")
    name = record.get("sender_name") or "Пользователь"
    if username:
        prefix = f"@{username}\n"
    else:
        prefix = f"{name}\n"
    shift = len(prefix.encode("utf-16-le")) // 2
    for entity in entities:
        entity.offset += shift
    if not username and isinstance(sender_id, int) and sender_id > 0:
        entities.insert(
            0,
            types.MessageEntityTextUrl(
                offset=0,
                length=len(name.encode("utf-16-le")) // 2,
                url=f"tg://user?id={sender_id}",
            ),
        )
    return prefix + content, entities


async def check_perma_messages(client: TelegramClient) -> None:
    """Restore deleted bot messages and save their replacement IDs.

    Args:
        client: Connected Telegram bot client.
    """
    for key, record in list(perma_messages.items()):
        try:
            sent = await client.get_messages(record["chat_id"], ids=record["sent_id"])
            if _message_present(sent):
                continue
            original = await client.get_messages(
                record["chat_id"], ids=record["source_id"]
            )
            reply_exists = _message_present(original)
            content, entities = _restoration_content(record, reply_exists)
            replacement = await client.send_message(
                record["chat_id"],
                content,
                reply_to=record["source_id"] if reply_exists else None,
                parse_mode=None,
                formatting_entities=entities,
                link_preview=record.get("link_preview", False),
            )
            updated = {**record, "sent_id": replacement.id}
            new_key = f"{record['chat_id']}:{replacement.id}"
            perma_messages.pop(key)
            perma_messages[new_key] = updated
            saved, error = save_perma_messages()
            if not saved:
                perma_messages.pop(new_key)
                perma_messages[key] = record
                logger.error("Unable to persist restored /perma-msg: %s", error)
                await client.delete_messages(record["chat_id"], [replacement.id])
                continue
            logger.info("Restored /perma-msg %s as %s", key, new_key)
        except Exception:
            logger.exception("Unable to check /perma-msg %s", key)


async def perma_message_loop(client: TelegramClient) -> None:
    """Check every permanent Telegram message at 15-minute intervals.

    Args:
        client: Connected Telegram bot client.
    """
    while True:
        await asyncio.sleep(PERMA_CHECK_INTERVAL)
        await check_perma_messages(client)


def save_perma_messages(
    filename: str | os.PathLike[str] = PERMA_MESSAGES_FILE,
) -> tuple[bool, Exception | None]:
    """Atomically persist permanent message records as UTF-8 JSON.

    Args:
        filename: Destination JSON path.
    """
    temporary: Path | None = None
    try:
        destination = Path(filename)
        temporary = destination.with_suffix(destination.suffix + ".tmp")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(perma_messages, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, destination)
        return True, None
    except (OSError, TypeError, ValueError) as error:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
        return False, error


def load_perma_messages(
    filename: str | os.PathLike[str] = PERMA_MESSAGES_FILE,
) -> tuple[bool, Exception | None]:
    """Load permanent message records without discarding state on failure.

    Args:
        filename: Source JSON path.
    """
    global perma_messages
    source = Path(filename)
    if not source.exists():
        perma_messages = {}
        return True, None
    try:
        with source.open("r", encoding="utf-8") as stream:
            loaded = json.load(stream)
        if not isinstance(loaded, dict):
            raise ValueError("Permanent message file root must be an object")
        for key, record in loaded.items():
            if not isinstance(key, str) or not isinstance(record, dict):
                raise ValueError("Invalid permanent message record")
            if not all(
                isinstance(record.get(field), int)
                for field in ("chat_id", "source_id", "sent_id")
            ) or not isinstance(record.get("text"), str):
                raise ValueError("Invalid permanent message fields")
            if not isinstance(record.get("entities"), list):
                raise ValueError("Invalid permanent message entities")
            _decode_entities(record["entities"])
        perma_messages = loaded
        return True, None
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as error:
        return False, error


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
    loaded, load_error = load_perma_messages()
    if not loaded:
        raise RuntimeError(f"Unable to load permanent messages: {load_error}")
    client = create_bot()
    perma_task = None
    try:
        client.start(bot_token=API_TOKEN)
        perma_task = client.loop.create_task(perma_message_loop(client))
        client.run_until_disconnected()
    finally:
        if perma_task is not None:
            perma_task.cancel()
            with suppress(asyncio.CancelledError):
                client.loop.run_until_complete(perma_task)
        saved, save_error = save_tags()
        if not saved:
            logger.error("Unable to save tags: %s", save_error)
        saved, save_error = save_perma_messages()
        if not saved:
            logger.error("Unable to save permanent messages: %s", save_error)
        client.disconnect()


if __name__ == "__main__":
    main()
