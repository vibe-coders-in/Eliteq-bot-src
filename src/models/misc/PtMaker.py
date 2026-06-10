from __future__ import annotations

import typing as T

if T.TYPE_CHECKING:
    from core import EliteQ

from tortoise import fields
from tortoise.exceptions import DoesNotExist

from models import BaseDbModel

__all__ = ("PtMaker",)


class PtMaker(BaseDbModel):
    class Meta:
        table = "pt_maker"

    id = fields.BigIntField(pk=True, generated=True)
    guild_id = fields.BigIntField()
    user_id = fields.BigIntField()
    channel_id = fields.BigIntField(null=True)
    message_id = fields.BigIntField(null=True)
    
    # Status tracking
    slotlist_submitted = fields.BooleanField(default=False)
    lobby_submitted = fields.BooleanField(default=False)
    results_submitted = fields.BooleanField(default=False)
    
    # Stored data
    slotlist_data = fields.JSONField(default=dict)
    lobby_data = fields.JSONField(default=dict)  
    results_data = fields.JSONField(default=dict)
    combined_data = fields.JSONField(default=dict)
    
    created_at = fields.DatetimeField(auto_now_add=True)
    updated_at = fields.DatetimeField(auto_now=True)
    
    @classmethod
    async def create_slotlist(cls, guild_id: int, user_id: int, slotlist_data: dict, 
                           channel_id: int = None, message_id: int = None) -> PtMaker:
        """Create a new slotlist record"""
        return await cls.create(
            guild_id=guild_id,
            user_id=user_id,
            slotlist_data=slotlist_data,
            channel_id=channel_id,
            message_id=message_id,
            slotlist_submitted=True
        )
        
    @classmethod
    async def get_user_slotlists(cls, user_id: int, limit: int = 5) -> T.List[PtMaker]:
        """Get the most recent slotlists for a user"""
        return await cls.filter(user_id=user_id).order_by("-created_at").limit(limit)