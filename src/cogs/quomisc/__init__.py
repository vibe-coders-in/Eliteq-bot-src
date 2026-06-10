from __future__ import annotations

import typing

if typing.TYPE_CHECKING:
    from core import EliteQ

import inspect
import itertools
import math
import os
from collections import Counter
from datetime import datetime, timedelta, timezone

import discord
import pkg_resources
import psutil
import pygit2
import platform
from discord.ext import commands

from cogs.quomisc.helper import format_relative
from core import Cog, Context, EliteQView
from models import Commands, Guild, User, Votes
from utils import LinkButton, LinkType, QuoColor, checks, get_ipm, human_timedelta, truncate_string

from .alerts import *
from .dev import *
from .views import MoneyButton, SetupButtonView, VoteButton


class Quomisc(Cog, name="quomisc"):
    def __init__(self, bot: EliteQ):
        self.bot = bot

    @commands.command(aliases=("inv",))
    async def invite(self, ctx: Context):
        """EliteQ Invite Links."""
        v = discord.ui.View(timeout=None)
        v.add_item(
            discord.ui.Button(
                style=discord.ButtonStyle.link, label="Invite EliteQ (Me)", url=self.bot.config.BOT_INVITE, row=1
            )
        )
        v.add_item(
            discord.ui.Button(
                style=discord.ButtonStyle.link, label="Invite EliteQ Pro", url=self.bot.config.PRO_LINK, row=2
            )
        )
        v.add_item(
            discord.ui.Button(
                style=discord.ButtonStyle.link, label="Join Support Server", url=self.bot.config.SERVER_LINK, row=3
            )
        )

        await ctx.reply(view=v)

    async def make_private_channel(self, ctx: Context) -> discord.TextChannel:
        support_link = f"[Support Server]({ctx.config.SERVER_LINK})"
        invite_link = f"[Invite Me]({ctx.config.BOT_INVITE})"
        vote_link = f"[Vote]({ctx.config.WEBSITE}/vote)"
        source = f"[Source]({ctx.config.REPOSITORY})"

        guild = ctx.guild
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            guild.me: discord.PermissionOverwrite(
                read_messages=True,
                send_messages=True,
                read_message_history=True,
                embed_links=True,
                attach_files=True,
                manage_channels=True,
            ),
            ctx.author: discord.PermissionOverwrite(read_messages=True, send_messages=True, read_message_history=True),
        }
        channel = await guild.create_text_channel(
            "eliteq-private", overwrites=overwrites, reason=f"Made by {str(ctx.author)}"
        )
        await Guild.filter(guild_id=ctx.guild.id).update(private_channel=channel.id)

        e = self.bot.embed(ctx)
        e.add_field(
            name="**What is this channel for?**",
            inline=False,
            value="This channel is made for EliteQ to send important announcements and activities that need your attention. If anything goes wrong with any of my functionality I will notify you here. Important announcements from the developer will be sent directly here too.\n\nYou can test my commands in this channel if you like. Kindly don't delete it , some of my commands won't work without this channel.",
        )
        e.add_field(
            name="**__Important Links__**", value=f"{support_link} | {invite_link} | {vote_link} | {source}", inline=False
        )

        links = [LinkType("Support Server", ctx.config.SERVER_LINK)]
        view = LinkButton(links)
        m = await channel.send(embed=e, view=view)
        await m.pin()

        return channel

    @commands.command(name="setup")
    @commands.has_permissions(manage_guild=True)
    @commands.bot_has_guild_permissions(manage_channels=True, manage_webhooks=True)
    async def setup_cmd(self, ctx: Context):
        """
        Setup EliteQ in the current server.
        This creates a private channel in the server. You can rename that if you like.
        EliteQ requires manage channels and manage wehooks permissions for this to work.
        You must have manage server permission.
        """

        _view = SetupButtonView(ctx)
        _view.add_item(EliteQView.tricky_invite_button())
        record = await Guild.get(guild_id=ctx.guild.id)

        if record.private_ch is not None:
            return await ctx.error(f"You already have a private channel ({record.private_ch.mention})", view=_view)
        channel = await self.make_private_channel(ctx)
        await ctx.success(f"Created {channel.mention}", view=_view)

    def get_bot_uptime(self, *, brief=False):
        return human_timedelta(self.bot.start_time, accuracy=None, brief=brief, suffix=False)

    @staticmethod
    def format_commit(commit):  # source: R danny
        short, _, _ = commit.message.partition("\n")
        short_sha2 = commit.hex[0:6]
        commit_tz = timezone(timedelta(minutes=commit.commit_time_offset))
        commit_time = datetime.fromtimestamp(commit.commit_time).astimezone(commit_tz)

        # [`hash`](url) message (offset)
        offset = format_relative(commit_time.astimezone(timezone.utc))
        return f"[`{short_sha2}`](https://github.com/EliteQ/EliteQ-Bot/commit/{commit.hex}) {truncate_string(short,40)} ({offset})"

    def get_last_commits(self, count=3):
        repo = pygit2.Repository(".git")
        commits = list(itertools.islice(repo.walk(repo.head.target, pygit2.GIT_SORT_TOPOLOGICAL), count))
        return "\n".join(self.format_commit(c) for c in commits)

    @commands.command(aliases=("stats",))
    @commands.cooldown(1, 10, commands.BucketType.guild)
    async def about(self, ctx: Context):
        """Statistics of EliteQ."""
        db_latency = await self.bot.db_latency

        version = discord.__version__
        revision = self.get_last_commits()

        total_memory = psutil.virtual_memory().total >> 20
        used_memory = psutil.virtual_memory().used >> 20
        cpu_used = str(psutil.cpu_percent())

        total_members = sum(g.member_count for g in self.bot.guilds)
        cached_members = len(self.bot.users)

        total_command_uses = await Commands.all().count()
        user_invokes = await Commands.filter(user_id=ctx.author.id, guild_id=ctx.guild.id).count() or 0
        server_invokes = await Commands.filter(guild_id=ctx.guild.id).count() or 0

        chnl_count = Counter(map(lambda ch: ch.type, self.bot.get_all_channels()))

        owner = await self.bot.getch(self.bot.get_user, self.bot.fetch_user, 162213250719547392)

        msges = self.bot.seen_messages

        embed = discord.Embed(
            title=f"{self.bot.user.name} | Statistics",
            color=discord.Color.blurple(),
            url=ctx.config.SERVER_LINK
        )
        embed.description = (
            f"✨ **Latest Changes:**\n{revision}\n"
        )
        embed.set_author(name=f"{owner}", icon_url=owner.display_avatar.url)

        # Bot Statistics Section
        embed.add_field(
            name="<:tour:1364257070156742799> EliteQ Statistics",
            value=(
                f"<:user:1365647480359751730> **User's :** `{total_members:,}`\n"
                f"<a:server:1365647895206035519> **Server's :** `{len(self.bot.guilds):,}`\n"
                f"<:chnnnel:1365648306293833799> **Channels :** `{chnl_count[discord.ChannelType.text] + chnl_count[discord.ChannelType.voice]:,}`\n"
                f"<:test:1365648885317374056> **Total Messages Seen :** `{msges:,}`\n"
                f"<:cmd:1365649181414522931> **Total Commands Used :** `{total_command_uses:,} (Global)`/`{user_invokes:,}(You)`\n"
                f"<:time:1365649373349937183> **Uptime :** `{self.get_bot_uptime(brief=True)}`\n"
            ),
            inline=False
        )

        # System Info Section
        embed.add_field(
            name="<:pc:1365649892768219177> System Info",
            value=(
                f"💾 **RAM :** `{used_memory}/{total_memory} MB`\n"
                f"🧠 **CPU :** `{cpu_used}%` used\n"
                "<:js:1365650430360551525> **discord.js :** `v14.0`"
            ),
            inline=True
        )

        # Technical Details Section
        embed.add_field(
            name="<:info:1365651847435522098> Technical Details",
            value=(
                f"🏓 **Ping:** `{round(self.bot.latency * 1000, 2)} ms`\n"
                f"🗄 **Database:** `{db_latency}`\n"
            ),
            inline=True
        )

        # Top 3 servers by member count
        top_guilds = sorted(self.bot.guilds, key=lambda g: g.member_count or 0, reverse=True)[:3]
        top_servers = "\n".join(
            f"`{idx+1}.` **{guild.name}** ({guild.member_count} members)" for idx, guild in enumerate(top_guilds)
        )

        embed.add_field(
            name="<a:server:1365647895206035519> **Tuested By Servers**",
            value=top_servers or "No servers found.",
            inline=False
        )

        embed.set_footer(
            text="Made With discord.js v14.0",
            icon_url="https://cdn.discordapp.com/attachments/1363820063689281596/1365608286820241448/image-removebg-preview.png?ex=680ded53&is=680c9bd3&hm=fb4f4b0d17ed110c76d6288cc1cc470a85becef25f95d750c5f8cf393e7259ee&"
        )

        links = [
            LinkType("Support Server", ctx.config.SERVER_LINK),
            LinkType("Invite Me", ctx.config.BOT_INVITE)
        ]
        await ctx.send(embed=embed, embed_perms=True, view=LinkButton(links))

    @commands.command()
    async def ping(self, ctx: Context):
        """Check how the bot is doing"""
        await ctx.send(f"Bot: `{round(self.bot.latency*1000, 2)} ms`, Database: `{await self.bot.db_latency}`")

    @commands.command()
    @commands.has_permissions(manage_guild=True)
    async def prefix(self, ctx: Context, *, new_prefix: str = None):
        """Change your server's prefix"""

        if not new_prefix:
            prefix = self.bot.cache.guild_data[ctx.guild.id].get("prefix", "q")
            return await ctx.simple(f"Prefix for this server is `{prefix}`")

        if len(new_prefix) > 5:
            return await ctx.error(f"Prefix cannot contain more than 5 characters.")

        self.bot.cache.guild_data[ctx.guild.id]["prefix"] = new_prefix
        await Guild.filter(guild_id=ctx.guild.id).update(prefix=new_prefix)
        await ctx.success(f"Updated server prefix to: `{new_prefix}`")

    @commands.command()
    @commands.has_permissions(manage_guild=True)
    @checks.is_premium_guild()
    async def color(self, ctx: Context, *, new_color: QuoColor):
        """Change color of EliteQ's embeds"""
        color = int(str(new_color).replace("#", ""), 16)  # The hex value of a color.

        self.bot.cache.guild_data[ctx.guild.id]["color"] = color
        await Guild.filter(guild_id=ctx.guild.id).update(embed_color=color)
        await ctx.success(f"Updated server color.")

    @commands.command()
    @checks.is_premium_guild()
    @commands.has_permissions(manage_guild=True)
    async def footer(self, ctx: Context, *, new_footer: str):
        """Change footer of embeds sent by EliteQ"""
        if len(new_footer) > 50:
            return await ctx.success(f"Footer cannot contain more than 50 characters.")

        self.bot.cache.guild_data[ctx.guild.id]["footer"] = new_footer
        await Guild.filter(guild_id=ctx.guild.id).update(embed_footer=new_footer)
        await ctx.send(f"Updated server footer.")

    @commands.hybrid_command()
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def contributors(self, ctx):
        """People who made EliteQ Possible."""
        url = "https://api.github.com/repos/eliteq_scrims_manager_bot/eliteq/contributors"  # replace with your repo

        e = discord.Embed(
            title="Project Contributors",
            color=self.bot.color,
            timestamp=self.bot.current_time
        )

        async with self.bot.session.get(url) as response:
            if response.status != 200:
                e.description = "EliteQ Devs"
                return await ctx.send(embed=e)

            data = await response.json()

            e.description = ""
            for idx, contributor in enumerate(data, start=1):
                if contributor.get("type") == "Bot":
                    continue

                e.description += (
                    f"`{idx:02}.` [{contributor['login']} ({contributor['contributions']})]({contributor['html_url']})\n"
                )

        await ctx.send(embed=e)

    @commands.command()
    @commands.is_owner()
    async def servers(self, ctx: Context):
        """Shows all servers the bot is in, with member counts."""
        guilds = sorted(self.bot.guilds, key=lambda g: g.member_count or 0, reverse=True)
        per_page = 10
        pages = math.ceil(len(guilds) / per_page)

        def make_embed(page: int):
            start = page * per_page
            end = start + per_page
            embed = discord.Embed(
                title=f"EliteQ's Servers ({len(guilds)})",
                color=discord.Color.blurple(),
                description="**List of all servers I'm in, sorted by member count:**"
            )
            for idx, guild in enumerate(guilds[start:end], start=start+1):
                embed.add_field(
                    name=f"`{idx}.` {guild.name}",
                    value=f"👥 Members: `{guild.member_count}`\n🆔 ID: `{guild.id}`",
                    inline=False
                )
            embed.set_footer(text=f"Page {page+1}/{pages} • Requested by {ctx.author}", icon_url=ctx.author.display_avatar.url)
            return embed

        if pages == 1:
            await ctx.send(embed=make_embed(0))
            return

        # Pagination with buttons
        class ServerPages(discord.ui.View):
            def __init__(self):
                super().__init__(timeout=60)
                self.page = 0

            @discord.ui.button(label="⏮️", style=discord.ButtonStyle.gray)
            async def first(self, interaction: discord.Interaction, button: discord.ui.Button):
                self.page = 0
                await interaction.response.edit_message(embed=make_embed(self.page), view=self)

            @discord.ui.button(label="⬅️", style=discord.ButtonStyle.gray)
            async def prev(self, interaction: discord.Interaction, button: discord.ui.Button):
                if self.page > 0:
                    self.page -= 1
                    await interaction.response.edit_message(embed=make_embed(self.page), view=self)
                else:
                    await interaction.response.defer()

            @discord.ui.button(label="➡️", style=discord.ButtonStyle.gray)
            async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
                if self.page < pages - 1:
                    self.page += 1
                    await interaction.response.edit_message(embed=make_embed(self.page), view=self)
                else:
                    await interaction.response.defer()

            @discord.ui.button(label="⏭️", style=discord.ButtonStyle.gray)
            async def last(self, interaction: discord.Interaction, button: discord.ui.Button):
                self.page = pages - 1
                await interaction.response.edit_message(embed=make_embed(self.page), view=self)

            async def interaction_check(self, interaction: discord.Interaction) -> bool:
                return interaction.user.id == ctx.author.id

        view = ServerPages()
        await ctx.send(embed=make_embed(0), view=view)

async def setup(bot: EliteQ) -> None:
    await bot.add_cog(Quomisc(bot))
    await bot.add_cog(Dev(bot))
    await bot.add_cog(QuoAlerts(bot))
