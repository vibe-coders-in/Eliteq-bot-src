from tortoise import fields
from models import BaseDbModel
import datetime

class Aidp(BaseDbModel):
    class Meta:
        table = "aidp"

    id = fields.BigIntField(pk=True, index=True)
    guild_id = fields.BigIntField(index=True)
    channel_id = fields.BigIntField(index=True)
    panel_message = fields.TextField(default="Default aidp panel message")
    template = fields.TextField(default="Default aidp template")
    message_id = fields.BigIntField(null=True)
    daily_usage = fields.IntField(default=0)  # Track daily usage
    last_reset = fields.DatetimeField(null=True)  # When the counter was last reset
    
    def __str__(self):
        return f"{self.channel_id}"
        
    @property
    def channel(self):
        return self.bot.get_channel(self.channel_id)
    
    async def increment_usage(self):
        """Increment usage counter, reset if it's a new day"""
        now = datetime.datetime.utcnow()
        
        # If last_reset is None or it's a different day, reset counter
        if not self.last_reset or (now.date() != self.last_reset.date()):
            self.daily_usage = 1
            self.last_reset = now
        else:
            self.daily_usage += 1
            
        await self.save()
        return self.daily_usage