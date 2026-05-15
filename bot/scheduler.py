"""
bot/scheduler.py — фоновый цикл планировщика: отправка напоминаний и их перепланирование.

Улучшения:
  • Перепланирование выполняется ДО отправки сообщения (at-most-once delivery).
    Если бот упадёт между reschedule и send — пользователь пропустит одно уведомление,
    но двойной fire при рестарте исключён.
  • Пагинация: цикл по батчам get_due пока не вернётся пустой список.
    Раньше при >50 просроченных напоминаний лишние ждали следующего прохода.
  • Экспоненциальный back-off при повторяющихся ошибках (до MAX_SLEEP_SECONDS).
  • Дублирующий if/elif блок перепланирования заменён вызовом compute_next_run_utc_ts().
"""
from __future__ import annotations

import asyncio
import aiosqlite
import os
import logging
from datetime import datetime

from .models import (
    UTC,
    POLL_INTERVAL_SECONDS, IDLE_SLEEP_SECONDS, MAX_SLEEP_SECONDS,
    ENABLED_ACTIVE,
)
from .keyboards import make_snooze_keyboard
from .utils import now_utc_ts, compute_next_run_utc_ts
from .cross_notify import send_tg_message_sync
from .state import state, bot

# Lazy import для digest
_digest_check = None
_birthday_check = None

log = logging.getLogger(__name__)

# Максимальное число напоминаний за один батч (защита от перегрузки)
_BATCH_SIZE = 50


async def _process_due_batch(ts: int) -> int:
    """Обработать один батч просроченных напоминаний.

    Возвращает количество обработанных записей.
    """
    due = await state.db.get_due(ts, limit=_BATCH_SIZE)
    if not due:
        return 0

    for r in due:
        # ── 1. Перепланирование СНАЧАЛА ────────────────────────
        # Выполняем ПЕРЕД отправкой, чтобы при падении между шагами
        # бот не сфайрил напоминание повторно при следующем старте.
        try:
            u_tz  = state.get_user_tz(r.user_id)
            now_u = datetime.now(tz=u_tz)
            next_ts, new_enabled = compute_next_run_utc_ts(r, now_u, ts)
            await state.db.update_next_or_disable(r.id, next_ts, new_enabled)
            log.debug(
                "rescheduled | id=%s kind=%s next_ts=%s enabled=%s",
                r.id, r.kind, next_ts, new_enabled,
            )
        except Exception as e:
            log.exception("reschedule error | id=%s err=%r", r.id, e)
            # Не отправляем, если не смогли перепланировать —
            # лучше пропустить один fire, чем зациклить.
            continue

        # ── 2. Отправка ПОСЛЕ ─────────────────────────────────
        try:
            kb = make_snooze_keyboard(r.id)
            await bot.api.messages.send(
                peer_id=r.peer_id,
                message=f"🔔 {r.text}",
                keyboard=kb,
                random_id=0,
            )
            log.info("fire | id=%s peer_id=%s kind=%s", r.id, r.peer_id, r.kind)
            # Кросс-уведомление в TG
            import asyncio as _asyncio
            await _asyncio.to_thread(send_tg_message_sync, r.text)
        except Exception as e:
            log.exception("send error | id=%s err=%r", r.id, e)
            # Перепланирование уже сохранено — не откатываем.

    return len(due)


async def poller_loop() -> None:
    """Фоновый цикл: отправляет напоминания и перепланирует их.

    Использует экспоненциальный back-off при ошибках БД/сети,
    чтобы не спамить в логи при длительном сбое.
    """
    token        = state.poller_wake.token()
    error_streak = 0  # количество последовательных ошибок основного цикла
    _db_err_count = 0  # отдельный счётчик DatabaseError для self-restart
    _DB_ERR_THRESHOLD = 5

    while True:
        try:
            ts    = now_utc_ts()
            total = 0

            # Пагинация: обрабатываем все просроченные по батчам
            while True:
                batch_count = await _process_due_batch(ts)
                total += batch_count
                if batch_count < _BATCH_SIZE:
                    break  # меньше батча — больше просроченных нет

            if total:
                log.debug("poller cycle complete | fired=%d", total)

            error_streak = 0  # сброс счётчика ошибок после успешного прохода
            _db_err_count = 0
            state.cleanup_stale_pending()  # очистка устаревших pending_edit / pending_snooze

            # Проверка дайджеста
            try:
                global _digest_check
                if _digest_check is None:
                    from .digest_handlers import check_and_send_digest
                    _digest_check = check_and_send_digest
                await _digest_check()
            except Exception as e:
                log.debug("digest check error: %r", e)

            # Проверка дней рождения
            try:
                global _birthday_check
                if _birthday_check is None:
                    from .birthday_auto import check_birthdays
                    _birthday_check = check_birthdays
                await _birthday_check()
            except Exception as e:
                log.debug("birthday check error: %r", e)
            # Healthcheck
            try:
                from pathlib import Path as _P
                _P("/root/vk_bot/healthcheck.txt").write_text(str(int(__import__("time").time())))
            except Exception:
                pass

        except asyncio.CancelledError:
            log.info("poller_loop cancelled — exiting.")
            raise
        except aiosqlite.DatabaseError as e:
            _db_err_count += 1
            error_streak += 1
            log.error("VK poller DB error #%d/%d (streak=%d) | err=%r",
                      _db_err_count, _DB_ERR_THRESHOLD, error_streak, e)
            if _db_err_count >= _DB_ERR_THRESHOLD:
                log.critical("VK poller: persistent DB failure, exiting for systemd restart")
                os._exit(1)
        except Exception as e:
            error_streak += 1
            log.exception("poller error (streak=%d) | err=%r", error_streak, e)

        # ── Умный сон до следующего напоминания ───────────────
        try:
            ts      = now_utc_ts()
            next_ts = await state.db.get_next_enabled_run_utc_ts()

            if error_streak > 0:
                # Экспоненциальный back-off: 60, 120, 240, …, MAX_SLEEP_SECONDS
                backoff = min(
                    POLL_INTERVAL_SECONDS * (2 ** min(error_streak - 1, 6)),
                    MAX_SLEEP_SECONDS,
                )
                timeout = float(backoff)
                log.info("backoff sleep | streak=%d timeout=%.0fs", error_streak, timeout)
            elif next_ts is None:
                timeout = float(IDLE_SLEEP_SECONDS)
            else:
                timeout = float(max(1, min(MAX_SLEEP_SECONDS, int(next_ts) - int(ts))))

        except Exception:
            timeout = float(POLL_INTERVAL_SECONDS)

        token = await state.poller_wake.wait(token, timeout)
