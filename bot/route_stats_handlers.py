"""VK /route_stats — статистика geocode-кэша (общая с TG)."""
import logging
from vkbottle.bot import Message

from .state import bot
from . import route_stats_core as core

log = logging.getLogger(__name__)


@bot.on.message(text=["/route_stats", "/route_stats@*",
                      "/route_stats ", "/route_stats@* "])
async def cmd_route_stats(message: Message, args: str = ""):
    await message.answer(core.render_stats(core.load_stats()))
