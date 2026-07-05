"""VK /route_history — история маршрутов (общая с TG). Read-only."""
import logging
from vkbottle.bot import Message

from .state import bot
from . import route_history_core as core

log = logging.getLogger(__name__)


@bot.on.message(text=["/route_history", "/route_history@*",
                      "/route_history ", "/route_history@* "])
async def cmd_route_history(message: Message, args: str = ""):
    entries = core.load_history()
    await message.answer(core.render_history(entries))
