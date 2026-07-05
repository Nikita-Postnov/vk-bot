"""VK /places — список сохранённых мест (общий с TG). Read-only."""
import logging
from vkbottle.bot import Message

from .state import bot
from .format_adapter import split_message
from . import place_core as core

log = logging.getLogger(__name__)


@bot.on.message(text=["/places", "/places@*", "/places ", "/places@* "])
async def cmd_places(message: Message, args: str = ""):
    text = core.render_places(core.list_places())
    for chunk in split_message(text):
        await message.answer(chunk)
