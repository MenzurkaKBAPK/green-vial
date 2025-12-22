"""Discord bot entry point, command registration, and background scheduler."""

import asyncio
import datetime
import logging
import logging.handlers
import time
from pathlib import Path

import commands.admin as admin
import commands.slash as slash
import errors.errors as errors
import events.events as events
from config import (
    DATABASE_URL,
    DISCORD_GUILD_ID,
    DISCORD_OWNER_ID,
    DISCORD_TOKEN,
    EMISSION_CHANNEL_ID,
    LOGGING_LEVEL,
)
from data import db_session
from data.bootstrap import ensure_owner
from discord.ext import commands
from methods import Bot, get_emission_info

import discord
from discord import app_commands


def configure_logging() -> None:
    """Configure rotating UTF-8 logs for the Discord client."""
    log_dir = Path("logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("discord")
    logger.setLevel(LOGGING_LEVEL)
    logging.getLogger("discord.http").setLevel(LOGGING_LEVEL)
    if any(
        isinstance(handler, logging.handlers.RotatingFileHandler)
        for handler in logger.handlers
    ):
        return
    handler = logging.handlers.RotatingFileHandler(
        filename=log_dir / "discord.log",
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
    logger.addHandler(handler)


configure_logging()
logger = logging.getLogger(__name__)

intents = discord.Intents.all()
client = Bot(command_prefix="!", intents=intents)
COMMAND_GUILD = discord.Object(id=DISCORD_GUILD_ID)

emission_active = False
unsorted_data: dict[tuple[int, int], int] = {}
private_channels: dict[int, tuple[int, int]] = {}
private_channels_list: set[tuple[int, int]] = set()


@client.command()
async def ping(ctx: commands.Context) -> None:
    """Delegate the prefix health check using a short-lived DB session.

    Args:
        ctx: Discord command context.
    """
    with db_session.session_scope() as session:
        await admin.ping(ctx, session)


@client.command()
async def sync(ctx: commands.Context) -> None:
    """Delegate application-command synchronization.

    Args:
        ctx: Discord command context.
    """
    with db_session.session_scope() as session:
        await admin.sync(ctx, session, client)


@client.command()
async def give_permissions(
    ctx: commands.Context,
    target_user: discord.Member,
    perm_level: int | str,
) -> None:
    """Delegate assignment of application permission levels.

    Args:
        ctx: Discord command context.
        target_user: Member receiving the level.
        perm_level: Permission tier to assign.
    """
    with db_session.session_scope() as session:
        await admin.give_permissions(ctx, target_user, perm_level, session)


@client.command()
async def remove_permissions(
    ctx: commands.Context, target_user: discord.Member
) -> None:
    """Delegate removal of a member's application permissions.

    Args:
        ctx: Discord command context.
        target_user: Member whose level should be removed.
    """
    with db_session.session_scope() as session:
        await admin.remove_permissions(ctx, target_user, session)


@client.command()
@commands.has_guild_permissions(administrator=True)
async def add_new_channel(ctx: commands.Context, channel_link: str) -> None:
    """Delegate registration of a private-channel creation lobby.

    Args:
        ctx: Discord command context.
        channel_link: Canonical Discord channel URL.
    """
    with db_session.session_scope() as session:
        await admin.add_new_channel(ctx, channel_link, session, client)


@add_new_channel.error
async def add_new_channel_error(ctx: commands.Context, error: Exception) -> None:
    """Delegate errors from lobby registration.

    Args:
        ctx: Discord command context.
        error: Command invocation exception.
    """
    await errors.add_new_channel_error(ctx, error)


@client.command()
@commands.has_guild_permissions(administrator=True)
async def remove_new_channel(ctx: commands.Context, channel_link: str) -> None:
    """Delegate removal of a private-channel creation lobby.

    Args:
        ctx: Discord command context.
        channel_link: Canonical Discord channel URL.
    """
    with db_session.session_scope() as session:
        await admin.remove_new_channel(ctx, channel_link, session, client)


@remove_new_channel.error
async def remove_new_channel_error(ctx: commands.Context, error: Exception) -> None:
    """Delegate errors from lobby removal.

    Args:
        ctx: Discord command context.
        error: Command invocation exception.
    """
    await errors.remove_new_channel_error(ctx, error)


@client.command()
async def употребить(ctx: commands.Context) -> None:
    """Delegate the permission-protected legacy joke command.

    Args:
        ctx: Discord command context.
    """
    with db_session.session_scope() as session:
        await admin.употребить(ctx, session)


@client.tree.command(
    name="пинг",
    description="Звенькнуть по боту",
    guild=COMMAND_GUILD,
)
async def slash_ping(interaction: discord.Interaction) -> None:
    """Delegate the application-command health check.

    Args:
        interaction: Discord application-command interaction.
    """
    await slash.slash_ping(interaction)


@client.tree.command(
    name="gpt",
    description="Сделать запрос в Яндекс GPT",
    guild=COMMAND_GUILD,
)
@app_commands.describe(message="Сообщение боту")
@app_commands.rename(message="сообщение")
async def gpt_command(inter: discord.Interaction, message: str) -> None:
    """Delegate a standard Yandex GPT request.

    Args:
        inter: Discord application-command interaction.
        message: User prompt.
    """
    await slash.gpt_command(inter, message)


@client.tree.command(
    name="гэпэтэ",
    description="Шуточный запрос в Яндекс GPT",
    guild=COMMAND_GUILD,
)
@app_commands.describe(message="Сообщение боту")
@app_commands.rename(message="сообщение")
async def gepete_command(inter: discord.Interaction, message: str) -> None:
    """Delegate the legacy joke Yandex GPT request.

    Args:
        inter: Discord application-command interaction.
        message: User prompt.
    """
    await slash.gepete_command(inter, message)


@client.tree.command(
    name="отправить-через",
    description="Отправить сообщение через заданный промежуток",
    guild=COMMAND_GUILD,
)
@app_commands.describe(
    message="Сообщение для отправки",
    to="Пользователь-получатель",
    delay="Задержка перед отправкой",
)
@app_commands.rename(message="сообщение", to="кому", delay="задержка")
async def delayed_sending(
    inter: discord.Interaction, message: str, to: str, delay: str
) -> None:
    """Delegate scheduling relative to the current time.

    Args:
        inter: Discord application-command interaction.
        message: Text to deliver.
        to: Recipient mention.
        delay: Relative day/hour/minute delay.
    """
    with db_session.session_scope() as session:
        await slash.delayed_sending(inter, message, to, delay, session)


@client.tree.command(
    name="отправить",
    description="Отправить сообщение в заданное время",
    guild=COMMAND_GUILD,
)
@app_commands.describe(
    message="Сообщение для отправки",
    to="Пользователь-получатель",
    date_time="Дата и время отправки",
)
@app_commands.rename(message="сообщение", to="кому", date_time="дата-время")
async def scheduled_sending(
    inter: discord.Interaction, message: str, to: str, date_time: str
) -> None:
    """Delegate scheduling for an absolute Moscow date and time.

    Args:
        inter: Discord application-command interaction.
        message: Text to deliver.
        to: Recipient mention.
        date_time: Target date and time.
    """
    with db_session.session_scope() as session:
        await slash.scheduled_sending(inter, message, to, date_time, session)


@client.event
async def on_message(msg: discord.Message) -> None:
    """Handle a Discord message with all required dependencies.

    Args:
        msg: Incoming Discord message.
    """
    with db_session.session_scope() as session:
        await events.on_message(msg, client, unsorted_data, session)


async def on_emission_update(bot: Bot) -> None:
    """Check emission status and notify only on an inactive-to-active edge.

    Args:
        bot: Running Discord bot.
    """
    global emission_active
    is_active = await asyncio.to_thread(get_emission_info)
    if not is_active:
        emission_active = False
        return
    if emission_active:
        return
    channel = bot.get_channel(EMISSION_CHANNEL_ID)
    if channel is None:
        logger.warning("Emission channel %s is unavailable", EMISSION_CHANNEL_ID)
        return
    await channel.send("@everyone emission!")
    emission_active = True


async def on_send_dms(bot: Bot) -> None:
    """Deliver due direct messages in one transaction.

    Args:
        bot: Running Discord bot.
    """
    with db_session.session_scope() as session:
        await events.on_send_dms(bot, session)


@client.event
async def on_voice_state_update(
    member: discord.Member,
    before: discord.VoiceState,
    after: discord.VoiceState,
) -> None:
    """Delegate a voice-state transition using an isolated transaction.

    Args:
        member: Member whose state changed.
        before: Previous voice state.
        after: New voice state.
    """
    with db_session.session_scope() as session:
        await events.on_voice_state_update(
            member,
            before,
            after,
            session,
            private_channels,
            private_channels_list,
        )


@client.event
async def on_guild_channel_delete(channel: discord.abc.GuildChannel) -> None:
    """Delegate cleanup after an externally deleted guild channel.

    Args:
        channel: Deleted Discord channel.
    """
    with db_session.session_scope() as session:
        await events.on_guild_channel_delete(
            channel, session, private_channels, private_channels_list
        )


def persist_stats() -> None:
    """Persist and remove the current message-count snapshot atomically."""
    snapshot = dict(unsorted_data)
    if not snapshot:
        return
    with db_session.session_scope() as session:
        events.on_stats_update(session, snapshot)
    for key, persisted_count in snapshot.items():
        current_count = unsorted_data.get(key, 0)
        remaining = current_count - persisted_count
        if remaining > 0:
            unsorted_data[key] = remaining
        else:
            unsorted_data.pop(key, None)


async def scheduler_loop() -> None:
    """Run periodic bot jobs on the Discord event loop without extra threads."""
    await client.wait_until_ready()
    last_emission_check = 0.0
    last_minute: datetime.datetime | None = None
    while not client.is_closed():
        try:
            monotonic_now = time.monotonic()
            if monotonic_now - last_emission_check >= 45:
                await on_emission_update(client)
                last_emission_check = monotonic_now

            current_minute = datetime.datetime.now().replace(second=0, microsecond=0)
            if current_minute != last_minute:
                await on_send_dms(client)
                persist_stats()
                last_minute = current_minute
        except Exception:
            logger.exception("Background scheduler iteration failed")
        await asyncio.sleep(1)


async def run_bot() -> None:
    """Run the Discord client and its scheduler until disconnected.

    Raises:
        RuntimeError: If the Discord token is absent.
    """
    if not DISCORD_TOKEN:
        raise RuntimeError("DISCORD_TOKEN is required")
    async with client:
        scheduler = asyncio.create_task(scheduler_loop(), name="bot-scheduler")
        try:
            await client.start(DISCORD_TOKEN)
        finally:
            scheduler.cancel()
            await asyncio.gather(scheduler, return_exceptions=True)


def main() -> None:
    """Initialize the PostgreSQL schema and start the Discord bot process."""
    db_session.global_init(DATABASE_URL)
    try:
        with db_session.session_scope() as session:
            ensure_owner(DISCORD_OWNER_ID, session)
        asyncio.run(run_bot())
    finally:
        db_session.dispose()


if __name__ == "__main__":
    main()
