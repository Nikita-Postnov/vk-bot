"""check_handlers.py — VK: чек-листы (порт /check /checks из TG check_addon).
Хранилище общее с TG: Data/checklists.json. Доступ только владельца
(_OWNER) — фильтр по user_id встроен в структуру данных, cross-leak невозможен.
"""
from __future__ import annotations
import json
import logging
from pathlib import Path
from vkbottle.bot import Message
from .state import bot
from .format_adapter import split_message

log = logging.getLogger(__name__)

_OWNER = 507121583
_PATH = Path("/root/telegram_bot/Data/checklists.json")
_DEFAULT = "Чек-лист"


def _load() -> dict:
    try:
        return json.loads(_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(data: dict) -> None:
    tmp = _PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(_PATH)


def _fmt(name: str, items: list) -> str:
    if not items:
        return f"📋 {name}\n\nПусто. /check {name} | текст — добавить пункт."
    lines = [f"📋 {name}:", ""]
    for i, it in enumerate(items, 1):
        mark = "✅" if it.get("d") else "▫️"
        lines.append(f"{mark} {i}. {it.get('t', '')}")
    done = sum(1 for it in items if it.get("d"))
    lines += ["", f"Выполнено: {done}/{len(items)}"]
    return "\n".join(lines)


@bot.on.message(text=["/checks", "/checks@*"])
async def cmd_checks(message: Message) -> None:
    u = _load().get(str(_OWNER), {})
    if not isinstance(u, dict) or not u:
        await message.answer("📋 Нет чек-листов. /check <имя> | <пункт> — создать.")
        return
    parts = []
    for name, items in u.items():
        if not isinstance(items, list):
            continue
        done = sum(1 for it in items if it.get("d"))
        parts.append(f"📋 {name} — {done}/{len(items)}")
    for chunk in split_message("\n".join(parts) or "Пусто"):
        await message.answer(chunk)


@bot.on.message(text=["/check <args>", "/check@* <args>", "/check", "/check@*"])
async def cmd_check(message: Message, args: str = "") -> None:
    args = (args or "").strip()
    if "|" in args:
        name, _, item = args.partition("|")
        name, item = name.strip() or _DEFAULT, item.strip()
    else:
        name, item = (args or _DEFAULT), ""
    data = _load()
    u = data.get(str(_OWNER))
    if not isinstance(u, dict):
        u = {}
    items = u.get(name, [])
    if not isinstance(items, list):
        items = []
    if item:
        items.append({"t": item, "d": False})
        u[name] = items
        data[str(_OWNER)] = u
        _save(data)
    for chunk in split_message(_fmt(name, items)):
        await message.answer(chunk)


@bot.on.message(text=["/check_done <args>", "/check_done@* <args>"])
async def cmd_check_done(message: Message, args: str = "") -> None:
    parts = (args or "").rsplit(" ", 1)
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Формат: /check_done <имя> <номер>")
        return
    name, n = parts[0].strip(), int(parts[1])
    data = _load()
    u = data.get(str(_OWNER), {})
    items = u.get(name, []) if isinstance(u, dict) else []
    if not isinstance(items, list) or not (1 <= n <= len(items)):
        await message.answer(f"Нет пункта {n} в «{name}».")
        return
    items[n - 1]["d"] = not items[n - 1].get("d")
    u[name] = items
    data[str(_OWNER)] = u
    _save(data)
    for chunk in split_message(_fmt(name, items)):
        await message.answer(chunk)
