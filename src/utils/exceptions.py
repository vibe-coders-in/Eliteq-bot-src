from discord.ext import commands


class EliteQError(commands.CheckFailure):
    pass


class NotSetup(EliteQError):
    def __init__(self):
        super().__init__(
            "This command requires you to have EliteQ's private channel.\nKindly run `{ctx.prefix}setup` and try again."
        )


class NotPremiumGuild(EliteQError):
    def __init__(self):
        super().__init__(
            "This command requires this server to be premium.\n\nCheckout EliteQ Premium [here]({ctx.bot.prime_link})"
        )


class NotPremiumUser(EliteQError):
    def __init__(self):
        super().__init__(
            "This command requires you to be a premium user.\nCheckout EliteQ Premium [here]({ctx.bot.prime_link})"
        )


class InputError(EliteQError):
    pass


class SMNotUsable(EliteQError):
    def __init__(self):
        super().__init__("You need either the `scrims-mod` role or `Manage Server` permissions to use this command.")


class TMNotUsable(EliteQError):
    def __init__(self):
        super().__init__("You need either the `tourney-mod` role or `Manage Server` permissions to use tourney manager.")


class PastTime(EliteQError):
    def __init__(self):
        super().__init__(
            f"The time you entered seems to be in past.\n\nKindly try again, use times like: `tomorrow` , `friday 9pm`"
        )


TimeInPast = PastTime


class InvalidTime(EliteQError):
    def __init__(self):
        super().__init__(f"The time you entered seems to be invalid.\n\nKindly try again.")
