from __future__ import annotations
import typing

if typing.TYPE_CHECKING:
    from core import EliteQ

import discord
from core import Cog


class LogEvents(Cog):
    def __init__(self, bot: EliteQ) -> None:
        self.bot = bot
        # self.guild_log = discord.Webhook.from_url(self.bot.config.GUILD_LOGS, session=self.bot.session)

    @Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        if not guild:
            return  # during bot startup sometimes

        # Insert or update DB entries for this guild
        try:
            async with self.bot.db.acquire() as conn:
                # Insert into guild_data, default is_premium False
                await conn.execute(
                    """
                    INSERT INTO guild_data (guild_id, is_premium)
                    VALUES ($1, FALSE)
                    ON CONFLICT (guild_id) DO NOTHING
                    """,
                    guild.id,
                )

                # Insert or update guild_config with latest name/icon
                await conn.execute(
                    """
                    INSERT INTO guild_config (guild_id, name, icon)
                    VALUES ($1, $2, $3)
                    ON CONFLICT (guild_id) DO UPDATE
                    SET name = EXCLUDED.name,
                        icon = EXCLUDED.icon
                    """,
                    guild.id,
                    guild.name,
                    guild.icon,
                )
            print(f"Inserted/Updated guild {guild.name} ({guild.id}) in DB after join")
        except Exception as e:
            print(f"Error updating DB for guild join: {e}")

        # Optional: send log message to webhook (if enabled)
        # await self.guild_log.send(...)
