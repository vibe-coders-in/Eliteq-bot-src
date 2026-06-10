from __future__ import annotations

import typing as T

if T.TYPE_CHECKING:
    from core import EliteQ

from .scrims import ScrimsSlash

# This is what discord.py looks for when loading extensions
async def setup(bot: EliteQ) -> None:
    """Sets up the slash commands cogs"""
    await bot.add_cog(ScrimsSlash(bot))
    print(f"Added ScrimsSlash cog with commands: {[cmd.name for cmd in ScrimsSlash(bot).get_app_commands()]}")
