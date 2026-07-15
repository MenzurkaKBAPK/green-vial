"""Unit tests for Discord mention and scheduling parsers."""

import datetime
import sys
import unittest
from pathlib import Path

DISCORD_ROOT = Path(__file__).resolve().parents[1] / "discord"
sys.path.insert(0, str(DISCORD_ROOT))

from commands.slash import (  # noqa: E402
    MSC,
    _ceil_to_minute,
    _is_valid_delayed_message,
    _parse_datetime,
    _parse_delay,
    _parse_mention,
    _split_discord_message,
)


class SchedulingTests(unittest.TestCase):
    """Verify strict parsing and future-time normalization."""

    def test_mentions_support_member_and_nickname_forms(self) -> None:
        """Accept both Discord mention formats and reject arbitrary text."""
        self.assertEqual(12345678901234567, _parse_mention("<@12345678901234567>"))
        self.assertEqual(12345678901234567, _parse_mention("<@!12345678901234567>"))
        self.assertIsNone(_parse_mention("12345678901234567"))

    def test_delay_must_be_positive_and_well_formed(self) -> None:
        """Parse valid components while rejecting empty and zero delays."""
        self.assertEqual(
            datetime.timedelta(days=2, hours=3, minutes=4),
            _parse_delay("2d 3h 4m"),
        )
        self.assertIsNone(_parse_delay("0m"))
        self.assertIsNone(_parse_delay("tomorrow"))
        self.assertIsNone(_parse_delay(f"{'9' * 400}d"))
        self.assertIsNone(_parse_delay(f"{'9' * 5000}d"))
        self.assertIsNone(_parse_delay("999999999d"))

    def test_time_only_rolls_to_the_next_day(self) -> None:
        """Move a past time-only value to tomorrow in Moscow time."""
        now = datetime.datetime(2026, 7, 15, 12, 0, tzinfo=MSC)
        self.assertEqual(
            datetime.datetime(2026, 7, 16, 11, 30, tzinfo=MSC),
            _parse_datetime("11:30", now),
        )

    def test_relative_delivery_never_rounds_earlier(self) -> None:
        """Round sub-minute delivery timestamps toward the future."""
        exact = datetime.datetime(2026, 7, 15, 12, 1, tzinfo=MSC)
        with_seconds = exact - datetime.timedelta(seconds=1)
        self.assertEqual(exact, _ceil_to_minute(exact))
        self.assertEqual(exact, _ceil_to_minute(with_seconds))

    def test_scheduled_messages_respect_discord_limits(self) -> None:
        """Reject oversized DMs and split long generated responses."""
        self.assertFalse(_is_valid_delayed_message(""))
        self.assertTrue(_is_valid_delayed_message("a" * 1800))
        self.assertFalse(_is_valid_delayed_message("a" * 1801))
        chunks = _split_discord_message("a" * 4001)
        self.assertEqual([2000, 2000, 1], [len(chunk) for chunk in chunks])
        self.assertEqual(["Получен пустой ответ."], _split_discord_message(""))

    def test_invalid_or_past_absolute_dates_are_rejected(self) -> None:
        """Reject impossible dates and explicit dates in the past."""
        now = datetime.datetime(2026, 7, 15, 12, 0, tzinfo=MSC)
        self.assertIsNone(_parse_datetime("31.02.2027 12:00", now))
        self.assertIsNone(_parse_datetime("14.07.2026 12:00", now))


if __name__ == "__main__":
    unittest.main()
