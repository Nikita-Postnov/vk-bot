"""
bot/search_handlers.py — умный поиск по всем данным (/search).
Ищет по: заметкам, задачам, напоминаниям, дням рождения, словарю.
"""
from __future__ import annotations

import logging

from vkbottle.bot import Message

from .data_files import (
    NOTES_PATH, TODOS_PATH, BIRTHDAYS_PATH,
    read_json, shared_user_key,
)
from .flat_records import read_owned, read_todos
from .format_adapter import split_message
from .state import state, bot
from .models import ENABLED_ACTIVE, ENABLED_PAUSED
from .utils import utc_ts_to_local_str
from .search_improver import SearchImprover

log = logging.getLogger(__name__)


async def _search_all(user_key: str, vk_user_id: int, query: str) -> list[tuple[str, str]]:
    """Вернуть список (тип_иконка, текст) результатов."""
    q = query.lower()
    results: list[tuple[str, str]] = []

    # Заметки
    notes = read_owned(NOTES_PATH, int(user_key), legacy_owner=507121583)
    for n in notes:
        if q in n.get("text", "").lower():
            results.append(("📝", f"Заметка #{n.get('id', '?')}: {n['text'][:60]}"))

    # Задачи
    todos_data = read_todos(TODOS_PATH, int(user_key))
    if isinstance(todos_data, list):
        todos_data = {"default": todos_data}
    for lname, items in todos_data.items():
        for t in items:
            if q in t.get("text", "").lower():
                status = "☑" if t.get("done") else "☐"
                results.append(("📋", f"Задача {status} #{t.get('id', '?')}: {t['text'][:60]}"))

    # Дни рождения
    bdays = read_owned(BIRTHDAYS_PATH, int(user_key))
    for b in bdays:
        if q in b.get("name", "").lower():
            date_label = b.get('date') or f"{b.get('day',0):02d}.{b.get('month',0):02d}"
            results.append(("🎂", f"{b['name']} — {date_label}"))

    # Напоминания
    try:
        user_tz = state.get_user_tz(vk_user_id)
        rows = await state.db.list_all_global(vk_user_id)
        for r in rows:
            if q in r.text.lower():
                src = "[VK]" if getattr(r, "source", "") == "vk" else "[TG]"
                results.append(("🔔", f"Напоминание #{r.id} {src}: {r.text[:50]} [{utc_ts_to_local_str(r.next_run_utc_ts, user_tz)}]"))
    except Exception:
        pass

    # Словарь
    try:
        async with state.db._conn.execute(
            "SELECT id, word, translation FROM words WHERE user_id=? AND (LOWER(word) LIKE ? OR LOWER(translation) LIKE ?);",
            (vk_user_id, f"%{q}%", f"%{q}%"),
        ) as cur:
            for r in await cur.fetchall():
                tr = f" — {r[2]}" if r[2] else ""
                results.append(("📖", f"#{r[0]} {r[1]}{tr}"))
    except Exception:
        pass

    return results


@bot.on.message(text=["/search <args>", "/search@* <args>"])
async def cmd_search(message: Message, args: str = "") -> None:
    query = args.strip()
    if not query:
        await message.answer("Формат: /search запрос")
        return
    user_key = shared_user_key(message.from_id)
    results = await _search_all(user_key, message.from_id, query)
    if not results:
        await message.answer(f"По запросу «{query}» ничего не найдено.")
        return
    # Группируем по типу
    grouped: dict[str, list[str]] = {}
    for icon, text in results:
        grouped.setdefault(icon, []).append(text)
    lines = [f"🔍 Результаты по «{query}» ({len(results)} шт.)", ""]
    for icon, items in grouped.items():
        for item in items[:10]:
            lines.append(f"{icon} {item}")
        if len(items) > 10:
            lines.append(f"  ...и ещё {len(items) - 10}")
        lines.append("")
    text = "\n".join(lines).strip()
    for part in split_message(text):
        await message.answer(part)


@bot.on.message(text=["/search_fuzzy <args>", "/search_fuzzy@* <args>"])
async def cmd_search_fuzzy(message: Message, args: str = "") -> None:
    """Нечеткий поиск с устойчивостью к опечаткам."""
    query = args.strip()
    if not query:
        await message.answer("Формат: /search_fuzzy запрос")
        return
    
    user_key = shared_user_key(message.from_id)
    results = await _search_all(user_key, message.from_id, query)
    
    if not results:
        await message.answer(f"По запросу «{query}» ничего не найдено.")
        return
    
    # Ранжируем результаты через SearchImprover
    improver = SearchImprover()
    ranked = []
    for icon, text in results:
        score = improver.fuzzy_score(query, text)
        if score > 0.5:  # threshold
            ranked.append((score, icon, text))
    
    if not ranked:
        await message.answer(f"По запросу «{query}» ничего не найдено (нечеткий поиск).")
        return
    
    # Сортируем по score (убывающий)
    ranked.sort(key=lambda x: -x[0])
    
    lines = [f"🔍 Нечеткий поиск «{query}» ({len(ranked)} шт.)", ""]
    for score, icon, text in ranked[:20]:
        bar_len = int(score * 10)
        bar = "█" * bar_len + "░" * (10 - bar_len)
        lines.append(f"{icon} [{bar}] {text}")
    
    text = "\n".join(lines).strip()
    for part in split_message(text):
        await message.answer(part)
