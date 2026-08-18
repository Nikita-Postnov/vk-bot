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
import bot.done_handlers  # noqa: F401
import bot.extra_handlers
import bot.tts_handlers  # noqa: F401
import bot.extras_handlers  # noqa: F401
import bot.archive_handlers  # noqa: F401
import bot.macro_handlers  # noqa: F401
import bot.meet_handlers  # noqa: F401
import bot.route_handlers  # noqa: F401
import bot.route_history_handlers  # noqa: F401
import bot.route_stats_handlers  # noqa: F401
import bot.place_handlers  # noqa: F401
import bot.check_handlers  # noqa: F401
import bot.order_handlers  # noqa: F401
import bot.qa_onec_handlers  # noqa: F401
import bot.what_handlers  # noqa: F401
import bot.error_handler  # noqa: F401
import bot.rate_limiter  # noqa: F401
import bot.health_check  # noqa: F401
import bot.db_migrations  # noqa: F401
import bot.handlers  # noqa: F401  — регистрирует все обработчики команд


class AllowedUserMiddleware(BaseMiddleware[Message]):
    async def pre(self) -> None:
        if self.event.from_id != ALLOWED_USER_ID:
            log.debug("blocked message from user_id=%s", self.event.from_id)
            self.stop()

class RateLimiterMiddleware(BaseMiddleware[Message]):
    """Rate limiting: 5 commands per 10 seconds per user."""
    async def pre(self) -> None:
        from bot.rate_limiter import check_rate_limit
        user_id = self.event.from_id
        allowed, error_msg = check_rate_limit(user_id)
        if not allowed:
            log.warning("Rate limit exceeded for user_id=%s", user_id)
            await self.event.answer(f"⏱ {error_msg}")
            self.stop()



async def on_startup() -> None:
    log.info("VK bot starting…")
    vk_bot.labeler.message_view.register_middleware(AllowedUserMiddleware)
    vk_bot.labeler.message_view.register_middleware(RateLimiterMiddleware)
    log.info("AllowedUserMiddleware registered | allowed_user_id=%d", ALLOWED_USER_ID)
    log.info("RateLimiterMiddleware registered")

    # БД может быть кратковременно недоступна (бэкап / WAL-checkpoint) —
    # повторяем инициализацию, чтобы не падать в рестарт-луп systemd.
    import sqlite3
    _db_attempts = 5
    for _attempt in range(1, _db_attempts + 1):
        try:
            bot.db_migrations.apply_migrations()
            log.info("DB migrations applied")
            state.db = Db(DB_PATH)
            await state.db.init()
            state.user_tz = await state.db.load_all_user_tz()
            break
        except sqlite3.OperationalError as _e:
            if _attempt >= _db_attempts:
                log.error("DB init failed after %d attempts: %r", _db_attempts, _e)
                raise
            log.warning("DB unavailable (attempt %d/%d): %r — retrying in 3s",
                        _attempt, _db_attempts, _e)
            await asyncio.sleep(3)
    # Initialize error tracking
    from bot.error_handler import get_error_stats
    from bot.health_check import get_health_summary
    log.info("Error handler initialized")
    log.info("Health check initialized")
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
