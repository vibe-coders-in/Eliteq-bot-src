# models/guild.py

import discord
from tortoise import fields

import config
from models import BaseDbModel

_dict = {"embed": [], "scrims": [], "tourney": [], "slotm": []}


class Guild(BaseDbModel):
    class Meta:
        table = "guild_data"

    guild_id = fields.BigIntField(pk=True, index=True)

    prefix = fields.CharField(default="e", max_length=5)
    embed_color = fields.IntField(default=65459, null=True)
    embed_footer = fields.TextField(default=config.FOOTER)
    
    # Additional fields matching DB columns
    color = fields.IntField(default=65459, null=True)
    footer = fields.TextField(default=config.FOOTER, null=True)

    tag_enabled_for_everyone = fields.BooleanField(default=True)

    is_premium = fields.BooleanField(default=False)
    made_premium_by = fields.BigIntField(null=True)
    premium_end_time = fields.DatetimeField(null=True)
    premium_notified = fields.BooleanField(default=False)

    public_profile = fields.BooleanField(default=True)

    private_channel = fields.BigIntField(null=True)

    dashboard_access = fields.JSONField(default=_dict)

    @property
    def _guild(self) -> discord.Guild:
        return self.bot.get_guild(self.guild_id)

    @property
    def private_ch(self) -> discord.TextChannel | None:
        if (g := self._guild) is not None and self.private_channel:
            return g.get_channel(self.private_channel)

    @property
    def booster(self) -> discord.User | None:
        if self.made_premium_by:
            return self.bot.get_user(self.made_premium_by)
