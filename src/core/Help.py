from __future__ import annotations

from difflib import get_close_matches
from typing import List, Mapping, Dict

import discord
from discord.ext import commands
from discord import app_commands

import config
from models import Guild
from utils import LinkButton, LinkType, QuoPaginator, discord_timestamp, truncate_string

from .Cog import Cog


class HelpCommand(commands.HelpCommand):
    def __init__(self) -> None:
        super().__init__(
            verify_checks=False,
            command_attrs={
                "cooldown": commands.CooldownMapping.from_cooldown(1, 8.0, commands.BucketType.member),
                "help": "Shows help about the bot, a command, or a category",
            },
        )

    @property
    def color(self):
        return self.context.bot.color
        
    async def get_slash_commands(self) -> Dict[str, List[discord.app_commands.Command]]:
        """Get all slash commands organized by category"""
        result = {}
        
        # Get all app commands from the bot's tree
        cmds = self.context.bot.tree.get_commands()
        
        for cmd in cmds:
            # Handle group commands
            if isinstance(cmd, app_commands.Group):
                result[cmd.name] = list(cmd.commands)
            else:
                # For top-level commands, use "General" category
                if "General" not in result:
                    result["General"] = []
                result["General"].append(cmd)
                
        return result

    async def send_bot_help(self, mapping: Mapping[Cog, List[commands.Command]]):
        ctx = self.context

        hidden = ("HelpCog", "Dev")

        embed = discord.Embed(color=self.color)

        server = f"[Support Server]({config.SERVER_LINK})"
        invite = f"[Invite Me]({config.BOT_INVITE})"
        dashboard = f"[Privacy Policy](https://docs.google.com/document/d/104uiSzIlfd4DkQWM9Vh8W0a3pINnV7ToTHJv5kTT6xU/edit?usp=sharing)"

        embed.description = f"{server} **|** {invite} **|** {dashboard}\n\n"

        guild = await Guild.get_or_none(pk=ctx.guild.id)
        if guild and guild.is_premium:
            embed.description += f"<a:premium:1364129456767369216> [__Server Premium ending:__]({config.SERVER_LINK}) {discord_timestamp(guild.premium_end_time)}"

        # Regular prefixed commands
        for cog, cmds in mapping.items():
            if cog and cog.qualified_name not in hidden and await self.filter_commands(cmds, sort=True):
                embed.add_field(
                    inline=False,
                    name=cog.qualified_name.title(),
                    value=", ".join(map(lambda x: f"`{x}`", cog.get_commands())),
                )

        # Add slash commands section
        slash_commands = await self.get_slash_commands()
        if slash_commands:
            embed.add_field(
                inline=False,
                name="Slash Commands",
                value="Use `/` to access these commands directly in Discord",
            )
            
            for category, commands_list in slash_commands.items():
                if commands_list:
                    cmd_list = []
                    for cmd in commands_list:
                        cmd_list.append(f"`{cmd.name}`")
                    
                    embed.add_field(
                        inline=False,
                        name=f"/{category}" if category != "General" else "General Slash Commands",
                        value=", ".join(cmd_list),
                    )

        links = [
            LinkType("Support Server", config.SERVER_LINK),
            LinkType("Invite Me", config.BOT_INVITE),
        ]
        await ctx.send(embed=embed, embed_perms=True, view=LinkButton(links))

    async def send_group_help(self, group: commands.Group):
        prefix = self.context.prefix

        if not group.commands:
            return await self.send_command_help(group)

        embed = discord.Embed(color=discord.Color(self.color))

        embed.title = f"{group.qualified_name} {group.signature}"
        _help = group.help or "No description provided..."

        _cmds = "\n".join(f"`{prefix}{c.qualified_name}` : {truncate_string(c.short_doc,60)}" for c in group.commands)

        embed.description = f"> {_help}\n\n**Subcommands**\n{_cmds}"

        embed.set_footer(text=f'Use "{prefix}help <command>" for more information.')

        if group.aliases:
            embed.add_field(
                name="Aliases",
                value=", ".join(f"`{aliases}`" for aliases in group.aliases),
                inline=False,
            )

        examples = []
        if group.extras:
            if _gif := group.extras.get("gif"):
                embed.set_image(url=_gif)

            if _ex := group.extras.get("examples"):
                examples = [f"{self.context.prefix}{i}" for i in _ex]

        if examples:
            examples: str = "\n".join(examples)  # type: ignore
            embed.add_field(name="Examples", value=f"```{examples}```")

        await self.context.send(embed=embed, embed_perms=True)

    async def send_cog_help(self, cog: Cog):
        paginator = QuoPaginator(self.context, per_page=14)
        c = 0
        for cmd in cog.get_commands():
            if not cmd.hidden:
                # Fix: Change c.short_doc to cmd.short_doc
                _brief = "No Information..." if not cmd.short_doc else truncate_string(cmd.short_doc, 60)
                paginator.add_line(f"`{cmd.qualified_name}` : {_brief}")
                c += 1

        paginator.title = f"{cog.qualified_name.title()} ({c})"
        await paginator.start()
        
    async def send_slash_command_help(self, command_name: str):
        """Get help for a slash command"""
        # Strip the leading slash if present
        if command_name.startswith('/'):
            command_name = command_name[1:]
            
        # Check if it's a group command
        for cmd in self.context.bot.tree.get_commands():
            if cmd.name.lower() == command_name.lower():
                embed = discord.Embed(color=self.color, title=f"Slash Command: /{cmd.name}")
                embed.description = cmd.description or "No description provided"
                
                # If it's a group, show subcommands
                if isinstance(cmd, app_commands.Group):
                    subcommands = []
                    for subcmd in cmd.commands:
                        subcommands.append(f"`/{cmd.name} {subcmd.name}` - {subcmd.description or 'No description'}")
                    
                    if subcommands:
                        embed.add_field(name="Subcommands", value="\n".join(subcommands), inline=False)
                # If it's a regular command, show parameters
                elif hasattr(cmd, 'parameters') and cmd.parameters:
                    params = []
                    for param in cmd.parameters:
                        params.append(f"`{param.name}` - {param.description or 'No description'}")
                    
                    if params:
                        embed.add_field(name="Parameters", value="\n".join(params), inline=False)
                
                await self.context.send(embed=embed)
                return
                
        # Check subcommands if not found as main command
        parts = command_name.split()
        if len(parts) == 2:  # Check if it's a subcommand format "group subcommand"
            group_name, sub_name = parts
            
            for cmd in self.context.bot.tree.get_commands():
                if isinstance(cmd, app_commands.Group) and cmd.name.lower() == group_name.lower():
                    for subcmd in cmd.commands:
                        if subcmd.name.lower() == sub_name.lower():
                            embed = discord.Embed(color=self.color, title=f"Slash Command: /{group_name} {sub_name}")
                            embed.description = subcmd.description or "No description provided"
                            
                            # Show parameters
                            if hasattr(subcmd, 'parameters') and subcmd.parameters:
                                params = []
                                for param in subcmd.parameters:
                                    params.append(f"`{param.name}` - {param.description or 'No description'}")
                                
                                if params:
                                    embed.add_field(name="Parameters", value="\n".join(params), inline=False)
                            
                            await self.context.send(embed=embed)
                            return
        
        await self.context.send(f"Could not find slash command `/{command_name}`")

    async def send_command_help(self, cmd: commands.Command):
        # Check if this is a slash command request (starts with /)
        if isinstance(cmd.name, str) and cmd.name.startswith('/'):
            await self.send_slash_command_help(cmd.name)
            return
            
        embed = discord.Embed(color=self.color)
        embed.title = "Command: " + cmd.qualified_name

        examples = []

        alias = ",".join((f"`{alias}`" for alias in cmd.aliases)) if cmd.aliases else "No aliases"
        _text = (
            f"**Description:** {cmd.help or 'No help found...'}\n"
            f"**Usage:** `{self.get_command_signature(cmd)}`\n"
            f"**Aliases:** {alias}\n"
            f"**Examples:**"
        )

        if cmd.extras:
            if _gif := cmd.extras.get("gif"):
                embed.set_image(url=_gif)

            if _ex := cmd.extras.get("examples"):
                examples = [f"{self.context.prefix}{i}" for i in _ex]

        examples: str = "\n".join(examples) if examples else "Command has no examples"  # type: ignore

        _text += f"```{examples}```"

        embed.description = _text

        await self.context.send(embed=embed, embed_perms=True)

    async def command_not_found(self, string: str):
        # Check if it's a slash command (starts with /)
        if string.startswith('/'):
            await self.send_slash_command_help(string)
            return None
            
        message = f"Could not find the `{string}` command. "
        commands_list = (str(cmd) for cmd in self.context.bot.walk_commands())

        if dym := "\n".join(get_close_matches(string, commands_list)):
            message += f"Did you mean...\n{dym}"

        return message


# Add a SlashHelpCog to handle /help command
class SlashHelpCog(Cog):
    """Slash command help system"""
    
    def __init__(self, bot):
        self.bot = bot
        super().__init__()
    
    @app_commands.command(name="help")
    @app_commands.describe(command="The command to get help for")
    async def help_slash(self, interaction: discord.Interaction, command: str = None):
        """Get help with EliteQ bot commands"""
        await interaction.response.defer(ephemeral=True)
        
        if command:
            # Help for specific command
            embed = discord.Embed(color=self.bot.color, title=f"Help: /{command}")
            
            # Check for group commands
            for cmd in self.bot.tree.get_commands():
                if cmd.name == command:
                    embed.description = cmd.description or "No description provided"
                    
                    # If it's a group, show subcommands
                    if isinstance(cmd, app_commands.Group):
                        subcommands = []
                        for subcmd in cmd.commands:
                            subcommands.append(f"`/{cmd.name} {subcmd.name}` - {subcmd.description or 'No description'}")
                        
                        if subcommands:
                            embed.add_field(name="Subcommands", value="\n".join(subcommands), inline=False)
                    
                    await interaction.followup.send(embed=embed, ephemeral=True)
                    return
            
            # If we get here, command wasn't found
            embed.description = f"Command `/{command}` not found"
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            # General help
            embed = discord.Embed(color=self.bot.color, title="EliteQ Bot Commands")
            embed.description = "Here are all available commands:\n\n"
            
            # Add slash commands
            slash_commands = self.bot.tree.get_commands()
            if slash_commands:
                embed.add_field(
                    name="Slash Commands",
                    value=", ".join(f"`/{cmd.name}`" for cmd in slash_commands),
                    inline=False
                )
                
                # Add specific info for each group
                for cmd in slash_commands:
                    if isinstance(cmd, app_commands.Group):
                        embed.add_field(
                            name=f"/{cmd.name} Subcommands",
                            value=", ".join(f"`{subcmd.name}`" for subcmd in cmd.commands) or "No subcommands",
                            inline=False
                        )
            
            await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot):
    """Setup function for the help cog"""
    bot.help_command = HelpCommand()
    await bot.add_cog(SlashHelpCog(bot))