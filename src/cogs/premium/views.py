from typing import List

import discord

import config
from models import PremiumPlan, PremiumTxn
from utils import emote


class PlanSelector(discord.ui.Select):
    def __init__(self, plans: List[PremiumPlan]):
        options = []
        
        # Ensure we have at least one plan to select
        if not plans:
            # Add a default option if no plans are available
            options.append(
                discord.SelectOption(
                    label="Basic Plan - ₹100", 
                    description="Basic Premium Plan", 
                    value="default",
                    emoji="💎"
                )
            )
        else:
            # Add all available plans from the database with emojis based on tier
            emojis = ["🥉", "🥈", "🥇", "🏆", "👑"]
            for idx, plan in enumerate(plans):
                emoji = emojis[min(idx, len(emojis)-1)]
                options.append(
                    discord.SelectOption(
                        label=f"{plan.name} - ₹{plan.price}", 
                        description=plan.description, 
                        value=str(plan.id),
                        emoji=emoji
                    )
                )
        
        super().__init__(
            placeholder="Select an EliteQ Premium Plan...", 
            options=options,
            min_values=1,
            max_values=1
        )

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer()
        self.view.plan = self.values[0]
        self.view.stop()


class PremiumPurchaseBtn(discord.ui.Button):
    def __init__(self, label="Get EliteQ Pro", emoji=emote.diamond, style=discord.ButtonStyle.grey):
        super().__init__(style=style, label=label, emoji=emoji)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer()
        
        # Get available plans from the database
        plans = await PremiumPlan.all().order_by("id")
        
        # Create view with plan selector
        v = discord.ui.View(timeout=100)
        # Set plan attribute without type annotation
        v.plan = None
        
        # Add the plan selector to the view
        v.add_item(PlanSelector(plans))
        
        await interaction.followup.send("Please select the EliteQ Pro plan you want to purchase:", view=v, ephemeral=True)
        await v.wait()

        if not v.plan:
            return
            
        # If we got "default" as the plan value, create a default plan transaction
        if v.plan == "default":
            # Get the first available plan or create a basic one for this transaction
            default_plan = await PremiumPlan.get_or_none(id=1)  # Try to get plan with ID 1
            if not default_plan:
                # If no plans exist, use a fallback ID that will be handled properly later
                plan_id = 1
            else:
                plan_id = default_plan.id
        else:
            plan_id = v.plan

        # Generate transaction ID for this purchase
        txn = await PremiumTxn.create(
            txnid=await PremiumTxn.gen_txnid(),
            user_id=interaction.user.id,
            guild_id=interaction.guild.id,
            plan_id=plan_id,
        )
        
        # Create payment link using Cashfree - we use the URL endpoint that handles Cashfree integration
        payment_link = f"{config.WEBSITE}/getpremium?txnId={txn.txnid}"

        # Create embed for payment link
        embed = discord.Embed(
            title="Complete Your Payment",
            description=(
                f"You're about to upgrade **{interaction.guild.name}** to EliteQ Pro!\n\n"
                f"• Your transaction is secured with Cashfree Payment Gateway\n"
                f"• You'll be redirected back after payment completion\n"
                f"• Premium features will be activated instantly upon successful payment"
            ),
            color=0x00FFB3
        )
        embed.set_thumbnail(url=config.PREMIUM_AVATAR)
        embed.set_footer(text="Payment secured by Cashfree | EliteQ Premium")
        
        # Create button for payment
        payment_view = discord.ui.View(timeout=None)
        payment_link_button = discord.ui.Button(
            style=discord.ButtonStyle.url,
            url=payment_link,
            label="Proceed to Payment",
            emoji="💳"
        )
        payment_view.add_item(payment_link_button)

        await interaction.followup.send(
            embed=embed,
            view=payment_view,
            ephemeral=True,
        )


class PremiumView(discord.ui.View):
    def __init__(self, text="This feature requires EliteQ Premium.", *, label="Get EliteQ Pro"):
        super().__init__(timeout=None)
        self.text = text
        self.add_item(PremiumPurchaseBtn(label=label))

    @property
    def premium_embed(self) -> discord.Embed:
        _e = discord.Embed(
            color=0x00FFB3, description=f"**You discovered a premium feature {config.PRIME_EMOJI}**"
        )
        _e.description = (
            f"\n*`{self.text}`*\n\n"
            "__Perks you get with EliteQ Pro:__\n"
            f"{emote.check} Access to `EliteQ Pro` bot.\n"
            f"{emote.check} Unlimited Scrims.\n"
            f"{emote.check} Unlimited Tournaments.\n"
            f"{emote.check} Custom Reactions for Regs.\n"
            f"{emote.check} Smart SSverification.\n"
            f"{emote.check} Cancel-Claim Panel.\n"
            f"{emote.check} Premium Role + more...\n"
        )
        return _e
