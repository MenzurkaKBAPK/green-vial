"""Discord gateway event implementations."""

import datetime
import logging
from random import choice, randint

from config import CHANNEL_TYPES
from data.channels import Channels
from data.delayed_messages import DelayedMessage
from data.phrases import Phrase
from data.servers import Server
from data.stats import Stats
from data.users import User
from methods import (
    Bot,
    create_channel,
    delete_channel,
    get_key_by_value,
    save_channel_data,
)
from sqlalchemy.orm import Session, joinedload

import discord

logger = logging.getLogger(__name__)
MSC = datetime.timezone(datetime.timedelta(hours=3))


async def on_message(
    msg: discord.Message,
    client: Bot,
    unsorted_data: dict[tuple[int, int], int],
    db_sess: Session,
) -> None:
    """Process commands, count guild messages, and occasionally send a phrase.

    Args:
        msg: Incoming Discord message.
        client: Running Discord bot.
        unsorted_data: In-memory message counters awaiting persistence.
        db_sess: Active SQLAlchemy session.
    """
    if msg.author == client.user:
        return
    await client.process_commands(msg)
    if msg.guild is None:
        return

    key = (msg.guild.id, msg.author.id)
    unsorted_data[key] = unsorted_data.get(key, 0) + 1

    if randint(1, 1000) == 348:
        phrases = db_sess.query(Phrase).all()
        if phrases:
            await msg.channel.send(choice(phrases).phrase.replace("\\n", "\n"))


async def on_send_dms(bot: Bot, db_sess: Session) -> None:
    """Deliver due direct messages and commit each successful removal.

    Args:
        bot: Running Discord bot.
        db_sess: Active SQLAlchemy session.
    """
    now = datetime.datetime.now(MSC)
    delayed_messages = (
        db_sess.query(DelayedMessage)
        .options(
            joinedload(DelayedMessage.from_user),
            joinedload(DelayedMessage.to_user),
        )
        .all()
    )
    for delayed_message in delayed_messages:
        try:
            delivery_time = datetime.datetime(
                year=delayed_message.year,
                month=delayed_message.month,
                day=delayed_message.day,
                hour=delayed_message.hour,
                minute=delayed_message.minute,
                tzinfo=MSC,
            )
        except (TypeError, ValueError):
            logger.error(
                "Discarding delayed message %s with an invalid delivery time",
                delayed_message.id,
            )
            db_sess.delete(delayed_message)
            continue
        if delivery_time > now:
            continue
        try:
            recipient = await bot.fetch_user(delayed_message.to_user.user_id)
            await recipient.send(
                f"Сообщение от <@{delayed_message.from_user.user_id}>\n"
                f">>> {delayed_message.message}"
            )
        except discord.HTTPException:
            logger.exception("Unable to deliver delayed message %s", delayed_message.id)
            continue
        db_sess.delete(delayed_message)
        db_sess.commit()


async def on_voice_state_update(
    member: discord.Member,
    before: discord.VoiceState,
    after: discord.VoiceState,
    db_sess: Session,
    private_channels: dict[int, tuple[int, int]],
    private_channels_list: set[tuple[int, int]],
) -> None:
    """Create personal voice channels and remove them when they become empty.

    Args:
        member: Member whose voice state changed.
        before: Previous voice state.
        after: New voice state.
        db_sess: Active SQLAlchemy session.
        private_channels: Owner-to-channel mapping for live private channels.
        private_channels_list: Set of live private channel identifiers.
    """
    if after.channel is not None:
        server = db_sess.query(Server).filter_by(server_id=member.guild.id).first()
        lobby = None
        if server is not None:
            lobby = (
                db_sess.query(Channels)
                .filter_by(
                    server_id=server.id,
                    channel_id=after.channel.id,
                    channel_type=CHANNEL_TYPES["NEW_CHANNEL"],
                )
                .first()
            )
        if lobby is not None:
            existing_key = private_channels.get(member.id)
            if existing_key is not None:
                existing_channel = member.guild.get_channel(existing_key[1])
                if isinstance(existing_channel, discord.VoiceChannel):
                    await member.move_to(existing_channel)
                    return
                private_channels.pop(member.id, None)
                private_channels_list.discard(existing_key)
            new_channel = await create_channel(member, after, db_sess)
            try:
                await member.move_to(new_channel)
            except Exception:
                try:
                    await new_channel.delete()
                except Exception:
                    logger.exception(
                        "Unable to remove private channel after a failed move"
                    )
                raise
            channel_key = (member.guild.id, new_channel.id)
            private_channels[member.id] = channel_key
            private_channels_list.add(channel_key)

    if before.channel is None:
        return
    channel_key = (member.guild.id, before.channel.id)
    if channel_key not in private_channels.values() or before.channel.members:
        return

    owner_id = get_key_by_value(private_channels, channel_key)
    await delete_channel(member, before, owner_id, db_sess)
    if owner_id is not None:
        private_channels.pop(owner_id, None)
    private_channels_list.discard(channel_key)


async def on_guild_channel_delete(
    channel: discord.abc.GuildChannel,
    db_sess: Session,
    private_channels: dict[int, tuple[int, int]],
    private_channels_list: set[tuple[int, int]],
) -> None:
    """Forget runtime and database state for an externally deleted channel.

    Args:
        channel: Deleted Discord guild channel.
        db_sess: Active SQLAlchemy session.
        private_channels: Owner-to-channel mapping for live private channels.
        private_channels_list: Set of live private channel identifiers.
    """
    if not isinstance(channel, discord.VoiceChannel):
        return
    channel_key = (channel.guild.id, channel.id)
    owner_id = get_key_by_value(private_channels, channel_key)
    if owner_id is not None:
        private_channels.pop(owner_id, None)
    private_channels_list.discard(channel_key)

    server = db_sess.query(Server).filter_by(server_id=channel.guild.id).first()
    if owner_id is not None:
        user = db_sess.query(User).filter_by(user_id=owner_id).first()
        if user is not None and server is not None:
            await save_channel_data(channel, user.id, server.id, db_sess)

    if server is None:
        return
    configured_channel = (
        db_sess.query(Channels)
        .filter_by(server_id=server.id, channel_id=channel.id)
        .first()
    )
    if configured_channel is not None:
        db_sess.delete(configured_channel)


def on_stats_update(
    db_sess: Session, unsorted_data: dict[tuple[int, int], int]
) -> None:
    """Merge an in-memory message-count snapshot into the database.

    Args:
        db_sess: Active SQLAlchemy session.
        unsorted_data: Snapshot mapping ``(guild_id, user_id)`` to counts.
    """
    for (server_snowflake, user_snowflake), value in unsorted_data.items():
        server = db_sess.query(Server).filter_by(server_id=server_snowflake).first()
        if server is None:
            server = Server(server_id=server_snowflake)
            db_sess.add(server)
            db_sess.flush()

        user = db_sess.query(User).filter_by(user_id=user_snowflake).first()
        if user is None:
            user = User(user_id=user_snowflake)
            db_sess.add(user)
            db_sess.flush()

        stats = (
            db_sess.query(Stats).filter_by(user_id=user.id, server_id=server.id).first()
        )
        if stats is None:
            db_sess.add(
                Stats(user_id=user.id, server_id=server.id, message_count=value)
            )
        else:
            stats.message_count += value
