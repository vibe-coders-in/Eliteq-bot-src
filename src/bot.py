import sys
import os
import discord
import traceback

# Add the 'src' directory to the Python path so that 'models' is found
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), 'src')))

from core import bot  # Import the bot instance

if __name__ == "__main__":
    @bot.event
    async def on_ready():
        print(f"Logged in as {bot.user}")
        
        # Print loaded cogs to diagnose issues
        print(f"Loaded cogs: {', '.join(bot.cogs.keys())}")
        
        # Print commands in tree
        cmds = bot.tree.get_commands()
        cmd_names = [cmd.name for cmd in cmds]
        print(f"Commands in tree: {', '.join(cmd_names) if cmd_names else 'None'}")
        
        # If 'scrims' is a group command, print its subcommands
        for cmd in cmds:
            if isinstance(cmd, discord.app_commands.Group) and cmd.name == "scrims":
                subcmds = [subcmd.name for subcmd in cmd.commands]
                print(f"Scrims subcommands: {', '.join(subcmds) if subcmds else 'None'}")
        
        # Database migration for Aidp table
        print("Checking for necessary database migrations...")
        try:
            # Check if we need to update the Aidp table schema
            from models import Aidp
            from tortoise import connections
            from tortoise.exceptions import OperationalError
            
            connection = connections.get("default")
            
            try:
                # Test if we have permission to create/alter tables
                await connection.execute_query("CREATE TABLE IF NOT EXISTS permission_test (id SERIAL PRIMARY KEY)")
                await connection.execute_query("DROP TABLE permission_test")
                print("✅ Database permissions verified")
            except Exception as e:
                if "permission denied for schema public" in str(e):
                    print("\n❌ DATABASE PERMISSION ERROR ❌")
                    print("The database user doesn't have sufficient permissions to create or alter tables.")
                    print("\nTo fix this issue, either:")
                    print("1. Grant the necessary permissions to your database user using a superuser account:")
                    print("   GRANT ALL PRIVILEGES ON SCHEMA public TO harsh;")
                    print("   GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO harsh;")
                    print("   GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO harsh;")
                    print("   ALTER ROLE harsh WITH CREATEDB;")
                    print("\n2. Or modify your config.py to use a database user with sufficient permissions")
                    print("\nExiting program. Please fix the permissions and try again.")
                    sys.exit(1)
                else:
                    raise
            
            # Check if daily_usage column exists
            try:
                await connection.execute_query("SELECT daily_usage FROM aidp LIMIT 1")
                print("✅ Aidp table schema is up to date")
            except Exception:
                # Column doesn't exist, add it
                print("⚠️ Adding missing columns to Aidp table")
                await connection.execute_query("ALTER TABLE aidp ADD COLUMN daily_usage INTEGER DEFAULT 0")
                await connection.execute_query("ALTER TABLE aidp ADD COLUMN last_reset TIMESTAMP WITH TIME ZONE DEFAULT NULL")
                print("✅ Successfully updated Aidp table schema")
                
            # Check for color column in guild_data table and add if missing
            try:
                await connection.execute_query("SELECT color FROM guild_data LIMIT 1")
                print("✅ 'color' column exists in guild_data table")
            except Exception:
                print("⚠️ Adding missing 'color' column to guild_data table")
                # Add color column and copy values from embed_color column as they should be the same
                await connection.execute_query("ALTER TABLE guild_data ADD COLUMN color INTEGER")
                await connection.execute_query("UPDATE guild_data SET color = embed_color")
                print("✅ Added 'color' column to guild_data table and copied values from embed_color")

            # Check for footer column in guild_data table and add if missing
            try:
                await connection.execute_query("SELECT footer FROM guild_data LIMIT 1")
                print("✅ 'footer' column exists in guild_data table")
            except Exception:
                print("⚠️ Adding missing 'footer' column to guild_data table")
                # Add footer column and copy values from embed_footer column
                await connection.execute_query("ALTER TABLE guild_data ADD COLUMN footer TEXT")
                await connection.execute_query("UPDATE guild_data SET footer = embed_footer")
                print("✅ Added 'footer' column to guild_data table and copied values from embed_footer")

            # Check for missing columns in tickets table
            # Auto-patch missing columns in the tickets table
            try:
                await connection.execute_query("SELECT id FROM tickets LIMIT 1")
                print("✅ 'id' column exists")
            except Exception:
                print("⚠️ Adding missing column 'id'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN id BIGINT PRIMARY KEY")
                print("✅ Added 'id' column")

            try:
                await connection.execute_query("SELECT guild_id FROM tickets LIMIT 1")
                print("✅ 'guild_id' column exists")
            except Exception:
                print("⚠️ Adding missing column 'guild_id'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN guild_id BIGINT")
                print("✅ Added 'guild_id' column")

            try:
                await connection.execute_query("SELECT panel_channel_id FROM tickets LIMIT 1")
                print("✅ 'panel_channel_id' column exists")
            except Exception:
                print("⚠️ Adding missing column 'panel_channel_id'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN panel_channel_id BIGINT")
                print("✅ Added 'panel_channel_id' column")

            try:
                await connection.execute_query("SELECT category_id FROM tickets LIMIT 1")
                print("✅ 'category_id' column exists")
            except Exception:
                print("⚠️ Adding missing column 'category_id'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN category_id BIGINT")
                print("✅ Added 'category_id' column")

            try:
                await connection.execute_query("SELECT transcript_channel_id FROM tickets LIMIT 1")
                print("✅ 'transcript_channel_id' column exists")
            except Exception:
                print("⚠️ Adding missing column 'transcript_channel_id'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN transcript_channel_id BIGINT")
                print("✅ Added 'transcript_channel_id' column")

            try:
                await connection.execute_query("SELECT support_role_id FROM tickets LIMIT 1")
                print("✅ 'support_role_id' column exists")
            except Exception:
                print("⚠️ Adding missing column 'support_role_id'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN support_role_id BIGINT")
                print("✅ Added 'support_role_id' column")

            try:
                await connection.execute_query("SELECT panel_message FROM tickets LIMIT 1")
                print("✅ 'panel_message' column exists")
            except Exception:
                print("⚠️ Adding missing column 'panel_message'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN panel_message TEXT DEFAULT 'Need help? Open a ticket and our support team will assist you.'")
                print("✅ Added 'panel_message' column")

            try:
                await connection.execute_query("SELECT message_id FROM tickets LIMIT 1")
                print("✅ 'message_id' column exists")
            except Exception:
                print("⚠️ Adding missing column 'message_id'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN message_id BIGINT")
                print("✅ Added 'message_id' column")

            try:
                await connection.execute_query("SELECT ping_support FROM tickets LIMIT 1")
                print("✅ 'ping_support' column exists")
            except Exception:
                print("⚠️ Adding missing column 'ping_support'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN ping_support BOOLEAN DEFAULT TRUE")
                print("✅ Added 'ping_support' column")

            # Optional future-proofing for "ticket_open_message"
            try:
                await connection.execute_query("SELECT ticket_open_message FROM tickets LIMIT 1")
                print("✅ 'ticket_open_message' column exists")
                # Fix existing NULL values in the ticket_open_message column
                await connection.execute_query("UPDATE tickets SET ticket_open_message = 'Thank you for creating a ticket. Our support team will assist you shortly.' WHERE ticket_open_message IS NULL")
                print("✅ Updated NULL values in 'ticket_open_message' column")
            except Exception:
                print("⚠️ Adding missing column 'ticket_open_message'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN ticket_open_message TEXT DEFAULT 'Thank you for creating a ticket. Our support team will assist you shortly.' NOT NULL")
                print("✅ Added 'ticket_open_message' column")

            # Add the new embed-related columns that were missing
            try:
                await connection.execute_query("SELECT open_embed_title FROM tickets LIMIT 1")
                print("✅ 'open_embed_title' column exists")
            except Exception:
                print("⚠️ Adding missing column 'open_embed_title'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN open_embed_title TEXT NULL")
                print("✅ Added 'open_embed_title' column")

            try:
                await connection.execute_query("SELECT open_embed_color FROM tickets LIMIT 1")
                print("✅ 'open_embed_color' column exists")
            except Exception:
                print("⚠️ Adding missing column 'open_embed_color'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN open_embed_color INTEGER DEFAULT 5865242")
                print("✅ Added 'open_embed_color' column")

            try:
                await connection.execute_query("SELECT open_embed_thumbnail FROM tickets LIMIT 1")
                print("✅ 'open_embed_thumbnail' column exists")
            except Exception:
                print("⚠️ Adding missing column 'open_embed_thumbnail'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN open_embed_thumbnail TEXT NULL")
                print("✅ Added 'open_embed_thumbnail' column")

            try:
                await connection.execute_query("SELECT open_embed_image FROM tickets LIMIT 1")
                print("✅ 'open_embed_image' column exists")
            except Exception:
                print("⚠️ Adding missing column 'open_embed_image'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN open_embed_image TEXT NULL")
                print("✅ Added 'open_embed_image' column")

            try:
                await connection.execute_query("SELECT open_embed_footer FROM tickets LIMIT 1")
                print("✅ 'open_embed_footer' column exists")
            except Exception:
                print("⚠️ Adding missing column 'open_embed_footer'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN open_embed_footer TEXT NULL")
                print("✅ Added 'open_embed_footer' column")

            try:
                await connection.execute_query("SELECT open_embed_footer_icon FROM tickets LIMIT 1")
                print("✅ 'open_embed_footer_icon' column exists")
            except Exception:
                print("⚠️ Adding missing column 'open_embed_footer_icon'")
                await connection.execute_query("ALTER TABLE tickets ADD COLUMN open_embed_footer_icon TEXT NULL")
                print("✅ Added 'open_embed_footer_icon' column")

            # Register drop location persistent views from all existing maps
            try:
                from models.esports.scrims import Scrim
                all_scrims = await Scrim.all()
                
                # Keep track of registered map views to avoid duplicates
                registered_maps = set()
                
                for scrim in all_scrims:
                    # Get today's day name
                    today = bot.current_time.strftime('%A')
                    
                    # Check if drop location exists for today
                    if today in scrim.drop_locations:
                        maps = scrim.drop_locations[today].split(", ")
                        
                        # Register persistent views for each map
                        for map_name in maps:
                            # Create a unique key for this map
                            map_key = f"{map_name}-{scrim.guild_id}"
                            
                            # Skip if we've already registered this map
                            if map_key in registered_maps:
                                continue
                                
                            registered_maps.add(map_key)
                            
                            # Create and register a generic view handler for this map
                            from discord.ui import View
                            
                            class DropLocationPersistentView(View):
                                def __init__(self):
                                    super().__init__(timeout=None)
                                    
                                # Add custom ID to make truly persistent
                                custom_id = f"drop_location_{map_name}_{scrim.guild_id}"
                                
                                # These are just stubs - the actual handlers are set up in send_drop_location_embed
                                # But we need to register the view so Discord can route button presses to our bot
                                
                            # Register this view - it will handle callbacks for this map
                            bot.add_view(DropLocationPersistentView())
                
                print(f"✅ Registered persistent views for {len(registered_maps)} map drop locations")
            except Exception as e:
                print(f"❌ Failed to register map drop views: {e}")
                traceback.print_exception(type(e), e, e.__traceback__)

        except Exception as e:
            print(f"❌ Database migration error: {e}")
            # Don't crash the bot if migration fails
            traceback.print_exception(type(e), e, e.__traceback__)
        
        # Register persistent views for buttons to work after restart
        from cogs.utility.views.aidp import IDPPanelView
        bot.add_view(IDPPanelView(bot, None))  # The None will be replaced with actual IDs when buttons are created
        
        # Import and register ticket system views
        try:
            from cogs.utility.views.ticket import TicketPanelView, TicketControlView, setup_views_for_all_tickets
            # Register generic views first
            bot.add_view(TicketPanelView(bot, None))  
            bot.add_view(TicketControlView(bot, None))
            
            # Register all active ticket panels from database
            await setup_views_for_all_tickets(bot)
            print("✅ Registered all ticket panel persistent views")
        except Exception as e:
            print(f"❌ Failed to register ticket views: {e}")
            traceback.print_exception(type(e), e, e.__traceback__)
        
        print("✅ Registered persistent views")
        
        print("Syncing commands with Discord...")
        
        # Try guild sync with a specific guild ID
        specific_guild_id = None  # Replace with a specific guild ID if needed
        
        try:
            if specific_guild_id:
                # If you have a specific test guild, use that
                test_guild = discord.Object(id=specific_guild_id)
                guild_synced = await bot.tree.sync(guild=test_guild)
                print(f"✅ Synced {len(guild_synced)} commands to test guild")
            else:
                # Otherwise, try global sync
                global_synced = await bot.tree.sync()
                print(f"✅ Synced {len(global_synced)} commands globally")
                
                # Display what was synced
                for cmd in global_synced:
                    print(f" - /{cmd.name}")
                
        except Exception as e:
            print(f"❌ Failed to sync commands: {e}")
            traceback.print_exception(type(e), e, e.__traceback__)
    
    # Run the bot
    bot.run(bot.config.DISCORD_TOKEN)