"""Regression tests for Discord emission and scheduler runtime behavior."""

import datetime
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

DISCORD_ROOT = Path(__file__).resolve().parents[1] / "discord"
sys.path.insert(0, str(DISCORD_ROOT))

import main as discord_main  # noqa: E402
import methods  # noqa: E402
from methods import EmissionStatus  # noqa: E402


def _tracker_data(status_heading: list[str] | None) -> dict:
    """Build the tracker hierarchy consumed by the production parser.

    Args:
        status_heading: Text nodes placed in the tracker status heading.

    Returns:
        Nested tracker data matching the expected HTML hierarchy.
    """
    article = {}
    if status_heading is not None:
        article["h4"] = {"data": status_heading}
    return {"html": {"body": {"div": {"body": {"main": {"article": article}}}}}}


class EmissionInfoTests(unittest.TestCase):
    """Verify that tracker failures cannot masquerade as valid state changes."""

    @staticmethod
    def _response() -> Mock:
        """Return a successful HTTP response stub for parser-focused tests."""
        response = Mock()
        response.text = "<html></html>"
        return response

    def test_recognizes_active_and_inactive_statuses(self) -> None:
        """Map only recognized tracker headings to definitive states."""
        cases = (
            (["Risk Level: NONE"], EmissionStatus.INACTIVE),
            (["Emission in progress"], EmissionStatus.ACTIVE),
            (["Emission inactive"], EmissionStatus.INACTIVE),
        )
        for heading, expected in cases:
            with (
                self.subTest(heading=heading),
                patch.object(methods.requests, "get", return_value=self._response()),
                patch.object(
                    methods.HtmlToDict,
                    "feed",
                    return_value=_tracker_data(heading),
                ),
            ):
                self.assertIs(expected, methods.get_emission_info())

    def test_missing_status_heading_is_unknown(self) -> None:
        """Treat a changed page schema as unknown instead of an active emission."""
        with (
            patch.object(methods.requests, "get", return_value=self._response()),
            patch.object(methods.HtmlToDict, "feed", return_value=_tracker_data(None)),
            self.assertLogs(methods.logger, level="WARNING"),
        ):
            self.assertIs(EmissionStatus.UNKNOWN, methods.get_emission_info())

    def test_request_failure_is_unknown(self) -> None:
        """Preserve uncertainty when the tracker cannot be reached."""
        with (
            patch.object(
                methods.requests,
                "get",
                side_effect=methods.requests.RequestException("offline"),
            ),
            self.assertLogs(methods.logger, level="ERROR"),
        ):
            self.assertIs(EmissionStatus.UNKNOWN, methods.get_emission_info())


class DiscordRuntimeTests(unittest.IsolatedAsyncioTestCase):
    """Verify notification edges and independent periodic-job execution."""

    def setUp(self) -> None:
        """Reset process-local emission state before every asynchronous test."""
        discord_main.emission_active = False

    def tearDown(self) -> None:
        """Restore process-local emission state after every asynchronous test."""
        discord_main.emission_active = False

    async def test_unknown_status_preserves_active_edge_state(self) -> None:
        """Avoid a duplicate notification across a transient tracker failure."""
        channel = Mock()
        channel.send = AsyncMock()
        bot = Mock()
        bot.get_channel.return_value = channel
        statuses = (
            EmissionStatus.ACTIVE,
            EmissionStatus.UNKNOWN,
            EmissionStatus.ACTIVE,
        )
        status_reader = AsyncMock(side_effect=statuses)
        with patch.object(discord_main.asyncio, "to_thread", status_reader):
            for _ in statuses:
                await discord_main.on_emission_update(bot)
        self.assertEqual(3, status_reader.await_count)
        channel.send.assert_awaited_once_with("@everyone emission!")
        self.assertTrue(discord_main.emission_active)

    async def test_scheduler_failures_are_isolated_and_not_retried_immediately(
        self,
    ) -> None:
        """Run every due job once even when preceding jobs fail."""
        current_minute = datetime.datetime(2026, 7, 15, 18, 30)
        emission_job = AsyncMock(side_effect=RuntimeError("emission failure"))
        message_job = AsyncMock(side_effect=RuntimeError("message failure"))
        stats_job = Mock(side_effect=RuntimeError("stats failure"))
        with (
            patch.object(discord_main, "on_emission_update", emission_job),
            patch.object(discord_main, "on_send_dms", message_job),
            patch.object(discord_main, "persist_stats", stats_job),
            self.assertLogs(discord_main.logger, level="ERROR"),
        ):
            last_check, last_minute = await discord_main._run_scheduler_iteration(
                0.0,
                None,
                monotonic_now=50.0,
                current_minute=current_minute,
            )
            await discord_main._run_scheduler_iteration(
                last_check,
                last_minute,
                monotonic_now=50.0,
                current_minute=current_minute,
            )

        emission_job.assert_awaited_once_with(discord_main.client)
        message_job.assert_awaited_once_with(discord_main.client)
        stats_job.assert_called_once_with()
        self.assertEqual(50.0, last_check)
        self.assertEqual(current_minute, last_minute)


if __name__ == "__main__":
    unittest.main()
