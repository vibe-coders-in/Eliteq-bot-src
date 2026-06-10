from tortoise import fields, models
from models.helpers import ArrayField

class User(models.Model):
    class Meta:
        table = "user_data"

    user_id = fields.BigIntField(pk=True, index=True)
    is_premium = fields.BooleanField(default=False, index=True)
    premium_expire_time = fields.DatetimeField(null=True)
    made_premium = ArrayField(fields.BigIntField(), default=list)  # Default to an empty list
    premiums = fields.IntField(default=0)
    premium_notified = fields.BooleanField(default=False)
    public_profile = fields.BooleanField(default=True)
    money = fields.IntField(default=0)

    # Ensure `made_premium` is never None
    @classmethod
    async def create(cls, **kwargs):
        # Ensure made_premium is never None
        if 'made_premium' not in kwargs:
            kwargs['made_premium'] = []
        elif kwargs['made_premium'] is None:
            kwargs['made_premium'] = []
        
        return await super().create(**kwargs)

    async def save(self, *args, **kwargs):
        # Ensure made_premium is never None
        if self.made_premium is None:
            self.made_premium = []
        return await super().save(*args, **kwargs)

    # Optional: Validate the data before saving
    def clean(self):
        # Ensure `made_premium` is never None
        if self.made_premium is None:
            self.made_premium = []
