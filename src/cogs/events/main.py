# cogs/main_events.py

from __future__ import annotations

import typing
from collections import defaultdict
import re
from contextlib import suppress

import discord

import config
from constants import random_greeting
from core import Cog, Context, cooldown
from models import Guild

if typing.TYPE_CHECKING:
    from core import EliteQ


class MentionLimits(defaultdict):
    def __missing__(self, key):
        limiter = cooldown.EliteQRatelimiter(2, 12)
        self[key] = limiter
        return limiter


class MainEvents(Cog, name="Main Events"):
    def __init__(self, bot: EliteQ) -> None:
        self.bot = bot
        self.mentions_limiter = MentionLimits()

    @Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        with suppress(AttributeError):
            defaults = {
                "prefix": "e",
                "embed_color": None,
                "embed_footer": config.FOOTER,
                "color": None,
                "footer": config.FOOTER,
                "tag_enabled_for_everyone": True,
                "is_premium": False,
                "made_premium_by": None,
                "premium_end_time": None,
                "premium_notified": False,
                "public_profile": True,
                "private_channel": None,
                "dashboard_access": {"embed": [], "scrims": [], "tourney": [], "slotm": []},
            }

            # Create or get Guild DB entry
            guild_obj, created = await Guild.get_or_create(guild_id=guild.id, defaults=defaults)

            # If you want to update name/icon in another model/table, add here
            # e.g. await GuildConfig.update_or_create(...)

            # Update cache with guild info
            self.bot.cache.guild_data[guild.id] = {
                "prefix": guild_obj.prefix,
                "color": guild_obj.embed_color or self.bot.color,
                "footer": guild_obj.embed_footer or config.FOOTER,
            }

            # Start chunking members for cache
            self.bot.loop.create_task(guild.chunk())

            print(f"Guild {guild.name} ({guild.id}) added and cached")

    @Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return

        # Respond to bot mention with prefix info and greeting
        if re.match(f"^<@!?{self.bot.user.id}>$", message.content):
            if self.mentions_limiter[message.author].is_ratelimited(message.author):
                return

            ctx: Context = await self.bot.get_context(message)
            self.bot.dispatch("mention", ctx)

    @Cog.listener()
    async def on_mention(self, ctx: Context) -> None:
        prefix: str = self.bot.cache.guild_data.get(ctx.guild.id, {}).get("prefix", "e")
        await ctx.send(
            f"{random_greeting()} You seem lost. Are you?\n"
            f"Current prefix for this server is: `{prefix}`.\n\nUse it like: `{prefix}help`"
        )
