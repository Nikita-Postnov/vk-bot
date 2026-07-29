"""
bot/db.py — работает с единой БД /root/telegram_bot/Data/reminders.db.
VK-бот использует поле vk_peer_id для фильтрации своих напоминаний.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import aiosqlite

from .models import (
    ReminderRow,
    ENABLED_ACTIVE, ENABLED_PAUSED, ENABLED_DISABLED,
    KIND_ONCE, KIND_EVERY, KIND_WEEKDAYS, KIND_WEEKLY,
    KIND_MONTHLY, KIND_YEARLY, KIND_MULTI_WEEKLY,
    DEFAULT_TZ_KEY, SHARED_DB_PATH,
)
from .utils import now_utc_ts

log = logging.getLogger(__name__)

# TG chat_id куда слать кросс-уведомления из VK
_TG_NOTIFY_PATH = Path("/root/vk_bot/Data/tg_notify_chat_id.txt")
_TG_TOKEN_PATH  = Path("/root/telegram_bot/Data/bot_token.txt")


def _read_tg_chat_id() -> Optional[int]:
    try:
        v = _TG_NOTIFY_PATH.read_text(encoding="utf-8").strip()
        return int(v) if v else None
    except Exception:
        return None


class Db:
    def __init__(self, path: Path) -> None:
        # Игнорируем переданный path — всегда используем единую БД
        self._path = SHARED_DB_PATH
        self._conn: Optional[aiosqlite.Connection] = None

    async def init(self) -> None:
        self._conn = await aiosqlite.connect(str(self._path))
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA synchronous=NORMAL;")
        # Таблица создаётся TG-ботом, здесь только проверяем доступность
        async with self._conn.execute("SELECT COUNT(*) FROM reminders;") as cur:
            cnt = (await cur.fetchone())[0]
        log.info("Unified DB ready | path=%s | total_rows=%d", self._path, cnt)

    async def aclose(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def _reconnect(self) -> None:
        """Re-create aiosqlite connection on 'file is not a database' DatabaseError."""
        try:
            if self._conn is not None:
                await self._conn.close()
        except Exception:
            pass
        try:
            self._conn = await aiosqlite.connect(str(self._path))
            self._conn.row_factory = aiosqlite.Row
            await self._conn.execute("PRAGMA journal_mode=WAL;")
            await self._conn.execute("PRAGMA synchronous=NORMAL;")
            log.warning("db: connection re-created after DatabaseError")
        except Exception as e:
            log.exception("db: reconnect failed: %r", e)

    @staticmethod
    def _row_to_model(r: aiosqlite.Row) -> ReminderRow:
        keys = r.keys()
        return ReminderRow(
            id=int(r["id"]),
            peer_id=int(r["vk_peer_id"]) if r["vk_peer_id"] is not None else 0,
            user_id=int(r["user_id"]),
            text=str(r["text"]),
            kind=str(r["kind"]),
            interval_seconds=int(r["interval_seconds"]) if r["interval_seconds"] is not None else None,
            weekday_time_hhmm=str(r["weekday_time_hhmm"]) if r["weekday_time_hhmm"] is not None else None,
            next_run_utc_ts=int(r["next_run_utc_ts"]),
            enabled=int(r["enabled"]),
            created_at_utc_ts=int(r["created_at_utc_ts"]),
            source=str(r["source"]) if "source" in keys else "vk",
            tg_chat_id=int(r["chat_id"]) if "chat_id" in keys and r["chat_id"] else None,
            tg_thread_id=int(r["thread_id"]) if "thread_id" in keys and r["thread_id"] else None,
        )

    async def _fetch_rows(self, sql: str, params: tuple = ()) -> list[ReminderRow]:
        for attempt in range(2):
            try:
                async with self._conn.execute(sql, params) as cur:
                    rows = await cur.fetchall()
                return [self._row_to_model(r) for r in rows]
            except aiosqlite.DatabaseError as e:
                if attempt == 0 and "file is not a database" in str(e):
                    await self._reconnect()
                    continue
                raise

    async def _fetch_scalar(self, sql: str, params: tuple = ()) -> Optional[int]:
        for attempt in range(2):
            try:
                async with self._conn.execute(sql, params) as cur:
                    row = await cur.fetchone()
                if row is None or row[0] is None:
                    return None
                return int(row[0])
            except aiosqlite.DatabaseError as e:
                if attempt == 0 and "file is not a database" in str(e):
                    await self._reconnect()
                    continue
                raise

    async def _insert(self, sql: str, params: tuple) -> int:
        async with self._conn.execute(sql, params) as cur:
            rowid = cur.lastrowid
        await self._conn.commit()
        if "reminders" in sql:
            self._wake_tg_poller()
        return int(rowid)

    @staticmethod
    def _wake_tg_poller() -> None:
        """Напоминания ведёт TG-поллер, он спит до ближайшего срока —
        после вставки его нужно разбудить."""
        try:
            import subprocess as _sp
            from os import environ as _oe
            _env = dict(_oe)
            _env["LD_PRELOAD"] = ""
            _sp.run(["curl", "-sS", "--max-time", "3", "-X", "POST",
                     "http://127.0.0.1:9102/wake"],
                    capture_output=True, timeout=6, env=_env)
        except Exception:
            pass

    async def _update(self, sql: str, params: tuple) -> int:
        async with self._conn.execute(sql, params) as cur:
            rowcount = cur.rowcount
        await self._conn.commit()
        return int(rowcount)

    # ── Часовой пояс ──────────────────────────────────────────

    async def get_user_tz(self, user_id: int) -> str:
        async with self._conn.execute(
            "SELECT timezone FROM user_settings WHERE user_id = ?;", (user_id,)
        ) as cur:
            row = await cur.fetchone()
        return str(row[0]) if row else DEFAULT_TZ_KEY

    async def set_user_tz(self, user_id: int, tz_key: str) -> None:
        await self._update(
            "INSERT OR REPLACE INTO user_settings (user_id, timezone) VALUES (?, ?);",
            (user_id, tz_key),
        )

    async def load_all_user_tz(self) -> dict[int, str]:
        async with self._conn.execute("SELECT user_id, timezone FROM user_settings;") as cur:
            rows = await cur.fetchall()
        return {int(r[0]): str(r[1]) for r in rows}

    # ── Чтение (фильтр по vk_peer_id) ─────────────────────────

    async def get_due(self, now_ts: int, limit: int) -> list[ReminderRow]:
        """Только VK-напоминания (source='vk')."""
        return await self._fetch_rows(
            "SELECT * FROM reminders WHERE enabled=? AND next_run_utc_ts<=? AND source='vk' "
            "ORDER BY next_run_utc_ts ASC, id ASC LIMIT ?;",
            (ENABLED_ACTIVE, now_ts, limit),
        )

    async def get_by_id(self, rid: int) -> Optional[ReminderRow]:
        rows = await self._fetch_rows(
            "SELECT * FROM reminders WHERE id=? LIMIT 1;", (rid,)
        )
        return rows[0] if rows else None

    async def list_by_peer(self, peer_id: int, *statuses: int) -> list[ReminderRow]:
        placeholders = ",".join("?" * len(statuses))
        return await self._fetch_rows(
            f"SELECT * FROM reminders WHERE vk_peer_id=? AND enabled IN ({placeholders}) "
            "ORDER BY next_run_utc_ts ASC LIMIT 200;",
            (peer_id, *statuses),
        )

    async def list_enabled_by_peer(self, peer_id: int) -> list[ReminderRow]:
        return await self.list_by_peer(peer_id, ENABLED_ACTIVE)

    async def list_paused_by_peer(self, peer_id: int) -> list[ReminderRow]:
        return await self.list_by_peer(peer_id, ENABLED_PAUSED)

    async def list_all_active_paused_by_peer(self, peer_id: int) -> list[ReminderRow]:
        return await self.list_by_peer(peer_id, ENABLED_ACTIVE, ENABLED_PAUSED)

    async def list_all_by_user(self, user_id: int) -> list[ReminderRow]:
        return await self._fetch_rows(
            "SELECT * FROM reminders WHERE user_id=? AND enabled IN (?,?) "
            "ORDER BY next_run_utc_ts ASC LIMIT 500;",
            (user_id, ENABLED_ACTIVE, ENABLED_PAUSED),
        )

    async def get_next_enabled_run_utc_ts(self) -> Optional[int]:
        return await self._fetch_scalar(
            "SELECT MIN(next_run_utc_ts) FROM reminders WHERE enabled=? AND source='vk';",
            (ENABLED_ACTIVE,),
        )

    async def count_active_by_peer(self, peer_id: int) -> int:
        v = await self._fetch_scalar(
            "SELECT COUNT(*) FROM reminders WHERE vk_peer_id=? AND enabled=?;",
            (peer_id, ENABLED_ACTIVE),
        )
        return v or 0

    async def count_active_global(self) -> int:
        v = await self._fetch_scalar(
            "SELECT COUNT(*) FROM reminders WHERE enabled=?;", (ENABLED_ACTIVE,)
        )
        return v or 0

    async def get_next_enabled_run_utc_ts_by_peer(self, peer_id: int) -> Optional[int]:
        return await self._fetch_scalar(
            "SELECT MIN(next_run_utc_ts) FROM reminders WHERE vk_peer_id=? AND enabled=?;",
            (peer_id, ENABLED_ACTIVE),
        )

    # ── INSERT (единая БД: chat_id=vk_peer_id, source='vk') ───

    # Доставка идёт в тот же топик TG, что и у напоминаний из Telegram;
    # vk_peer_id отвечает только за дубль в VK.
    _TG_CHAT_ID = -1003710661511
    _TG_THREAD_ID = 837
    _INSERT_SQL = (
        "INSERT INTO reminders "
        "(chat_id, user_id, thread_id, text, kind, interval_seconds, weekday_time_hhmm, "
        "next_run_utc_ts, enabled, created_at_utc_ts, source, vk_peer_id) "
        "VALUES (%d, 507121583, %d, ?, ?, ?, ?, ?, 1, ?, 'tg', ?);"
        % (_TG_CHAT_ID, _TG_THREAD_ID)
    )

    async def add_once(self, peer_id: int, user_id: int, text: str,
                       next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (text, KIND_ONCE, None, None,
             next_run_utc_ts, created_at_utc_ts, peer_id))

    async def add_every(self, peer_id: int, user_id: int, text: str,
                        interval_seconds: int, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (text, KIND_EVERY, interval_seconds, None,
             next_run_utc_ts, created_at_utc_ts, peer_id))

    async def add_weekdays(self, peer_id: int, user_id: int, text: str,
                           weekday_time_hhmm: str, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (text, KIND_WEEKDAYS, None, weekday_time_hhmm,
             next_run_utc_ts, created_at_utc_ts, peer_id))

    async def add_weekly(self, peer_id: int, user_id: int, text: str,
                         weekly_spec: str, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (text, KIND_WEEKLY, None, weekly_spec,
             next_run_utc_ts, created_at_utc_ts, peer_id))

    async def add_monthly(self, peer_id: int, user_id: int, text: str,
                          monthly_spec: str, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (text, KIND_MONTHLY, None, monthly_spec,
             next_run_utc_ts, created_at_utc_ts, peer_id))

    async def add_yearly(self, peer_id: int, user_id: int, text: str,
                         yearly_spec: str, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (text, KIND_YEARLY, None, yearly_spec,
             next_run_utc_ts, created_at_utc_ts, peer_id))

    async def add_multi_weekly(self, peer_id: int, user_id: int, text: str,
                               multi_weekly_spec: str, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (peer_id, user_id, text, KIND_MULTI_WEEKLY, None, multi_weekly_spec,
             next_run_utc_ts, created_at_utc_ts, peer_id))

    # ── UPDATE ────────────────────────────────────────────────

    async def list_all_global(self, user_id: int):
        """Все напоминания пользователя из всех источников (tg + vk).
        Ищет по всем известным user_id пользователя."""
        # Читаем маппинг VK→TG user_id
        from pathlib import Path
        user_ids = [user_id]
        try:
            mapping = Path("/root/telegram_bot/Data/user_id_map.txt").read_text().strip()
            for line in mapping.splitlines():
                if "=" in line:
                    tg_id, vk_id = line.strip().split("=")
                    if int(vk_id) == user_id:
                        user_ids.append(int(tg_id))
                    elif int(tg_id) == user_id:
                        user_ids.append(int(vk_id))
        except Exception:
            pass
        placeholders = ",".join("?" * len(user_ids))
        return await self._fetch_rows(
            f"SELECT * FROM reminders WHERE user_id IN ({placeholders}) AND enabled IN (?,?) "
            "ORDER BY next_run_utc_ts ASC LIMIT 500;",
            (*user_ids, 1, 2),
        )

    @staticmethod
    def _known_uids(user_id: int) -> list:
        """user_id + связанные id из user_id_map.txt (TG<->VK)."""
        ids = [user_id]
        try:
            from pathlib import Path as _P
            for line in _P('/root/telegram_bot/Data/user_id_map.txt').read_text().splitlines():
                if '=' in line:
                    x, y = line.strip().split('=')
                    x, y = int(x), int(y)
                    if x == user_id:
                        ids.append(y)
                    elif y == user_id:
                        ids.append(x)
        except Exception:
            pass
        return ids

    async def disable_by_id_for_user(self, peer_id: int, user_id: int, rid: int) -> bool:
        uids = self._known_uids(user_id)
        ph = ",".join("?" * len(uids))
        cnt = await self._update(
            f"UPDATE reminders SET enabled=? WHERE id=? AND vk_peer_id=? AND user_id IN ({ph}) AND enabled IN (?,?);",
            (ENABLED_DISABLED, rid, peer_id, *uids, ENABLED_ACTIVE, ENABLED_PAUSED),
        )
        return cnt > 0

    async def disable_all_for_user(self, peer_id: int, user_id: int) -> int:
        return await self._update(
            "UPDATE reminders SET enabled=? WHERE vk_peer_id=? AND user_id=? AND enabled IN (?,?);",
            (ENABLED_DISABLED, peer_id, user_id, ENABLED_ACTIVE, ENABLED_PAUSED),
        )

    async def pause_by_id_for_user(self, peer_id: int, user_id: int, rid: int) -> bool:
        uids = self._known_uids(user_id)
        ph = ",".join("?" * len(uids))
        cnt = await self._update(
            f"UPDATE reminders SET enabled=? WHERE id=? AND vk_peer_id=? AND user_id IN ({ph}) AND enabled=?;",
            (ENABLED_PAUSED, rid, peer_id, *uids, ENABLED_ACTIVE),
        )
        return cnt > 0

    async def resume_by_id_for_user(self, peer_id: int, user_id: int, rid: int, next_run_utc_ts: int) -> bool:
        uids = self._known_uids(user_id)
        ph = ",".join("?" * len(uids))
        cnt = await self._update(
            f"UPDATE reminders SET enabled=?, next_run_utc_ts=? WHERE id=? AND vk_peer_id=? AND user_id IN ({ph}) AND enabled=?;",
            (ENABLED_ACTIVE, next_run_utc_ts, rid, peer_id, *uids, ENABLED_PAUSED),
        )
        return cnt > 0

    async def snooze_by_id_for_user(self, peer_id: int, user_id: int, rid: int, delta_seconds: int) -> bool:
        next_ts = now_utc_ts() + max(1, delta_seconds)
        cnt = await self._update(
            "UPDATE reminders SET next_run_utc_ts=?, enabled=? WHERE id=? AND vk_peer_id=? AND user_id=? AND enabled IN (?,?);",
            (next_ts, ENABLED_ACTIVE, rid, peer_id, user_id, ENABLED_ACTIVE, ENABLED_PAUSED),
        )
        return cnt > 0


    async def shift_by_id_for_user(self, peer_id: int, user_id: int, reminder_id: int, delta_seconds: int) -> bool:
        from .utils import now_utc_ts
        ts = now_utc_ts()
        cnt = await self._update(
            "UPDATE reminders SET next_run_utc_ts = CASE "
            "WHEN (next_run_utc_ts + ?) <= ? THEN ? ELSE (next_run_utc_ts + ?) END, "
            "enabled = ? WHERE id = ? AND peer_id = ? AND user_id = ?;",
            (
                int(delta_seconds), int(ts), int(ts + 1), int(delta_seconds),
                1, int(reminder_id), int(peer_id), int(user_id),
            ),
        )
        return cnt > 0

    async def update_text_by_id_for_user(self, peer_id: int, user_id: int, rid: int, new_text: str) -> bool:
        cnt = await self._update(
            "UPDATE reminders SET text=? WHERE id=? AND vk_peer_id=? AND user_id=?;",
            (new_text, rid, peer_id, user_id),
        )
        return cnt > 0

    async def update_next_or_disable(self, rid: int, next_run_utc_ts: Optional[int], enabled: int) -> None:
        actual_ts = next_run_utc_ts if next_run_utc_ts is not None else 0
        await self._update(
            "UPDATE reminders SET next_run_utc_ts=?, enabled=? WHERE id=?;",
            (actual_ts, enabled, rid),
        )
