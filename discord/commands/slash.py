"""Discord application-command implementations."""

import asyncio
import datetime
import re

from data.delayed_messages import DelayedMessage
from data.users import User
from sqlalchemy.orm import Session
from yagpt_request import yagpt_interact

import discord

MSC = datetime.timezone(datetime.timedelta(hours=3))
MENTION_PATTERN = re.compile(r"<@!?(\d{17,20})>")
DELAY_PATTERN = re.compile(
    r"(?:(\d+)d)?\s*(?:(\d+)h)?\s*(?:(\d+)m)?",
    re.IGNORECASE,
)
MAX_DELAYED_MESSAGE_LENGTH = 1800
MAX_DISCORD_MESSAGE_LENGTH = 2000
MAX_SCHEDULE_DELAY = datetime.timedelta(days=3650)


def _parse_mention(value: str) -> int | None:
    """Extract a Discord user snowflake from a mention.

    Args:
        value: Mention in ``<@id>`` or ``<@!id>`` form.

    Returns:
        The numeric Discord ID, or ``None`` for invalid text.
    """
    match = MENTION_PATTERN.fullmatch(value.strip())
    return int(match.group(1)) if match else None


def _parse_delay(value: str) -> datetime.timedelta | None:
    """Parse a compact day/hour/minute delay.

    Args:
        value: Delay such as ``2d 3h 15m``.

    Returns:
        Parsed non-zero delay, or ``None`` for invalid input.
    """
    match = DELAY_PATTERN.fullmatch(value.strip())
    if match is None or not any(match.groups()):
        return None
    try:
        days, hours, minutes = (int(part or 0) for part in match.groups())
        delay = datetime.timedelta(days=days, hours=hours, minutes=minutes)
    except (OverflowError, ValueError):
        return None
    if datetime.timedelta(0) < delay <= MAX_SCHEDULE_DELAY:
        return delay
    return None


def _parse_datetime(
    value: str, now: datetime.datetime | None = None
) -> datetime.datetime | None:
    """Parse a Moscow-time delivery date in one of the documented formats.

    Args:
        value: ``HH:MM``, ``DD.MM HH:MM``, or ``DD.MM.YYYY HH:MM``.
        now: Reference time used for omitted date components.

    Returns:
        A timezone-aware delivery time, or ``None`` for invalid/past input.
    """
    current = now or datetime.datetime.now(MSC)
    parts = value.strip().split()
    if len(parts) == 1:
        date_part = None
        time_part = parts[0]
    elif len(parts) == 2:
        date_part, time_part = parts
    else:
        return None

    try:
        hour, minute = (
            int(part) for part in time_part.split("." if "." in time_part else ":")
        )
        if date_part is None:
            day, month, year = current.day, current.month, current.year
        else:
            date_values = [int(part) for part in date_part.split(".")]
            if len(date_values) == 2:
                day, month = date_values
                year = current.year
            elif len(date_values) == 3:
                day, month, year = date_values
            else:
                return None
        result = datetime.datetime(year, month, day, hour, minute, tzinfo=MSC)
    except (TypeError, ValueError):
        return None

    if date_part is None and result <= current:
        result += datetime.timedelta(days=1)
    return result if result > current else None


def _get_or_create_user(discord_user_id: int, db_sess: Session) -> User:
    """Return a persisted user for an external Discord identifier.

    Args:
        discord_user_id: External Discord user snowflake.
        db_sess: Active SQLAlchemy session.

    Returns:
        Existing or newly flushed user model.
    """
    user = db_sess.query(User).filter_by(user_id=discord_user_id).first()
    if user is None:
        user = User(user_id=discord_user_id)
        db_sess.add(user)
        db_sess.flush()
    return user


def _ceil_to_minute(value: datetime.datetime) -> datetime.datetime:
    """Round a timestamp up to the storage model's minute precision.

    Args:
        value: Exact delivery timestamp.

    Returns:
        The same minute when exact, otherwise the start of the next minute.
    """
    rounded = value.replace(second=0, microsecond=0)
    if value == rounded:
        return rounded
    return rounded + datetime.timedelta(minutes=1)


def _is_valid_delayed_message(message: str) -> bool:
    """Return whether a scheduled message can fit in a prefixed Discord DM.

    Args:
        message: User-provided direct-message body.

    Returns:
        ``True`` for a non-empty body within the safe delivery limit.
    """
    return 0 < len(message) <= MAX_DELAYED_MESSAGE_LENGTH


def _split_discord_message(message: str) -> list[str]:
    """Split generated text into chunks accepted by the Discord API.

    Args:
        message: Complete response text.

    Returns:
        One or more chunks no longer than Discord's message limit.
    """
    content = message or "Получен пустой ответ."
    return [
        content[index : index + MAX_DISCORD_MESSAGE_LENGTH]
        for index in range(0, len(content), MAX_DISCORD_MESSAGE_LENGTH)
    ]


def _queue_message(
    from_discord_id: int,
    to_discord_id: int,
    message: str,
    delivery_time: datetime.datetime,
    db_sess: Session,
) -> None:
    """Persist a scheduled direct message using internal foreign keys.

    Args:
        from_discord_id: External sender snowflake.
        to_discord_id: External recipient snowflake.
        message: Message text to deliver.
        delivery_time: Timezone-aware target time.
        db_sess: Active SQLAlchemy session.
    """
    delivery_time = _ceil_to_minute(delivery_time)
    from_user = _get_or_create_user(from_discord_id, db_sess)
    to_user = _get_or_create_user(to_discord_id, db_sess)
    db_sess.add(
        DelayedMessage(
            from_user_id=from_user.id,
            to_user_id=to_user.id,
            message=message,
            day=delivery_time.day,
            month=delivery_time.month,
            year=delivery_time.year,
            hour=delivery_time.hour,
            minute=delivery_time.minute,
        )
    )


async def slash_ping(interaction: discord.Interaction) -> None:
    """Reply to the slash-command health check.

    Args:
        interaction: Discord application-command interaction.
    """
    await interaction.response.send_message("Звень!", ephemeral=True)


async def gpt_command(inter: discord.Interaction, message: str) -> None:
    """Send a prompt to Yandex GPT without blocking the Discord event loop.

    Args:
        inter: Discord application-command interaction.
        message: User prompt.
    """
    await inter.response.defer()
    answer = await asyncio.to_thread(yagpt_interact, message)
    for chunk in _split_discord_message(answer):
        await inter.followup.send(chunk, ephemeral=False)


async def gepete_command(inter: discord.Interaction, message: str) -> None:
    """Send a prompt and apply the legacy joke substitutions to the answer.

    Args:
        inter: Discord application-command interaction.
        message: User prompt.
    """
    await inter.response.defer()
    answer = await asyncio.to_thread(yagpt_interact, message)
    answer = (
        answer.replace("мечи", "члены")
        .replace("Мечи", "Члены")
        .replace("меч", "член")
        .replace("Меч", "Член")
    )
    for chunk in _split_discord_message(answer):
        await inter.followup.send(chunk, ephemeral=False)


async def delayed_sending(
    inter: discord.Interaction,
    message: str,
    to: str,
    delay: str,
    db_sess: Session,
) -> None:
    """Schedule a direct message after a relative delay.

    Args:
        inter: Discord application-command interaction.
        message: Text to deliver.
        to: Recipient mention.
        delay: Relative delay in day/hour/minute form.
        db_sess: Active SQLAlchemy session.
    """
    await inter.response.defer(ephemeral=True)
    if not _is_valid_delayed_message(message):
        await inter.followup.send(
            f"Сообщение должно содержать от 1 до {MAX_DELAYED_MESSAGE_LENGTH} "
            "символов.",
            ephemeral=True,
        )
        return
    parsed_delay = _parse_delay(delay)
    if parsed_delay is None:
        await inter.followup.send(
            "Задержка должна иметь формат `0d 0h 0m`, быть больше нуля "
            "и не превышать 3650 дней.",
            ephemeral=True,
        )
        return
    recipient_id = _parse_mention(to)
    if recipient_id is None:
        await inter.followup.send(
            f"В поле **кому** упомяните пользователя, например <@{inter.user.id}>.",
            ephemeral=True,
        )
        return
    if inter.guild is None or inter.guild.get_member(recipient_id) is None:
        await inter.followup.send("Пользователь не найден на сервере.", ephemeral=True)
        return

    _queue_message(
        inter.user.id,
        recipient_id,
        message,
        datetime.datetime.now(MSC) + parsed_delay,
        db_sess,
    )
    db_sess.commit()
    await inter.followup.send("Сообщение запланировано. Динь!", ephemeral=True)


async def scheduled_sending(
    inter: discord.Interaction,
    message: str,
    to: str,
    date_time: str,
    db_sess: Session,
) -> None:
    """Schedule a direct message for an absolute Moscow date and time.

    Args:
        inter: Discord application-command interaction.
        message: Text to deliver.
        to: Recipient mention.
        date_time: Moscow time in a supported format.
        db_sess: Active SQLAlchemy session.
    """
    await inter.response.defer(ephemeral=True)
    if not _is_valid_delayed_message(message):
        await inter.followup.send(
            f"Сообщение должно содержать от 1 до {MAX_DELAYED_MESSAGE_LENGTH} "
            "символов.",
            ephemeral=True,
        )
        return
    delivery_time = _parse_datetime(date_time)
    if delivery_time is None:
        await inter.followup.send(
            "Дата должна быть будущей и иметь формат `HH:MM`, "
            "`DD.MM HH:MM` или `DD.MM.YYYY HH:MM` (МСК).",
            ephemeral=True,
        )
        return
    recipient_id = _parse_mention(to)
    if recipient_id is None:
        await inter.followup.send(
            f"В поле **кому** упомяните пользователя, например <@{inter.user.id}>.",
            ephemeral=True,
        )
        return
    if inter.guild is None or inter.guild.get_member(recipient_id) is None:
        await inter.followup.send("Пользователь не найден на сервере.", ephemeral=True)
        return

    _queue_message(
        inter.user.id,
        recipient_id,
        message,
        delivery_time,
        db_sess,
    )
    db_sess.commit()
    await inter.followup.send("Сообщение запланировано. Динь!", ephemeral=True)
