"""Regression tests for Discord event processing."""

import datetime
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

DISCORD_ROOT = Path(__file__).resolve().parents[1] / "discord"
sys.path.insert(0, str(DISCORD_ROOT))

from data import db_session  # noqa: E402
from data.channels import Channels  # noqa: E402
from data.delayed_messages import DelayedMessage  # noqa: E402
from data.servers import Server  # noqa: E402
from data.users import User  # noqa: E402
from events.events import MSC, on_send_dms, on_voice_state_update  # noqa: E402
from methods import create_channel  # noqa: E402

import discord  # noqa: E402


class DelayedMessageEventTests(unittest.IsolatedAsyncioTestCase):
    """Verify that one corrupt record cannot block valid direct messages."""

    def setUp(self) -> None:
        """Create an isolated schema for each event test."""
        db_session.dispose()
        db_session.global_init("sqlite+pysqlite:///:memory:")

    def tearDown(self) -> None:
        """Dispose the event test database."""
        db_session.dispose()

    async def test_invalid_date_does_not_block_valid_delivery(self) -> None:
        """Discard an impossible date and continue delivering the batch."""
        now = datetime.datetime.now(MSC)
        with db_session.session_scope() as session:
            sender = User(user_id=11111111111111111)
            recipient = User(user_id=22222222222222222)
            session.add_all([sender, recipient])
            session.flush()
            common = {
                "from_user_id": sender.id,
                "to_user_id": recipient.id,
                "message": "hello",
                "day": now.day,
                "year": now.year,
                "hour": now.hour,
                "minute": now.minute,
            }
            session.add(DelayedMessage(month=13, **common))
            session.add(DelayedMessage(month=now.month, **common))

        target = SimpleNamespace(send=AsyncMock())
        bot = SimpleNamespace(fetch_user=AsyncMock(return_value=target))
        with (
            self.assertLogs("events.events", level="ERROR"),
            db_session.session_scope() as session,
        ):
            await on_send_dms(bot, session)

        target.send.assert_awaited_once()
        with db_session.session_scope() as session:
            self.assertEqual(0, session.query(DelayedMessage).count())

    async def test_completed_delivery_is_not_rolled_back_with_later_failure(
        self,
    ) -> None:
        """Keep a successful deletion committed if the next send crashes."""
        now = datetime.datetime.now(MSC)
        with db_session.session_scope() as session:
            sender = User(user_id=33333333333333333)
            recipient = User(user_id=44444444444444444)
            session.add_all([sender, recipient])
            session.flush()
            for message in ("first", "second"):
                session.add(
                    DelayedMessage(
                        from_user_id=sender.id,
                        to_user_id=recipient.id,
                        message=message,
                        day=now.day,
                        month=now.month,
                        year=now.year,
                        hour=now.hour,
                        minute=now.minute,
                    )
                )

        target = SimpleNamespace(
            send=AsyncMock(side_effect=[None, RuntimeError("send crashed")])
        )
        bot = SimpleNamespace(fetch_user=AsyncMock(return_value=target))
        with self.assertRaisesRegex(RuntimeError, "send crashed"):
            with db_session.session_scope() as session:
                await on_send_dms(bot, session)

        with db_session.session_scope() as session:
            remaining = session.query(DelayedMessage).one()
            self.assertEqual("second", remaining.message)


class VoiceChannelEventTests(unittest.IsolatedAsyncioTestCase):
    """Verify private voice-channel ownership and failure cleanup."""

    def setUp(self) -> None:
        """Create an isolated registered lobby for each voice-state test."""
        db_session.dispose()
        db_session.global_init("sqlite+pysqlite:///:memory:")
        self.guild_id = 55555555555555555
        self.lobby_id = 66666666666666666
        with db_session.session_scope() as session:
            server = Server(server_id=self.guild_id)
            session.add(server)
            session.flush()
            session.add(
                Channels(server_id=server.id, channel_id=self.lobby_id, channel_type=0)
            )

    def tearDown(self) -> None:
        """Dispose the voice-state test database."""
        db_session.dispose()

    async def test_existing_owner_channel_is_reused(self) -> None:
        """Move an owner back instead of orphaning a second channel."""
        existing_id = 77777777777777777
        existing_channel = MagicMock(spec=discord.VoiceChannel)
        guild = SimpleNamespace(
            id=self.guild_id,
            get_channel=MagicMock(return_value=existing_channel),
        )
        member = SimpleNamespace(id=88888888888888888, guild=guild, move_to=AsyncMock())
        before = SimpleNamespace(channel=None)
        after = SimpleNamespace(channel=SimpleNamespace(id=self.lobby_id))
        private_channels = {member.id: (self.guild_id, existing_id)}
        private_channels_list = {(self.guild_id, existing_id)}

        with (
            patch("events.events.create_channel", new=AsyncMock()) as create,
            db_session.session_scope() as session,
        ):
            await on_voice_state_update(
                member,
                before,
                after,
                session,
                private_channels,
                private_channels_list,
            )

        member.move_to.assert_awaited_once_with(existing_channel)
        create.assert_not_awaited()

    async def test_failed_move_removes_new_channel(self) -> None:
        """Delete a newly created channel when moving its owner fails."""
        new_channel = MagicMock(spec=discord.VoiceChannel)
        new_channel.delete = AsyncMock()
        guild = SimpleNamespace(id=self.guild_id, get_channel=MagicMock())
        member = SimpleNamespace(
            id=99999999999999999,
            guild=guild,
            move_to=AsyncMock(side_effect=RuntimeError("move failed")),
        )
        before = SimpleNamespace(channel=None)
        after = SimpleNamespace(channel=SimpleNamespace(id=self.lobby_id))

        with (
            patch(
                "events.events.create_channel",
                new=AsyncMock(return_value=new_channel),
            ),
            db_session.session_scope() as session,
            self.assertRaisesRegex(RuntimeError, "move failed"),
        ):
            await on_voice_state_update(
                member,
                before,
                after,
                session,
                {},
                set(),
            )

        new_channel.delete.assert_awaited_once_with()

    async def test_failed_permission_setup_removes_new_channel(self) -> None:
        """Delete a channel if its saved permission setup cannot be restored."""
        new_channel = MagicMock(spec=discord.VoiceChannel)
        new_channel.overwrites = {}
        new_channel.delete = AsyncMock()
        guild = SimpleNamespace(
            id=self.guild_id,
            create_voice_channel=AsyncMock(return_value=new_channel),
            fetch_roles=AsyncMock(side_effect=RuntimeError("roles unavailable")),
        )
        member = SimpleNamespace(
            id=10101010101010101,
            display_name="member",
            guild=guild,
        )
        voice_state = SimpleNamespace(channel=SimpleNamespace(category=None))

        with (
            self.assertRaisesRegex(RuntimeError, "roles unavailable"),
            db_session.session_scope() as session,
        ):
            await create_channel(member, voice_state, session)

        new_channel.delete.assert_awaited_once_with()
        with db_session.session_scope() as session:
            self.assertIsNone(session.query(User).filter_by(user_id=member.id).first())


if __name__ == "__main__":
    unittest.main()
