import asyncio
import io
import os
from ast import literal_eval as leval
from contextlib import suppress
from datetime import timedelta
from pathlib import Path
from typing import List, Optional

import discord
import humanize
from aiocache import cached
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
from tortoise import fields, models

import utils
from constants import AutocleanType, Day, EsportsLog, EsportsRole
from core import Context
from models import BaseDbModel
from models.helpers import *
from utils import discord_timestamp, plural, truncate_string


class Scrim(BaseDbModel):
    class Meta:
        table = "sm.scrims"

    id = fields.BigIntField(pk=True, index=True)
    guild_id = fields.BigIntField()
    name = fields.TextField(default="EliteQ-Scrims")
    registration_channel_id = fields.BigIntField(index=True)
    slotlist_channel_id = fields.BigIntField()
    slotlist_message_id = fields.BigIntField(null=True)
    role_id = fields.BigIntField(null=True)
    required_mentions = fields.IntField(default=4)
    start_from = fields.IntField(default=1)
    available_slots = ArrayField(fields.IntField(), default=list)
    total_slots = fields.IntField()
    host_id = fields.BigIntField()
    open_time = fields.DatetimeField()
    opened_at = fields.DatetimeField(null=True)
    closed_at = fields.DatetimeField(null=True)

    autoclean = ArrayField(fields.CharEnumField(AutocleanType), default=lambda: list(AutocleanType))
    autoclean_done = fields.BooleanField(default=False)
    autoclean_time = fields.DatetimeField(null=True)

    autoslotlist = fields.BooleanField(default=True)
    ping_role_id = fields.BigIntField(null=True)
    multiregister = fields.BooleanField(default=False)
    stoggle = fields.BooleanField(default=True)
    open_role_id = fields.BigIntField(null=True)
    autodelete_rejects = fields.BooleanField(default=False)
    autodelete_extras = fields.BooleanField(default=True)
    teamname_compulsion = fields.BooleanField(default=False)

    time_elapsed = fields.CharField(null=True, max_length=100)
    show_time_elapsed = fields.BooleanField(default=True)

    open_days = ArrayField(fields.CharEnumField(Day), default=lambda: list(Day))
    slotlist_format = fields.JSONField(default=dict)  #!str > jsonb

    no_duplicate_name = fields.BooleanField(default=False)

    open_message = fields.JSONField(default=dict)
    close_message = fields.JSONField(default=dict)
    banlog_channel_id = fields.BigIntField(null=True)

    match_time = fields.DatetimeField(null=True)

    emojis = fields.JSONField(default=dict)  #!new
    cdn = fields.JSONField(default={"status": False, "countdown": 3, "msg": {}})  #!new

    required_lines = fields.SmallIntField(default=0)
    allow_duplicate_tags = fields.BooleanField(default=True)
    # require_drop_location = fields.BooleanField(default=False)
    drop_locations = fields.JSONField(default=dict)
    drop_assignments = fields.JSONField(default=dict)  # Store team drop location assignments

    assigned_slots: fields.ManyToManyRelation["AssignedSlot"] = fields.ManyToManyField("models.AssignedSlot")
    reserved_slots: fields.ManyToManyRelation["ReservedSlot"] = fields.ManyToManyField("models.ReservedSlot")
    banned_teams: fields.ManyToManyRelation["BannedTeam"] = fields.ManyToManyField("models.BannedTeam")
    slot_reminders: fields.ManyToManyRelation["ScrimsSlotReminder"] = fields.ManyToManyField("models.ScrimsSlotReminder")

    def __str__(self):
        return f"{getattr(self.registration_channel,'mention','deleted-channel')} (ID: {self.id})"

    @staticmethod
    def is_ignorable(member: discord.Member) -> bool:
        return "scrims-mod" in (role.name.lower() for role in member.roles)

    @property
    def guild(self) -> Optional[discord.Guild]:
        return self.bot.get_guild(self.guild_id)

    @property
    def role(self):
        if self.guild is not None:
            return self.guild.get_role(self.role_id)

    @property
    def logschan(self):
        if self.guild is not None:
            return discord.utils.get(self.guild.text_channels, name="eliteq-scrims-logs")

    @property
    def modrole(self):
        if self.guild is not None:
            return discord.utils.get(self.guild.roles, name="scrims-mod")

    @property
    def registration_channel(self):
        return self.bot.get_channel(self.registration_channel_id)

    @property
    def banlog_channel(self):
        return self.bot.get_channel(self.banlog_channel_id)

    @property
    def slotlist_channel(self):
        return self.bot.get_channel(self.slotlist_channel_id)

    @property
    def host(self):
        if self.guild is not None:
            return self.guild.get_member(self.host_id)

        return self.bot.get_user(self.host_id)

    @property
    def check_emoji(self):
        return self.emojis.get("tick", "✅")

    @property
    def cross_emoji(self):
        return self.emojis.get("cross", "❌")

    @property
    def available_to_reserve(self):
        """
        gives a range obj of available slots to reserve.
        this isn't true because some slots might be already reserved , we will sort them later
        """
        return range(self.start_from, self.total_slots + self.start_from)

    @property
    def opened(self):
        if self.opened_at is None:
            return False

        if self.closed_at is not None:
            return self.closed_at < self.opened_at

        return True

    @property
    def closed(self):
        return not self.opened

    @property
    def ping_role(self):
        if self.guild is not None:
            return self.guild.get_role(self.ping_role_id)

    @property
    def open_role(self):
        if self.guild is not None:
            if self.open_role_id is not None:
                return self.guild.get_role(self.open_role_id)
            return self.guild.default_role

    @property  # what? you think its useless , i know :)
    def toggle(self):
        return self.stoggle

    @property
    def teams_registered(self):  # This should be awaited
        return self.assigned_slots.order_by("num")

    async def reserved_user_ids(self):
        return (i.user_id for i in await self.reserved_slots.all())

    async def banned_user_ids(self):
        return (i.user_id for i in await self.banned_teams.all())

    async def cleaned_slots(self) -> List["AssignedSlot"]:
        slots = await self.assigned_slots.order_by("num")

        _list = []
        for _ in {slot.num for slot in slots}:
            _list.append(next(i for i in slots if i.num == _))

        return _list

    async def add_tick(self, msg: discord.Message):
        with suppress(discord.HTTPException):
            await msg.add_reaction(self.check_emoji)
            await msg.author.add_roles(self.role)

    @staticmethod
    def default_slotlist_format():
        return discord.Embed(color=0x5865F2, title=f"<<name>> Slotlist", description="```\n<<slots>>\n```").set_footer(
            text=f"Registration took: <<time_taken>>"
        )

    async def create_slotlist(self):
        _slots = await self.cleaned_slots()

        desc = "\n".join(f"Slot {slot.num:02}  ->  {slot.team_name}" for slot in _slots)

        if len(self.slotlist_format) <= 1:
            text = str(self.default_slotlist_format().to_dict())
        else:
            text = str(self.slotlist_format)

        changes = [
            ("<<name>>", self.name),
            ("<<time_taken>>", self.time_elapsed or "N/A"),
            ("<<open_time>>", discord_timestamp(self.open_time)),
        ]

        for _ in changes:
            text = text.replace(*_)

        embed = discord.Embed.from_dict(leval(text))
        if embed.color == None:
            embed.color = 0x2F3136

        embed.description = embed.description.replace("<<slots>>", desc)

        return embed, self.slotlist_channel

    async def refresh_slotlist_message(self, msg: discord.Message = None):
        embed, channel = await self.create_slotlist()

        with suppress(discord.HTTPException, AttributeError):
            if not msg:
                msg = await self.bot.get_or_fetch_message(channel, self.slotlist_message_id)
                # msg = await channel.fetch_message(self.slotlist_message_id)

            await msg.edit(embed=embed)

    async def send_slotlist(self, channel: discord.TextChannel = None) -> discord.Message:
        from cogs.esports.views.smslotlist.button import SlotlistEditButton

        channel = channel or self.slotlist_channel

        _v = SlotlistEditButton(self.bot, self)
        embed, schannel = await self.create_slotlist()
        _v.message = await channel.send(embed=embed, view=_v)

        if channel == schannel:
            await self.make_changes(slotlist_message_id=_v.message.id)

        return _v.message

    async def dispatch_reminders(self, channel: discord.TextChannel, link: str):
        reminders = await self.slot_reminders.all().order_by("created_at")

        if not reminders:
            return

        _e = discord.Embed(color=0x5865F2, title=f"Slot Available to Claim - {channel.guild.name}", url=link)
        _e.description = f"A slot of {self} is available to claim in {channel.mention}!\nClaim it before anyone else do."

        async for user in self.bot.resolve_member_ids(self.guild, [i.user_id for i in reminders]):
            with suppress(discord.HTTPException):
                await user.send(embed=_e)

        await ScrimsSlotReminder.filter(pk__in=(i.pk for i in reminders)).delete()

    async def ensure_match_timer(self):
        from models import Timer
        from .slotm import ScrimsSlotManager

        if not self.match_time:
            self.match_time = self.bot.current_time.replace(hour=0, minute=0, microsecond=0, second=0)

        _time = self.match_time
        while _time < self.bot.current_time:
            _time = _time + timedelta(hours=24)

        if self.match_time != _time:
            await Scrim.filter(pk=self.pk).update(match_time=_time)

        check = await Timer.filter(event="scrim_match", expires=_time, extra={"args": [], "kwargs": {"scrim_id": self.pk}}).exists()
        if not check:
            await self.bot.reminders.create_timer(_time, "scrim_match", scrim_id=self.pk)

        # Handle multiple slot managers safely
        try:
            # Instead of using the method, directly get all matching slot managers and handle each one
            slot_managers = await ScrimsSlotManager.filter(guild_id=self.guild_id, scrim_ids__contains=self.pk)
            for slotm in slot_managers:
                await slotm.refresh_public_message()
        except Exception as e:
            self.bot.logger.error(f"Error refreshing slot managers for scrim {self.pk}: {e}")

    async def make_changes(self, **kwargs):
        await Scrim.filter(pk=self.pk).update(**kwargs)
        return await self.refresh_from_db()

    async def get_text_slotlist(self):
        _text = f"{self} Slot details:\n\n"
        _slots = await self.cleaned_slots()

        for _ in _slots:
            _text += f"{_.num}. {_.team_name} <@{_.user_id}>\n"

        return _text

    async def ban_slot(self, slot: "AssignedSlot", *, reason, mod: discord.Member, ban_type: str):
        to_ban, scrims = [slot.user_id], [self]

        if ban_type == "2":
            to_ban = [_ for _ in slot.members]

        elif ban_type == "3":
            scrims = await Scrim.filter(guild_id=self.guild_id).order_by("open_time")

        elif ban_type == "4":
            to_ban = [_ for _ in slot.members]
            scrims = await Scrim.filter(guild_id=self.guild_id).order_by("open_time")

        for _ in to_ban:
            for scrim in scrims:
                if _ in await scrim.banned_user_ids():
                    continue

                b = await BannedTeam.create(user_id=_, expires=reason.dt, reason=reason.arg)
                await scrim.banned_teams.add(b)

            if banlog := await BanLog.get_or_none(guild_id=self.guild_id):
                await banlog.log_ban(_, mod, scrims, reason.arg, reason.dt)

            if reason.dt:
                await self.bot.reminders.create_timer(
                    reason.dt,
                    "scrim_ban",
                    scrims=[scrim.id for scrim in scrims],
                    user_id=_,
                    mod=mod.id,
                    reason=reason.arg,
                )

        return f"Banned {utils.plural(to_ban):player|players} from {utils.plural(scrims):scrim|scrims}."

    async def create_slotlist_img(self):
        """
        This is done! Now do whatever you can : )
        """
        slots = await self.teams_registered

        def wrapper():
            font = ImageFont.truetype(str(Path.cwd() / "src" / "data" / "font" / "Ubuntu-Regular.ttf"), 16)
            rects = []

            for slot in slots:
                image = Image.new("RGBA", (290, 30), "#2e2e2e")
                draw = ImageDraw.Draw(image)
                draw.text((10, 5), f"Slot {slot.num:02}  |  {slot.team_name}", font=font, fill="white")
                rects.append(image)

            # We will add 10 slots in a image.
            images = []
            for group in utils.split_list(rects, 10):
                size = (
                    290,
                    len(group) * 40,
                )
                image = Image.new("RGBA", size)
                x = 0
                y = 0

                for rect in group:
                    image.paste(rect, (x, y))
                    y += rect.size[1] + 10

                img_bytes = io.BytesIO()
                image.save(img_bytes, "PNG")
                img_bytes.seek(0)
                images.append(discord.File(img_bytes, "slotlist.png"))

            return images

        return await asyncio.get_event_loop().run_in_executor(
            None, wrapper
        )  # As pillow is blocking, we will process image in executor

    async def reg_open_msg(self):
        reserved_count = await self.reserved_slots.all().count()

        if len(self.open_message) <= 1:
            return discord.Embed(
                color=self.bot.color,
                title="Registration is now open!",
                description=f"📣 **`{self.required_mentions}`** mentions required.\n"
                f"📣 Total slots: **`{self.total_slots}`** [`{reserved_count}` slots reserved]",
            )

        changes = [
            ("<<mentions>>", str(self.required_mentions)),
            ("<<slots>>", str(self.total_slots)),
            ("<<reserved>>", str(reserved_count)),
            ("<<slotlist>>", getattr(self.slotlist_channel, "mention", "Not Found")),
            ("<<multireg>>", "Enabled" if self.multiregister else "Not Enabled"),
            ("<<teamname>>", "Yes" if self.teamname_compulsion else "No"),
            (
                "<<mention_banned>>",
                ", ".join(map(lambda x: getattr(x, "mention", "Left"), map(self.guild.get_member, await self.banned_user_ids()))),
            ),
            (
                "<<mention_reserved>>",
                ", ".join(
                    map(
                        lambda x: getattr(x, "mention", "Left"),
                        map(self.guild.get_member, await self.reserved_user_ids()),
                    )
                ),
            ),
        ]

        text = str(self.open_message)
        for _ in changes:
            text = text.replace(*_)

        return discord.Embed.from_dict(leval(text))

    def reg_close_msg(self):
        if len(self.close_message) <= 1:
            return discord.Embed(color=self.bot.config.COLOR, description="**Registration is now Closed!**")

        changes = [
            ("<<slots>>", str(self.total_slots)),
            ("<<filled>>", str(self.total_slots - len(self.available_slots))),
            ("<<time_taken>>", self.time_elapsed or "N/A"),
            ("<<open_time>>", discord_timestamp(self.open_time)),
        ]

        text = str(self.close_message)
        for _ in changes:
            text = text.replace(*_)

        return discord.Embed.from_dict(leval(text))

    async def setup_logs(self):
        _reason = "Created for scrims management."

        guild = self.guild

        if not (scrims_mod := self.modrole):
            scrims_mod = await guild.create_role(name="scrims-mod", color=self.bot.color, reason=_reason)

        overwrite = self.registration_channel.overwrites_for(guild.default_role)
        overwrite.update(read_messages=True, send_messages=True, read_message_history=True)
        await self.registration_channel.set_permissions(scrims_mod, overwrite=overwrite)

        if (scrims_log_channel := self.logschan) is None:
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(read_messages=False),
                guild.me: discord.PermissionOverwrite(read_messages=True),
                scrims_mod: discord.PermissionOverwrite(read_messages=True),
            }
            scrims_log_channel = await guild.create_text_channel(
                name="eliteq-scrims-logs",
                overwrites=overwrites,
                reason=_reason,
                topic="**DO NOT RENAME THIS CHANNEL**",
            )

            note = await scrims_log_channel.send(
                embed=discord.Embed(
                    description=f"If events related to scrims i.e opening registrations or adding roles, "
                    f"etc are triggered, then they will be logged in this channel. "
                    f"Also I have created {scrims_mod.mention}, you can give that role to your "
                    f"scrims-moderators. User with {scrims_mod.mention} can also send messages in "
                    f"registration channels and they won't be considered as scrims-registration.\n\n"
                    f"`Note`: **Do not rename this channel.**",
                    color=0x5865F2,
                )
            )
            await note.pin()

    async def full_delete(self):
        from .slotm import ScrimsSlotManager

        _id = self.pk
        self.bot.cache.scrim_channels.discard(self.registration_channel_id)

        slotm = await ScrimsSlotManager.filter(guild_id=self.guild_id, scrim_ids__contains=self.pk)
        await ScrimsSlotManager.filter(pk__in=[_.pk for _ in slotm]).update(scrim_ids=ArrayRemove("scrim_ids", _id))

        _d = await self.assigned_slots.all()
        await AssignedSlot.filter(pk__in=[_.pk for _ in _d]).delete()
        _r = await self.slot_reminders.all()
        await ScrimsSlotReminder.filter(pk__in=[_.pk for _ in _r]).delete()
        _re = await self.reserved_slots.all()
        await ReservedSlot.filter(pk__in=[_.pk for _ in _re]).delete()
        await self.delete()

    async def confirm_all_scrims(self, ctx: Context, **kwargs):
        if not await Scrim.scrim_count(ctx.guild.id) > 1:
            return

        prompt = await ctx.prompt("Do you want to apply these changes to all scrims in this server?")
        if not prompt:
            return await ctx.simple("Alright, this scrim only.", 4)

        await Scrim.filter(guild_id=ctx.guild.id).update(**kwargs)
        await ctx.simple("This change was applied to all your scrims.", 4)

    async def close_registration(self):
        from cogs.esports.helpers.utils import toggle_channel, wait_and_purge
        from .slotm import ScrimsSlotManager

        closed_at = self.bot.current_time
        registration_channel = self.registration_channel
        open_role = self.open_role

        self.time_elapsed = humanize.precisedelta(closed_at - self.opened_at)
        await self.make_changes(opened_at=None, time_elapsed=self.time_elapsed, closed_at=closed_at)

        channel_update = await toggle_channel(registration_channel, open_role, False)
        _e = self.reg_close_msg()
        await registration_channel.send(embed=_e)

        self.bot.dispatch("scrim_log", EsportsLog.closed, self, permission_updated=channel_update)

        registered = await self.teams_registered

        if self.autoslotlist and registered:
            await self.send_slotlist()
            
            # Get today's day name
            today = self.bot.current_time.strftime('%A')
            
            # Check if drop location exists for today
            if today in self.drop_locations:
                maps = self.drop_locations[today].split(", ")
                
                # Send separate embed for each map with a delay between them
                for i, map_name in enumerate(maps):
                    # Create map-specific drops list
                    map_drops = []
                    if map_name == "Erangel":
                        map_drops = ["Pochinki", "School", "Rozhok", "Yasnaya Polyana", "Georgo contcontainer","Georgo city","Georgo north city", "Hospital", 
                                   "Novorepnoye", "Ferry Pier", "Mylta", "Mylta Power", "Lipovka", "Shelter", 
                                   "Mansion", "Prison", "Farm", "Primorsk", "Gatka", "Severny", "Shooting Range", 
                                   "Stalber", "Quarry", "Military Base", "Zharki","Kameshki","Ruins"]
                    elif map_name == "Miramar":
                        map_drops = ["Pecado", "Hacienda del Patrón", "San Martin", "El Pozo", "Los Leones", 
                                   "Chumacera", "Graveyard", "Water Treatment", "Minas Generales", "Power Grid", 
                                   "Impala", "Puerto Paraiso", "Valle del Mar", "Monte Nuevo", "La Cobreria", 
                                   "Campo Militar", "Ladrillera", "Minas Del Valle", "Trailer Park", "Cruz del Valle", 
                                   "Torre Ahumada", "Tierra Bronca", "Junkyard", "El Azahar", "La Bendita",
                                   "Minas Del Sur", "Partona", "Ruins", "Ceater Fields"]
                    elif map_name == "Sanhok":
                        map_drops = ["Bootcamp", "Paradise Resort", "Pai Nan", "Camp Alpha", "Camp Bravo", 
                                   "Camp Charlie", "Ruins", "Quarry", "Docks", "Mongnai", "Tambang", "Lakawi", 
                                   "Sahmee", "Cave", "Bhan", "Kampong", "Tat Mok", "Khao", "Ha Tinh",
                                   "Na kham", "Ban Tai"]
                    elif map_name == "Vikendi":
                        map_drops = ["Castle", "Cosmodrome", "Cement Factory", "Villa", "Podvosto", "Tovar", 
                                   "Dino Park", "Dobro Mesto", "Volnova", "Krichas", "Abbey", "Trevno", 
                                   "Movatra", "Cantra", "Peshkova", "Hot Springs", "Malnar", "Vihar", "Coal Mine", 
                                   "Jabava", "Mount Kreznic", "Winery", "Goroka"]
                    
                    # Add a small delay between sending maps to prevent race conditions
                    if i > 0:
                        await asyncio.sleep(1.5)
                        
                    await self.send_drop_location_embed(registration_channel, map_name, map_drops, today)

        if self.autodelete_extras:
            msg_ids = (i.message_id for i in registered)

            check = lambda x: all((not x.pinned, not x.reactions, not x.embeds, not x.author == self.bot.user, not x.id in msg_ids))
            self.bot.loop.create_task(wait_and_purge(registration_channel, check=check, wait_for=60))

        slotm = await ScrimsSlotManager.get_or_none(guild_id=self.guild_id, scrim_ids__contains=self.id)
        if slotm:
            await slotm.refresh_public_message()

    async def __add_role_to_reserved_users(self, member_ids: set[int]):
        role = discord.Object(id=self.role_id)
        async for member in self.bot.resolve_member_ids(self.guild, member_ids):
            try:
                if not member._roles.has(role.id):
                    await member.add_roles(role, reason=f"Reserved Slot [{self.pk}]")
                    await asyncio.sleep(0.2)
            except discord.HTTPException:
                continue

    async def start_registration(self):
        from cogs.esports.helpers.utils import (
            available_to_reserve,
            scrim_work_role,
            toggle_channel,
        )

        oldslots = await self.assigned_slots
        await AssignedSlot.filter(id__in=(slot.id for slot in oldslots)).delete()
        await self.assigned_slots.clear()
        
        # Reset drop assignments when registration reopens
        # Store today's day for logging
        today = self.bot.current_time.strftime('%A')
        
        # Log the reset if there are assignments to clear
        if self.drop_assignments:
            print(f"Resetting all drop assignments for scrim {self.id} for {today} as registration is reopening")
            with open("map_updates.log", "a") as log_file:
                log_file.write(f"[{self.bot.current_time}] RESET: All drop assignments for scrim {self.id} cleared when reopening registration\n")
                
        # Clear drop assignments
        await self.make_changes(drop_assignments={})

        # here we insert a list of slots we can give for the registration.
        await self.bot.db.execute(
            """
            UPDATE public."sm.scrims" SET available_slots = $1 WHERE id = $2
            """,
            await available_to_reserve(self),
            self.id,
        )

        reserved_slots = await self.reserved_slots.all().order_by("num")
        reserved_user_ids = {slot.user_id for slot in reserved_slots if slot.user_id is not None}

        for slot in reserved_slots:
            assinged_slot = await AssignedSlot.create(
                num=slot.num,
                user_id=slot.user_id,
                team_name=slot.team_name,
                jump_url=None,
            )

            await self.assigned_slots.add(assinged_slot)

        self.bot.loop.create_task(self.__add_role_to_reserved_users(reserved_user_ids))

        await Scrim.filter(pk=self.id).update(
            opened_at=self.bot.current_time,
            closed_at=None,
            slotlist_message_id=None,
        )
        self.bot.loop.create_task(self.ensure_match_timer())
        await asyncio.sleep(0.2)

        # Opening Channel for Normal Janta
        registration_channel = self.registration_channel
        open_role = self.open_role

        # check if countdown is on

        # if self.cdn.get("status", False):
        #     ...

        _e = await self.reg_open_msg()

        await registration_channel.send(
            content=scrim_work_role(self, EsportsRole.ping),
            embed=_e,
            allowed_mentions=discord.AllowedMentions(roles=True, everyone=True),
        )

        self.bot.cache.scrim_channels.add(registration_channel.id)

        await toggle_channel(registration_channel, open_role, True)
        self.bot.dispatch("scrim_log", EsportsLog.open, self)

    @staticmethod
    async def show_selector(*args, **kwargs):
        """
        :param: ctx: Context
        :param: scrims: List[Scrim]
        :param: placeholder:str
        :param: multi:bool=True
        """
        from cogs.esports.views.scrims.selector import prompt_selector

        return await prompt_selector(*args, **kwargs)

    async def scrim_posi(self):
        from cogs.esports.views.scrims.selector import scrim_position

        return await scrim_position(self.pk, self.guild_id)

    @staticmethod
    @cached(ttl=60 * 2)
    async def scrim_count(guild_id: int):
        return await Scrim.filter(guild_id=guild_id).count()

    async def check_fake_tags(self, message: discord.Message):
        query = """
        SELECT *
            FROM PUBLIC."sm.scrims_sm.assigned_slots" AS ASSIGNED_SLOT
            INNER JOIN PUBLIC."sm.assigned_slots" AS SLOTS ON SLOTS.ID = ASSIGNED_SLOT.ASSIGNEDSLOT_ID
        WHERE ASSIGNED_SLOT."sm.scrims_id" = $1
        AND $2 && SLOTS.MEMBERS;

        """
        return await self.bot.db.fetch(query, self.id, [i.id for i in message.mentions])

    async def send_drop_location_embed(self, channel, map_name, map_drops, today):
        import os
        from discord.ui import Select, View, Button
        import uuid
        
        # Generate a unique ID for this specific embed/map combination
        unique_map_id = str(uuid.uuid4())[:8]
        
        # Remove duplicates from map_drops
        map_drops = list(dict.fromkeys(map_drops))
        
        de = discord.Embed(
            color=self.bot.config.COLOR,
            title=f"Today's Drop Location ({today})",
            description=f"**{map_name}**"
        )
        
        # Create proper path to map images
        possible_paths = [
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), "src", "maps", f"{map_name}.png"),
            os.path.join(os.getcwd(), "src", "maps", f"{map_name}.png"),
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "maps", f"{map_name}.png"),
            os.path.join("src", "maps", f"{map_name}.png")
        ]
        
        file = None
        for path in possible_paths:
            if os.path.exists(path):
                file = discord.File(path, filename=f"{map_name}.png")
                break
        
        if file:
            de.set_image(url=f"attachment://{map_name}.png")
        
        # Create view with custom class to handle callbacks properly
        class DropLocationView(View):
            def __init__(self, scrim, map_name, *args, **kwargs):
                super().__init__(*args, **kwargs, timeout=None)  # Set timeout to None for persistent view
                self.scrim = scrim
                self.map_name = map_name
            
            async def cancel_callback(self, interaction):
                # Immediately acknowledge the interaction to prevent timeout
                await interaction.response.defer(ephemeral=True)
                
                # Check if user has appropriate permissions or is a team leader
                registered_teams = await self.scrim.assigned_slots.filter(user_id=interaction.user.id)
                is_team_leader = len(registered_teams) > 0
                is_admin = interaction.user.guild_permissions.administrator
                is_mod = Scrim.is_ignorable(interaction.user)
                
                if not (is_team_leader or is_admin or is_mod):
                    return await interaction.followup.send(
                        "You don't have permission to cancel drop locations.", 
                        ephemeral=True
                    )
                
                # Get fresh data from the database to ensure we have the latest state
                scrim = await Scrim.get(id=self.scrim.id)
                drop_assignments = scrim.drop_assignments or {}
                
                # For team leaders, only allow canceling their own drop
                if is_team_leader and not (is_admin or is_mod):
                    team_slot = registered_teams[0]
                    slot_str = str(team_slot.num)
                    team_name = team_slot.team_name
                    
                    # Check if the team has a drop location assigned for this map
                    if self.map_name in drop_assignments and slot_str in drop_assignments[self.map_name]:
                        # Store the location that was removed for the confirmation message
                        removed_location = drop_assignments[self.map_name][slot_str]
                        
                        # Remove the team's drop location
                        del drop_assignments[self.map_name][slot_str]
                        
                        # Update the database
                        await scrim.make_changes(drop_assignments=drop_assignments)
                        
                        # Log the action
                        print(f"Team {slot_str} ({team_name}) canceled their drop at {removed_location} on {self.map_name}")
                        with open("map_updates.log", "a") as log_file:
                            log_file.write(f"[{scrim.bot.current_time}] CANCELED: Team {slot_str} ({team_name}) - {self.map_name}: {removed_location}\n")
                        
                        # Update the map image to reflect the change
                        try:
                            await self.update_map_after_cancel(interaction, scrim, self.map_name)
                            await interaction.followup.send(
                                f"Your drop location **{removed_location}** for **{self.map_name}** has been canceled.",
                                ephemeral=True
                            )
                        except Exception as e:
                            print(f"Error updating map after cancellation: {e}")
                            import traceback
                            traceback.print_exc()
                            await interaction.followup.send(
                                f"Your drop location was canceled, but there was an issue updating the map. The administrator has been notified.",
                                ephemeral=True
                            )
                    else:
                        await interaction.followup.send(
                            f"You don't have a drop location set for **{self.map_name}**.",
                            ephemeral=True
                        )
                # For admins/mods show a prompt with all teams to select which one to cancel
                elif is_admin or is_mod:
                    # For simplicity in this implementation, admins cancel all drops for the map
                    # A more comprehensive solution would show a dropdown of teams to select from
                    if self.map_name in drop_assignments and drop_assignments[self.map_name]:
                        # Show confirmation prompt
                        confirm_embed = discord.Embed(
                            color=scrim.bot.config.COLOR,
                            title=f"Admin Drop Cancellation",
                            description=f"Are you sure you want to cancel all drop locations for **{self.map_name}**?"
                        )
                        from utils import Prompt
                        prompt = Prompt(interaction.user.id)
                        await interaction.followup.send(embed=confirm_embed, view=prompt, ephemeral=True)
                        await prompt.wait()
                        
                        if prompt.value:
                            # Log what's being removed
                            for team_slot, location in drop_assignments[self.map_name].items():
                                print(f"Admin {interaction.user.name} canceled team {team_slot}'s drop at {location}")
                            
                            # Clear all drop locations for this map
                            drop_assignments[self.map_name] = {}
                            await scrim.make_changes(drop_assignments=drop_assignments)
                            
                            # Update the map
                            await self.update_map_after_cancel(interaction, scrim, self.map_name)
                            
                            await interaction.followup.send(
                                f"All drop locations for **{self.map_name}** have been canceled.",
                                ephemeral=True
                            )
                        else:
                            await interaction.followup.send("Operation canceled.", ephemeral=True)
                    else:
                        await interaction.followup.send(
                            f"There are no drop locations set for **{self.map_name}**.",
                            ephemeral=True
                        )
                
            async def admin_callback(self, interaction):
                
                await interaction.response.defer(ephemeral=True)
                
                # Check if user has appropriate permissions or is a team leader
                is_admin = interaction.user.guild_permissions.administrator
                is_mod = Scrim.is_ignorable(interaction.user)
                
                if not ( is_admin or is_mod):
                    return await interaction.followup.send(
                        "Only administrators can assign drops.", 
                        ephemeral=True
                    )
                # Check if user has admin permissions
                

                # Create the admin view for drops
                admin_view = AdminDropView(self.scrim, self.map_name, timeout=60)
                mod_view = AdminDropView(self.scrim, self.map_name, timeout=60)
                
                # Add location selects
                for i, location_group in enumerate([map_drops[i:i+25] for i in range(0, len(map_drops), 25)]):
                    admin_select = AdminDropSelect(self.scrim, self.map_name, location_group, i, unique_map_id)
                    mod_select = AdminDropSelect(self.scrim, self.map_name, location_group, i, unique_map_id)
                    mod_view.add_item(admin_select)
                    admin_view.add_item(admin_select)
                await interaction.followup.send(
                    "Admin: Please select a drop location to assign:",
                     view=admin_view,
                     ephemeral=True)

            async def update_map_after_cancel(self, interaction, scrim, map_name):
                """Update the map image after canceling drop locations"""
                # Find the map message
                found_message = None
                channel = interaction.channel
                
                # Search through recent messages to find the map message
                async for message in channel.history(limit=50):
                    if message.author.id == scrim.bot.user.id and message.embeds:
                        for embed in message.embeds:
                            if embed.title and f"Today's Drop Location" in embed.title and map_name in embed.description:
                                found_message = message
                                break
                    if found_message:
                        break
                
                if found_message:
                    # Regenerate the map image with current drop assignments
                    import os
                    from PIL import Image, ImageDraw, ImageFont
                    import io
                    
                    # Find the map image
                    possible_paths = [
                        os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), "src", "maps", f"{map_name}.png"),
                        os.path.join(os.getcwd(), "src", "maps", f"{map_name}.png"),
                        os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "maps", f"{map_name}.png"),
                        os.path.join("src", "maps", f"{map_name}.png")
                    ]
                    
                    map_path = None
                    for path in possible_paths:
                        if os.path.exists(path):
                            map_path = path
                            break
                    
                    if not map_path:
                        print(f"Error: Map image for {map_name} not found")
                        return
                    
                    # Get updated drop assignments
                    drop_assignments = scrim.drop_assignments.get(map_name, {})
                    
                    # Process image creation in executor to avoid blocking
                    def process_updated_map():
                        try:
                            # Load clean map image (original without any markers)
                            map_img = Image.open(map_path).convert("RGBA")
                            
                            # Create draw object
                            draw = ImageDraw.Draw(map_img)
                            
                            # Find proper font
                            font_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), 
                                                "src", "data", "font", "Ubuntu-Bold.ttf")
                            if not os.path.exists(font_path):
                                font_path = os.path.join(os.getcwd(), "src", "data", "font", "Ubuntu-Bold.ttf")
                            
                            try:
                                # IMPROVED: Much larger font for better visibility
                                font = ImageFont.truetype(font_path, 150)  # Increased from 100 to 150
                            except IOError:
                                print("Warning: Default font being used as custom font not found")
                                font = ImageFont.load_default()
                
                            # Create temporary transparent layer for shadow effects
                            shadow_layer = Image.new("RGBA", map_img.size, (0, 0, 0, 0))
                            shadow_draw = ImageDraw.Draw(shadow_layer)
                            glow_layer = Image.new("RGBA", map_img.size, (0, 0, 0, 0))
                            glow_draw = ImageDraw.Draw(glow_layer)
                            
                            # Draw all remaining team assignments on the map
                            for team_slot, location in drop_assignments.items():
                                coords = get_location_coordinates(map_name, location)
                                
                                if coords:
                                    x, y = coords
                                    
                                    # IMPROVED: Much larger circle radius for better visibility
                                    circle_radius = 45  # Increased from 25 to 45
                                    
                                    # IMPROVED: More vibrant blue color with full opacity
                                    circle_color = (0, 102, 255, 255)  # Slightly adjusted blue for better visibility
                                    text_color = (255, 255, 255, 255)  # Pure white text
                                        
                                    # IMPROVED: Add outer glow effect to make circle stand out
                                    for radius_offset in range(1, 8):
                                        glow_draw.ellipse(
                                            (x - circle_radius - radius_offset, 
                                             y - circle_radius - radius_offset, 
                                             x + circle_radius + radius_offset, 
                                             y + circle_radius + radius_offset),
                                            fill=(0, 102, 255, 60 - radius_offset * 8)
                                        )
                                    
                                    # IMPROVED: Draw white border circle first
                                    draw.ellipse(
                                        (x - circle_radius - 3, 
                                         y - circle_radius - 3, 
                                         x + circle_radius + 3, 
                                         y + circle_radius + 3),
                                        fill=(255, 255, 255, 255)
                                    )
                                        
                                    # Draw the blue circle
                                    draw.ellipse(
                                        (x - circle_radius, 
                                         y - circle_radius, 
                                         x + circle_radius, 
                                         y + circle_radius),
                                        fill=circle_color
                                    )
                                    
                                    # Draw the text (team slot number)
                                    text = str(team_slot)
                                    
                                    # Get text size to center it
                                    try:
                                        # Increase font size from 36 to 150 to make slot numbers much bigger
                                        if hasattr(draw, 'textbbox'):
                                            # Use the newer method if available
                                            bbox = draw.textbbox((0, 0), text, font=font)
                                            text_width = bbox[2] - bbox[0]
                                            text_height = bbox[3] - bbox[1]
                                        else:
                                            # Fallback to older method
                                            text_width, text_height = draw.textsize(text, font=font)
                                    except:
                                        # Hard fallback
                                        text_width, text_height = 75, 75  # Adjusted for bigger font
                                    
                                    # Calculate text position (centered in circle)
                                    text_x = x - text_width // 2
                                    text_y = y - text_height // 2
                                    
                                    # IMPROVED: Draw text shadow for better readability
                                    for offset_x, offset_y in [(1, 1), (1, -1), (-1, 1), (-1, -1)]:
                                        draw.text(
                                            (text_x + offset_x, text_y + offset_y),
                                            text,
                                            fill=(0, 0, 0, 180),  # Semi-transparent black for shadow
                                            font=font
                                        )
                                    
                                    # Draw the slot number text (white)
                                    draw.text(
                                        (50, 50),
                                        text,
                                        fill=text_color,
                                        font=font
                                    )
                            
                            # Apply glow effect
                            glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=10))
                            map_img = Image.alpha_composite(map_img, glow_layer)
                            
                            # Apply any shadow effects if needed
                            if shadow_layer.getextrema()[3][1] > 0:  # Check if shadow layer has content
                                shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=2))
                                map_img = Image.alpha_composite(map_img, shadow_layer)
                
                            # IMPROVED: Slightly enhance contrast to make markers pop
                            enhancer = ImageEnhance.Contrast(map_img)
                            map_img = enhancer.enhance(1.1)
                            
                            # Save image to bytes
                            img_bytes = io.BytesIO()
                            map_img.save(img_bytes, format="PNG")
                            img_bytes.seek(0)
                            return img_bytes
                            
                        except Exception as e:
                            print(f"Error processing map image: {e}")
                            import traceback
                            traceback.print_exc()
                            return None
                    
                    # Run image processing in thread pool
                    img_bytes = await asyncio.get_event_loop().run_in_executor(None, process_updated_map)
                    if not img_bytes:
                        print("Failed to generate updated map image")
                        return
                    
                    # Update the message with the new image
                    new_file = discord.File(img_bytes, filename=f"{map_name}_updated.png")
                    
                    original_embed = found_message.embeds[0]
                    new_embed = discord.Embed(
                        color=original_embed.color,
                        title=original_embed.title,
                        description=original_embed.description
                    )
                    new_embed.set_image(url=f"attachment://{map_name}_updated.png")
                    
                    # Update the message
                    await found_message.edit(embed=new_embed, attachments=[new_file])
                    print(f"Successfully updated map after cancellation for {map_name}")
                else:
                    print(f"Could not find message with {map_name} map to update after cancel")

        class DropSelect(Select):
            def __init__(self, scrim, map_name, locations, group_idx, unique_id):
                options = []
                for idx, location in enumerate(locations):
                    options.append(discord.SelectOption(
                        label=location,
                        value=f"{location}_{group_idx}_{idx}"  # Make truly unique
                    ))
                
                suffix = f" ({chr(65+group_idx)})" if len([map_drops[i:i+25] for i in range(0, len(map_drops), 25)]) > 1 else ""
                super().__init__(
                    placeholder=f"Select drop location for {map_name}{suffix}",
                    min_values=1, 
                    max_values=1,
                    options=options,
                    custom_id=f"drop_{unique_id}_{map_name}_{group_idx}"
                )
                self.scrim = scrim
                self.map_name = map_name
                
            async def callback(self, interaction):
                try:
                    # Immediately acknowledge the interaction to prevent timeout
                    await interaction.response.defer(ephemeral=True)
                    
                    # Check if the user is a registered team leader in this scrim
                    registered_teams = await self.scrim.assigned_slots.filter(user_id=interaction.user.id)
                    
                    # Check if user is admin - they can assign drops but not select drops themselves
                    is_admin = interaction.user.guild_permissions.administrator
                    is_mod = Scrim.is_ignorable(interaction.user)
                    
                    # If user is admin or mod but not a registered team leader, inform them to use admin button
                    if (is_admin or is_mod) and not registered_teams:
                        return await interaction.followup.send(
                            "As an admin/mod, please use the 'Assign Drop (Admin)' button to assign drops for teams. "
                            "Only registered teams can select their own drops directly.",
                            ephemeral=True
                        )
                    
                    # If the user is not a registered team leader and not a mod/admin
                    if not registered_teams:
                        return await interaction.followup.send(
                            "You are not able to select a drop because you are not registered in this scrim.", 
                            ephemeral=True
                        )
                    
                    # Get user's team slot - we know it exists now
                    team_slot = registered_teams[0]
                    team_name = team_slot.team_name
                    
                    # Get selected location from the dropdown
                    selected_location = interaction.data["values"][0].split("_")[0]
                    
                    # Get current drop assignments - fetch fresh from database
                    scrim = await Scrim.get(id=self.scrim.id)
                    drop_assignments = scrim.drop_assignments or {}
                    
                    # Initialize the map's dictionary if it doesn't exist
                    if self.map_name not in drop_assignments:
                        drop_assignments[self.map_name] = {}
                    
                    # Check if this user's team already has a drop location for this map
                    user_slot_str = str(team_slot.num)
                    if user_slot_str in drop_assignments[self.map_name]:
                        current_location = drop_assignments[self.map_name][user_slot_str]
                        return await interaction.followup.send(
                            f"⚠️ You've already selected **{current_location}** as your drop location for **{self.map_name}**.\n"
                            f"Please use the **Cancel Drop** button first if you want to change your selection.",
                            ephemeral=True
                        )
                    
                    # Check if the selected location is already taken by another team
                    for slot, location in drop_assignments[self.map_name].items():
                        if location == selected_location:
                            return await interaction.followup.send(
                                f"⚠️ **{selected_location}** has already been claimed by another team (Slot {slot}). "
                                f"Please select a different location.",
                                ephemeral=True
                            )
                    
                    # Log for debugging
                    print(f"Adding drop: User {interaction.user.id}, Slot {team_slot.num}, Team {team_name}, Map {self.map_name}, Location {selected_location}")
                    
                    # Store the team's selection
                    drop_assignments[self.map_name][user_slot_str] = selected_location
                    
                    # Update the scrim with new drop assignments first
                    await scrim.make_changes(drop_assignments=drop_assignments)
                    
                    # Send confirmation to the user
                    confirm_embed = discord.Embed(
                        color=self.scrim.bot.config.COLOR,
                        title=f"Drop Location Selected",
                        description=f"**{selected_location}** has been selected as your drop location for **{self.map_name}**.\n\nSlot: **{team_slot.num}**\nTeam: **{team_name}**"
                    )
                    await interaction.followup.send(embed=confirm_embed, ephemeral=True)
                    
                    # AFTER confirming to the user, update the map image (so user doesn't have to wait)
                    try:
                        # Pass the scrim object to update_map_image
                        await scrim.update_map_image(interaction, team_slot.num, selected_location, self.map_name, team_name)
                    except Exception as map_error:
                        print(f"Error updating map image: {map_error}")
                        import traceback
                        traceback.print_exc()
                        # This error is not shown to user since we already confirmed their selection
                
                except Exception as e:
                    print(f"Error in drop selection: {e}")
                    import traceback
                    traceback.print_exc()
                    try:
                        await interaction.followup.send(
                            "There was an error processing your drop selection. Please try again or contact an administrator.",
                            ephemeral=True
                        )
                    except:
                        print("Failed to send error message")

        class AdminDropSelect(Select):
            def __init__(self, scrim, map_name, locations, group_idx, unique_id):
                options = []
                for idx, location in enumerate(locations):
                    options.append(discord.SelectOption(
                        label=location,
                        value=f"{location}_{group_idx}_{idx}"
                    ))

                suffix = f" ({chr(65+group_idx)})" if len([map_drops[i:i+25] for i in range(0, len(map_drops), 25)]) > 1 else ""
                super().__init__(
                    placeholder=f"Admin: Select drop for {map_name}{suffix}",
                    min_values=1,
                    max_values=1,
                    options=options,
                    custom_id=f"admin_{unique_id}_{map_name}_{group_idx}"
                )
                self.scrim = scrim
                self.map_name = map_name

            async def callback(self, interaction):
                
                # Check if user has admin permissions
                

                # Get all registered teams for admin assignment
                scrim = await Scrim.get(id=self.scrim.id)
                registered_teams = await scrim.assigned_slots.all().order_by("num")
                
                if not registered_teams:
                    return await interaction.response.send_message(
                        "There are no registered teams to assign drops to.", 
                        ephemeral=True
                    )
                
                selected_location = interaction.data["values"][0].split("_")[0]
                
                # Check if the selected location is already taken by another team
                drop_assignments = scrim.drop_assignments or {}
                if self.map_name in drop_assignments:
                    for slot, location in drop_assignments[self.map_name].items():
                        if location == selected_location:
                            return await interaction.response.send_message(
                                f"⚠️ **{selected_location}** has already been claimed by team in Slot {slot}. "
                                f"Please select a different location or have that team cancel their drop first.",
                                ephemeral=True
                            )
                
                # Create a Select menu with all teams
                team_options = []
                for team in registered_teams:
                    # Check if this team already has a drop location assigned
                    has_drop = False
                    current_location = None
                    if self.map_name in drop_assignments:
                        current_location = drop_assignments[self.map_name].get(str(team.num))
                        has_drop = current_location is not None
                    
                    team_options.append(discord.SelectOption(
                        label=f"Slot {team.num} - {team.team_name[:40]}",
                        value=str(team.num),
                        description=f"{'Current: ' + current_location if has_drop else 'No drop selected'}"
                    ))
                
                # Create the team selection menu
                team_select = discord.ui.Select(
                    placeholder="Select team to assign drop location",
                    min_values=1,
                    max_values=1,
                    options=team_options[:25]  # Discord limit of 25 options
                )
                
                # Create view for team selection
                team_view = discord.ui.View(timeout=60)
                team_view.add_item(team_select)
                
                # Handle team selection
                async def team_selected(team_interaction):
                    team_slot = team_interaction.data["values"][0]
                    
                    # Check if the team already has a drop location
                    if self.map_name in drop_assignments and team_slot in drop_assignments[self.map_name]:
                        previous_location = drop_assignments[self.map_name][team_slot]
                        confirm_embed = discord.Embed(
                            color=scrim.bot.config.COLOR,
                            title=f"Team Already Has a Drop Location",
                            description=f"Slot {team_slot} already has **{previous_location}** assigned. "
                                       f"Do you want to change it to **{selected_location}**?"
                        )
                        from utils import Prompt
                        prompt = Prompt(team_interaction.user.id)
                        await team_interaction.response.send_message(embed=confirm_embed, view=prompt, ephemeral=True)
                        await prompt.wait()
                        
                        if not prompt.value:
                            return await team_interaction.followup.send("Operation cancelled.", ephemeral=True)
                    else:
                        # For new assignments, just defer response
                        await team_interaction.response.defer(ephemeral=True)
                    
                    # Update drop assignments
                    if self.map_name not in drop_assignments:
                        drop_assignments[self.map_name] = {}
                    
                    drop_assignments[self.map_name][team_slot] = selected_location
                    
                    # Save to database
                    await scrim.make_changes(drop_assignments=drop_assignments)
                    
                    # Find team name
                    team_name = next((team.team_name for team in registered_teams if str(team.num) == team_slot), f"Slot {team_slot}")
                    
                    # Update the map
                    try:
                        await scrim.update_map_image(
                            team_interaction, 
                            team_slot, 
                            selected_location, 
                            self.map_name,
                            team_name
                        )
                        
                        # Send confirmation
                        await team_interaction.followup.send(
                            f"✅ Drop location **{selected_location}** assigned to slot **{team_slot}** ({team_name}) for **{self.map_name}**.",
                            ephemeral=True
                        )
                    except Exception as e:
                        print(f"Error updating map image: {e}")
                        await team_interaction.followup.send(
                            f"Assignment saved, but there was an error updating the map image: {e}",
                            ephemeral=True
                        )
                
                team_select.callback = team_selected
                
                # Send the team selection to the admin
                await interaction.response.send_message(
                    f"Select which team to assign **{selected_location}** on **{map_name}**:",
                    view=team_view,
                    ephemeral=True
                )

        class AdminDropView(View):
            def __init__(self, scrim, map_name, *args, **kwargs):
                super().__init__(*args, **kwargs)  # Don't repeat timeout parameter
                self.scrim = scrim
                self.map_name = map_name

        # Create main view
        view = DropLocationView(self, map_name)

        # Split locations into groups and add selects
        location_groups = [map_drops[i:i+25] for i in range(0, len(map_drops), 25)]
        for i, location_group in enumerate(location_groups):
            drop_select = DropSelect(self, map_name, location_group, i, unique_map_id)
            view.add_item(drop_select)

        # Add control buttons
        cancel_button = Button(
            style=discord.ButtonStyle.danger,
            label="Cancel Drop",
            custom_id=f"cancel_{unique_map_id}"
        )

        admin_button = Button(
            style=discord.ButtonStyle.success, 
            label="Assign Drop (Admin)",
            custom_id=f"admin_{unique_map_id}"
        )

        # Set button callbacks
        cancel_button.callback = view.cancel_callback
        admin_button.callback = view.admin_callback

        view.add_item(cancel_button)
        view.add_item(admin_button)

        # Send the embed with the file and view
        if file:
            await channel.send(embed=de, file=file, view=view)
        else:
            await channel.send(embed=de, view=view)

    async def update_map_image(self, interaction, slot_num, location, map_name, team_name=None):
        """Update the map image with the team's slot number at the selected location"""
        import os
        from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
        import io
        
        # Get location coordinates for the selected drop point
        location_coords = get_location_coordinates(map_name, location)
        print(f"Updating map for slot {slot_num} ({team_name or 'Unknown Team'}) at {location} (coordinates: {location_coords})")
        
        # Find the map image
        possible_paths = [
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), "src", "maps", f"{map_name}.png"),
            os.path.join(os.getcwd(), "src", "maps", f"{map_name}.png"),
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "maps", f"{map_name}.png"),
            os.path.join("src", "maps", f"{map_name}.png")
        ]
        
        map_path = None
        for path in possible_paths:
            if os.path.exists(path):
                map_path = path
                break
        
        if not map_path:
            print(f"Error: Map image for {map_name} not found")
            return
        
        # Get fresh data from the database
        scrim = await Scrim.get(id=self.id)
        drop_assignments = scrim.drop_assignments.get(map_name, {})
        
        # Make sure the current assignment is included (in case it was just added)
        if str(slot_num) not in drop_assignments:
            drop_assignments[str(slot_num)] = location
            await scrim.make_changes(drop_assignments=drop_assignments)
        
        # Process image creation in executor to avoid blocking
        def process_image():
            try:
                # Load the map image
                map_img = Image.open(map_path).convert("RGBA")
                
                # Create draw object
                draw = ImageDraw.Draw(map_img)
                
                # Find proper font
                font_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), 
                                    "src", "a.ttf")
                if not os.path.exists(font_path):
                    font_path = os.path.join(os.getcwd(), "src", "a.ttf")
                
                try:
                    # IMPROVED: Much larger font for better visibility
                    font = ImageFont.truetype(font_path, 60)  # Increased from 100 to 150
                except IOError:
                    print("Warning: Default font being used as custom font not found")
                    font = ImageFont.load_default()
                   
                
                # Create temporary transparent layer for shadow effects
                shadow_layer = Image.new("RGBA", map_img.size, (0, 0, 0, 0))
                shadow_draw = ImageDraw.Draw(shadow_layer)
                glow_layer = Image.new("RGBA", map_img.size, (0, 0, 0, 0))
                glow_draw = ImageDraw.Draw(glow_layer)
                
                # Draw all team assignments on the map
                for team_slot, team_location in drop_assignments.items():
                    # Get location coordinates
                    coords = get_location_coordinates(map_name, team_location)
                    
                    if coords:
                        x, y = coords
                        
                        # IMPROVED: Much larger circle radius for better visibility
                        circle_radius = 35  # Increased from 25 to 45
                        
                        # IMPROVED: More vibrant blue color with full opacity
                        circle_color = (0, 255, 0)  # Slightly adjusted blue for better visibility
                        text_color = (0, 255, 0, 1)  # Pure white text
                           
                         # IMPROVED: Add outer glow effect to make circle stand out
                        for radius_offset in range(1, 8):
                             glow_draw.ellipse(
                                 (x - circle_radius - radius_offset, 
                                  y - circle_radius - radius_offset, 
                                  x + circle_radius + radius_offset, 
                                  y + circle_radius + radius_offset),
                                 fill=(0, 102, 255, 60 - radius_offset * 8)
                             )
                        
                        # # IMPROVED: Draw white border circle first
                        draw.ellipse(
                             (x - circle_radius - 3, 
                              y - circle_radius - 3, 
                              x + circle_radius + 3, 
                              y + circle_radius + 3),
                             fill=(255, 255, 255, 255)
                         )
                            
                        # Draw the blue circle
                        draw.ellipse(
                             (x - circle_radius, 
                              y - circle_radius, 
                              x + circle_radius, 
                              y + circle_radius),
                             fill=circle_color
                         )
                        
                        # Draw the text (team slot number)
                        text = str(team_slot)
                        
                        # Get text size to center it
                        try:
                            # Increase font size from 36 to 150 to make slot numbers much bigger
                            if hasattr(draw, 'textbbox'):
                                # Use the newer method if available
                                bbox = draw.textbbox((0, 0), text, font=font)
                                text_width = bbox[2] - bbox[0]
                                text_height = bbox[3] - bbox[1]
                            else:
                                # Fallback to older method
                                text_width, text_height = draw.textsize(text, font=font)
                        except:
                            # Hard fallback
                            text_width, text_height = 500, 500  # Adjusted for bigger font
                        
                        # Calculate text position (centered in circle)
                        text_x = x - text_width // 2
                        text_y = y - text_height // 2
                        
                        # IMPROVED: Draw text shadow for better readability
                        for offset_x, offset_y in [(1, 1), (1, -1), (-1, 1), (-1, -1)]:
                            draw.text(
                                (text_x + offset_x, text_y-10 + offset_y),
                                text,
                                fill=(0, 0, 0, 130),  # Semi-transparent black for shadow
                                font=font
                            )
                        
                        # Draw the slot number text (white)
                        draw.text(
                            (text_x, text_y-10),
                            text,
                            fill=text_color,
                            font=font
                        )
                    print("Using font:", font_path, "Size:", font.size if hasattr(font, 'size') else 'Default font')

                
                # # Apply glow effect
                glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=10))
                map_img = Image.alpha_composite(map_img, glow_layer)
                
                # Apply any shadow effects if needed
                if shadow_layer.getextrema()[3][1] > 0:  # Check if shadow layer has content
                    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=2))
                    map_img = Image.alpha_composite(map_img, shadow_layer)
                
                # IMPROVED: Slightly enhance contrast to make markers pop
                enhancer = ImageEnhance.Contrast(map_img)
                map_img = enhancer.enhance(1.1)
                
                # Save image to bytes
                img_bytes = io.BytesIO()
                map_img.save(img_bytes, format="PNG")
                img_bytes.seek(0)
                return img_bytes
                
            except Exception as e:
                print(f"Error processing map image: {e}")
                import traceback
                traceback.print_exc()
                return None
        
        # Run image processing in thread pool
        img_bytes = await asyncio.get_event_loop().run_in_executor(None, process_image)
        if not img_bytes:
            print("Failed to generate map image")
            raise Exception("Failed to generate map image")
        
        # Find and update the map message
        try:
            # Look for the message with the map in the channel
            found_message = None
            channel = interaction.channel
            
            # Search through recent messages to find the map message
            async for message in channel.history(limit=50):
                if message.author.id == self.bot.user.id and message.embeds:
                    for embed in message.embeds:
                        if embed.title and f"Today's Drop Location" in embed.title and map_name in embed.description:
                            found_message = message
                            break
                if found_message:
                    break
            
            if found_message:
                # Create new file and embed
                new_file = discord.File(img_bytes, filename=f"{map_name}_updated.png")
                
                original_embed = found_message.embeds[0]
                new_embed = discord.Embed(
                    color=original_embed.color,
                    title=original_embed.title,
                    description=original_embed.description
                )
                new_embed.set_image(url=f"attachment://{map_name}_updated.png")
                
                # Update the message
                await found_message.edit(embed=new_embed, attachments=[new_file])
                print(f"Successfully updated map for {map_name} with slot {slot_num} at {location}")
                
                # Log the update
                with open("map_updates.log", "a") as log_file:
                    log_file.write(f"[{self.bot.current_time}] Updated {map_name}: Slot {slot_num} ({team_name or 'Unknown Team'}) at {location} ({location_coords})\n")
                
            else:
                print(f"Could not find message with {map_name} map to update")
                raise Exception(f"Could not find message with {map_name} map to update")
                
        except Exception as e:
            print(f"Error updating map message: {e}")
            import traceback
            traceback.print_exc()
            raise Exception(f"Error updating map message: {e}")
        
        


class BaseSlot(models.Model):
    class Meta:
        abstract = True

    id = fields.IntField(pk=True)
    num = fields.IntField(null=True)  # this will never be null but there are already records in the table so
    user_id = fields.BigIntField(null=True)
    team_name = fields.TextField(null=True)
    # drop_location = fields.CharField(max_length=30, null=True)
    members = ArrayField(fields.BigIntField(), default=list)


class AssignedSlot(BaseSlot):
    class Meta:
        table = "sm.assigned_slots"

    message_id = fields.BigIntField(null=True)
    jump_url = fields.TextField(null=True)

    @property
    def owner(self) -> discord.User:
        return self.bot.get_user(self.user_id)


class ReservedSlot(BaseSlot):
    class Meta:
        table = "sm.reserved_slots"

    expires = fields.DatetimeField(null=True)

    @property
    def leader(self):
        return self.bot.get_user(self.user_id)


class BannedTeam(BaseSlot):
    class Meta:
        table = "sm.banned_teams"

    reason = fields.CharField(max_length=200, null=True)
    expires = fields.DatetimeField(null=True)


class BanLog(BaseDbModel):
    class Meta:
        table = "esports_bans"

    id = fields.IntField(pk=True)
    guild_id = fields.BigIntField()
    channel_id = fields.BigIntField()

    @property
    def channel(self):
        return self.bot.get_channel(self.channel_id)

    def __format_scrims(self, scrims: List[Scrim]):
        _scrims = []
        for idx, _ in enumerate(scrims, start=1):
            if idx < 4:
                _scrims.append(getattr(_.registration_channel, "mention", "`deleted-channel`"))

            elif idx == 4:
                _scrims.append(f"**...{len(scrims) -  3} more**")

        return ", ".join(_scrims)

    async def log_ban(self, user_id: int, mod: discord.Member, scrims: List[Scrim], reason: str = None, dt: str = None):
        user: discord.User = await self.bot.getch(self.bot.get_user, self.bot.fetch_user, user_id)

        _e = discord.Embed(color=discord.Color.red(), title=f"🔨 Banned from {plural(scrims):scrim|scrims}")
        _e.add_field(name="User", value=f"{user} ({getattr(user, 'mention', 'unknown-user')})")
        _e.add_field(name="Moderator", value=mod)
        _e.add_field(name="Effected Scrims", value=self.__format_scrims(scrims), inline=False)
        _e.add_field(name="Reason", value=f"```{truncate_string(reason,100) if reason else 'No reason given'}```")

        _e.set_footer(text=f"Expiring: {'Never' if not dt else ''}")
        if dt:
            _e.timestamp = dt

        if user:
            _e.set_thumbnail(url=getattr(user.display_avatar, "url", "https://cdn.discordapp.com/embed/avatars/0.png"))

        with suppress(discord.HTTPException, AttributeError):
            await self.channel.send(getattr(user, "mention", ""), embed=_e)

    async def log_unban(self, user_id: int, mod: discord.Member, scrims: List[Scrim], reason: str = None):
        user = await self.bot.getch(self.bot.get_user, self.bot.fetch_user, user_id)
        _e = discord.Embed(color=discord.Color.dark_orange(), title=f"🍃 Unbanned from {plural(scrims):Scrim|Scrims}")
        _e.add_field(name="User", value=f"{user} ({getattr(user, 'mention', 'unknown-user')})")
        _e.add_field(name="Moderator", value=mod)
        _e.add_field(name="Effected Scrims", value=self.__format_scrims(scrims), inline=False)
        _e.add_field(name="Reason", value=reason or "```No Reason given..```", inline=False)
        _e.timestamp = self.bot.current_time

        if user:
            _e.set_thumbnail(url=getattr(user.display_avatar, "url", "https://cdn.discordapp.com/embed/avatars/0.png"))

        with suppress(discord.HTTPException, AttributeError):
            await self.channel.send(getattr(user, "mention", ""), embed=_e)


class ScrimsSlotReminder(BaseDbModel):
    class Meta:
        table = "scrims_slot_reminders"

    id = fields.IntField(pk=True)
    user_id = fields.BigIntField()
    created_at = fields.DatetimeField(auto_now=True)


def get_location_coordinates(map_name, location):
    """Return the coordinates for a location on a specific map"""
    coordinates = {
        "Erangel": {
            "Zharki": (278, 318),
            "Georgopol": (518, 750),
            "Georgo north city":(482,600),
            "Georgo city":(383,775),
            "Hospital": (363, 866),
            "Shooting Range": (868, 429),
            "Severny": (1029, 318),
            "Stalber": (1548, 325),
            "Kameshki": (1835, 271),
            "Ruins": (807, 870),
            "Rozhok": (1077, 799),
            "School": (1169, 906),
            "Yasnaya Polyana": (1460, 663),
            "Lipovka": (1948, 901),
            "Mansion": (1707, 824),
            "Shelter": (1540, 1046),
            "Prison": (1723, 1046),
            "Farm": (1402, 1278),
            "Mylta": (1634, 1334),
            "Mylta Power": (1934, 1226),
            "Pochinki": (967, 1126),
            "Gatka": (558, 1085),
            "Quarry": (427, 1476),
            "Ferry Pier": (718, 1582),
            "Primorsk": (393, 1702),
            "Military Base": (1195, 1805),
            "Novorepnoye": (1674, 1701)
        },
        "Miramar": {
                       "Pecado": (1012, 1182),
            "Hacienda del Patrón": (1206, 780),
            "San Martin": (1012, 812),
            "El Pozo": (455, 795),
            "Los Leones": (1295, 1531),
            "Chumacera": (700, 1475),
            "Graveyard": (1269, 973),
            "Water Treatment": (1176, 535),
            "Minas Generales": (1420, 990),
            "Power Grid": (870, 976),
            "Impala": (1737, 1299),
            "Puerto Paraiso": (1716, 1718),
            "Valle del Mar": (403, 1646),
            "Monte Nuevo": (516, 1118),
            "La Cobreria": (675, 385),
            "Campo Militar": (1922, 191),
            "Ladrillera": (555, 1283),
            "Minas Del Valle": (619, 1626),
            "Trailer Park": (216, 479),
            "Cruz del Valle": (1502, 399),
            "Torre Ahumada": (1287, 181),
            "Tierra Bronca": (1802, 372),
            "Truck Stop": (1670, 893),
            "El Azahar": (1750, 709),
            "La Bendita": (1378, 1186),
            "Minas Del Sur": (332, 1948),
            "Partona": (935, 2075),
            "Ruins": (114, 364),
            "Crater Fields": (695, 542)
        },
        "Sanhok": {
            "Bootcamp": (1083, 1088),
            "Paradise Resort": (1385, 728),
            "Pai Nan": (1042, 1501),
            "Camp Alpha": (442, 918),
            "Camp Bravo": (1919, 842),
            "Camp Charlie": (1315, 1914),
            "Ruins": (682, 1422),
            "Quarry": (1452, 1369),
            "Docks": (1819, 1915),
            "Mongnai": (1776, 433),
            "Tambang": (513, 1600),
            "Lakawi": (1924, 1255),
            "Sahmee": (834, 1982),
            "Cave": (1460, 1676),
            "Bhan": (1738, 1003),
            "Kampong": (1886, 1609),
            "Tat Mok": (1259, 495),
            "Khao": (1297, 375),
            "Ha Tinh": (724, 610),
            "Na kham": (624, 1848),
            "Ban Tai": (1353, 2074)
        },
        "Vikendi": {
            "Castle": (330, 160),
            "Cosmodrome": (260, 95),
            "Cement Factory": (160, 340),
            "Villa": (345, 275),
            "Podvosto": (435, 302),
            "Tovar": (350, 400),
            "Dino Park": (115, 280),
            "Dobro Mesto": (270, 210),
            "Volnova": (265, 370),
            "Krichas": (200, 430),
            "Abbey": (295, 300),
            "Trevno": (475, 370),
            "Movatra": (490, 410),
            "Cantra": (190, 265),
            "Peshkova": (355, 120),
            "Hot Springs": (440, 215),
            "Malnar": (555, 320),
            "Vihar": (405, 455),
            "Coal Mine": (395, 360),
            "Jabava": (312, 440),
            "Mount Kreznic": (330, 320),
            "Winery": (230, 295),
            "Goroka": (295, 215)
        }
    }
    
    # Check if the exact location name exists in our coordinates
    map_coords = coordinates.get(map_name, {})
    if location in map_coords:
        return map_coords[location]
    
    # Try case-insensitive match
    location_lower = location.lower()
    for loc, coords in map_coords.items():
        if loc.lower() == location_lower:
            return coords
    
    # Finally try fuzzy match
    for loc, coords in map_coords.items():
        if location_lower in loc.lower() or loc.lower() in location_lower:
            return coords
    
    # Default to center of map if not found
    print(f"Warning: No coordinates found for {location} on {map_name}")
    return (1000, 1000)  # Modified to better center of most maps
