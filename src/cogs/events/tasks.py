from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core import EliteQ

from discord.ext import tasks

import config
from core import Cog


class QuoTasks(Cog):
    def __init__(self, bot: EliteQ):
        self.bot = bot
        self.insert_guilds.start()

    @tasks.loop(count=1)
    async def insert_guilds(self):
        query = """
            INSERT INTO guild_data
            (guild_id, prefix, color, footer, dashboard_access)
            VALUES ($1, $2, $3, $4, FALSE)
            ON CONFLICT (guild_id) DO NOTHING
        """
        
        # Ensure that footer (config.FOOTER) is not None or empty
        footer = str(config.FOOTER) if config.FOOTER else "Default Footer Text"  # Fallback value for footer

        for guild in self.bot.guilds:
            await self.bot.db.execute(
                query,
                guild.id,  # Guild ID as integer
                str(config.PREFIX),  # Prefix as string
                str(config.COLOR),   # Color as string
                footer,  # Ensure footer is a valid string
            )

    @insert_guilds.before_loop
    async def before_loops(self):
        await self.bot.wait_until_ready()
        await self.bot.db.execute(
            """CREATE TABLE IF NOT EXISTS guild_data (
                guild_id BIGINT PRIMARY KEY,
                prefix TEXT,
                color TEXT,
                footer TEXT NOT NULL,  # Ensure footer cannot be NULL
                dashboard_access BOOLEAN DEFAULT FALSE
            )"""
        )
        await self.bot.db.execute(
            """CREATE TABLE IF NOT EXISTS user_data (
                user_id BIGINT PRIMARY KEY,
                guild_id BIGINT,
                is_voter BOOLEAN DEFAULT FALSE,
                is_premium BOOLEAN DEFAULT FALSE,
                notified BOOLEAN DEFAULT FALSE,
                FOREIGN KEY (guild_id) REFERENCES guild_data(guild_id) ON DELETE CASCADE
            )"""
        )