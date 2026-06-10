from tortoise import fields
from models import BaseDbModel

class Ticket(BaseDbModel):
    class Meta:
        table = "tickets"
    
    id = fields.BigIntField(pk=True, index=True)
    guild_id = fields.BigIntField(index=True)
    panel_channel_id = fields.BigIntField(index=True)
    category_id = fields.BigIntField()  # Category where tickets will be created
    transcript_channel_id = fields.BigIntField()  # Channel for ticket transcripts
    support_role_id = fields.BigIntField()  # Role to ping for tickets
    panel_message = fields.TextField(default="Need help? Open a ticket and our support team will assist you.")
    message_id = fields.BigIntField(null=True)
    ping_support = fields.BooleanField(default=True)  # Whether to ping support role
    ticket_open_message = fields.TextField(default="Thank you for creating a ticket. Our support team will assist you shortly.")
    
    # New fields for storing full embed data
    open_embed_title = fields.TextField(null=True)
    open_embed_color = fields.IntField(default=0x5865F2)
    open_embed_thumbnail = fields.TextField(null=True)
    open_embed_image = fields.TextField(null=True)
    open_embed_footer = fields.TextField(null=True)
    open_embed_footer_icon = fields.TextField(null=True)
    
    def __str__(self):
        return f"{self.panel_channel_id}"
        
    @property
    def panel_channel(self):
        return self.bot.get_channel(self.panel_channel_id)
        
    @property
    def category(self):
        return self.bot.get_channel(self.category_id)
        
    @property
    def transcript_channel(self):
        return self.bot.get_channel(self.transcript_channel_id)
        
    @property
    def support_role(self):
        guild = self.bot.get_guild(self.guild_id)
        if guild:
            return guild.get_role(self.support_role_id)
        return None