"""archive_handlers.py — VK: архив напоминаний (/archive_stats, /archive_now, /archive_restore).
БД общая с TG (SHARED_DB_PATH); таблица reminders_archive и скрипт /root/archive_reminders.sh — общие.
"""
from __future__ import annotations
import asyncio
import sqlite3
import logging
from pathlib import Path
from datetime import datetime
from vkbottle.bot import Message
from .state import bot
from .models import SHARED_DB_PATH

log = logging.getLogger(__name__)
_DB = str(SHARED_DB_PATH)
_ARCHIVE_SH = "/root/archive_reminders.sh"


@bot.on.message(text=["/archive_stats", "/archive_stats@*"])
async def cmd_archive_stats(message: Message) -> None:
    try:
        conn = sqlite3.connect(_DB)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM reminders WHERE enabled=1")
        active = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM reminders WHERE enabled=0")
        disabled = cur.fetchone()[0]
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='reminders_archive'")
        if cur.fetchone():
            cur.execute("SELECT COUNT(*), MIN(archived_at_utc_ts), MAX(archived_at_utc_ts) FROM reminders_archive")
            archived, oldest, newest = cur.fetchone()
        else:
            archived, oldest, newest = 0, None, None
        conn.close()
        size_kb = Path(_DB).stat().st_size / 1024
        size_str = f"{size_kb:.1f} KB" if size_kb < 1024 else f"{size_kb / 1024:.1f} MB"
        lines = [
            "📊 Статистика напоминаний (общая БД):",
            "",
            f"🟢 Активных: {active}",
            f"⏸ Disabled (свежие, до 30 дней): {disabled}",
            f"📦 В архиве: {archived}",
            "",
            f"💾 Размер БД: {size_str}",
        ]
        if archived and oldest:
            lines.append(
                f"📅 Архив: {datetime.fromtimestamp(oldest):%d.%m.%Y} … {datetime.fromtimestamp(newest):%d.%m.%Y}")
        lines += ["", "/archive_now — архивировать сейчас", "/archive_restore ID — вернуть из архива"]
        await message.answer("\n".join(lines))
    except Exception as e:
        log.exception("archive_stats failed")
        await message.answer(f"❌ Ошибка: {e}")


@bot.on.message(text=["/archive_now", "/archive_now@*"])
async def cmd_archive_now(message: Message) -> None:
    try:
        proc = await asyncio.create_subprocess_exec(
            _ARCHIVE_SH,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), timeout=60)
        output = (out.decode(errors="replace").strip()
                  or err.decode(errors="replace").strip() or "(нет вывода)")
        await message.answer(f"⚙️ Архивация:\n{output[:3000]}")
    except Exception as e:
        log.exception("archive_now failed")
        await message.answer(f"❌ Ошибка: {e}")


@bot.on.message(text=["/archive_restore <args>", "/archive_restore@* <args>"])
async def cmd_archive_restore(message: Message, args: str = "") -> None:
    a = args.strip()
    if not a.isdigit():
        await message.answer("Укажи числовой ID: /archive_restore 123")
        return
    rem_id = int(a)
    try:
        conn = sqlite3.connect(_DB)
        cur = conn.cursor()
        cur.execute("PRAGMA table_info(reminders_archive)")
        cols = [c[1] for c in cur.fetchall()]
        if not cols:
            conn.close()
            await message.answer("❌ Архивная таблица не существует")
            return
        cur.execute("SELECT * FROM reminders_archive WHERE id=?", (rem_id,))
        row = cur.fetchone()
        if not row:
            conn.close()
            await message.answer(f"❌ #{rem_id} не найден в архиве")
            return
        exclude = {"id", "archived_at_utc_ts"}
        cols_to_insert, values = [], []
        for i, c in enumerate(cols):
            if c in exclude:
                continue
            cols_to_insert.append(c)
            values.append(1 if c == "enabled" else row[i])
        placeholders = ",".join("?" * len(values))
        cur.execute(f"INSERT INTO reminders ({','.join(cols_to_insert)}) VALUES ({placeholders})", values)
        new_id = cur.lastrowid
        cur.execute("DELETE FROM reminders_archive WHERE id=?", (rem_id,))
        conn.commit()
        preview = str(row[cols.index("text")])[:60] if "text" in cols else ""
        conn.close()
        await message.answer(
            f"✅ Восстановлено: #{rem_id} → новый #{new_id}\n«{preview}»\n\n"
            f"Если время в прошлом — поправь через /edit {new_id}")
    except Exception as e:
        log.exception("archive_restore failed")
        await message.answer(f"❌ Ошибка: {e}")
