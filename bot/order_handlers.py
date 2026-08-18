"""order_handlers.py — VK: заказы по людям (порт /order /orders из TG order_addon).
Хранилище общее с TG: Data/orders.json. Только владелец (_OWNER) — фильтр
по user_id встроен в структуру, cross-leak невозможен.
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
_PATH = Path("/root/telegram_bot/Data/orders.json")
_DEFAULT = "Заказ"


def _load() -> dict:
    try:
        return json.loads(_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(data: dict) -> None:
    tmp = _PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(_PATH)


def _fmt(person: str, items: list) -> str:
    if not items:
        return f"🍽 Заказ — {person}\n\n/order {person} | позиция — добавить."
    lines = [f"🍽 Заказ — {person}:", ""]
    for i, it in enumerate(items, 1):
        mark = "✅" if it.get("d") else "▫️"
        lines.append(f"{mark} {i}. {it.get('t', '')}")
    done = sum(1 for it in items if it.get("d"))
    lines += ["", f"Отмечено: {done}/{len(items)}"]
    return "\n".join(lines)


@bot.on.message(text=["/orders", "/orders@*"])
async def cmd_orders(message: Message) -> None:
    u = _load().get(str(_OWNER), {})
    if not isinstance(u, dict) or not u:
        await message.answer("🍽 Нет заказов. /order <кто> | <позиция> — создать.")
        return
    parts = []
    for person, items in u.items():
        if not isinstance(items, list):
            continue
        done = sum(1 for it in items if it.get("d"))
        parts.append(f"🍽 {person} — {done}/{len(items)}")
    for chunk in split_message("\n".join(parts) or "Пусто"):
        await message.answer(chunk)


@bot.on.message(text=["/order <args>", "/order@* <args>", "/order", "/order@*"])
async def cmd_order(message: Message, args: str = "") -> None:
    args = (args or "").strip()
    if "|" in args:
        person, _, item = args.partition("|")
        person, item = person.strip() or _DEFAULT, item.strip()
    else:
        person, item = (args or _DEFAULT), ""
    data = _load()
    u = data.get(str(_OWNER))
    if not isinstance(u, dict):
        u = {}
    items = u.get(person, [])
    if not isinstance(items, list):
        items = []
    if item:
        items.append({"t": item, "d": False})
        u[person] = items
        data[str(_OWNER)] = u
        _save(data)
    for chunk in split_message(_fmt(person, items)):
        await message.answer(chunk)


@bot.on.message(text=["/order_done <args>", "/order_done@* <args>"])
async def cmd_order_done(message: Message, args: str = "") -> None:
    parts = (args or "").rsplit(" ", 1)
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Формат: /order_done <кто> <номер>")
        return
    person, n = parts[0].strip(), int(parts[1])
    data = _load()
    u = data.get(str(_OWNER), {})
    items = u.get(person, []) if isinstance(u, dict) else []
    if not isinstance(items, list) or not (1 <= n <= len(items)):
        await message.answer(f"Нет позиции {n} в «{person}».")
        return
    items[n - 1]["d"] = not items[n - 1].get("d")
    u[person] = items
    data[str(_OWNER)] = u
    _save(data)
    for chunk in split_message(_fmt(person, items)):
        await message.answer(chunk)
