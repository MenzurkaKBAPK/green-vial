"""Regression tests for Telegram tag persistence and application logging."""

import importlib.util
import json
import logging
import logging.handlers
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TELEGRAM_MAIN_PATH = ROOT / "telegram" / "main.py"


def _load_telegram_main():
    """Load Telegram runtime code with inert configuration and client modules.

    Returns:
        Imported Telegram main module without network-capable dependencies.
    """
    fake_config = types.ModuleType("config")
    fake_config.API_HASH = "test-hash"
    fake_config.API_ID = "12345"
    fake_config.API_TOKEN = "test-token"
    fake_config.LOGGING_LEVEL = logging.INFO
    fake_config.TAGS_FILE = "data/tags.json"
    fake_config.PERMA_MESSAGES_FILE = "data/perma_messages.json"

    class MessageEmpty:
        """Stand in for an unavailable Telegram message."""

    class MessageMediaWebPage:
        """Stand in for a Telegram URL preview."""

    class MessageEntityBold:
        """Represent Telegram bold formatting in persistence tests."""

        def __init__(self, offset: int, length: int) -> None:
            """Store the UTF-16 offset and length.

            Args:
                offset: Entity offset.
                length: Entity length.
            """
            self.offset = offset
            self.length = length

        def to_dict(self) -> dict[str, int | str]:
            """Return the serialized entity.

            Returns:
                The JSON-compatible Telegram entity.
            """
            return {
                "_": "MessageEntityBold",
                "offset": self.offset,
                "length": self.length,
            }

    class MessageEntityTextUrl(MessageEntityBold):
        """Represent a linked mention in persistence tests."""

        def __init__(self, offset: int, length: int, url: str) -> None:
            """Store the mention target.

            Args:
                offset: Entity offset.
                length: Entity length.
                url: User link.
            """
            super().__init__(offset, length)
            self.url = url

    fake_telethon = types.ModuleType("telethon")
    fake_telethon.TelegramClient = type("TelegramClient", (), {})
    fake_telethon.events = types.SimpleNamespace(NewMessage=object)
    fake_telethon.types = types.SimpleNamespace(
        MessageEmpty=MessageEmpty,
        MessageMediaWebPage=MessageMediaWebPage,
        MessageEntityBold=MessageEntityBold,
        MessageEntityTextUrl=MessageEntityTextUrl,
    )
    fake_telethon.utils = types.SimpleNamespace(get_peer_id=lambda chat: chat)

    specification = importlib.util.spec_from_file_location(
        "tested_telegram_main", TELEGRAM_MAIN_PATH
    )
    if specification is None or specification.loader is None:
        raise RuntimeError("Unable to load telegram/main.py")
    module = importlib.util.module_from_spec(specification)
    with patch.dict(
        sys.modules,
        {"config": fake_config, "telethon": fake_telethon},
    ):
        specification.loader.exec_module(module)
    return module


class FakeEvent:
    """Collect replies sent by a Telegram command handler."""

    def __init__(self, raw_text: str, chat_id: int = 42) -> None:
        """Initialize a minimal command event.

        Args:
            raw_text: Full Telegram command text.
            chat_id: Chat identifier exposed to the handler.
        """
        self.raw_text = raw_text
        self.chat_id = chat_id
        self.sender_id = 7
        self.replies: list[str] = []
        self.is_private = True
        self.client = None
        self.message = types.SimpleNamespace(
            id=100, message=raw_text, media=None, entities=[]
        )

    async def reply(self, message: str, **kwargs: object) -> None:
        """Record one reply without contacting Telegram.

        Args:
            message: Reply text.
            **kwargs: Optional Telethon reply settings.
        """
        del kwargs
        self.replies.append(message)


class FakeTelegramClient:
    """Keep messages and sent payloads in memory for command tests."""

    def __init__(self) -> None:
        """Initialize an accessible public chat and its source message."""
        self.chat_id = -10012345
        self.messages = {
            (self.chat_id, 42): types.SimpleNamespace(
                id=42,
                sender_id=55,
                sender=types.SimpleNamespace(username="alice", first_name="Alice"),
            )
        }
        self.sent: list[tuple[int, str, dict[str, object]]] = []

    async def get_input_entity(self, chat: str | int) -> int:
        """Resolve one public username or an accessible private chat.

        Args:
            chat: Username or marked Telegram chat ID.

        Returns:
            The accessible chat ID.
        """
        if chat not in {"samplechat", self.chat_id}:
            raise ValueError("chat unavailable")
        return self.chat_id

    async def get_messages(self, chat: int, *, ids: int) -> object | None:
        """Fetch one message by ID.

        Args:
            chat: Telegram chat ID.
            ids: Message ID.

        Returns:
            The stored message, if it exists.
        """
        return self.messages.get((chat, ids))

    async def send_message(self, chat: int, content: str, **kwargs: object) -> object:
        """Record an outgoing message and give it a stable ID.

        Args:
            chat: Telegram chat ID.
            content: Exact message text.
            **kwargs: Telegram send options.

        Returns:
            The outgoing message stub.
        """
        message = types.SimpleNamespace(id=900 + len(self.sent))
        self.messages[(chat, message.id)] = message
        self.sent.append((chat, content, kwargs))
        return message

    async def delete_messages(self, chat: int, ids: list[int]) -> None:
        """Remove sent messages.

        Args:
            chat: Telegram chat ID.
            ids: Message IDs to remove.
        """
        for message_id in ids:
            self.messages.pop((chat, message_id), None)


class TelegramPersistenceTests(unittest.IsolatedAsyncioTestCase):
    """Verify durable tag mutations and exact rollback on write failures."""

    @classmethod
    def setUpClass(cls) -> None:
        """Load the Telegram module once with inert external dependencies."""
        cls.telegram = _load_telegram_main()

    def setUp(self) -> None:
        """Start each persistence test with an empty in-memory tag store."""
        self.telegram.tags = {}
        self.telegram.perma_messages = {}
        self.telegram.pending_perma_messages = {}

    async def test_tag_is_saved_before_success_is_reported(self) -> None:
        """Persist a newly added username and then acknowledge the command."""
        event = FakeEvent("/tag @alice team")
        with patch.object(
            self.telegram,
            "save_tags",
            return_value=(True, None),
        ) as save_tags:
            await self.telegram.tag_handler(event)

        save_tags.assert_called_once_with()
        self.assertEqual({42: {"team": ["alice"]}}, self.telegram.tags)
        self.assertIn("добавлен", event.replies[-1])

    async def test_tag_save_failure_rolls_back_new_state(self) -> None:
        """Remove a new chat and tag when their atomic save fails."""
        event = FakeEvent("/tag @alice team")
        error = OSError("disk full")
        with (
            patch.object(
                self.telegram,
                "save_tags",
                return_value=(False, error),
            ) as save_tags,
            self.assertLogs(self.telegram.logger, level="ERROR"),
        ):
            await self.telegram.tag_handler(event)

        save_tags.assert_called_once_with()
        self.assertEqual({}, self.telegram.tags)
        self.assertIn("Не удалось сохранить", event.replies[-1])

    async def test_untag_removal_is_saved_immediately(self) -> None:
        """Persist removal of the final username, tag, and chat entry."""
        self.telegram.tags = {42: {"team": ["alice"]}}
        event = FakeEvent("/untag @alice team")
        with patch.object(
            self.telegram,
            "save_tags",
            return_value=(True, None),
        ) as save_tags:
            await self.telegram.untag_handler(event)

        save_tags.assert_called_once_with()
        self.assertEqual({}, self.telegram.tags)
        self.assertIn("удалён", event.replies[-1])

    async def test_untag_save_failure_restores_original_state(self) -> None:
        """Restore list order and neighboring tags after a failed removal."""
        original = {
            42: {
                "team": ["alice", "bob"],
                "other": ["carol"],
            }
        }
        self.telegram.tags = {
            chat_id: {tag: list(usernames) for tag, usernames in chat_tags.items()}
            for chat_id, chat_tags in original.items()
        }
        event = FakeEvent("/untag @alice team")
        error = OSError("read-only filesystem")
        with (
            patch.object(
                self.telegram,
                "save_tags",
                return_value=(False, error),
            ) as save_tags,
            self.assertLogs(self.telegram.logger, level="ERROR"),
        ):
            await self.telegram.untag_handler(event)

        save_tags.assert_called_once_with()
        self.assertEqual(original, self.telegram.tags)
        self.assertIn("Не удалось сохранить", event.replies[-1])

    async def test_untag_save_failure_restores_removed_chat(self) -> None:
        """Recreate a removed tag and chat when their save fails."""
        original = {42: {"team": ["alice"]}}
        self.telegram.tags = {42: {"team": ["alice"]}}
        event = FakeEvent("/untag @alice team")
        error = OSError("read-only filesystem")
        with (
            patch.object(
                self.telegram,
                "save_tags",
                return_value=(False, error),
            ) as save_tags,
            self.assertLogs(self.telegram.logger, level="ERROR"),
        ):
            await self.telegram.untag_handler(event)

        save_tags.assert_called_once_with()
        self.assertEqual(original, self.telegram.tags)
        self.assertIn("Не удалось сохранить", event.replies[-1])

    def test_rotating_file_handler_receives_application_logs(self) -> None:
        """Attach the Telegram log file to the root application logger."""
        handlers = [
            handler
            for handler in logging.getLogger().handlers
            if isinstance(handler, logging.handlers.RotatingFileHandler)
            and Path(handler.baseFilename).name == "telegram.log"
        ]
        self.assertTrue(handlers)
        self.assertTrue(self.telegram.logger.propagate)


class PermanentMessageTests(unittest.IsolatedAsyncioTestCase):
    """Verify private setup, exact text, persistence, and restoration."""

    @classmethod
    def setUpClass(cls) -> None:
        """Load Telegram handlers with inert dependencies."""
        cls.telegram = _load_telegram_main()

    def setUp(self) -> None:
        """Reset each permanent message test to empty state."""
        self.telegram.perma_messages = {}
        self.telegram.pending_perma_messages = {}
        self.client = FakeTelegramClient()

    def command(self, link: str = "https://t.me/samplechat/42") -> FakeEvent:
        """Build a private command event for the fake client.

        Args:
            link: Telegram message link.

        Returns:
            A ready command event.
        """
        event = FakeEvent(f"/perma-msg {link}")
        event.client = self.client
        return event

    async def test_only_private_commands_create_pending_state(self) -> None:
        """Ignore group commands and reject inaccessible message links."""
        group = self.command()
        group.is_private = False
        await self.telegram.perma_command_handler(group)
        self.assertEqual({}, self.telegram.pending_perma_messages)

        inaccessible = self.command("https://t.me/samplechat/99")
        await self.telegram.perma_command_handler(inaccessible)
        self.assertEqual({}, self.telegram.pending_perma_messages)
        self.assertIn("не найдено", inaccessible.replies[-1])

    async def test_two_step_command_preserves_text_and_formatting(self) -> None:
        """Reply to the source with exact text and Telegram entities."""
        command = self.command()
        await self.telegram.perma_command_handler(command)
        self.assertIn(7, self.telegram.pending_perma_messages)
        text_event = FakeEvent("  Bold  ")
        text_event.client = self.client
        text_event.message.id = 101
        text_event.message.entities = [self.telegram.types.MessageEntityBold(2, 4)]
        with patch.object(
            self.telegram, "save_perma_messages", return_value=(True, None)
        ) as save:
            await self.telegram.perma_text_handler(text_event)
        save.assert_called_once_with()
        chat, content, options = self.client.sent[0]
        self.assertEqual(self.client.chat_id, chat)
        self.assertEqual("  Bold  ", content)
        self.assertEqual(42, options["reply_to"])
        self.assertIsNone(options["parse_mode"])
        self.assertEqual(2, options["formatting_entities"][0].offset)
        self.assertEqual(
            "  Bold  ", next(iter(self.telegram.perma_messages.values()))["text"]
        )

    async def test_restoration_replies_or_mentions_original_sender(self) -> None:
        """Restore deleted bot messages with a reply or a sender prefix."""
        record = {
            "chat_id": self.client.chat_id,
            "source_id": 42,
            "sent_id": 800,
            "text": "Bold",
            "entities": [{"_": "MessageEntityBold", "offset": 0, "length": 4}],
            "link_preview": False,
            "sender_id": 55,
            "sender_username": "alice",
            "sender_name": "Alice",
        }
        self.telegram.perma_messages = {f"{self.client.chat_id}:800": record}
        with patch.object(
            self.telegram, "save_perma_messages", return_value=(True, None)
        ):
            await self.telegram.check_perma_messages(self.client)
            self.assertEqual("Bold", self.client.sent[0][1])
            self.assertEqual(42, self.client.sent[0][2]["reply_to"])
            self.client.messages.pop((self.client.chat_id, 42))
            self.client.messages.pop((self.client.chat_id, 900))
            await self.telegram.check_perma_messages(self.client)
        self.assertEqual("@alice\nBold", self.client.sent[1][1])
        self.assertIsNone(self.client.sent[1][2]["reply_to"])
        self.assertEqual(7, self.client.sent[1][2]["formatting_entities"][0].offset)
        self.assertEqual(
            901, next(iter(self.telegram.perma_messages.values()))["sent_id"]
        )

    def test_sender_without_username_gets_clickable_mention(self) -> None:
        """Use a user-ID mention when the original sender has no username."""
        record = {
            "text": "Bold",
            "entities": [{"_": "MessageEntityBold", "offset": 0, "length": 4}],
            "sender_id": 55,
            "sender_username": None,
            "sender_name": "Alice",
        }
        content, entities = self.telegram._restoration_content(record, False)
        self.assertEqual("Alice\nBold", content)
        self.assertEqual("tg://user?id=55", entities[0].url)
        self.assertEqual(6, entities[1].offset)

    async def test_text_with_url_preview_is_accepted(self) -> None:
        """Keep the sender's URL preview choice for later restoration."""
        await self.telegram.perma_command_handler(self.command())
        text_event = FakeEvent("https://example.com")
        text_event.client = self.client
        text_event.message.id = 101
        text_event.message.media = self.telegram.types.MessageMediaWebPage()
        with patch.object(
            self.telegram, "save_perma_messages", return_value=(True, None)
        ):
            await self.telegram.perma_text_handler(text_event)
        self.assertTrue(self.client.sent[0][2]["link_preview"])
        self.assertTrue(
            next(iter(self.telegram.perma_messages.values()))["link_preview"]
        )

    def test_records_survive_json_round_trip(self) -> None:
        """Load stored message IDs and formatting for a later bot run."""
        record = {
            "chat_id": self.client.chat_id,
            "source_id": 42,
            "sent_id": 800,
            "text": "Bold",
            "entities": [{"_": "MessageEntityBold", "offset": 0, "length": 4}],
            "link_preview": False,
            "sender_id": 55,
            "sender_username": "alice",
            "sender_name": "Alice",
        }
        self.telegram.perma_messages = {f"{self.client.chat_id}:800": record}
        with tempfile.TemporaryDirectory() as directory:
            filename = Path(directory) / "perma.json"
            self.assertEqual((True, None), self.telegram.save_perma_messages(filename))
            self.assertEqual(
                record, next(iter(json.loads(filename.read_text()).values()))
            )
            self.telegram.perma_messages = {}
            self.assertEqual((True, None), self.telegram.load_perma_messages(filename))
        self.assertEqual(record, next(iter(self.telegram.perma_messages.values())))


if __name__ == "__main__":
    unittest.main()
