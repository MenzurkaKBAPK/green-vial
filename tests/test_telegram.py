"""Regression tests for Telegram tag persistence and application logging."""

import importlib.util
import logging
import logging.handlers
import sys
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

    fake_telethon = types.ModuleType("telethon")
    fake_telethon.TelegramClient = type("TelegramClient", (), {})
    fake_telethon.events = types.SimpleNamespace(NewMessage=object)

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

    async def reply(self, message: str, **kwargs: object) -> None:
        """Record one reply without contacting Telegram.

        Args:
            message: Reply text.
            **kwargs: Optional Telethon reply settings.
        """
        del kwargs
        self.replies.append(message)


class TelegramPersistenceTests(unittest.IsolatedAsyncioTestCase):
    """Verify durable tag mutations and exact rollback on write failures."""

    @classmethod
    def setUpClass(cls) -> None:
        """Load the Telegram module once with inert external dependencies."""
        cls.telegram = _load_telegram_main()

    def setUp(self) -> None:
        """Start each persistence test with an empty in-memory tag store."""
        self.telegram.tags = {}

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


if __name__ == "__main__":
    unittest.main()
