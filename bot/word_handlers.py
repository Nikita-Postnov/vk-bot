"""
bot/word_handlers.py — словарь (/word, /words, /words_del, /word_quiz).
Данные хранятся в таблице `words` в общей reminders.db.
Если таблицы нет — создаём при первом обращении.
"""
from __future__ import annotations

import logging
import random

from vkbottle.bot import Message

from .state import state, bot

log = logging.getLogger(__name__)

_TABLE_READY = False


async def _ensure_table() -> None:
    global _TABLE_READY
    if _TABLE_READY:
        return
    await state.db._conn.execute("""
        CREATE TABLE IF NOT EXISTS words (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            word TEXT NOT NULL,
            translation TEXT DEFAULT '',
            example TEXT DEFAULT '',
            created_at INTEGER DEFAULT 0
        );
    """)
    await state.db._conn.commit()
    _TABLE_READY = True


@bot.on.message(text=["/word <args>", "/word@* <args>"])
async def cmd_word(message: Message, args: str = "") -> None:
    """Добавить слово: /word apple — яблоко — An apple a day"""
    await _ensure_table()
    parts = [p.strip() for p in args.split("—")] if "—" in args else [p.strip() for p in args.split("-", 2)]
    word = parts[0].strip() if parts else ""
    if not word:
        await message.answer("Формат: /word слово — перевод — пример")
        return
    translation = parts[1].strip() if len(parts) > 1 else ""
    example = parts[2].strip() if len(parts) > 2 else ""
    from .utils import now_utc_ts
    await state.db._conn.execute(
        "INSERT INTO words (user_id, word, translation, example, created_at) VALUES (?,?,?,?,?);",
        (message.from_id, word, translation, example, now_utc_ts()),
    )
    await state.db._conn.commit()
    await message.answer(f"📖 «{word}» добавлено в словарь.")


@bot.on.message(text=["/words", "/words@*"])
async def cmd_words(message: Message) -> None:
    await _ensure_table()
    async with state.db._conn.execute(
        "SELECT id, word, translation FROM words WHERE user_id=? ORDER BY created_at DESC LIMIT 50;",
        (message.from_id,),
    ) as cur:
        rows = await cur.fetchall()
    if not rows:
        await message.answer("Словарь пуст. Добавить: /word apple — яблоко")
        return
    lines = [f"📖 Словарь ({len(rows)} слов)", ""]
    for r in rows:
        tr = f" — {r[2]}" if r[2] else ""
        lines.append(f"#{r[0]} {r[1]}{tr}")
    await message.answer("\n".join(lines))


@bot.on.message(text=["/words_del <args>", "/words_del@* <args>"])
async def cmd_words_del(message: Message, args: str = "") -> None:
    await _ensure_table()
    if not args.strip().isdigit():
        await message.answer("Формат: /words_del 42")
        return
    wid = int(args.strip())
    async with state.db._conn.execute(
        "DELETE FROM words WHERE id=? AND user_id=?;", (wid, message.from_id),
    ) as cur:
        if cur.rowcount == 0:
            await message.answer(f"Слово #{wid} не найдено.")
            return
    await state.db._conn.commit()
    await message.answer(f"🗑 Слово #{wid} удалено.")


@bot.on.message(text=["/word_quiz", "/word_quiz@*"])
async def cmd_word_quiz(message: Message) -> None:
    await _ensure_table()
    async with state.db._conn.execute(
        "SELECT word, translation, example FROM words WHERE user_id=? AND translation != '';",
        (message.from_id,),
    ) as cur:
        rows = await cur.fetchall()
    if len(rows) < 2:
        await message.answer("Нужно минимум 2 слова с переводом для квиза.")
        return
    target = random.choice(rows)
    others = [r for r in rows if r[0] != target[0]]
    wrong = random.sample(others, min(3, len(others)))
    options = [target[1]] + [w[1] for w in wrong]
    random.shuffle(options)
    correct_idx = options.index(target[1]) + 1
    lines = [f"📖 Что означает «{target[0]}»?", ""]
    for i, opt in enumerate(options, 1):
        lines.append(f"{i}. {opt}")
    lines.append(f"\nОтвет: {correct_idx}. {target[1]}")
    if target[2]:
        lines.append(f"Пример: {target[2]}")
    await message.answer("\n".join(lines))
