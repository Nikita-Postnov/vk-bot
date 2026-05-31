from __future__ import annotations

import asyncio
import logging
import sys

from bot.models import LOG_PATH

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
    ],
    force=True,
)

log = logging.getLogger(__name__)

from vkbottle.dispatch.middlewares.abc import BaseMiddleware
from vkbottle.bot import Message

from bot.state import state, bot as vk_bot
from bot.db import Db
from bot.models import DB_PATH, ALLOWED_USER_ID
from bot.scheduler import poller_loop

import bot.digest_handlers  # noqa: F401
import bot.system_handlers  # noqa: F401
import bot.info_handlers  # noqa: F401
import bot.search_handlers  # noqa: F401
import bot.gpt_handlers  # noqa: F401
import bot.word_handlers  # noqa: F401
import bot.birthday_handlers  # noqa: F401
import bot.todo_handlers  # noqa: F401
import bot.notes_handlers  # noqa: F401
import bot.voice_handlers  # noqa: F401
import bot.file_handlers  # noqa: F401
import bot.extra_handlers
import bot.tts_handlers  # noqa: F401
import bot.extras_handlers  # noqa: F401
import bot.archive_handlers  # noqa: F401
import bot.macro_handlers  # noqa: F401
import bot.meet_handlers  # noqa: F401
import bot.route_handlers  # noqa: F401
import bot.qa_onec_handlers  # noqa: F401
import bot.handlers  # noqa: F401  — регистрирует все обработчики команд


class AllowedUserMiddleware(BaseMiddleware[Message]):
    async def pre(self) -> None:
        if self.event.from_id != ALLOWED_USER_ID:
            log.debug("blocked message from user_id=%s", self.event.from_id)
            self.stop()


async def on_startup() -> None:
    log.info("VK bot starting…")
    vk_bot.labeler.message_view.register_middleware(AllowedUserMiddleware)
    log.info("AllowedUserMiddleware registered | allowed_user_id=%d", ALLOWED_USER_ID)
    state.db = Db(DB_PATH)
    await state.db.init()
    state.user_tz = await state.db.load_all_user_tz()
    log.info("DB ready | user_tz loaded (%d entries)", len(state.user_tz))


async def on_shutdown() -> None:
    log.info("VK bot shutting down…")
    if state.poller_task is not None and not state.poller_task.done():
        state.poller_task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(state.poller_task), timeout=5.0)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
    if state.db is not None:
        await state.db.aclose()
    log.info("VK bot stopped.")


async def _start_poller() -> None:
    state.poller_task = asyncio.ensure_future(poller_loop())
    await state.poller_task


if __name__ == "__main__":
    vk_bot.loop_wrapper.on_startup.append(on_startup())
    vk_bot.loop_wrapper.on_shutdown.append(on_shutdown())
    vk_bot.loop_wrapper.add_task(_start_poller())
    vk_bot.run_forever()
