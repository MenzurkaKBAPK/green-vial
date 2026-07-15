"""Shared Discord bot helpers and the custom bot client."""

import logging
import re
from enum import Enum
from html.parser import HTMLParser
from typing import Any

import requests
from config import DISCORD_GUILD_ID
from data.channel_settings import ChannelSettings
from data.servers import Server
from data.users import User
from discord.ext import commands
from discord.member import Member, VoiceState
from sqlalchemy.orm import Session

import discord

logger = logging.getLogger(__name__)


class EmissionStatus(Enum):
    """Describe the validated state of the external emission tracker."""

    ACTIVE = "active"
    INACTIVE = "inactive"
    UNKNOWN = "unknown"


class HtmlToDict(HTMLParser):
    """Convert the simple emission-status HTML hierarchy into nested mappings."""

    def __init__(self, *, convert_charrefs: bool = True) -> None:
        """Initialize the parser and its current tag stack.

        Args:
            convert_charrefs: Whether HTML character references are converted.
        """
        super().__init__(convert_charrefs=convert_charrefs)
        self.data: dict[str, Any] = {}
        self.tags: list[str] = []

    def data_reset(self) -> None:
        """Clear all data collected during the previous parse."""
        self.data = {}
        self.tags = []

    def _current_node(self) -> dict[str, Any]:
        """Return the mapping represented by the current tag stack.

        Returns:
            Nested mapping for the currently open element.
        """
        node = self.data
        for tag in self.tags:
            node = node[tag]
        return node

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Record an opening tag that participates in the document hierarchy.

        Args:
            tag: Lowercase HTML tag name.
            attrs: Attribute pairs supplied by :class:`HTMLParser`.
        """
        del attrs
        if tag in {"meta", "link", "img", "br", "input"}:
            return
        node = self._current_node() if self.tags else self.data
        node.setdefault(tag, {})
        self.tags.append(tag)

    def handle_endtag(self, tag: str) -> None:
        """Close the current tag when the HTML nesting is balanced.

        Args:
            tag: Lowercase HTML tag name.
        """
        if self.tags and self.tags[-1] == tag:
            self.tags.pop()

    def handle_data(self, html_data: str) -> None:
        """Append non-empty text to the current HTML node.

        Args:
            html_data: Raw text between HTML tags.
        """
        text = html_data.strip()
        if not text:
            return
        node = self._current_node() if self.tags else self.data
        node.setdefault("data", []).append(text)

    def feed(self, data: str) -> dict[str, Any]:
        """Parse one HTML document from a clean state.

        Args:
            data: HTML document text.

        Returns:
            Nested mapping containing parsed tags and text nodes.
        """
        self.data_reset()
        super().feed(data)
        return self.data


class Bot(commands.Bot):
    """Discord bot client that synchronizes guild commands once per process."""

    def __init__(self, **kwargs: Any) -> None:
        """Initialize the Discord command client.

        Args:
            **kwargs: Keyword arguments accepted by :class:`commands.Bot`.
        """
        super().__init__(**kwargs)
        self.synced = False

    async def on_ready(self) -> None:
        """Synchronize configured guild commands and log the connected user."""
        if not self.synced:
            guild = discord.Object(id=DISCORD_GUILD_ID)
            await self.tree.sync(guild=guild)
            self.synced = True
        logger.info("Logged in as %s", self.user)


def get_emission_info() -> EmissionStatus:
    """Read and validate the state reported by the STALCRAFT tracker.

    Returns:
        ``ACTIVE`` or ``INACTIVE`` for a recognized page, and ``UNKNOWN`` for
        network failures or an unrecognized page structure.
    """
    try:
        response = requests.get(
            "https://last-emission-stalcraft.vercel.app/RU", timeout=10
        )
        response.raise_for_status()
        data = HtmlToDict().feed(response.text)
        emission_info = data["html"]["body"]["div"]["body"]["main"]["article"]
        risk_text = emission_info.get("h4", {}).get("data", [])
        if not risk_text or not all(isinstance(text, str) for text in risk_text):
            logger.warning("Emission status page has no recognized status heading")
            return EmissionStatus.UNKNOWN
        normalized_text = " ".join(risk_text).casefold()
        if "risk level" in normalized_text:
            return EmissionStatus.INACTIVE
        if "emission" in normalized_text:
            if re.search(r"\b(inactive|ended|over)\b", normalized_text):
                return EmissionStatus.INACTIVE
            if re.search(r"\b(active|progress|started)\b", normalized_text):
                return EmissionStatus.ACTIVE
        logger.warning("Emission status page has an unrecognized status heading")
        return EmissionStatus.UNKNOWN
    except (requests.RequestException, AttributeError, KeyError, TypeError):
        logger.exception("Unable to read emission status")
        return EmissionStatus.UNKNOWN


def get_key_by_value(mapping: dict[Any, Any], search_value: Any) -> Any | None:
    """Find the first mapping key associated with a value.

    Args:
        mapping: Mapping to inspect.
        search_value: Value to locate.

    Returns:
        Matching key, or ``None`` when the value is absent.
    """
    return next((key for key, value in mapping.items() if value == search_value), None)


async def create_channel(
    member: Member, voice_state: VoiceState, db_sess: Session
) -> discord.VoiceChannel:
    """Create and restore a member's private voice channel.

    Args:
        member: Member who entered the creation lobby.
        voice_state: Voice state containing the lobby and its category.
        db_sess: Active SQLAlchemy session.

    Returns:
        Newly created Discord voice channel.

    Raises:
        ValueError: If the voice state has no source channel.
    """
    if voice_state.channel is None:
        raise ValueError("Voice state does not contain a channel")

    server = db_sess.query(Server).filter_by(server_id=member.guild.id).first()
    if server is None:
        server = Server(server_id=member.guild.id)
        db_sess.add(server)
        db_sess.flush()

    user = db_sess.query(User).filter_by(user_id=member.id).first()
    if user is None:
        user = User(user_id=member.id)
        db_sess.add(user)
        db_sess.flush()

    settings = (
        db_sess.query(ChannelSettings)
        .filter_by(server_id=server.id, user_id=user.id)
        .first()
    )
    if settings is None:
        settings = ChannelSettings(
            user_id=user.id,
            server_id=server.id,
            name=f"{member.display_name}'s channel",
            permissions={},
        )
        db_sess.add(settings)

    channel = await member.guild.create_voice_channel(
        name=settings.name or f"{member.display_name}'s channel",
        category=voice_state.channel.category,
    )

    try:
        permissions = dict(settings.permissions or {})
        member_key = f"member/{member.id}"
        permissions.setdefault(member_key, {}).update(
            manage_channels=True,
            read_messages=True,
            manage_roles=True,
        )

        overwrites = channel.overwrites
        roles = {role.id: role for role in await member.guild.fetch_roles()}
        for target_key, values in permissions.items():
            target_type, raw_id = target_key.split("/", maxsplit=1)
            target_id = int(raw_id)
            target = (
                roles.get(target_id)
                if target_type == "role"
                else member.guild.get_member(target_id)
            )
            if target is None and target_type == "member":
                try:
                    target = await member.guild.fetch_member(target_id)
                except discord.NotFound:
                    continue
            if target is None:
                continue
            overwrite = overwrites.get(target, discord.PermissionOverwrite())
            overwrite.update(**values)
            overwrites[target] = overwrite

        await channel.edit(overwrites=overwrites)
    except Exception:
        try:
            await channel.delete()
        except Exception:
            logger.exception("Unable to remove an incompletely configured channel")
        raise
    return channel


async def delete_channel(
    member: Member,
    voice_state: VoiceState,
    owner_id: int | None,
    db_sess: Session,
) -> None:
    """Persist an owner's settings and delete an empty private channel.

    Args:
        member: Member whose guild contains the channel.
        voice_state: Voice state containing the channel to delete.
        owner_id: External Discord ID of the private-channel owner.
        db_sess: Active SQLAlchemy session.
    """
    if voice_state.channel is None:
        return
    if owner_id is not None:
        user = db_sess.query(User).filter_by(user_id=owner_id).first()
        server = db_sess.query(Server).filter_by(server_id=member.guild.id).first()
        if user is not None and server is not None:
            await save_channel_data(
                channel=voice_state.channel,
                user_id=user.id,
                guild_id=server.id,
                db_sess=db_sess,
            )
            db_sess.commit()
    await voice_state.channel.delete()


async def save_channel_data(
    channel: discord.VoiceChannel,
    user_id: int,
    guild_id: int,
    db_sess: Session,
) -> None:
    """Persist a private channel's name and permission overwrites as JSON.

    Args:
        channel: Discord voice channel being removed.
        user_id: Internal database ID of the owner.
        guild_id: Internal database ID of the server.
        db_sess: Active SQLAlchemy session.
    """
    permissions: dict[str, dict[str, bool | None]] = {}
    for target, overwrite in channel.overwrites.items():
        target_type = "role" if isinstance(target, discord.Role) else "member"
        permissions[f"{target_type}/{target.id}"] = dict(overwrite)

    settings = (
        db_sess.query(ChannelSettings)
        .filter_by(user_id=user_id, server_id=guild_id)
        .first()
    )
    if settings is None:
        settings = ChannelSettings(user_id=user_id, server_id=guild_id)
        db_sess.add(settings)
    settings.name = channel.name
    settings.permissions = permissions
