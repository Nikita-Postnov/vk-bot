"""
bot/state.py — глобальное состояние приложения, rate-limiter, загрузка токена, экземпляр Bot.

Улучшения:
  • load_token() больше не зависает на stdin в daemon-режиме — сразу завершает процесс
  • RateLimiter._last периодически очищается, чтобы не было утечки памяти
  • self.db объявлен как Optional[Db] без type: ignore
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import time as _time
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

from vkbottle.bot import Bot

from .models import DEFAULT_TZ_KEY, TOKEN_PATH, UTC
from .db import Db

# Максимальное время жизни ожидающего состояния (pending_edit и т.п.)
_PENDING_TTL = 300  # 5 минут

log = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════
#  Загрузка токена
# ═══════════════════════════════════════════════════════════

def load_token() -> str:
    """Загружает токен ВКонтакте из env → файла.

    Если токен не найден — немедленно завершает процесс с понятным сообщением.
    stdin-ввод убран: в daemon/systemd-режиме он вешает процесс навсегда.
    """
    env_token = os.environ.get("VK_TOKEN", "").strip()
    if env_token:
        return env_token

    if TOKEN_PATH.exists():
        token = TOKEN_PATH.read_text(encoding="utf-8").strip()
        if token:
            return token

    sys.exit(
        f"❌ VK token not found.\n"
        f"Set the VK_TOKEN environment variable  — или создайте файл {TOKEN_PATH} с токеном."
    )

# ═══════════════════════════════════════════════════════════
#  Rate-limiter (простая защита от флуда)
# ═══════════════════════════════════════════════════════════

class RateLimiter:
    """Разрешает не более одной команды в min_interval секунд на пользователя.

    Периодически удаляет устаревшие записи, чтобы _last не рос бесконечно.
    """

    def __init__(self, min_interval: float = 0.4, ttl: float = 3600.0) -> None:
        self._last: dict[int, float] = {}
        self._interval     = min_interval
        self._ttl          = ttl
        self._last_cleanup = _time.monotonic()

    def check(self, user_id: int) -> bool:
        """Возвращает True, если запрос разрешён; False — если слишком частый."""
        now = _time.monotonic()

        # Периодическая очистка устаревших записей раз в ttl секунд
        if now - self._last_cleanup >= self._ttl:
            cutoff      = now - self._ttl
            self._last  = {uid: t for uid, t in self._last.items() if t > cutoff}
            self._last_cleanup = now

        last = self._last.get(user_id, 0.0)
        if now - last < self._interval:
            return False
        self._last[user_id] = now
        return True

# ═══════════════════════════════════════════════════════════
#  PollerWake — сигнализация планировщику
# ═══════════════════════════════════════════════════════════

class PollerWake:
    def __init__(self) -> None:
        self._cond  = asyncio.Condition()
        self._token = 0

    def token(self) -> int:
        return self._token

    async def bump(self) -> None:
        async with self._cond:
            self._token += 1
            self._cond.notify_all()

    async def wait(self, last_token: int, timeout: float) -> int:
        async with self._cond:
            if self._token != last_token:
                return self._token
            try:
                await asyncio.wait_for(
                    self._cond.wait_for(lambda: self._token != last_token),
                    timeout=max(0.0, float(timeout)),
                )
            except asyncio.TimeoutError:
                pass
            return self._token

# ═══════════════════════════════════════════════════════════
#  Глобальное состояние приложения
# ═══════════════════════════════════════════════════════════

class AppState:
    """Хранит всё состояние бота."""

    def __init__(self) -> None:
        # Optional[Db]: инициализируется в on_startup, до этого None
        self.db: Optional[Db]            = None
        self.poller_wake: PollerWake     = PollerWake()
        self.rate_limiter: RateLimiter   = RateLimiter()
        self.user_tz: dict[int, str]     = {}
        self.poller_task: Optional[asyncio.Task] = None

        # pending_edit[user_id] = {"rid": int, "at": int, "peer_id": int}
        self.pending_edit: dict[int, dict]    = {}
        # pending_snooze[user_id] = {"rid": int, "at": int, "peer_id": int}
        self.pending_snooze: dict[int, dict]  = {}
        # pending_del_all[user_id] = timestamp первого вызова /del_all
        self.pending_del_all: dict[int, int]  = {}
        self.rem_pos: dict[int, dict[int, int]] = {}  # {user_id: {позиция: id}} — снимок /list
        # timers[user_id] = datetime запуска счётчика
        self.timers: dict[int, datetime]      = {}

    def set_rem_pos(self, user_id: int, rows) -> None:
        self.rem_pos[user_id] = {i: r.id for i, r in enumerate(rows, start=1)}

    def resolve_rid(self, user_id: int, raw: str):
        """Позиция из /list → реальный id; иначе literal id; None если мусор."""
        if not raw:
            return None
        t = str(raw).strip().lstrip('#')
        if not t.isdigit():
            return None
        n = int(t)
        if n <= 0:
            return None
        return self.rem_pos.get(user_id, {}).get(n, n)

    def get_user_tz(self, user_id: int) -> ZoneInfo:
        tz_key = self.user_tz.get(user_id, DEFAULT_TZ_KEY)
        try:
            return ZoneInfo(tz_key)
        except Exception:
            return ZoneInfo(DEFAULT_TZ_KEY)

    def cleanup_stale_pending(self) -> None:
        """Удалить устаревшие pending-состояния, чтобы словари не росли бесконечно.

        Вызывается из poller_loop один раз за цикл.
        pending_edit / pending_snooze хранят {"at": int, ...},
        pending_del_all хранит int (timestamp) напрямую.
        """
        import time as _t
        now = int(_t.time())
        for d in (self.pending_edit, self.pending_snooze):
            stale = [uid for uid, v in d.items() if now - v.get("at", 0) > _PENDING_TTL]
            for uid in stale:
                del d[uid]
        stale_del = [uid for uid, ts in self.pending_del_all.items() if now - ts > _PENDING_TTL]
        for uid in stale_del:
            del self.pending_del_all[uid]


# ── Синглтоны ────────────────────────────────────────────

state = AppState()
bot   = Bot(token=load_token())
