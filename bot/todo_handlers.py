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
from .state import state, bot

log = logging.getLogger(__name__)
_DEFAULT_LIST = "default"


def _load(user_key: str) -> dict[str, list[dict]]:
    data = read_json(TODOS_PATH)
    if isinstance(data, list):
        return {_DEFAULT_LIST: data}
    if isinstance(data, dict):
        # Ключи = названия списков ("главный", "работа"), не user_id
        # Проверяем: если значения — списки, это формат {list_name: [items]}
        if data and all(isinstance(v, list) for v in data.values()):
            return data if data else {_DEFAULT_LIST: []}
    return {_DEFAULT_LIST: []}


def _save(user_key: str, lists: dict[str, list[dict]]) -> None:
    write_json(TODOS_PATH, lists)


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
