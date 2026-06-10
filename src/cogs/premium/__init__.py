from __future__ import annotations

import asyncio
import typing

if typing.TYPE_CHECKING:
    from core import EliteQ

from contextlib import suppress
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks
from tortoise.expressions import Q

import config
from constants import random_greeting, random_thanks
from core import Cog, Context
from models import Guild, PremiumTxn, Timer, User
from utils import IST, discord_timestamp, emote, strtime

from .expire import deactivate_premium, extra_guild_perks, remind_guild_to_pay, remind_user_to_pay
from .views import PremiumPurchaseBtn, PremiumView


class PremiumCog(Cog, name="Premium"):
    def __init__(self, bot: EliteQ):
        self.bot = bot
        self.remind_peeps_to_pay.start()
        self.hook = discord.Webhook.from_url(self.bot.config.PUBLIC_LOG, session=self.bot.session)
        
        # Ensure premium plans are inserted
        bot.loop.create_task(self.initialize_premium_plans())
        
    async def initialize_premium_plans(self):
        """Insert premium plans into the database if they don't exist."""
        await self.bot.wait_until_ready()
        from models import PremiumPlan
        
        # Check if plans exist, if not insert them
        if not await PremiumPlan.all().count():
            await PremiumPlan.insert_plans()
            print("[Premium] ✓ Inserted premium plans into database")
        else:
            print(f"[Premium] ✓ Found {await PremiumPlan.all().count()} premium plans in database")

    @commands.command()
    @commands.bot_has_permissions(embed_links=True)
    async def pstatus(self, ctx: Context):
        """Get your EliteQ Premium status and the current server's."""
        try:
            user = await User.get_or_none(user_id=ctx.author.id)
            if not user:
                # Create a new user record if it doesn't exist
                user = await User.create(user_id=ctx.author.id, is_premium=False, made_premium=[])
        except ValueError as e:
            # Handle the case where made_premium is a boolean instead of an array
            if "Expected iterable for ArrayField" in str(e):
                # Fix the user record - using array syntax for PostgreSQL array column
                await self.bot.db.execute(
                    """UPDATE user_data SET made_premium = '{}' WHERE user_id = $1""",
                    ctx.author.id
                )
                # Then try to fetch the user again
                user = await User.get_or_none(user_id=ctx.author.id)
                if not user:
                    user = await User.create(user_id=ctx.author.id, is_premium=False, made_premium=[])
            else:
                raise
            
        guild = await Guild.filter(guild_id=ctx.guild.id).first()

        # User premium status
        if not user.is_premium:
            atext = "\n> Activated: No!"
        else:
            atext = f"\n> Activated: Yes!\n> Ending: {discord_timestamp(user.premium_expire_time, 'f')}"

        # Guild premium status
        if guild and guild.is_premium:
            try:
                booster = guild.booster or await self.bot.fetch_user(guild.made_premium_by)
            except discord.NotFound:
                booster = "Unknown User"

            btext = f"\n> Activated: Yes!\n> Ending: {discord_timestamp(guild.premium_end_time, 'f')}\n> Upgraded by: **{booster}**"
            embed = self.bot.embed(ctx, title="EliteQ Premium", url=f"{self.bot.config.WEBSITE}")
            embed.add_field(name="User", value=atext, inline=False)
            embed.add_field(name="Server", value=btext, inline=False)
            embed.set_thumbnail(url=ctx.guild.me.display_avatar.url)
        else:
            embed = self.bot.embed(ctx, title="EliteQ Premium", url=f"{self.bot.config.WEBSITE}")
            embed.add_field(name="User", value=atext, inline=False)
            embed.add_field(name="Server", value="\n> Activated: No!", inline=False)
            embed.set_thumbnail(url=ctx.guild.me.display_avatar.url)
        
        return await ctx.send(embed=embed)

    @commands.hybrid_command(aliases=("perks", "pro"))
    async def premium(self, ctx: Context):
        """Checkout EliteQ Premium Plans."""
        _e = discord.Embed(
            color=self.bot.color,
            description=f"[**Features of EliteQ Pro -**]({self.bot.config.SERVER_LINK})\n\n"
            f"{emote.check} Access to `EliteQ Pro` bot.\n"
            f"{emote.check} Unlimited Scrims.\n"
            f"{emote.check} Unlimited Tournaments.\n"
            f"{emote.check} Custom Reactions for Regs.\n"
            f"{emote.check} Smart SSverification.\n"
            f"{emote.check} Cancel-Claim Panel.\n"
            f"{emote.check} Premium Role + more...\n",
        )

        # Create a view with the premium purchase button
        v = discord.ui.View(timeout=None)
        v.add_item(PremiumPurchaseBtn(label="Get EliteQ Pro"))
        await ctx.send(embed=_e, view=v)

    @app_commands.command(name="add_premium")
    @app_commands.describe(
        guild_id="The ID of the guild to add premium to",
        user_id="The user ID who's activating premium",
        days="Number of days to add premium for (default: 30)"
    )
    async def add_premium(
        self, interaction: discord.Interaction, 
        guild_id: str, 
        user_id: str,
        days: int = 30
    ):
        """Add premium to a guild (Developer Only)"""
        # Check if user is a developer
        if interaction.user.id not in self.bot.config.DEVS:
            return await interaction.response.send_message(
                "You don't have permission to use this command.", 
                ephemeral=True
            )

        await interaction.response.defer(ephemeral=True)
        
        try:
            guild_id = int(guild_id)
            user_id = int(user_id)
        except ValueError:
            return await interaction.followup.send("Invalid guild or user ID. Must be integers.")
        
        # Get guild from database or create if not exists
        guild = await Guild.get_or_none(guild_id=guild_id)
        if not guild:
            guild = await Guild.create(guild_id=guild_id)
        
        # Get user from database or create if not exists
        user = await User.get_or_none(user_id=user_id)
        if not user:
            user = await User.create(user_id=user_id, is_premium=False, made_premium=[])

        # Calculate premium end date
        premium_end = datetime.now(IST) + timedelta(days=days)
        if guild.is_premium:
            # If already premium, extend the time
            premium_end = guild.premium_end_time + timedelta(days=days)

        # Fetch guild and user objects from Discord
        discord_guild = self.bot.get_guild(guild_id)
        discord_user = await self.bot.getch(self.bot.get_user, self.bot.fetch_user, user_id)
        
        guild_name = discord_guild.name if discord_guild else f"Unknown Guild ({guild_id})"
        
        # Directly update the guild model using tortoise-orm first
        # This ensures we update the model object in addition to the raw SQL
        guild.is_premium = True
        guild.made_premium_by = user_id
        guild.premium_end_time = premium_end  
        guild.premium_notified = False
        await guild.save()
        
        # Prepare default dashboard_access with proper JSON formatting
        dashboard_access = getattr(guild, "dashboard_access", {"embed": [], "scrims": [], "tourney": [], "slotm": []})
        
        # Convert dashboard_access to JSON string properly using the database's JSON conversion
        # Using PostgreSQL's ::jsonb type casting to ensure it's stored as proper JSONB
        
        try:
            # Use parameterized query for all fields except dashboard_access
            query = """
            UPDATE guild_data SET
                prefix = $1,
                embed_color = $2,
                embed_footer = $3,
                tag_enabled_for_everyone = $4,
                is_premium = TRUE,
                made_premium_by = $5,
                premium_end_time = $6,
                premium_notified = FALSE,
                public_profile = $7,
                private_channel = $8,
                color = $9,
                footer = $10
            WHERE guild_id = $11
            """
            
            # Use direct update query first, which will work for existing records
            await self.bot.db.execute(
                query,
                getattr(guild, "prefix", "e"),                   # $1: prefix
                getattr(guild, "embed_color", self.bot.color),   # $2: embed_color
                getattr(guild, "embed_footer", config.FOOTER),   # $3: embed_footer
                getattr(guild, "tag_enabled_for_everyone", True), # $4: tag_enabled_for_everyone
                user_id,                                         # $5: made_premium_by
                premium_end,                                     # $6: premium_end_time
                getattr(guild, "public_profile", True),          # $7: public_profile
                getattr(guild, "private_channel", None),         # $8: private_channel
                getattr(guild, "color", None),                   # $9: color
                getattr(guild, "footer", None),                  # $10: footer
                guild_id                                         # $11: guild_id
            )
            
            # Now update dashboard_access separately with proper JSON handling using PostgreSQL's syntax
            dashboard_query = """
            UPDATE guild_data SET dashboard_access = $1::jsonb WHERE guild_id = $2
            """
            
            import json
            dashboard_json = json.dumps(dashboard_access)
            await self.bot.db.execute(dashboard_query, dashboard_json, guild_id)
            
            # For new records, we need to insert a row if the update didn't affect anything
            # Check if the record exists
            exists_query = "SELECT COUNT(*) FROM guild_data WHERE guild_id = $1"
            result = await self.bot.db.fetchval(exists_query, guild_id)
            
            if not result:
                # If the record doesn't exist, insert it
                insert_query = """
                INSERT INTO guild_data (
                    guild_id, prefix, embed_color, embed_footer, tag_enabled_for_everyone,
                    is_premium, made_premium_by, premium_end_time, premium_notified,
                    public_profile, dashboard_access, private_channel, color, footer
                ) VALUES (
                    $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb, $12, $13, $14
                )
                """
                
                await self.bot.db.execute(
                    insert_query,
                    guild_id,                                        # $1: guild_id
                    getattr(guild, "prefix", "e"),                   # $2: prefix
                    getattr(guild, "embed_color", self.bot.color),   # $3: embed_color
                    getattr(guild, "embed_footer", config.FOOTER),   # $4: embed_footer
                    getattr(guild, "tag_enabled_for_everyone", True), # $5: tag_enabled_for_everyone
                    True,                                            # $6: is_premium
                    user_id,                                         # $7: made_premium_by
                    premium_end,                                     # $8: premium_end_time
                    False,                                           # $9: premium_notified
                    getattr(guild, "public_profile", True),          # $10: public_profile
                    dashboard_json,                                  # $11: dashboard_access as JSON
                    getattr(guild, "private_channel", None),         # $12: private_channel
                    getattr(guild, "color", None),                   # $13: color
                    getattr(guild, "footer", None)                   # $14: footer
                )
        except Exception as e:
            await interaction.followup.send(f"Error updating database: {str(e)}")
            print(f"Database error details: {e}")
            return
        
        # Update user's premium records
        if user_id not in getattr(user, 'made_premium', []):
            try:
                # First check if made_premium is a boolean and fix it if needed
                check_type_query = """
                SELECT pg_typeof(made_premium) as column_type 
                FROM user_data 
                WHERE user_id = $1
                """
                column_type = await self.bot.db.fetchval(check_type_query, user_id)
                
                if column_type == 'boolean':
                    # Convert the boolean to an array with the value
                    await self.bot.db.execute(
                        """UPDATE user_data SET made_premium = '{}'::bigint[] WHERE user_id = $1""",
                        user_id
                    )
                
                # Now safely append to the array
                await self.bot.db.execute(
                    """UPDATE user_data SET made_premium = array_append(made_premium, $1) WHERE user_id = $2""",
                    user_id, user_id
                )
            except Exception as e:
                # Log the error but continue with the process
                print(f"Error updating user made_premium array: {e}")
        
        # Create a reminder for when premium expires
        await self.bot.reminders.create_timer(
            premium_end, "guild_premium", guild_id=guild_id
        )
        
        # Send notification to the user via DM
        dm_sent = False
        if discord_user:
            try:
                user_embed = discord.Embed(
                    title="🌟 EliteQ Premium Activated",
                    description=(
                        f"You've successfully activated EliteQ Premium for **{guild_name}**!\n\n"
                        f"**Duration:** {days} days\n"
                        f"**Expires on:** {discord_timestamp(premium_end, 'f')}\n\n"
                        f"Thank you for supporting EliteQ! Enjoy the premium features."
                    ),
                    color=discord.Color.green()
                )
                user_embed.set_thumbnail(url=self.bot.user.display_avatar.url)
                await discord_user.send(embed=user_embed)
                dm_sent = True
            except discord.HTTPException:
                pass  # User might have DMs closed
        
        # Send notification to the server's private channel
        server_notified = False
        if discord_guild:
            # Get the private channel for this guild
            private_channel = None
            
            # First check if we have a private_channel field in the guild record
            if hasattr(guild, "private_channel") and guild.private_channel:
                private_channel = discord_guild.get_channel(guild.private_channel)
            
            # If we don't have a dedicated private_channel, try to use the system channel
            if not private_channel and discord_guild.system_channel:
                private_channel = discord_guild.system_channel
            
            if private_channel and private_channel.permissions_for(discord_guild.me).send_messages:
                server_embed = discord.Embed(
                    title="🌟 EliteQ Premium Activated",
                    description=(
                        f"This server now has EliteQ Premium!\n\n"
                        f"**Duration:** {days} days\n"
                        f"**Expires on:** {discord_timestamp(premium_end, 'f')}\n"
                        f"**Activated by:** <@{user_id}>\n\n"
                        f"Enjoy all the premium features available to your server now."
                    ),
                    color=discord.Color.green()
                )
                server_embed.set_thumbnail(url=self.bot.user.display_avatar.url)
                
                # Mention server admins
                admin_roles = [role.mention for role in discord_guild.roles 
                              if role.permissions.administrator and not role.managed and role.members]
                
                content = ", ".join(admin_roles[:2]) if admin_roles else (
                    discord_guild.owner.mention if discord_guild.owner else None
                )
                
                try:
                    await private_channel.send(
                        content=content,
                        embed=server_embed,
                        allowed_mentions=discord.AllowedMentions(roles=True)
                    )
                    server_notified = True
                except discord.HTTPException:
                    pass
        
        # Double-check that the premium status was properly set
        updated_guild = await Guild.get_or_none(guild_id=guild_id)
        if not updated_guild or not updated_guild.is_premium:
            await interaction.followup.send(
                "⚠️ Something went wrong setting premium status. Please try again or check the logs."
            )
            return
        
        # Send confirmation to command executor
        await interaction.followup.send(
            f"✅ Premium successfully added to guild **{guild_name}** for {days} days.\n"
            f"Premium will expire on {discord_timestamp(premium_end, 'f')}.\n"
            f"Made premium by user ID: {user_id}\n\n"
            f"✉️ Notifications: "
            f"{'✅ User DM sent' if dm_sent else '❌ Could not send user DM'}, "
            f"{'✅ Server notification sent' if server_notified else '❌ Could not send server notification'}"
        )

        # Log the premium activation to public logs
        try:
            log_embed = discord.Embed(
                color=discord.Color.green(),
                title="EliteQ Premium Activated",
                description=(
                    f"**Server:** {guild_name} (`{guild_id}`)\n"
                    f"**Activated by:** <@{user_id}> (`{user_id}`)\n"
                    f"**Duration:** {days} days\n"
                    f"**Expires on:** {discord_timestamp(premium_end, 'f')}"
                )
            )
            await self.hook.send(embed=log_embed, username="premium-logs", avatar_url=self.bot.config.PREMIUM_AVATAR)
        except Exception as e:
            print(f"Error sending log webhook: {e}")

    @app_commands.command(name="remove_premium")
    @app_commands.describe(
        guild_id="The ID of the guild to remove premium from"
    )
    async def remove_premium(self, interaction: discord.Interaction, guild_id: str):
        """Remove premium from a guild (Developer Only)"""
        # Check if user is a developer
        if interaction.user.id not in self.bot.config.DEVS:
            return await interaction.response.send_message(
                "You don't have permission to use this command.", 
                ephemeral=True
            )
        
        await interaction.response.defer(ephemeral=True)
        
        try:
            guild_id = int(guild_id)
        except ValueError:
            return await interaction.followup.send("Invalid guild ID. Must be an integer.")
        
        # Get guild from database
        guild = await Guild.get_or_none(guild_id=guild_id)
        if not guild:
            return await interaction.followup.send(f"Guild with ID {guild_id} not found in database.")
            
        if not guild.is_premium:
            return await interaction.followup.send(f"Guild with ID {guild_id} does not have premium.")
        
        # Fetch guild name
        guild_name = "Unknown"
        discord_guild = self.bot.get_guild(guild_id)
        if discord_guild:
            guild_name = discord_guild.name
            
        # Get premium perks that will be lost
        perks = await extra_guild_perks(guild_id)
        perks_text = "\n".join(perks) if perks else "No additional perks to remove."
        
        # Deactivate premium
        await deactivate_premium(guild_id)
        
        # Send confirmation
        await interaction.followup.send(
            f"✅ Premium removed from guild **{guild_name}** (ID: {guild_id}).\n\n"
            f"The following premium features have been removed:\n```diff\n{perks_text}```"
        )

    @tasks.loop(hours=48)
    async def remind_peeps_to_pay(self):
        await self.bot.wait_until_ready()

        await asyncio.sleep(900)
        async for user in User.filter(is_premium=True, premium_expire_time__lte=datetime.now(tz=IST) + timedelta(days=4)):
            _u = await self.bot.getch(self.bot.get_user, self.bot.fetch_user, user.pk)
            if _u:
                if not await self.ensure_reminders(user.pk, user.premium_expire_time):
                    await self.bot.reminders.create_timer(user.premium_expire_time, "user_premium", user_id=user.pk)

                await remind_user_to_pay(_u, user)

        async for guild in Guild.filter(is_premium=True, premium_end_time__lte=datetime.now(IST) + timedelta(days=4)):
            _g = self.bot.get_guild(guild.pk)

            if not await self.ensure_reminders(guild.pk, guild.premium_end_time):
                await self.bot.reminders.create_timer(guild.premium_end_time, "guild_premium", guild_id=guild.pk)

            if _g:
                await remind_guild_to_pay(_g, guild)

    async def ensure_reminders(self, _id: int, _time: datetime) -> bool:
        return await Timer.filter(
            Q(event="guild_premium", extra={"args": [], "kwargs": {"guild_id": _id}})
            | Q(event="user_premium", extra={"args": [], "kwargs": {"user_id": _id}}),
            expires=_time,
        ).exists()

    def cog_unload(self):
        self.remind_peeps_to_pay.stop()

    @Cog.listener()
    async def on_guild_premium_timer_complete(self, timer: Timer):
        guild_id = timer.kwargs["guild_id"]

        _g = await Guild.get_or_none(pk=guild_id)
        if not _g:
            return

        if not _g.premium_end_time == timer.expires:
            return

        _perks = "\n".join(await extra_guild_perks(guild_id))

        await deactivate_premium(guild_id)

        if (_ch := _g.private_ch) and _ch.permissions_for(_ch.guild.me).embed_links:
            _e = discord.Embed(
                color=discord.Color.red(), title="⚠️__**EliteQ Pro Subscription Ended**__⚠️", url=config.SERVER_LINK
            )
            _e.description = (
                "This is to inform you that your subscription of EliteQ Pro has been ended.\n\n"
                "*Following is a list of perks or data you lost:*"
            )

            _e.description += f"```diff\n{_perks}```"

            _roles = [
                role.mention
                for role in _ch.guild.roles
                if all((role.permissions.administrator, not role.managed, role.members))
            ]

            _view = PremiumView()
            await _ch.send(
                embed=_e,
                view=_view,
                content=", ".join(_roles[:2]) if _roles else _ch.guild.owner.mention,
                allowed_mentions=discord.AllowedMentions(roles=True),
            )

    @Cog.listener()
    async def on_user_premium_timer_complete(self, timer: Timer):
        user_id = timer.kwargs["user_id"]
        _user = await User.get(pk=user_id)

        if not _user.premium_expire_time == timer.expires:
            return

        # Using PostgreSQL empty array literal syntax '{}'
        _q = "UPDATE user_data SET is_premium = FALSE, premiums = 0, made_premium = '{}' WHERE user_id = $1"
        await self.bot.db.execute(_q, user_id)

        member = await self.bot.get_or_fetch_member(self.bot.server, _user.pk)
        if member:
            await member.remove_roles(discord.Object(id=config.PREMIUM_ROLE))

    @Cog.listener()
    async def on_premium_purchase(self, txnId: str):
        record = await PremiumTxn.get(txnid=txnId)

        member = self.bot.server.get_member(record.user_id)
        if member is not None:
            await member.add_roles(discord.Object(id=self.bot.config.PREMIUM_ROLE), reason="They purchased premium.")

        else:
            member = await self.bot.getch(self.bot.get_user, self.bot.fetch_user, record.user_id)

        with suppress(discord.HTTPException, AttributeError):
            _e = discord.Embed(
                color=discord.Color.green(), description=f"Thanks **{member}** for purchasing EliteQ Premium."
            )
            _e.set_image(url=random_thanks())
            await self.hook.send(embed=_e, username="premium-logs", avatar_url=self.bot.config.PREMIUM_AVATAR)

        upgraded_guild = self.bot.get_guild(record.guild_id)
        _guild = await Guild.get_or_none(pk=record.guild_id)

        _e = discord.Embed(
            color=self.bot.color,
            title="EliteQ Pro Purchase Successful!",
            url=self.bot.config.SERVER_LINK,
            description=(
                f"{random_greeting()} {member.mention},\n"
                f"Thanks for purchasing EliteQ Premium. Your server **{upgraded_guild}** has access to EliteQ Pro features until `{_guild.premium_end_time.strftime('%d-%b-%Y %I:%M %p')}`.\n\n"
                "[Click me to Invite EliteQ Pro Bot to your server](https://discord.gg/R788jZAA56)\n"
            ),
        )

        if member not in self.bot.server.members:
            _e.description += f"\n\n[To claim your Premium Role, Join EliteQ HQ]({self.bot.config.SERVER_LINK})."

        _view = discord.ui.View(timeout=None)

        try:
            await member.send(embed=_e, view=_view)
        except discord.HTTPException:
            pass


async def setup(bot: EliteQ) -> None:
    await bot.add_cog(PremiumCog(bot))
