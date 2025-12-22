"""Discord command error handlers."""

import logging

from discord.ext import commands

logger = logging.getLogger(__name__)


async def add_new_channel_error(ctx: commands.Context, error: Exception) -> None:
    """Report failures raised by the channel-registration command.

    Args:
        ctx: Discord command context.
        error: Exception raised while invoking the command.
    """
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("У вас недостаточно прав для выполнения этой команды.")
    else:
        logger.error("add_new_channel failed: %s", error)
        await ctx.send("Не удалось добавить канал из-за внутренней ошибки.")


async def remove_new_channel_error(ctx: commands.Context, error: Exception) -> None:
    """Report failures raised by the channel-removal command.

    Args:
        ctx: Discord command context.
        error: Exception raised while invoking the command.
    """
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("У вас недостаточно прав для выполнения этой команды.")
    else:
        logger.error("remove_new_channel failed: %s", error)
        await ctx.send("Не удалось удалить канал из-за внутренней ошибки.")
