from __future__ import annotations

import typing as T
from contextlib import suppress

import discord

from models import AssignedSlot, BanLog, Scrim

if T.TYPE_CHECKING:
    from core import EliteQ

import asyncio
import random
import json
import io
import re
import google.generativeai as genai
from PIL import Image
from datetime import datetime

from tortoise.exceptions import OperationalError

from utils import TimeText, emote
from core import bot
from .editor import *
from .select import BanOptions, prompt_slot_selection

__all__ = ("SlotlistEditButton",)

# # Initialize Gemini API with API key from config
# GEMINI_API_KEY = bot.config.GEMINI_API_KEY
# genai.configure(api_key=GEMINI_API_KEY)

# # Create the Gemini model client and attach it to the bot
# bot.gemini = genai.GenerativeModel('gemini-2.0-flash')


class SlotlistEditButton(discord.ui.View):
    message: discord.Message

    def __init__(self, bot: EliteQ, scrim: Scrim):
        super().__init__(timeout=None)

        self.bot = bot
        self.scrim = scrim

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not any(
            (
                interaction.user.guild_permissions.manage_guild,
                "scrims-mod" in (_.name.strip().lower() for _ in interaction.user.roles),
            )
        ):
            return await interaction.response.send_message(
                embed=discord.Embed(
                    color=discord.Color.red(),
                    description=("You need `manage server` permissions or `scrims-mod` role to edit this slotlist."),
                ),
                ephemeral=True,
            )

        return True

    @discord.ui.button(label="Edit", emoji="<:edit:1364255628025004072>", style=discord.ButtonStyle.green, custom_id="scrim_slotlist_edit_b")
    async def edit_slotlist(self, interaction: discord.Interaction, button: discord.Button):
        await interaction.response.defer(thinking=True, ephemeral=True)

        try:
            await self.scrim.refresh_from_db()
        except OperationalError:
            await interaction.followup.send("This scrim has been deleted.", ephemeral=True)

        _view = ScrimsSlotlistEditor(
            self.bot, self.scrim, await self.scrim.slotlist_channel.fetch_message(self.scrim.slotlist_message_id)
        )
        embed = _view.initial_embed()
        _view.message = await interaction.followup.send(embed=embed, view=_view, ephemeral=True)

    @discord.ui.button(label="Punish", emoji="<:cmd:1365649181414522931>", style=discord.ButtonStyle.danger, custom_id="scrim_slotlist_ban_b")
    async def ban_slot(self, interaction: discord.Interaction, button: discord.Button):
        await interaction.response.defer(thinking=True, ephemeral=True)

        __slots = await self.scrim.assigned_slots.all().order_by("num")
        if not __slots:
            return await interaction.followup.send("No slot in the scrim to ban.", ephemeral=True)

        _v = await prompt_slot_selection(__slots, placeholder="Select the slots to ban the teams...", multiple=True)

        _e = discord.Embed(color=0x5865F2, description="Kindly choose slots from the dropdown.")

        await interaction.followup.send(embed=_e, view=_v, ephemeral=True)

        await _v.wait()
        if slot_ids := _v.custom_id:
            _slots = await AssignedSlot.filter(pk__in=slot_ids)
            _e.description = "Enter the time & reason to ban the teams. (Time is optional)\n\nExamples:"
            _e.set_image(url="https://media.discordapp.net/attachments/1116257414711345152/1364647222574186526/ezgif.com-resize.gif?ex=680a6e43&is=68091cc3&hm=a7bc2cca0dfb0c982bdc06483e5a2fa0a4e2ac20e176b637de6670b7bd9c35e0&=&width=553&height=168")
            await interaction.followup.send(embed=_e, ephemeral=True)

            try:
                message: discord.Message = await self.bot.wait_for(
                    "message",
                    check=lambda x: x.author == interaction.user and x.channel == interaction.channel,
                    timeout=60,
                )

            except asyncio.TimeoutError:
                return await interaction.followup.send("Timed out", ephemeral=True)

            await message.delete()
            reason = await TimeText().convert(await self.bot.get_context(message), message.content)

            _v = BanOptions()
            await interaction.followup.send(embed=_v.initial_embed(), view=_v, ephemeral=True)
            await _v.wait()
            if _v.value:
                _e.title = "Banning teams..."
                _e.description = ""
                _e.set_image(url=None)

                m = await interaction.followup.send(embed=_e, ephemeral=True)

                for idx, _ in enumerate(_slots, start=1):
                    _e.description += f"`{idx}`: {emote.check} {await self.scrim.ban_slot(_,mod=interaction.user,reason=reason,ban_type=_v.value)}\n"
                    with suppress(discord.HTTPException):
                        await m.edit(embed=_e)
                        await asyncio.sleep(0.5)

                _e.title = "Banning Complete!"
                with suppress(discord.HTTPException):
                    await m.edit(_e)

                if not await BanLog.get(guild_id=interaction.guild_id).exists():
                    if random.randint(1, 50) == 1:
                        _e = discord.Embed(
                            color=0x5865F2,
                            description=(
                                "I see You don't have a public banlog channel in your server.\n\n"
                                "You can set it up with `qbanlog #channel`."
                            ),
                        )
                        return await interaction.followup.send(embed=_e, ephermeral=True)

    @discord.ui.button(label="Info", emoji="<:info:1365651847435522098>", style=discord.ButtonStyle.green, custom_id="scrim_slotlist_info_b")
    async def get_slot_info(self, interaction: discord.Interaction, button: discord.Button):
        try:
            await interaction.response.defer(thinking=True, ephemeral=True)
        except discord.errors.InteractionResponded:
            # If the interaction was already responded to, just continue
            pass

        __slots = await self.scrim.assigned_slots.all().order_by("num")
        if not __slots:
            return await interaction.followup.send("No slot in the scrim to fetch info.", ephemeral=True)

        _v = await prompt_slot_selection(__slots, placeholder="Select the slot to get info...", multiple=False)

        _e = discord.Embed(color=0x5865F2, description="Kindly choose slots from the dropdown.")

        await interaction.followup.send(embed=_e, view=_v, ephemeral=True)

        await _v.wait()
        if slot_id := _v.custom_id:
            _slot = await AssignedSlot.filter(pk=slot_id).first()

            if not _slot.user_id:
                return await interaction.followup.send(
                    "**This slot was manually added by a Scrims Moderator.**\n\n`No other info present.`", ephemeral=True
                )

            leader = await self.bot.get_or_fetch_member(interaction.guild, _slot.user_id)

            _e = discord.Embed(
                color=0x5865F2,
                description=(
                    f"**Slot No:** `{_slot.num}`\n"
                    f"**Name:** `{_slot.team_name}`\n"
                    f"**Captain:** `{leader}` (<@{_slot.user_id}>)\n"
                    f"**Team:** " + ", ".join([f"<@{i}>" for i in _slot.members])
                ),
            )

            if _slot.jump_url:
                _e.add_field(name="Registration Message", value=f"[Click me to Jump]({_slot.jump_url})", inline=False)

            _e.set_author(name="Slot Info", icon_url=self.bot.user.display_avatar.url)
            await interaction.followup.send(embed=_e, ephemeral=True)
            
    @discord.ui.button(label="Create PT", emoji="<:test:1365648885317374056>", style=discord.ButtonStyle.blurple, custom_id="scrim_slotlist_pt_b")
    async def create_pt(self, interaction: discord.Interaction, button: discord.Button):
        await interaction.response.defer(thinking=True, ephemeral=True)
        
        # Create the initial embed for the PT maker
        embed = discord.Embed(
            title="Upgrade Your Point Table Game with Our Two Powerful Bots!",
            url=self.bot.config.SERVER_LINK,
            color=0x00FFB3,
            description=(
                "**EliteQ Bot** 📊: Need a clean, ready-to-use **CSV Point Table**? EliteQ delivers accurate and organized CSVs in seconds.\n\n"
                "**Gfx Visual Bot** 🎨: Want your **Point Table with Stylish Theme**? GFX Visual offers multiple stylish themes for a vibrant visual experience.\n\n"
                "Choose your tool:\n"
                "EliteQ for CSV files ✅ | Gfx Visual for themed visuals ✨"
            )
        )
        
        # Create the view with buttons
        pt_view = botPreviewSs(self.bot, self.scrim, interaction.user)
        
        # Send the embed with the view
        pt_view.message = await interaction.followup.send(embed=embed, view=pt_view, ephemeral=True)
        
class botPreviewSs (discord.ui.View):
    def __init__(self, bot: EliteQ, scrim: Scrim, user: discord.User):
        super().__init__(timeout=None)
        self.bot = bot
        self.scrim = scrim
        self.user = user
        self.message = None

    @discord.ui.button(label="Try EliteQ", style=discord.ButtonStyle.secondary, custom_id="try_eliteq")
    async def preview_eliteq(self, interaction: discord.Interaction, button: discord.Button):
        await interaction.response.defer(ephemeral=True)
        
        # Create an embed showing EliteQ bot's point table
        embed = discord.Embed(
            title="EliteQ Bot Point Table Preview",
            url=self.bot.config.SERVER_LINK,
            description="A clean, organized CSV format for tournament statistics",
            color=0x00FFB3
        )
        embed.set_image(url="https://hc-cdn.hel1.your-objectstorage.com/s/v3/4c91782be8f990168203843643208f39bd4fe946_picsart_25-05-06_21-09-01-806.jpg")
        embed.add_field(
            name="Features",
            value="<:check:1364097947951824946> Clean CSV format\n<:check:1364097947951824946> Easy to import into `Pointcalc`\n<:check:1364097947951824946> Accurate data extraction\n<:check:1364097947951824946> Quick processing\n <:check:1364097947951824946> [Support Server of EliteQ](https://discord.gg/9gUwuW9msS)",
            inline=False
        )
        
        # Create a view with invite link
        view = botLinks(self.bot)
        
        # Send the embed with the view
        await interaction.followup.send(
            content="**Invite EliteQ Bot to your server:**\nhttps://discord.com/oauth2/authorize?client_id=1364516570964955186",
            embed=embed,
            view=view,
            ephemeral=True
        )
    
    @discord.ui.button(label="Try Gfx Visual", style=discord.ButtonStyle.secondary, custom_id="try_gfx_visual")
    async def preview_gfx(self, interaction: discord.Interaction, button: discord.Button):
        await interaction.response.defer(ephemeral=True)
        
        # Create an embed showing Gfx Visual bot's point table
        embed = discord.Embed(
            title="Gfx Visual Bot Point Table Preview",
            url="https://discord.gg/XWNtZxQYgm",
            description="Stylish themed visuals for your tournament results",
            color=0xFFD700
        )
        embed.set_image(url="https://hc-cdn.hel1.your-objectstorage.com/s/v3/ca8aebf20e4959a595ee273d8848240070cf2a6e_picsart_25-05-06_21-13-44-928.jpg")
        embed.add_field(
            name="Features",
            value="<:check:1364097947951824946> Multiple design themes\n<:check:1364097947951824946> Customizable layouts\n<:check:1364097947951824946> Eye-catching visuals\n<:check:1364097947951824946> Professional looking results\n <:check:1364097947951824946> [Support Server of Gfx Visual](https://discord.gg/XWNtZxQYgm)",
            inline=False
        )
        
        # Create a view with invite link
        view = botLinks(self.bot)
        
        # Send the embed with the view
        await interaction.followup.send(
            content="**Invite Gfx Visual Bot to your server:**\nhttps://discord.com/oauth2/authorize?client_id=873466122329006121",
            embed=embed,
            view=view,
            ephemeral=True
        )
        
class botLinks (discord.ui.View):
    def __init__(self, bot: EliteQ):
        super().__init__(timeout=None)
        self.bot = bot
        
        # Add buttons directly in the constructor
        eliteq_button = discord.ui.Button(
            label="EliteQ Bot", 
            style=discord.ButtonStyle.link, 
            url="https://discord.com/oauth2/authorize?client_id=1364516570964955186"
        )
        self.add_item(eliteq_button)
        
        gfx_button = discord.ui.Button(
            label="Gfx Visual Bot", 
            style=discord.ButtonStyle.link, 
            url="https://discord.com/oauth2/authorize?client_id=873466122329006121"
        )
        self.add_item(gfx_button)


# class PTMakerView(discord.ui.View):
#     def __init__(self, bot: EliteQ, scrim: Scrim, user: discord.User):
#         super().__init__(timeout=300)  # 5 minute timeout
        
#         self.bot = bot
#         self.scrim = scrim
#         self.user = user
#         self.message = None
        
#         # Track state
#         self.lobby_data = None
#         self.results_data = None
#         self.processed_lobby_images = []  # Store locally processed image data
#         self.processed_results_images = []  # Store locally processed image data
#         self.submission_timeout = 120  # 2 minutes timeout for image submission
        
#     async def update_embed(self):
#         """Update the embed to reflect current status"""
#         lobby_status = "✅ Submitted" if self.lobby_data else "❌ Not submitted"
#         results_status = "✅ Submitted" if self.results_data else "❌ Not submitted"
        
#         embed = discord.Embed(
#             title="EliteQ Advanced Point Table Maker",
#             url=self.bot.config.SERVER_LINK,
#             color=0x00FFB3,
#             description=(
#                 "This tool allows you to create professional point tables for your tournaments.\n\n"
#                 "**Submission Status:**\n"
#                 f"- Lobby Screenshot: {lobby_status}\n"
#                 f"- Results Screenshot: {results_status}\n\n"
#                 "Select an option below to proceed."
#             )
#         )
        
#         await self.message.edit(embed=embed, view=self)
    
#     async def save_to_database(self, data_type, processed_data, image_bytes_list):
#         """Save the processed image data to the database"""
#         try:
#             # Create a record in the database
#             # This is a placeholder - implement according to your database schema
#             # For example:
#             # await PTData.create(
#             #     scrim_id=self.scrim.id,
#             #     data_type=data_type,
#             #     processed_data=json.dumps(processed_data),
#             #     raw_images=image_bytes_list,  # You might want to store these as blobs
#             #     created_by=self.user.id,
#             #     created_at=datetime.now()
#             # )
            
#             # For now, just log it
#             print(f"Saved {data_type} data to database for scrim {self.scrim.id}")
#             # print(f"Processed data: {processed_data}")
#             print(f"Number of images saved: {len(image_bytes_list)}")
            
#             return True
#         except Exception as e:
#             print(f"Error saving {data_type} data to database: {e}")
#             import traceback
#             traceback.print_exc()
#             return False
    
#     @discord.ui.button(label="Submit Lobby SS", style=discord.ButtonStyle.green, custom_id="pt_lobby_ss")
#     async def submit_lobby_ss(self, interaction: discord.Interaction, button: discord.Button):
#         await interaction.response.defer(ephemeral=True)
        
#         # Ask for lobby screenshots
#         prompt_embed = discord.Embed(
#             title="Submit Lobby Screenshots",
#             color=0x00FFB3,
#             description=(
#                 "Please upload all lobby screenshots clearly showing team slots and player names.\n"
#                 "You can upload multiple screenshots - I'll process them all.\n\n"
#                 "Just send the images in this channel. Type 'cancel' to abort.\n\n"
#                 f"⏰ You have {self.submission_timeout} seconds to upload your images."
#             )
#         )
#         await interaction.followup.send(embed=prompt_embed, ephemeral=True)
        
#         # Wait for image uploads
#         image_files = []
#         messages_to_delete = []
        
#         try:
#             start_time = datetime.now()
#             while (datetime.now() - start_time).total_seconds() < self.submission_timeout:
#                 message = await self.bot.wait_for(
#                     "message",
#                     check=lambda m: m.author == self.user and m.channel == interaction.channel,
#                     timeout=self.submission_timeout - (datetime.now() - start_time).total_seconds()
#                 )
                
#                 messages_to_delete.append(message)
                
#                 if message.content.lower() == "cancel":
#                     await interaction.followup.send("Lobby screenshot submission cancelled.", ephemeral=True)
#                     # Delete collected messages
#                     for msg in messages_to_delete:
#                         try:
#                             await msg.delete()
#                         except discord.HTTPException:
#                             pass
#                     return
                
#                 if message.attachments:
#                     for attachment in message.attachments:
#                         if attachment.content_type and attachment.content_type.startswith("image/"):
#                             image_files.append(attachment)
                    
#                     if image_files:
#                         await interaction.followup.send(f"Received {len(image_files)} image(s). Processing...", ephemeral=True)
#                         break
#                 else:
#                     await interaction.followup.send("Please upload an image or type 'cancel'.", ephemeral=True)
        
#         except asyncio.TimeoutError:
#             await interaction.followup.send(f"Timed out waiting for lobby screenshots. You had {self.submission_timeout} seconds to upload.", ephemeral=True)
#             # Delete collected messages
#             for msg in messages_to_delete:
#                 try:
#                     await msg.delete()
#                 except discord.HTTPException:
#                     pass
#             return
        
#         # Process the images
#         status_msg = await interaction.followup.send("Processing lobby screenshots...", ephemeral=True)
        
#         processed_data = []
#         raw_image_data = []  # Store binary image data for database storage
        
#         for idx, attachment in enumerate(image_files):
#             try:
#                 # Cache the image URL for logging
#                 image_url = attachment.url
#                 print(f"Processing lobby image {idx+1}: {image_url}")
                
#                 # Download the image data with proper error handling
#                 try:
#                     image_data = await attachment.read()
                    
#                     # Verify we actually got image data
#                     if not image_data:
#                         raise ValueError("Empty image data received")
                    
#                     # Store raw image data for database
#                     raw_image_data.append(image_data)
                    
#                     # Open the image to validate it
#                     image = Image.open(io.BytesIO(image_data))
                    
#                     # Simulate Gemini API processing here
#                     # In a real implementation, this would call the Gemini API with the image
#                     # For now, we'll simulate some example data
#                     prompt2 = """
#     Analyze this PUBG Mobile lobby scoreboard image and extract the team slot information with precise player names in JSON format.
    
#     For each team slot visible in the image:
#     1. Extract the exact slot number (e.g., 03, 04, 05, etc.) as shown in the colored boxes
#     2. Extract all player names exactly as they appear (4 players per team)
    
#     Return ONLY a valid JSON object with the following structure:
#     {
#       "teams": [
#         {
#           "slot": "03",
#           "players": ["BHxHasneet", "JIN | VOD", "BHxGURMUKH", "HGxAIMGOD"]
#         },
#         {
#           "slot": "04", 
#           "players": ["CRIMALMIND", "GodLJonnyDI2", "H2O MIDORIYA", "Rox*op"]
#         }
#       ]
#     }
    
#     Critical instructions for accuracy:
#     - Include the exact slot number as shown with leading zeros (e.g., "03" not just "3")
#     - Extract player names EXACTLY as displayed - pay close attention to capitalization, symbols, and special characters
#     - Preserve all formatting in names including spaces, pipes (|), asterisks (*), and other special characters
#     - Look carefully at each character in the player names to ensure 100% accuracy
#     - Maintain the order of slots and players as displayed in the image
#     - Return ONLY the JSON with no additional text
#     - Make sure the JSON is properly formatted and valid
#     - Don't Use /n for new line.
#     """
                        
#                     # Generate response from Gemini
#                     response = self.bot.gemini.generate_content([
#                         prompt2, 
#                         {"mime_type": "image/jpeg", "data": image_data}
#                     ])
                    
#                     # Try to parse the response as JSON to validate it
#                     result_text = response.text
#                     print(f"Gemini response: {result_text}")
#                     try:
#                         # First try direct JSON parsing
#                         result_json = json.loads(result_text)
#                     except json.JSONDecodeError:
#                         # If response isn't valid JSON, try to extract just the JSON part
#                         import re
#                         json_match = re.search(r'(\{.*\})', result_text, re.DOTALL)
#                         if json_match:
#                             json_str = json_match.group(1)
#                             # Validate it's proper JSON
#                             json.loads(json_str)  # This will raise an exception if still invalid
#                             processed_data.append(json_str)
#                         else:
#                             print(f"Error: Could not extract valid JSON from response for image {idx+1}")
#                             print(f"Raw response: {result_text}")
#                             continue
                            
#                     print(f"Successfully extracted team data from image {idx+1}")
                    
#                 except discord.NotFound:
#                     print(f"Error: Image not found at URL {image_url} - Discord may have deleted it")
#                     await interaction.followup.send(
#                         f"Error processing image {idx+1}: Discord couldn't find the image. Please try again.", 
#                         ephemeral=True
#                     )
#                     continue
                    
#                 except (ValueError, IOError) as e:
#                     print(f"Error: Invalid image format for image {idx+1}: {str(e)}")
#                     await interaction.followup.send(
#                         f"Error processing image {idx+1}: The file is not a valid image. Please try again with a proper image file.", 
#                         ephemeral=True
#                     )
#                     continue
                
#             except Exception as e:
#                 print(f"Unexpected error processing lobby image {idx+1}: {e}")
#                 import traceback
#                 traceback.print_exc()
#                 await interaction.followup.send(
#                     f"Error processing image {idx+1}: {str(e)}", 
#                     ephemeral=True
#                 )
#                 continue
        
#         # Store the processed data
#         if processed_data:
#             # Save data to the database first
#             save_success = await self.save_to_database("lobby", processed_data, raw_image_data)
            
#             if save_success:
#                 self.lobby_data = processed_data
#                 self.processed_lobby_images = raw_image_data
#                 await status_msg.edit(content=f"Successfully processed and saved {len(processed_data)} lobby screenshots!")
#                 await self.update_embed()
                
#                 # Delete the messages with attachments after successful processing
#                 for msg in messages_to_delete:
#                     try:
#                         await msg.delete()
#                         print(f"Deleted message with ID: {msg.id}")
#                     except discord.HTTPException as e:
#                         print(f"Failed to delete message {msg.id}: {e}")
#             else:
#                 await status_msg.edit(content="Failed to save lobby screenshots to database. Please try again.")
#         else:
#             await status_msg.edit(content="Failed to process any lobby screenshots. Please try again with clearer images.")
    
#     @discord.ui.button(label="Submit Results SS", style=discord.ButtonStyle.green, custom_id="pt_results_ss")
#     async def submit_results_ss(self, interaction: discord.Interaction, button: discord.Button):
#         await interaction.response.defer(ephemeral=True)
        
#         if not self.lobby_data:
#             return await interaction.followup.send("Please submit lobby screenshots first!", ephemeral=True)
        
#         # Ask for result screenshots
#         prompt_embed = discord.Embed(
#             title="Submit Results Screenshots",
#             color=0x00FFB3,
#             description=(
#                 "Please upload all results screenshots clearly showing team placements and kill counts.\n"
#                 "You can upload multiple screenshots - I'll process them all.\n\n"
#                 "Just send the images in this channel. Type 'cancel' to abort.\n\n"
#                 f"⏰ You have {self.submission_timeout} seconds to upload your images."
#             )
#         )
#         await interaction.followup.send(embed=prompt_embed, ephemeral=True)
        
#         # Wait for image uploads
#         image_files = []
#         messages_to_delete = []
        
#         try:
#             start_time = datetime.now()
#             while (datetime.now() - start_time).total_seconds() < self.submission_timeout:
#                 message = await self.bot.wait_for(
#                     "message",
#                     check=lambda m: m.author == self.user and m.channel == interaction.channel,
#                     timeout=self.submission_timeout - (datetime.now() - start_time).total_seconds()
#                 )
                
#                 messages_to_delete.append(message)
                
#                 if message.content.lower() == "cancel":
#                     await interaction.followup.send("Results screenshot submission cancelled.", ephemeral=True)
#                     # Delete collected messages
#                     for msg in messages_to_delete:
#                         try:
#                             await msg.delete()
#                         except discord.HTTPException:
#                             pass
#                     return
                
#                 if message.attachments:
#                     for attachment in message.attachments:
#                         if attachment.content_type and attachment.content_type.startswith("image/"):
#                             image_files.append(attachment)
                    
#                     if image_files:
#                         await interaction.followup.send(f"Received {len(image_files)} image(s). Processing...", ephemeral=True)
#                         break
#                 else:
#                     await message.delete()
#                     await interaction.followup.send("Please upload an image or type 'cancel'.", ephemeral=True)
        
#         except asyncio.TimeoutError:
#             await interaction.followup.send(f"Timed out waiting for results screenshots. You had {self.submission_timeout} seconds to upload.", ephemeral=True)
#             # Delete collected messages
#             for msg in messages_to_delete:
#                 try:
#                     await msg.delete()
#                 except discord.HTTPException:
#                     pass
#             return
        
#         # Process the images
#         status_msg = await interaction.followup.send("Processing results screenshots...", ephemeral=True)
        
#         processed_data = []
#         raw_image_data = []  # Store binary image data for database storage
        
#         for idx, attachment in enumerate(image_files):
#             try:
#                 # Cache the image URL for logging
#                 image_url = attachment.url
#                 print(f"Processing results image {idx+1}: {image_url}")
                
#                 # Download the image data with proper error handling
#                 try:
#                     image_data = await attachment.read()
                    
#                     # Verify we actually got image data
#                     if not image_data:
#                         raise ValueError("Empty image data received")
                    
#                     # Store raw image data for database
#                     raw_image_data.append(image_data)
                    
#                     # Open the image to validate it
#                     image = Image.open(io.BytesIO(image_data))
                    
#                     # Generate the appropriate prompt for results images
#                     prompt = """
#     Analyze this PUBG Mobile results/scoreboard image and extract the team rankings, player names, and kill counts in JSON format.
    
#     For each team visible in the image:
#     1. Extract the team's rank (placement position)
#     2. Extract the team name or slot number (if available)
#     3. Extract all player names exactly as they appear
#     4. Extract the kill count for each player
#     5. Calculate total team kills and placement points
    
#     Return ONLY a valid JSON object with the following structure:
#     {
#       "teams": [
#         {
#           "rank": 1,
#           "team_name": "Team1",
#           "slot": "03",
#           "players": [
#             {"name": "Player1_Team1", "kills": 3},
#             {"name": "Player2_Team1", "kills": 2},
#             {"name": "Player3_Team1", "kills": 1},
#             {"name": "Player4_Team1", "kills": 0}
#           ],
#           "placement_points": 15,
#           "total_kills": 6,
#           "total_points": 21
#         }
#       ]
#     }
    
#     Critical instructions for accuracy:
#     - Extract player names EXACTLY as displayed with correct capitalization and symbols
#     - Count kills correctly for each player
#     - Calculate placement points based on team rank (1st=15, 2nd=12, 3rd=10, 4th=8, 5th=6, etc.)
#     - Sum up all player kills to get total_kills
#     - Add placement_points and total_kills to get total_points
#     - Return ONLY the JSON with no additional text
#     - Make sure the JSON is properly formatted and valid
#     """
                    
#                     # Generate response from Gemini
#                     response = self.bot.gemini.generate_content([
#                         prompt, 
#                         {"mime_type": "image/jpeg", "data": image_data}
#                     ])
                    
#                     # Try to parse the response as JSON to validate it
#                     result_text = response.text
#                     print(f"Gemini response: {result_text}")
#                     try:
#                         # First try direct JSON parsing
#                         result_json = json.loads(result_text)
#                         processed_data.append(result_text)
#                     except json.JSONDecodeError:
#                         # If response isn't valid JSON, try to extract just the JSON part
#                         json_match = re.search(r'(\{.*\})', result_text, re.DOTALL)
#                         if json_match:
#                             json_str = json_match.group(1)
#                             # Validate it's proper JSON
#                             json.loads(json_str)  # This will raise an exception if still invalid
#                             processed_data.append(json_str)
#                         else:
#                             print(f"Error: Could not extract valid JSON from response for image {idx+1}")
#                             print(f"Raw response: {result_text}")
#                             continue
                            
#                     print(f"Successfully extracted results data from image {idx+1}")
                    
#                 except discord.NotFound:
#                     print(f"Error: Image not found at URL {image_url} - Discord may have deleted it")
#                     await interaction.followup.send(
#                         f"Error processing image {idx+1}: Discord couldn't find the image. Please try again.", 
#                         ephemeral=True
#                     )
#                     continue
                    
#                 except (ValueError, IOError) as e:
#                     print(f"Error: Invalid image format for image {idx+1}: {str(e)}")
#                     await interaction.followup.send(
#                         f"Error processing image {idx+1}: The file is not a valid image. Please try again with a proper image file.", 
#                         ephemeral=True
#                     )
#                     continue
                
#             except Exception as e:
#                 print(f"Unexpected error processing results image {idx+1}: {e}")
#                 import traceback
#                 traceback.print_exc()
#                 await interaction.followup.send(f"Error processing image {idx+1}: {str(e)}", ephemeral=True)
#                 continue
        
#         # Store the processed data
#         if processed_data:
#             # Save data to the database first
#             save_success = await self.save_to_database("results", processed_data, raw_image_data)
            
#             if save_success:
#                 self.results_data = processed_data
#                 self.processed_results_images = raw_image_data
#                 await status_msg.edit(content=f"Successfully processed and saved {len(processed_data)} results screenshots!")
#                 await self.update_embed()
                
#                 # Delete the messages with attachments after successful processing
#                 for msg in messages_to_delete:
#                     try:
#                         await msg.delete()
#                         print(f"Deleted message with ID: {msg.id}")
#                     except discord.HTTPException as e:
#                         print(f"Failed to delete message {msg.id}: {e}")
#             else:
#                 await status_msg.edit(content="Failed to save results screenshots to database. Please try again.")
#         else:
#             await status_msg.edit(content="Failed to process any results screenshots. Please try again with clearer images.")
    
#     # @discord.ui.button(label="Create Point Table", style=discord.ButtonStyle.blurple, custom_id="pt_create")
#     # async def create_point_table(self, interaction: discord.Interaction, button: discord.Button):
#     #     await interaction.response.defer(ephemeral=True)
        
#     #     if not self.lobby_data or not self.results_data:
#     #         missing = []
#     #         if not self.lobby_data:
#     #             missing.append("lobby screenshots")
#     #         if not self.results_data:
#     #             missing.append("results screenshots")
            
#     #         return await interaction.followup.send(
#     #             f"Please submit {' and '.join(missing)} before creating a point table!", 
#     #             ephemeral=True
#     #         )
        
#     #     # Create a combined data structure that merges lobby and results data
#     #     try:
#     #         # In a real implementation, this would merge the actual lobby and results data
#     #         combined_data = {
#     #             "tournament_name": f"{self.scrim.name} Match Results",
#     #             "teams": [
#     #                 {
#     #                     "rank": 1,
#     #                     "team_name": "Team1",
#     #                     "slot": "03",
#     #                     "players": [
#     #                         {"name": "Player1_Team1", "kills": 3},
#     #                         {"name": "Player2_Team1", "kills": 2},
#     #                         {"name": "Player3_Team1", "kills": 1},
#     #                         {"name": "Player4_Team1", "kills": 0}
#     #                     ],
#     #                     "placement_points": 15,
#     #                     "total_kills": 6,
#     #                     "total_points": 21
#     #                 },
#     #                 {
#     #                     "rank": 2,
#     #                     "team_name": "Team2",
#     #                     "slot": "04",
#     #                     "players": [
#     #                         {"name": "Player1_Team2", "kills": 2},
#     #                         {"name": "Player2_Team2", "kills": 1},
#     #                         {"name": "Player3_Team2", "kills": 1},
#     #                         {"name": "Player4_Team2", "kills": 0}
#     #                     ],
#     #                     "placement_points": 12,
#     #                     "total_kills": 4,
#     #                     "total_points": 16
#     #                 }
#     #             ]
#     #         }
            
#     #         # Create a success message with the point table
#     #         embed = discord.Embed(
#     #             title=f"🏆 {combined_data['tournament_name']}",
#     #             color=0x00FFB3,
#     #             description="Point table created successfully!"
#     #         )
            
#     #         # Add a formatted table to the embed
#     #         table = "```\nRank | Team Name | Slot | Place Pts | Kills | Total\n" + "-" * 50 + "\n"
#     #         for team in combined_data["teams"]:
#     #             table += f"{team['rank']:4d} | {team['team_name']:9s} | {team['slot']:4s} | {team['placement_points']:9d} | {team['total_kills']:5d} | {team['total_points']:5d}\n"
            
#     #         table += "```"
#     #         embed.add_field(name="Results", value=table, inline=False)
            
#     #         # Add a footnote
#     #         embed.set_footer(text="Created with EliteQ Advanced Point Table Maker")
            
#     #         # Save the final combined data to database
#     #         await self.save_to_database("combined", combined_data, [])
            
#     #         # Send the point table
#     #         await interaction.followup.send(embed=embed, ephemeral=False)
            
#     #         # Log that point table was created
#     #         print(f"Point table created for scrim {self.scrim.id} by user {self.user.id}")
#     #         await interaction.followup.send("Point table data has been successfully saved to the database.", ephemeral=True)
            
#     #     except Exception as e:
#     #         print(f"Error creating point table: {e}")
#     #         import traceback
#     #         traceback.print_exc()
#     #         await interaction.followup.send(f"Error creating point table: {str(e)}", ephemeral=True)
    
#     @discord.ui.button(label="Cancel", style=discord.ButtonStyle.red, custom_id="pt_cancel")
#     async def cancel(self, interaction: discord.Interaction, button: discord.Button):
#         await interaction.response.defer(ephemeral=True)
        
#         self.stop()
#         await interaction.followup.send("Point table creation cancelled.", ephemeral=True)
        
#         try:
#             await self.message.delete()
#         except:
#             pass
