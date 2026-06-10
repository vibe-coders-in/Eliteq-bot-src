from __future__ import annotations

import asyncio
import discord
import re
from discord.ui import Modal, TextInput
from typing import Optional, Union
import io

from core import Context, EliteQView
from core.embeds import EmbedBuilder
from cogs.utility.views.embeds import EmbedSend, EmbedCancel
from models import Ticket
from utils import Prompt, emote


def extract_id_from_mention(text: str) -> Optional[int]:
    """Extract ID from channel, role or category mention or raw ID"""
    # Check for mentions (<#id>, @role, etc)
    mention_match = re.search(r'<[@#&]{1,2}(\d+)>', text)
    if mention_match:
        return int(mention_match.group(1))
    
    # Check for raw ID
    id_match = re.search(r'(\d{17,20})', text)
    if id_match:
        return int(id_match.group(1))
    
    return None


class TicketPanelView(discord.ui.View):
    def __init__(self, bot, record_id):
        super().__init__(timeout=None)  # Make the view persistent
        self.bot = bot
        self.record_id = record_id
        
        # IMPORTANT: Set custom_id for ALL buttons with the record_id to ensure persistence
        if record_id:
            for child in self.children:
                if isinstance(child, discord.ui.Button):
                    # Update custom_id to include record_id
                    base_id = child.custom_id.split(":")[0] if ":" in child.custom_id else child.custom_id
                    child.custom_id = f"{base_id}:{record_id}"
        
    # Ensure the interaction is valid
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return True

    @discord.ui.button(label="Create Ticket", style=discord.ButtonStyle.primary, emoji="🎫", custom_id="create_ticket")
    async def create_ticket_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)

        # Extract the ticket ID from the custom_id
        record_id = self.record_id
        custom_id = interaction.data.get("custom_id", "")
        
        # Log the received custom_id for debugging
        print(f"Received custom_id: {custom_id}")
        
        # If no record_id is stored in the view, try to extract it from the custom_id
        if not record_id and ":" in custom_id:
            try:
                record_id = int(custom_id.split(":", 1)[1])
                print(f"Extracted record_id: {record_id} from custom_id: {custom_id}")
            except (ValueError, IndexError) as e:
                print(f"Error extracting record_id from {custom_id}: {str(e)}")
                pass
        
        # If we still don't have a record_id, try to find one based on the message
        if not record_id and interaction.message:
            try:
                ticket_record = await Ticket.get_or_none(message_id=interaction.message.id)
                if ticket_record:
                    record_id = ticket_record.id
                    print(f"Found record_id: {record_id} from message_id: {interaction.message.id}")
            except Exception as e:
                print(f"Error finding ticket by message_id: {str(e)}")
        
        # If we still don't have a record_id, log and return an error
        if not record_id:
            print(f"Error: No record_id found in ticket button. Custom ID: {custom_id}")
            return await interaction.followup.send("This ticket panel is no longer valid. Please contact an administrator to recreate it.", ephemeral=True)
                
        # Get the ticket record from the database
        record = await Ticket.get_or_none(id=record_id)
        if not record:
            return await interaction.followup.send("This ticket configuration has been deleted. Please contact an administrator.", ephemeral=True)

        # Check existing tickets for this user to prevent multiple tickets
        guild = interaction.guild
        user = interaction.user
        
        # Check if user already has an open ticket
        for channel in guild.text_channels:
            if channel.category_id == record.category_id and channel.topic and f"Ticket Owner: {user.id}" in channel.topic:
                return await interaction.followup.send(f"You already have an open ticket: {channel.mention}", ephemeral=True)
        # ✅ Phase 1: Temporarily allow user to send messages in the current channel
        interaction_channel = interaction.channel
        try:
            await interaction_channel.set_permissions(user, overwrite=discord.PermissionOverwrite(send_messages=True))
            print(f"Temporary permission granted to {user} in {interaction_channel}")
        except Exception as e:
            print(f"Failed to set temporary permissions in panel channel: {e}")

        # Ask for ticket reason
        await interaction.followup.send("Please briefly describe your issue (60s):", ephemeral=True)
        


        try:
            reason_msg = await self.bot.wait_for(
                'message',
                check=lambda m: m.author.id == user.id and m.channel.id == interaction.channel.id,
                timeout=60.0
            )
            reason = reason_msg.content
            
            # Try to delete the user's message to keep channel clean
            try:
                await reason_msg.delete()
            except discord.HTTPException:
                pass
                
        except asyncio.TimeoutError:
            return await interaction.followup.send("Ticket creation canceled - you took too long to respond.", ephemeral=True)
        
        # Create the ticket channel
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            user: discord.PermissionOverwrite(read_messages=True, send_messages=True),
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True, manage_channels=True),
        }
        
        # ✅ Phase 2: Remove the temporary send_messages permission
        try:
            await interaction_channel.set_permissions(user, overwrite=None)
            print(f"Temporary permission removed for {user} in {interaction_channel}")
        except Exception as e:
            print(f"Failed to remove temporary permission: {e}")
            
        # Add support role permissions if it exists
        if record.support_role:
            overwrites[record.support_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)
            
        # Create the channel
        ticket_channel = await record.category.create_text_channel(
            name=f"ticket-{user.name}",
            topic=f"Ticket Owner: {user.id}",
            overwrites=overwrites
        )
        
        # Create the embed for the ticket using ALL the saved custom embed properties
        # Use default values for any missing properties
        title = record.open_embed_title or "Ticket Created"
        description = f"{record.ticket_open_message}\n\n**Reason:** {reason}"
        color = record.open_embed_color or 0x5865F2
        
        embed = discord.Embed(
            title=title,
            description=description,
            color=color
        )
        
        # Set thumbnail if saved
        if record.open_embed_thumbnail:
            embed.set_thumbnail(url=record.open_embed_thumbnail)
            
        # Set image if saved
        if record.open_embed_image:
            embed.set_image(url=record.open_embed_image)
        
        # Set footer - include the opener's name and avatar
        footer_text = record.open_embed_footer or f"Opened by {user}"
        footer_icon = record.open_embed_footer_icon or user.display_avatar.url
        embed.set_footer(text=footer_text, icon_url=footer_icon)
        
        # Determine if we should ping the support role
        content = None
        if record.ping_support and record.support_role:
            content = record.support_role.mention
            
        # Send the opening message
        await ticket_channel.send(content=content, embed=embed)
        
        # Add ticket control panel 
        control_view = TicketControlView(self.bot, record.id)
        control_message = await ticket_channel.send("Ticket Controls:", view=control_view)
        
        # Confirm to the user
        await interaction.followup.send(f"✅ Your ticket has been created: {ticket_channel.mention}", ephemeral=True)


class TicketControlView(discord.ui.View):
    def __init__(self, bot, record_id):
        super().__init__(timeout=None)
        self.bot = bot
        self.record_id = record_id
        
        # IMPORTANT: Set custom_id for ALL buttons with the record_id to ensure persistence
        if record_id:
            for child in self.children:
                if isinstance(child, discord.ui.Button):
                    # Update custom_id to include record_id
                    base_id = child.custom_id.split(":")[0] if ":" in child.custom_id else child.custom_id
                    child.custom_id = f"{base_id}:{record_id}"
    
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return True
    
    @discord.ui.button(label="Close", style=discord.ButtonStyle.red, emoji="🔒", custom_id="close_ticket")
    async def close_ticket_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        
        # Extract the ticket ID from the custom_id
        record_id = self.record_id
        custom_id = interaction.data.get("custom_id", "")
        
        # Log the received custom_id for debugging
        print(f"Received close button custom_id: {custom_id}")
        
        # If no record_id is stored in the view, try to extract it from the custom_id
        if not record_id and ":" in custom_id:
            try:
                record_id = int(custom_id.split(":", 1)[1])
                print(f"Extracted record_id: {record_id} from custom_id: {custom_id}")
            except (ValueError, IndexError) as e:
                print(f"Error extracting record_id from {custom_id}: {str(e)}")
                pass
        
        # If we still don't have a record_id, log and return an error
        if not record_id:
            print(f"Error: No record_id found in close ticket button. Custom ID: {custom_id}")
            return await interaction.followup.send("This ticket configuration is no longer valid. The ticket can still be closed by an administrator.", ephemeral=True)
                
        record = await Ticket.get_or_none(id=record_id)
        if not record:
            return await interaction.followup.send("This ticket configuration has been deleted. The ticket can still be closed by an administrator.", ephemeral=True)
            
        # Confirm closing
        confirm_view = Prompt(interaction.user.id)
        await interaction.followup.send("Are you sure you want to close this ticket?", view=confirm_view, ephemeral=True)
        await confirm_view.wait()
        
        if not confirm_view.value:
            return
            
        # Create transcript if needed
        if record.transcript_channel:
            try:
                # Basic transcript - get messages from channel
                messages = []
                async for message in interaction.channel.history(limit=500, oldest_first=True):
                    content = message.content or ""
                    if message.embeds:
                        content += f" [Embed: {message.embeds[0].title}]"
                    messages.append(f"[{message.created_at.strftime('%Y-%m-%d %H:%M')}] {message.author}: {content}")
                
                transcript_content = "\n".join(messages)
                
                # Create a transcript embed
                transcript_embed = discord.Embed(
                    title=f"Ticket Transcript - {interaction.channel.name}",
                    color=0x5865F2,
                    timestamp=discord.utils.utcnow()
                )
                
                # Parse the ticket owner from the channel topic
                owner_id = None
                if interaction.channel.topic:
                    try:
                        owner_id = int(interaction.channel.topic.split("Ticket Owner: ")[1])
                    except (IndexError, ValueError):
                        pass
                
                if owner_id:
                    owner = interaction.guild.get_member(owner_id) or await self.bot.fetch_user(owner_id)
                    transcript_embed.add_field(name="Ticket Owner", value=f"{owner.mention} ({owner.id})")
                
                transcript_embed.add_field(name="Closed By", value=f"{interaction.user.mention} ({interaction.user.id})")
                
                # Save the transcript - use io.StringIO
                file = discord.File(
                    fp=io.StringIO(transcript_content),
                    filename=f"transcript-{interaction.channel.name}.txt"
                )
                
                await record.transcript_channel.send(embed=transcript_embed, file=file)
                
            except Exception as e:
                print(f"Error creating transcript: {e}")
                await interaction.followup.send(f"Error creating transcript: {str(e)}", ephemeral=True)
        
        # Delete the ticket channel
        await interaction.followup.send("Closing ticket and deleting channel in 5 seconds...", ephemeral=True)
        await asyncio.sleep(5)
        try:
            await interaction.channel.delete(reason=f"Ticket closed by {interaction.user}")
        except discord.HTTPException as e:
            await interaction.followup.send(f"Error deleting channel: {str(e)}", ephemeral=True)


class TicketEmbedBuilder(EmbedBuilder):
    """Extended EmbedBuilder for ticket panel and open message customization"""
    def __init__(self, ctx: Context, ticket_record: Ticket, message_type: str = "panel", **kwargs):
        super().__init__(ctx, **kwargs)
        self.record = ticket_record
        self.message_type = message_type  # "panel" or "open"
        
        # Add save and cancel buttons
        self.add_item(TicketEmbedSave(self.record.panel_channel, self.message_type))
        self.add_item(EmbedCancel())
    
    async def initialize_embed(self):
        """Initialize the embed with current values from the ticket record"""
        if self.message_type == "panel":
            # Panel message embed
            self.embed = discord.Embed(
                title="🎫 Support Ticket System",
                description=self.record.panel_message,
                color=0x5865F2
            )
            self.embed.set_footer(
                text="EliteQ Advanced Ticket System", 
                icon_url=self.ctx.guild.icon.url if self.ctx.guild.icon else self.ctx.bot.user.avatar.url
            )
        else:
            # Open message embed (to be shown when a ticket is created)
            # Use the saved embed data if available
            title = self.record.open_embed_title or "Ticket Created"
            color = self.record.open_embed_color or 0x5865F2
            
            self.embed = discord.Embed(
                title=title,
                description=self.record.ticket_open_message,
                color=color
            )
            
            # Set thumbnail if saved
            if self.record.open_embed_thumbnail:
                self.embed.set_thumbnail(url=self.record.open_embed_thumbnail)
                
            # Set image if saved
            if self.record.open_embed_image:
                self.embed.set_image(url=self.record.open_embed_image)
            
            # Set footer
            footer_text = self.record.open_embed_footer or "EliteQ Advanced Ticket System"
            footer_icon = self.record.open_embed_footer_icon
            if not footer_icon:
                footer_icon = self.ctx.guild.icon.url if self.ctx.guild.icon else self.ctx.bot.user.avatar.url
                
            self.embed.set_footer(text=footer_text, icon_url=footer_icon)
        
        return self.embed
    
    async def save_to_record(self):
        """Save the customized embed data to the record"""
        if self.message_type == "panel":
            # For panel message, just save the description
            self.record.panel_message = self.embed.description or ""
        else:
            # For open message, save all embed properties
            self.record.ticket_open_message = self.embed.description or ""
            self.record.open_embed_title = self.embed.title
            self.record.open_embed_color = self.embed.color.value if self.embed.color else 0x5865F2
            
            # Save thumbnail URL
            if self.embed.thumbnail and self.embed.thumbnail.url:
                self.record.open_embed_thumbnail = self.embed.thumbnail.url
            else:
                self.record.open_embed_thumbnail = None
                
            # Save image URL
            if self.embed.image and self.embed.image.url:
                self.record.open_embed_image = self.embed.image.url
            else:
                self.record.open_embed_image = None
            
            # Save footer
            if self.embed.footer:
                self.record.open_embed_footer = self.embed.footer.text
                self.record.open_embed_footer_icon = self.embed.footer.icon_url
            
        await self.record.save()
        return self.record


class TicketEmbedSave(EmbedSend):
    """Button to save the ticket embed and update the panel message"""
    view: TicketEmbedBuilder
    
    def __init__(self, channel: discord.TextChannel, message_type: str):
        super().__init__(channel)
        self.message_type = message_type
        
    async def callback(self, interaction: discord.Interaction) -> None:
        # Save embed data to database
        record = await self.view.save_to_record()
        
        if self.message_type == "panel" and record.message_id:
            try:
                # Get the channel and message
                channel = interaction.guild.get_channel(record.panel_channel_id)
                if channel:
                    # Retrieve the existing message
                    message = await channel.fetch_message(record.message_id)
                    
                    # Create new view for the panel
                    panel_view = TicketPanelView(self.view.bot, record.id)
                    
                    # Update message with new embed but keep the view
                    await message.edit(embed=self.view.embed, view=panel_view)
                    
                    await interaction.response.send_message(
                        f"{emote.check} | Ticket panel has been updated in {channel.mention} ([Jump URL](<{message.jump_url}>))", 
                        ephemeral=True
                    )
                    await self.view.on_timeout()
                    return
            except discord.NotFound:
                # Message was deleted, create a new one
                pass
            except Exception as e:
                await interaction.response.send_message(f"An error occurred: {e}", ephemeral=True)
                return
        
        # If we're here, either it's not a panel message, or the message wasn't found
        try:
            if self.message_type == "panel":
                # Create new panel message
                panel_view = TicketPanelView(self.view.bot, record.id)
                m = await self.channel.send(embed=self.view.embed, view=panel_view)
                
                # Save the new message ID
                record.message_id = m.id
                await record.save()
                
                await interaction.response.send_message(
                    f"{emote.check} | New ticket panel has been created in {self.channel.mention} ([Jump URL](<{m.jump_url}>))", 
                    ephemeral=True
                )
            else:
                # Just confirm the ticket open message was saved
                await interaction.response.send_message(
                    f"{emote.check} | Ticket open message has been updated and will be used for new tickets.", 
                    ephemeral=True
                )
                
            await self.view.on_timeout()
            
        except Exception as e:
            await interaction.response.send_message(f"An error occurred: {e}", ephemeral=True)


class PanelMessageModal(Modal):
    def __init__(self, title: str, default_content: str = ""):
        super().__init__(title=title)
        
        self.message = TextInput(
            label="Panel Message",
            style=discord.TextStyle.paragraph,
            placeholder="Enter your ticket panel message here...",
            default=default_content,
            required=True,
            max_length=1000,
        )
        self.add_item(self.message)
        
    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()


class TicketSetupView(EliteQView):
    def __init__(self, ctx: Context, ticket_record: Ticket = None):
        super().__init__(ctx, timeout=180)  # Longer timeout for setup
        self.ctx = ctx
        self.record = ticket_record or Ticket(
            guild_id=ctx.guild.id,
            ticket_open_message="Thank you for creating a ticket. Our support team will assist you shortly."
        )
        
    async def initial_embed(self):
        """Create the initial embed with premium information"""
        panel_count = await Ticket.filter(guild_id=self.ctx.guild.id).count()
        is_premium = await self.ctx.is_premium_guild() if hasattr(self.ctx, "is_premium_guild") else False
        
        embed = discord.Embed(
            title="📝 EliteQ Advanced Ticket System",
            description=(
                f"This server has **{panel_count}** ticket panel{'s' if panel_count != 1 else ''} configured.\n\n"
                f"{'🔓 **PREMIUM**: Create unlimited ticket panels' if is_premium else '⚠️ **FREE TIER**: Only 1 ticket panel allowed'}\n\n"
                "Click the buttons below to manage your ticket panels."
            ),
            color=0x5865F2
        )
        
        embed.add_field(
            name="🔧 Setup Guide",
            value=(
                "• Create a **category** for your tickets\n"
                "• Create a **channel** for the ticket panel\n"
                "• Create a **channel** for transcripts (optional)\n"
                "• Create a **role** for support staff\n"
                "• Click **Setup Ticket Panel**"
            ),
            inline=False
        )
        
        embed.set_footer(text=f"Requested by {self.ctx.author}", icon_url=self.ctx.author.display_avatar.url)
        embed.timestamp = discord.utils.utcnow()
        
        return embed
        
    @discord.ui.button(label="Setup Ticket Panel", style=discord.ButtonStyle.green, emoji="🎫", row=0)
    async def setup_panel_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        
        # Check for premium limit
        is_premium = await self.ctx.is_premium_guild() if hasattr(self.ctx, "is_premium_guild") else False
        panel_count = await Ticket.filter(guild_id=interaction.guild.id).count()
        
        if panel_count >= 1 and not is_premium:
            premium_embed = discord.Embed(
                title="⭐ Premium Required",
                description=(
                    "Free users are limited to **1 ticket panel**.\n\n"
                    "Upgrade to EliteQ Premium to create unlimited ticket panels and access more features!"
                ),
                color=0xF1C40F
            )
            premium_embed.set_footer(text="EliteQ Premium", icon_url=self.ctx.bot.user.avatar.url)
            
            return await interaction.followup.send(embed=premium_embed, ephemeral=True)
        
        # Step 1: Panel Channel - with improved UI
        embed = discord.Embed(
            title="Step 1: Panel Channel",
            description=(
                "📊 Please enter the **channel** where you want to display your ticket panel.\n\n"
                "**You can:**\n"
                "• Mention the channel (#channel-name)\n"
                "• Enter the channel ID\n"
                "• Type 'cancel' to abort setup"
            ),
            color=0x3498DB
        )
        await interaction.followup.send(embed=embed, ephemeral=True)
        
        try:
            msg = await self.ctx.bot.wait_for(
                'message',
                check=lambda m: m.author.id == interaction.user.id and m.channel.id == interaction.channel.id,
                timeout=60.0
            )
            
            if msg.content.lower().strip() == 'cancel':
                return await interaction.followup.send("Setup canceled!", ephemeral=True)
            
            # Extract channel ID from mention or raw ID
            channel_id = extract_id_from_mention(msg.content.strip())
            
            if not channel_id:
                return await interaction.followup.send(
                    embed=discord.Embed(
                        title="❌ Invalid Channel",
                        description="Please provide a valid channel mention or ID. Setup canceled.",
                        color=0xE74C3C
                    ),
                    ephemeral=True
                )
            
            channel = interaction.guild.get_channel(channel_id)
            if not channel or not isinstance(channel, discord.TextChannel):
                return await interaction.followup.send(
                    embed=discord.Embed(
                        title="❌ Invalid Channel",
                        description="That doesn't appear to be a valid text channel. Setup canceled.",
                        color=0xE74C3C
                    ),
                    ephemeral=True
                )
                
            self.record.panel_channel_id = channel_id
            
            # Try to delete user message to keep chat clean
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
                
        except asyncio.TimeoutError:
            return await interaction.followup.send(
                embed=discord.Embed(
                    title="⏱️ Time's Up!",
                    description="Setup timed out. Please try again.",
                    color=0xE74C3C
                ), 
                ephemeral=True
            )
            
        # Step 2: Tickets Category - with improved UI
        embed = discord.Embed(
            title="Step 2: Ticket Category",
            description=(
                "📁 Please enter the **category** where tickets will be created.\n\n"
                "**You can:**\n"
                "• Enter the category ID\n"
                "• Type 'create' to automatically create a new category\n"
                "• Type 'cancel' to abort setup"
            ),
            color=0x3498DB
        )
        await interaction.followup.send(embed=embed, ephemeral=True)
        
        try:
            msg = await self.ctx.bot.wait_for(
                'message',
                check=lambda m: m.author.id == interaction.user.id and m.channel.id == interaction.channel.id,
                timeout=60.0
            )
            
            content = msg.content.lower().strip()
            
            if content == 'cancel':
                return await interaction.followup.send("Setup canceled!", ephemeral=True)
            
            # Auto-create category if requested
            if content == 'create':
                category = await interaction.guild.create_category(
                    name="Tickets",
                    reason=f"Ticket system setup by {interaction.user}"
                )
                self.record.category_id = category.id
                
                # Inform about automatic creation
                await interaction.followup.send(
                    embed=discord.Embed(
                        title="✅ Category Created",
                        description=f"Created category: **{category.name}** (ID: {category.id})",
                        color=0x2ECC71
                    ),
                    ephemeral=True
                )
            else:
                # Extract category ID from raw ID
                category_id = extract_id_from_mention(content)
                
                if not category_id:
                    return await interaction.followup.send(
                        embed=discord.Embed(
                            title="❌ Invalid Category",
                            description="Please provide a valid category ID. Setup canceled.",
                            color=0xE74C3C
                        ),
                        ephemeral=True
                    )
                
                category = interaction.guild.get_channel(category_id)
                
                if not category or not isinstance(category, discord.CategoryChannel):
                    return await interaction.followup.send(
                        embed=discord.Embed(
                            title="❌ Invalid Category",
                            description="That doesn't appear to be a valid category. Setup canceled.",
                            color=0xE74C3C
                        ),
                        ephemeral=True
                    )
                    
                self.record.category_id = category_id
            
            # Try to delete user message to keep chat clean
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
                
        except asyncio.TimeoutError:
            return await interaction.followup.send(
                embed=discord.Embed(
                    title="⏱️ Time's Up!",
                    description="Setup timed out. Please try again.",
                    color=0xE74C3C
                ), 
                ephemeral=True
            )
            
        # Step 3: Transcript Channel - with improved UI
        embed = discord.Embed(
            title="Step 3: Transcript Channel",
            description=(
                "📜 Please enter the **channel** where ticket transcripts will be saved.\n\n"
                "**You can:**\n"
                "• Mention the channel (#channel-name)\n"
                "• Enter the channel ID\n"
                "• Type 'none' to skip transcript logging\n"
                "• Type 'cancel' to abort setup"
            ),
            color=0x3498DB
        )
        await interaction.followup.send(embed=embed, ephemeral=True)
        
        try:
            msg = await self.ctx.bot.wait_for(
                'message',
                check=lambda m: m.author.id == interaction.user.id and m.channel.id == interaction.channel.id,
                timeout=60.0
            )
            
            content = msg.content.lower().strip()
            
            if content == 'cancel':
                return await interaction.followup.send("Setup canceled!", ephemeral=True)
            
            if content == 'none':
                # Skip transcript channel
                self.record.transcript_channel_id = None
                await interaction.followup.send(
                    embed=discord.Embed(
                        title="ℹ️ Transcript Logging Disabled",
                        description="Ticket transcripts will not be saved when tickets are closed.",
                        color=0x95A5A6
                    ),
                    ephemeral=True
                )
            else:
                # Extract channel ID from mention or raw ID
                channel_id = extract_id_from_mention(content)
                
                if not channel_id:
                    return await interaction.followup.send(
                        embed=discord.Embed(
                            title="❌ Invalid Channel",
                            description="Please provide a valid channel mention or ID. Setup canceled.",
                            color=0xE74C3C
                        ),
                        ephemeral=True
                    )
                
                channel = interaction.guild.get_channel(channel_id)
                
                if not channel or not isinstance(channel, discord.TextChannel):
                    return await interaction.followup.send(
                        embed=discord.Embed(
                            title="❌ Invalid Channel",
                            description="That doesn't appear to be a valid text channel. Setup canceled.",
                            color=0xE74C3C
                        ),
                        ephemeral=True
                    )
                    
                self.record.transcript_channel_id = channel_id
            
            # Try to delete user message to keep chat clean
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
                
        except asyncio.TimeoutError:
            return await interaction.followup.send(
                embed=discord.Embed(
                    title="⏱️ Time's Up!",
                    description="Setup timed out. Please try again.",
                    color=0xE74C3C
                ), 
                ephemeral=True
            )
            
        # Step 4: Support Role - with improved UI
        embed = discord.Embed(
            title="Step 4: Support Role",
            description=(
                "👮 Please enter the **role** for support staff.\n\n"
                "**You can:**\n"
                "• Mention the role (@role)\n"
                "• Enter the role ID\n"
                "• Type 'create' to automatically create a support role\n"
                "• Type 'cancel' to abort setup"
            ),
            color=0x3498DB
        )
        await interaction.followup.send(embed=embed, ephemeral=True)
        
        try:
            msg = await self.ctx.bot.wait_for(
                'message',
                check=lambda m: m.author.id == interaction.user.id and m.channel.id == interaction.channel.id,
                timeout=60.0
            )
            
            content = msg.content.lower().strip()
            
            if content == 'cancel':
                return await interaction.followup.send("Setup canceled!", ephemeral=True)
                
            if content == 'create':
                # Create support role
                role = await interaction.guild.create_role(
                    name="Ticket Support",
                    color=discord.Color.blue(),
                    reason=f"Ticket system setup by {interaction.user}"
                )
                self.record.support_role_id = role.id
                
                # Inform about role creation
                await interaction.followup.send(
                    embed=discord.Embed(
                        title="✅ Support Role Created",
                        description=f"Created role: **{role.name}** (ID: {role.id})\n\nRemember to assign this role to your support staff!",
                        color=0x2ECC71
                    ),
                    ephemeral=True
                )
            else:
                # Check for role mentions or IDs
                if msg.role_mentions:
                    role = msg.role_mentions[0]
                    self.record.support_role_id = role.id
                else:
                    # Extract role ID
                    role_id = extract_id_from_mention(content)
                    
                    if not role_id:
                        return await interaction.followup.send(
                            embed=discord.Embed(
                                title="❌ Invalid Role",
                                description="Please provide a valid role mention or ID. Setup canceled.",
                                color=0xE74C3C
                            ),
                            ephemeral=True
                        )
                    
                    role = interaction.guild.get_role(role_id)
                    
                    if not role:
                        return await interaction.followup.send(
                            embed=discord.Embed(
                                title="❌ Invalid Role",
                                description="That doesn't appear to be a valid role. Setup canceled.",
                                color=0xE74C3C
                            ),
                            ephemeral=True
                        )
                        
                    self.record.support_role_id = role_id
            
            # Try to delete user message to keep chat clean
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
                
        except asyncio.TimeoutError:
            return await interaction.followup.send(
                embed=discord.Embed(
                    title="⏱️ Time's Up!",
                    description="Setup timed out. Please try again.",
                    color=0xE74C3C
                ), 
                ephemeral=True
            )
            
        # Step 5: Ping Support Role - with improved UI
        embed = discord.Embed(
            title="Step 5: Notification Settings",
            description=(
                "🔔 Should the support role be pinged when a new ticket is created?\n\n"
                "**Type:**\n"
                "• `yes` - Ping support role (recommended)\n"
                "• `no` - Don't ping support role\n"
                "• `cancel` - Abort setup"
            ),
            color=0x3498DB
        )
        await interaction.followup.send(embed=embed, ephemeral=True)
        
        try:
            msg = await self.ctx.bot.wait_for(
                'message',
                check=lambda m: m.author.id == interaction.user.id and m.channel.id == interaction.channel.id,
                timeout=60.0
            )
            
            content = msg.content.lower().strip()
            
            if content == 'cancel':
                return await interaction.followup.send("Setup canceled!", ephemeral=True)
                
            self.record.ping_support = content == 'yes'
            
            # Try to delete user message to keep chat clean
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
                
        except asyncio.TimeoutError:
            return await interaction.followup.send(
                embed=discord.Embed(
                    title="⏱️ Time's Up!",
                    description="Setup timed out. Please try again.",
                    color=0xE74C3C
                ), 
                ephemeral=True
            )
            
        # Save the record
        await self.record.save()
        
        # Step 6: Panel Message - with improved UI
        embed = discord.Embed(
            title="Final Step: Panel Message",
            description=(
                "📝 Please enter the message that will be displayed on your ticket panel.\n\n"
                "Click the button below to open the message editor.\n\n"
                "**Default message:**\n```Need help? Open a ticket and our support team will assist you.```"
            ),
            color=0x3498DB
        )
        
        # Create panel message modal with default content
        default_content = self.record.panel_message or "Need help? Open a ticket and our support team will assist you."
        modal = PanelMessageModal("Edit Panel Message", default_content)
        
        await interaction.followup.send(
            embed=embed, 
            view=discord.ui.View().add_item(
                discord.ui.Button(label="📝 Edit Panel Message", style=discord.ButtonStyle.primary, custom_id="edit_message")
            ), 
            ephemeral=True
        )
        
        # Wait for button click
        try:
            button_interaction = await self.ctx.bot.wait_for(
                'interaction',
                check=lambda i: i.data.get('custom_id') == 'edit_message' and i.user.id == interaction.user.id,
                timeout=60.0
            )
            await button_interaction.response.send_modal(modal)
            await modal.wait()
            
            if modal.message.value:
                self.record.panel_message = modal.message.value
                await self.record.save()
            
        except asyncio.TimeoutError:
            return await interaction.followup.send(
                embed=discord.Embed(
                    title="⏱️ Time's Up!",
                    description="Setup timed out. Please try again.",
                    color=0xE74C3C
                ), 
                ephemeral=True
            )
        
        # Create and send the ticket panel
        embed = discord.Embed(
            title="🎫 Support Ticket System",
            description=self.record.panel_message,
            color=0x5865F2
        )
        
        embed.set_footer(text=f"EliteQ Advanced Ticket System", icon_url=self.ctx.guild.icon.url if self.ctx.guild.icon else self.ctx.bot.user.avatar.url)
        
        panel_view = TicketPanelView(self.ctx.bot, self.record.id)
        
        # Get panel channel
        panel_channel = interaction.guild.get_channel(self.record.panel_channel_id)
        if not panel_channel:
            return await interaction.followup.send(
                embed=discord.Embed(
                    title="❌ Error",
                    description="Could not find the panel channel. The configuration was saved but the panel could not be sent.",
                    color=0xE74C3C
                ),
                ephemeral=True
            )
        
        # Check if panel already exists and edit it, otherwise create new
        if self.record.message_id:
            try:
                message = await panel_channel.fetch_message(self.record.message_id)
                await message.edit(embed=embed, view=panel_view)
                sent_message = message
            except discord.NotFound:
                sent_message = await panel_channel.send(embed=embed, view=panel_view)
                self.record.message_id = sent_message.id
        else:
            sent_message = await panel_channel.send(embed=embed, view=panel_view)
            self.record.message_id = sent_message.id
            
        # Save the record with the message ID
        await self.record.save()
        
        # Send success message
        success_embed = discord.Embed(
            title="✅ Setup Complete",
            description=(
                f"Your ticket panel has been successfully set up in {panel_channel.mention}!\n\n"
                f"**Panel Message ID:** {sent_message.id}\n"
                f"**Support Role:** <@&{self.record.support_role_id}>\n"
                f"**Ping Support:** {'Yes' if self.record.ping_support else 'No'}\n"
                f"**Transcript Channel:** {f'<#{self.record.transcript_channel_id}>' if self.record.transcript_channel_id else 'None'}"
            ),
            color=0x2ECC71
        )
        success_embed.set_footer(text="You can edit these settings using the other buttons")
        
        await interaction.followup.send(embed=success_embed, ephemeral=True)
        
    @discord.ui.button(label="Delete Panel", style=discord.ButtonStyle.red, emoji="🗑️", row=0)
    async def delete_panel_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        
        # List all ticket panels
        tickets = await Ticket.filter(guild_id=interaction.guild.id)
        if not tickets:
            return await interaction.followup.send("❌ No ticket panels found.", ephemeral=True)
            
        # Create a select menu for the panels
        options = []
        for ticket in tickets:
            channel_name = f"#{getattr(ticket.panel_channel, 'name', 'unknown')}"
            options.append(
                discord.SelectOption(
                    label=f"Panel in {channel_name}",
                    description=f"Panel ID: {ticket.id}",
                    value=str(ticket.id)
                )
            )
            
        # Create the dropdown
        select = discord.ui.Select(
            placeholder="Select a panel to delete...",
            options=options
        )
        
        view = discord.ui.View()
        view.add_item(select)
        
        async def select_callback(select_interaction):
            panel_id = int(select.values[0])
            ticket_panel = await Ticket.get(id=panel_id)
            
            # Confirm deletion
            confirm_view = Prompt(select_interaction.user.id)
            await select_interaction.response.send_message(
                f"Are you sure you want to delete the ticket panel in <#{ticket_panel.panel_channel_id}>?",
                view=confirm_view,
                ephemeral=True
            )
            await confirm_view.wait()
            
            if not confirm_view.value:
                return
                
            # Try to delete the message
            if ticket_panel.message_id:
                try:
                    channel = interaction.guild.get_channel(ticket_panel.panel_channel_id)
                    if channel:
                        message = await channel.fetch_message(ticket_panel.message_id)
                        await message.delete()
                except (discord.NotFound, discord.Forbidden):
                    pass  # Message already deleted or no permissions
            
            # Delete from database
            await ticket_panel.delete()
            
            await select_interaction.followup.send("✅ Ticket panel has been deleted successfully!", ephemeral=True)
            
        select.callback = select_callback
        
        await interaction.followup.send("Select a ticket panel to delete:", view=view, ephemeral=True)
        
    @discord.ui.button(label="Change Panel Message", style=discord.ButtonStyle.blurple, emoji="📝", row=0)
    async def change_message_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        
        # List all ticket panels
        tickets = await Ticket.filter(guild_id=interaction.guild.id)
        if not tickets:
            return await interaction.followup.send("❌ No ticket panels found.", ephemeral=True)
            
        # Create a select menu for the panels
        options = []
        for ticket in tickets:
            channel_name = f"#{getattr(ticket.panel_channel, 'name', 'unknown')}"
            options.append(
                discord.SelectOption(
                    label=f"Panel in {channel_name}",
                    description=f"Panel ID: {ticket.id}",
                    value=str(ticket.id)
                )
            )
            
        # Create the dropdown
        select = discord.ui.Select(
            placeholder="Select a panel to edit...",
            options=options
        )
        
        view = discord.ui.View()
        view.add_item(select)
        
        async def select_callback(select_interaction):
            panel_id = int(select.values[0])
            ticket_panel = await Ticket.get(id=panel_id)
            
            # Create an embed builder for the panel message
            embed_builder = TicketEmbedBuilder(
                self.ctx, 
                ticket_panel, 
                message_type="panel"
            )
            
            # Initialize with current values
            await embed_builder.initialize_embed()
            
            # Render the embed editor
            await embed_builder.rendor()
            
            # Send confirmation
            await select_interaction.response.send_message(
                f"Use the dropdown to customize the ticket panel message for <#{ticket_panel.panel_channel_id}>.",
                ephemeral=True
            )
            
        select.callback = select_callback
        
        await interaction.followup.send("Select a ticket panel to edit:", view=view, ephemeral=True)
        
    @discord.ui.button(label="Change Ticket Open Msg", style=discord.ButtonStyle.blurple, emoji="📨", row=1)
    async def change_open_msg_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        
        # List all ticket panels
        tickets = await Ticket.filter(guild_id=interaction.guild.id)
        if not tickets:
            return await interaction.followup.send("❌ No ticket panels found.", ephemeral=True)
            
        # Create a select menu for the panels
        options = []
        for ticket in tickets:
            channel_name = f"#{getattr(ticket.panel_channel, 'name', 'unknown')}"
            options.append(
                discord.SelectOption(
                    label=f"Panel in {channel_name}",
                    description=f"Panel ID: {ticket.id}",
                    value=str(ticket.id)
                )
            )
            
        # Create the dropdown
        select = discord.ui.Select(
            placeholder="Select a ticket to edit open message...",
            options=options
        )
        
        view = discord.ui.View()
        view.add_item(select)
        
        async def select_callback(select_interaction):
            panel_id = int(select.values[0])
            ticket_panel = await Ticket.get(id=panel_id)
            
            # Create an embed builder for the open message
            embed_builder = TicketEmbedBuilder(
                self.ctx, 
                ticket_panel, 
                message_type="open"
            )
            
            # Initialize with current values
            await embed_builder.initialize_embed()
            
            # Render the embed editor
            await embed_builder.rendor()
            
            # Send confirmation
            await select_interaction.response.send_message(
                f"Use the dropdown to customize the ticket open message for tickets created from <#{ticket_panel.panel_channel_id}>.",
                ephemeral=True
            )
            
        select.callback = select_callback
        
        await interaction.followup.send("Select a ticket panel to edit its open message:", view=view, ephemeral=True)


async def setup_views_for_all_tickets(bot):
    """Register views for all tickets in the database to make buttons work after restart"""
    try:
        from models import Ticket
        print("Loading ticket panels from database...")
        tickets = await Ticket.all()
        print(f"Found {len(tickets)} ticket panels to register")
        
        for ticket in tickets:
            try:
                # Create and register panel view with proper custom_id
                panel_view = TicketPanelView(bot, ticket.id)
                bot.add_view(panel_view)
                
                # Also register control view with proper custom_id
                control_view = TicketControlView(bot, ticket.id)
                bot.add_view(control_view)
                
                print(f"✅ Registered ticket panel ID {ticket.id} with message ID {ticket.message_id}")
            except Exception as e:
                print(f"❌ Error registering ticket panel ID {ticket.id}: {e}")
        
        # Also register generic views for new tickets
        bot.add_view(TicketPanelView(bot, None))
        bot.add_view(TicketControlView(bot, None))
        
        print("✅ All ticket panels registered successfully")
        return True
    except Exception as e:
        print(f"❌ Failed to register ticket views: {e}")
        import traceback
        traceback.print_exc()
        return False


def setup(bot):
    # Register the persistent view for ticket panels
    bot.loop.create_task(setup_views_for_all_tickets(bot))