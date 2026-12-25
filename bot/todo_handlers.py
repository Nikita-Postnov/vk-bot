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
from datetime import datetime

from vkbottle.bot import Message

from .data_files import TODOS_PATH, shared_user_key
from .flat_records import read_todos, save_todos, next_todo_id
from .models import SHARED_DB_PATH
from .parsers import parse_natural_when_and_text
from .state import state, bot

log = logging.getLogger(__name__)
_DEFAULT_LIST = "default"


def _load(user_key: str) -> dict[str, list[dict]]:
    return read_todos(TODOS_PATH, int(user_key))


def _save(user_key: str, lists: dict[str, list[dict]]) -> None:
    save_todos(TODOS_PATH, int(user_key), lists)


def _next_id(user_key: str, lists: dict[str, list[dict]]) -> int:
    return next_todo_id(SHARED_DB_PATH, int(user_key), lists)


def _matches(lists, tid):
    return [(name, row) for name, rows in lists.items() for row in rows if row.get("id") == tid]


# ── /todo [список] ───────────────────────────────────────

@bot.on.message(text=["/todo", "/todo@*"])
async def cmd_todo(message: Message) -> None:
    key = shared_user_key(message.from_id)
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
    key = shared_user_key(message.from_id)
    lists = _load(key)
    if list_name not in lists:
        lists[list_name] = []
    tid = _next_id(key, lists)
    lists[list_name].append({
        "id": tid, "text": text, "done": False, "ts": int(_time.time()),
        "created_at": datetime.now(tz=state.get_user_tz(message.from_id)).strftime("%Y-%m-%d %H:%M"),
        "deadline_at": None,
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
    key = shared_user_key(message.from_id)
    lists = _load(key)
    matches = _matches(lists, tid)
    if len(matches) != 1:
        await message.answer(f"Задача #{tid} не найдена или номер неоднозначен.")
        return
    _, task = matches[0]
    if task.get("done"):
        await message.answer(f"Задача #{tid} уже выполнена.")
        return
    from datetime import datetime
    from zoneinfo import ZoneInfo
    task["done"] = True
    task["done_at"] = datetime.now(tz=ZoneInfo("Europe/Moscow")).strftime("%Y-%m-%d %H:%M")
    _save(key, lists)
    await message.answer(f"☑ Задача #{tid} выполнена.")


# ── /todo_del <id> ────────────────────────────────────────

@bot.on.message(text=["/todo_del <args>", "/todo_del@* <args>"])
async def cmd_todo_del(message: Message, args: str = "") -> None:
    if not args.strip().isdigit():
        await message.answer("Формат: /todo_del 42")
        return
    tid = int(args.strip())
    key = shared_user_key(message.from_id)
    lists = _load(key)
    matches = _matches(lists, tid)
    if len(matches) != 1:
        await message.answer(f"Задача #{tid} не найдена или номер неоднозначен.")
        return
    name, task = matches[0]
    lists[name].remove(task)
    _save(key, lists)
    await message.answer(f"🗑 Задача #{tid} удалена.")


# ── /todo_lists ───────────────────────────────────────────

@bot.on.message(text=["/todo_lists", "/todo_lists@*"])
async def cmd_todo_lists(message: Message) -> None:
    key = shared_user_key(message.from_id)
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
    key = shared_user_key(message.from_id)
    lists = _load(key)
    
    matches = _matches(lists, tid)
    if len(matches) != 1:
        await message.answer(f"Задача #{tid} не найдена или номер неоднозначен.")
        return
    _, task = matches[0]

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
        tz = state.get_user_tz(message.from_id)
        dt, _ = parse_natural_when_and_text(time_str.split(), default_text="дедлайн",
                                             require_text=False, user_tz=tz)
        if dt <= datetime.now(tz=tz):
            await message.answer("❌ Дедлайн должен быть в будущем.")
            return
        task["deadline_at"] = dt.isoformat()
        _save(key, lists)
        await message.answer(f"✅ Дедлайн задачи #{tid}: {dt.strftime('%Y-%m-%d %H:%M')}")
    except Exception as e:
        log.error("deadline parsing error: %r", e)
        await message.answer(f"❌ Ошибка парсинга: {e}")


# ── /todos_renumber (сквозная нумерация по всем спискам) ──
@bot.on.message(text=["/todos_renumber", "/todos_renumber@*"])
async def cmd_todos_renumber(message: Message) -> None:
    await message.answer("ℹ️ Перенумерация задач отключена: к номерам привязаны вложения и связи. Пропуски в номерах ничему не мешают.")
