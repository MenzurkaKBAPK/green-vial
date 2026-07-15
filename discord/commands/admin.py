"""Administrative Discord prefix-command implementations."""

import re

from config import CHANNEL_TYPES, DISCORD_GUILD_ID, PERMISSION_LEVELS, PERMISSIONS
from data.channels import Channels
from data.permissions import UserPermissions
from data.servers import Server
from data.users import User
from discord.ext import commands
from methods import Bot
from sqlalchemy.orm import Session

import discord

CHANNEL_LINK_PATTERN = re.compile(
    r"https://discord\.com/channels/(\d{17,20})/(\d{17,20})"
)


def _get_user_permissions(
    discord_user_id: int, db_sess: Session
) -> UserPermissions | None:
    """Find application permissions assigned to a Discord user.

    Args:
        discord_user_id: External Discord user identifier.
        db_sess: Active SQLAlchemy session.

    Returns:
        The permission record, or ``None`` when the user has no record.
    """
    return (
        db_sess.query(UserPermissions)
        .join(User)
        .filter(User.user_id == discord_user_id)
        .first()
    )


def _parse_channel_link(channel_link: str) -> tuple[int, int] | None:
    """Extract server and channel snowflakes from a canonical Discord URL.

    Args:
        channel_link: URL copied from Discord.

    Returns:
        A ``(server_id, channel_id)`` tuple, or ``None`` for an invalid URL.
    """
    match = CHANNEL_LINK_PATTERN.fullmatch(channel_link.strip())
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


async def ping(ctx: commands.Context, db_sess: Session) -> None:
    """Reply to an authorized user with a health-check response.

    Args:
        ctx: Discord command context.
        db_sess: Active SQLAlchemy session.
    """
    if _get_user_permissions(ctx.author.id, db_sess) is not None:
        await ctx.reply("pong")


async def give_permissions(
    ctx: commands.Context,
    target_user: discord.Member,
    perm_level: int | str,
    db_sess: Session,
) -> None:
    """Assign a permission level that is below the caller's own level.

    Args:
        ctx: Discord command context.
        target_user: Member whose application permissions should change.
        perm_level: Numeric permission tier to assign.
        db_sess: Active SQLAlchemy session.
    """
    actor_permissions = _get_user_permissions(ctx.author.id, db_sess)
    if actor_permissions is None:
        return

    actor_level = actor_permissions.permission_level
    role, allowed_actions = PERMISSION_LEVELS.get(actor_level, ("Unknown", []))
    if PERMISSIONS["GIVE_PERMISSION"] not in allowed_actions:
        return

    try:
        requested_level = int(perm_level)
    except (TypeError, ValueError):
        await ctx.reply("Уровень полномочий должен быть целым числом.")
        return

    if requested_level not in PERMISSION_LEVELS:
        await ctx.reply("Такого уровня полномочий не существует.")
        return
    if requested_level <= actor_level:
        await ctx.reply(
            "Недостаточно полномочий: "
            f"{role} не может выдать {PERMISSION_LEVELS[requested_level][0]}"
        )
        return

    target = db_sess.query(User).filter_by(user_id=target_user.id).first()
    if target is None:
        target = User(user_id=target_user.id)
        db_sess.add(target)
        db_sess.flush()

    target_permissions = (
        db_sess.query(UserPermissions).filter_by(user_id=target.id).first()
    )
    if (
        target_permissions is not None
        and target_permissions.permission_level <= actor_level
    ):
        await ctx.reply(
            "Нельзя изменять полномочия пользователя вашего уровня или выше."
        )
        return

    if target_permissions is None:
        target_permissions = UserPermissions(user_id=target.id)
        db_sess.add(target_permissions)
    target_permissions.permission_level = requested_level
    db_sess.commit()
    await ctx.reply("Полномочия обновлены.")


async def remove_permissions(
    ctx: commands.Context,
    target_user: discord.Member,
    db_sess: Session,
) -> None:
    """Remove a lower-ranked member's application permissions.

    Args:
        ctx: Discord command context.
        target_user: Member whose application permissions should be removed.
        db_sess: Active SQLAlchemy session.
    """
    actor_permissions = _get_user_permissions(ctx.author.id, db_sess)
    if actor_permissions is None:
        return

    actor_level = actor_permissions.permission_level
    role, allowed_actions = PERMISSION_LEVELS.get(actor_level, ("Unknown", []))
    if PERMISSIONS["REMOVE_PERMISSIONS"] not in allowed_actions:
        return

    target_permissions = _get_user_permissions(target_user.id, db_sess)
    if target_permissions is None:
        await ctx.reply("У пользователя нет полномочий.")
        return
    if actor_level >= target_permissions.permission_level:
        target_role = PERMISSION_LEVELS.get(
            target_permissions.permission_level, ("Unknown", [])
        )[0]
        await ctx.reply(f"Недостаточно полномочий: {role} не может снять {target_role}")
        return

    db_sess.delete(target_permissions)
    db_sess.commit()
    await ctx.reply("Полномочия отозваны.")


async def add_new_channel(
    ctx: commands.Context,
    channel_link: str,
    db_sess: Session,
    client: Bot,
) -> None:
    """Register a voice channel as a private-channel creation lobby.

    Args:
        ctx: Discord command context.
        channel_link: Canonical Discord channel URL.
        db_sess: Active SQLAlchemy session.
        client: Running Discord bot.
    """
    identifiers = _parse_channel_link(channel_link)
    if identifiers is None:
        await ctx.reply(
            "Ссылка не соответствует шаблону "
            "`https://discord.com/channels/000000000000000000/"
            "000000000000000000`"
        )
        return

    server_snowflake, channel_snowflake = identifiers
    if ctx.guild is None or ctx.guild.id != server_snowflake:
        await ctx.reply("Можно добавить канал только с текущего сервера.")
        return

    guild = client.get_guild(server_snowflake) or await client.fetch_guild(
        server_snowflake
    )
    voice_channel = await guild.fetch_channel(channel_snowflake)
    if not isinstance(voice_channel, discord.VoiceChannel):
        await ctx.reply("Указанный канал не является голосовым.")
        return

    bot_member = guild.me or await guild.fetch_member(ctx.bot.user.id)
    if not voice_channel.permissions_for(bot_member).move_members:
        await ctx.reply("У бота нет права перемещать участников из этого канала.")
        return

    server = db_sess.query(Server).filter_by(server_id=server_snowflake).first()
    if server is None:
        server = Server(server_id=server_snowflake)
        db_sess.add(server)
        db_sess.flush()

    existing = (
        db_sess.query(Channels)
        .filter_by(server_id=server.id, channel_id=channel_snowflake)
        .first()
    )
    if existing is not None:
        await ctx.reply("Канал уже зарегистрирован.")
        return

    db_sess.add(
        Channels(
            server_id=server.id,
            channel_id=channel_snowflake,
            channel_type=CHANNEL_TYPES["NEW_CHANNEL"],
        )
    )
    db_sess.commit()
    await ctx.reply("Канал зарегистрирован для создания личных комнат.")


async def remove_new_channel(
    ctx: commands.Context,
    channel_link: str,
    db_sess: Session,
    client: Bot,
) -> None:
    """Stop using a voice channel as a private-channel creation lobby.

    Args:
        ctx: Discord command context.
        channel_link: Canonical Discord channel URL.
        db_sess: Active SQLAlchemy session.
        client: Running Discord bot.
    """
    del client  # Kept in the public signature for command-wrapper compatibility.
    identifiers = _parse_channel_link(channel_link)
    if identifiers is None:
        await ctx.reply("Некорректная ссылка на Discord-канал.")
        return

    server_snowflake, channel_snowflake = identifiers
    if ctx.guild is None or ctx.guild.id != server_snowflake:
        await ctx.reply("Можно удалить настройку только для текущего сервера.")
        return

    server = db_sess.query(Server).filter_by(server_id=server_snowflake).first()
    channel = None
    if server is not None:
        channel = (
            db_sess.query(Channels)
            .filter_by(server_id=server.id, channel_id=channel_snowflake)
            .first()
        )
    if channel is None:
        await ctx.reply("Канал не зарегистрирован в базе.")
        return

    db_sess.delete(channel)
    db_sess.commit()
    await ctx.reply("Канал больше не используется для создания личных комнат.")


async def sync(ctx: commands.Context, db_sess: Session, client: Bot) -> None:
    """Synchronize application commands for an authorized user.

    Args:
        ctx: Discord command context.
        db_sess: Active SQLAlchemy session.
        client: Running Discord bot.
    """
    user_permissions = _get_user_permissions(ctx.author.id, db_sess)
    if user_permissions is None:
        return
    allowed_actions = PERMISSION_LEVELS.get(
        user_permissions.permission_level, ("Unknown", [])
    )[1]
    if PERMISSIONS["SYNC"] not in allowed_actions:
        return
    await client.tree.sync(guild=discord.Object(id=DISCORD_GUILD_ID))
    await ctx.send("Синхронизация произведена.")


async def употребить(ctx: commands.Context, db_sess: Session) -> None:
    """Send the legacy joke response for users allowed to invoke it.

    Args:
        ctx: Discord command context.
        db_sess: Active SQLAlchemy session.
    """
    user_permissions = _get_user_permissions(ctx.author.id, db_sess)
    if user_permissions is None:
        return
    allowed_actions = PERMISSION_LEVELS.get(
        user_permissions.permission_level, ("Unknown", [])
    )[1]
    if PERMISSIONS["DRUGS"] in allowed_actions:
        await ctx.send(f"<@{ctx.author.id}> употребил 3 кг кокаина одним вдохом")
