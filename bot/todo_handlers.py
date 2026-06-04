"""
bot/todo_handlers.py — задачи (/todo, /todo_add, /todo_lists, /todo_done, /todo_del).
Данные: /root/telegram_bot/Data/todos.json (общий с TG ботом).

Формат todos.json:
{
  "<user_id>": {
    "<list_name>": [
      {"id": 1, "text": "...", "done": false, "ts": 1234567890}
    ]
  }
}
"""
from __future__ import annotations

import logging
import time as _time

from vkbottle.bot import Message

from .data_files import TODOS_PATH, read_json, write_json, resolve_user_key
from .parsers import parse_natural_when_and_text
from .state import state, bot

log = logging.getLogger(__name__)
_DEFAULT_LIST = "default"


def _load(user_key: str) -> dict[str, list[dict]]:
    data = read_json(TODOS_PATH)
    # Формат: {user_id: {list_name: [items]}}
    # user_key = "507121583" (строка)
    if isinstance(data, dict) and user_key in data:
        user_data = data[user_key]
        if isinstance(user_data, dict):
            return user_data
    # Fallback для старого формата
    if isinstance(data, list):
        return {_DEFAULT_LIST: data}
    if isinstance(data, dict) and all(isinstance(v, list) for v in data.values()):
        return data
    return {_DEFAULT_LIST: []}


def _save(user_key: str, lists: dict[str, list[dict]]) -> None:
    data = read_json(TODOS_PATH)
    if not isinstance(data, dict):
        data = {}
    data[user_key] = lists
    write_json(TODOS_PATH, data)


def _next_id(lists: dict[str, list[dict]]) -> int:
    all_ids = [t.get("id", 0) for items in lists.values() for t in items]
    return max(all_ids, default=0) + 1


# ── /todo [список] ───────────────────────────────────────

@bot.on.message(text=["/todo", "/todo@*"])
async def cmd_todo(message: Message) -> None:
    key = resolve_user_key(message.from_id)
    lists = _load(key)
    if not lists or all(not v for v in lists.values()):
        await message.answer("Задач нет. Добавить: /todo_add Текст задачи")
        return
    lines: list[str] = []
    for list_name, items in lists.items():
        active = [t for t in items if not t.get("done")]
        done = [t for t in items if t.get("done")]
        header = f"📋 {list_name}" if list_name != _DEFAULT_LIST else "📋 Задачи"
        lines.append(f"{header} ({len(active)} активных, {len(done)} выполненных)")
        for t in active:
            lines.append(f"  ☐ #{t['id']} {t['text'][:60]}")
        for t in done[-3:]:
            lines.append(f"  ☑ #{t['id']} {t['text'][:60]}")
        lines.append("")
    await message.answer("\n".join(lines).strip())


# ── /todo_add [список:] <текст> ──────────────────────────

@bot.on.message(text=["/todo_add <args>", "/todo_add@* <args>"])
async def cmd_todo_add(message: Message, args: str = "") -> None:
    text = args.strip()
    if not text:
        await message.answer("Формат: /todo_add Текст задачи\nИли: /todo_add работа: Текст")
        return
    list_name = _DEFAULT_LIST
    if ":" in text:
        prefix, rest = text.split(":", 1)
        if len(prefix) <= 20 and rest.strip():
            list_name = prefix.strip().lower()
            text = rest.strip()
    key = resolve_user_key(message.from_id)
    lists = _load(key)
    if list_name not in lists:
        lists[list_name] = []
    tid = _next_id(lists)
    lists[list_name].append({
        "id": tid, "text": text, "done": False, "ts": int(_time.time()),
    })
    _save(key, lists)
    label = "" if list_name == _DEFAULT_LIST else f" [{list_name}]"
    await message.answer(f"✅ Задача #{tid}{label} добавлена.")


# ── /todo_done <id> ───────────────────────────────────────

@bot.on.message(text=["/todo_done <args>", "/todo_done@* <args>"])
async def cmd_todo_done(message: Message, args: str = "") -> None:
    if not args.strip().isdigit():
        await message.answer("Формат: /todo_done 42")
        return
    tid = int(args.strip())
    key = resolve_user_key(message.from_id)
    lists = _load(key)
    for items in lists.values():
        for t in items:
            if t.get("id") == tid:
                t["done"] = not t.get("done", False)
                _save(key, lists)
                icon = "☑" if t["done"] else "☐"
                await message.answer(f"{icon} Задача #{tid} {'выполнена' if t['done'] else 'снова активна'}.")
                return
    await message.answer(f"Задача #{tid} не найдена.")


# ── /todo_del <id> ────────────────────────────────────────

@bot.on.message(text=["/todo_del <args>", "/todo_del@* <args>"])
async def cmd_todo_del(message: Message, args: str = "") -> None:
    if not args.strip().isdigit():
        await message.answer("Формат: /todo_del 42")
        return
    tid = int(args.strip())
    key = resolve_user_key(message.from_id)
    lists = _load(key)
    for lname, items in lists.items():
        before = len(items)
        lists[lname] = [t for t in items if t.get("id") != tid]
        if len(lists[lname]) < before:
            _save(key, lists)
            await message.answer(f"🗑 Задача #{tid} удалена.")
            return
    await message.answer(f"Задача #{tid} не найдена.")


# ── /todo_lists ───────────────────────────────────────────

@bot.on.message(text=["/todo_lists", "/todo_lists@*"])
async def cmd_todo_lists(message: Message) -> None:
    key = resolve_user_key(message.from_id)
    lists = _load(key)
    if not lists:
        await message.answer("Списков нет.")
        return
    lines = ["📋 Списки задач:", ""]
    for lname, items in lists.items():
        active = sum(1 for t in items if not t.get("done"))
        done = sum(1 for t in items if t.get("done"))
        name = lname if lname != _DEFAULT_LIST else "(основной)"
        lines.append(f"  {name}: {active} активных, {done} выполненных")
    await message.answer("\n".join(lines))


# ── /todo_deadline <id> [время] ──────────────────────────
@bot.on.message(text=["/todo_deadline <args>", "/todo_deadline@* <args>"])
async def cmd_todo_deadline(message: Message, args: str = "") -> None:
    """Установить или показать дедлайн задачи."""
    parts = args.strip().split(None, 1)
    if not parts or not parts[0].isdigit():
        await message.answer("Формат: /todo_deadline 42 [время]\nПримеры: завтра 18:00, в пятницу, через 3 дня")
        return
    
    tid = int(parts[0])
    key = resolve_user_key(message.from_id)
    lists = _load(key)
    
    # Ищем задачу
    task = None
    for items in lists.values():
        task = next((t for t in items if t.get("id") == tid), None)
        if task:
            break
    
    if not task:
        await message.answer(f"Задача #{tid} не найдена.")
        return
    
    # Если время не указано - показываем текущий дедлайн
    if not parts or len(parts) < 2:
        deadline = task.get("deadline_at")
        if deadline:
            await message.answer(f"📅 Задача #{tid}: дедлайн {deadline}")
        else:
            await message.answer(f"📅 Задача #{tid}: дедлайн не установлен")
        return
    
    # Парсим время
    time_str = parts[1].strip()
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Europe/Moscow")
        parsed = parse_natural_when_and_text(time_str, tz)
        if not parsed or not parsed[0]:
            await message.answer(f"❌ Не смог распарсить время: {time_str}")
            return
        dt = parsed[0]
        deadline_str = dt.strftime("%Y-%m-%d %H:%M")
        task["deadline_at"] = deadline_str
        _save(key, lists)
        await message.answer(f"✅ Дедлайн задачи #{tid}: {deadline_str}")
    except Exception as e:
        log.error("deadline parsing error: %r", e)
        await message.answer(f"❌ Ошибка парсинга: {e}")


# ── /todos_renumber (сквозная нумерация по всем спискам) ──
@bot.on.message(text=["/todos_renumber", "/todos_renumber@*"])
async def cmd_todos_renumber(message: Message) -> None:
    key = resolve_user_key(message.from_id)
    lists = _load(key)
    total = sum(len(v) for v in lists.values())
    if total == 0:
        await message.answer("Задач нет.")
        return
    counter = 1
    for lname, items in lists.items():
        items.sort(key=lambda x: x.get("id", 0))
        for x in items:
            x["id"] = counter
            counter += 1
    _save(key, lists)
    await message.answer(f"♻️ Перенумеровано: {total} задач (1..{total}) по всем спискам.")
