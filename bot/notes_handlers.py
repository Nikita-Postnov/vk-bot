"""
bot/notes_handlers.py — заметки (/note, /notes, /note_find, /note_edit, /note_del, /note_pin, /note_tags).
Данные: /root/telegram_bot/Data/notes.json (общий с TG ботом).

Формат notes.json:
{
  "<user_id>": [
    {"id": 1, "text": "...", "tags": ["tag"], "pinned": false, "ts": 1234567890}
  ]
}
Если формат в TG отличается — скорректировать _load/_save.
"""
from __future__ import annotations

import logging
import re
import time as _time
from typing import Optional

from vkbottle.bot import Message

from .data_files import NOTES_PATH, read_json, write_json, resolve_user_key
from .format_adapter import split_message
from .state import state, bot

log = logging.getLogger(__name__)


def _load(user_key: str) -> list[dict]:
    data = read_json(NOTES_PATH)
    if isinstance(data, list):
        return data
    return data.get(user_key, [])


def _save(user_key: str, notes: list[dict]) -> None:
    data = read_json(NOTES_PATH)
    if isinstance(data, list):
        write_json(NOTES_PATH, notes)
    else:
        data[user_key] = notes
        write_json(NOTES_PATH, data)


def _next_id(notes: list[dict]) -> int:
    return max((n.get("id", 0) for n in notes), default=0) + 1


def _find_note(notes: list[dict], nid: int) -> Optional[dict]:
    return next((n for n in notes if n.get("id") == nid), None)


def _extract_tags(text: str) -> list[str]:
    return re.findall(r"#(\w+)", text)


# ── /note <текст> ────────────────────────────────────────

@bot.on.message(text=["/note <args>", "/note@* <args>"])
async def cmd_note(message: Message, args: str = "") -> None:
    text = args.strip()
    if not text:
        await message.answer("Формат: /note Текст заметки #тег")
        return
    key = resolve_user_key(message.from_id)
    notes = _load(key)
    nid = _next_id(notes)
    notes.append({
        "id": nid,
        "text": text,
        "tags": _extract_tags(text),
        "pinned": False,
        "ts": int(_time.time()),
    })
    _save(key, notes)
    await message.answer(f"📝 Заметка #{nid} сохранена.")


# ── /notes ────────────────────────────────────────────────

@bot.on.message(text=["/notes", "/notes@*"])
async def cmd_notes(message: Message) -> None:
    key = resolve_user_key(message.from_id)
    notes = _load(key)
    if not notes:
        await message.answer("Заметок нет. Создать: /note Текст")
        return
    pinned = [n for n in notes if n.get("pinned")]
    other = [n for n in notes if not n.get("pinned")]
    lines: list[str] = [f"📝 Заметки ({len(notes)} шт.)", ""]
    for n in pinned:
        lines.append(f"📌 #{n['id']} {n['text'][:80]}")
    for n in other[-20:]:
        lines.append(f"#{n['id']} {n['text'][:80]}")
    text = "\n".join(lines)
    for part in split_message(text):
        await message.answer(part)


# ── /note_find <запрос> ───────────────────────────────────

@bot.on.message(text=["/note_find <args>", "/note_find@* <args>"])
async def cmd_note_find(message: Message, args: str = "") -> None:
    q = args.strip().lower()
    if not q:
        await message.answer("Формат: /note_find слово")
        return
    key = resolve_user_key(message.from_id)
    notes = _load(key)
    found = [n for n in notes if q in n.get("text", "").lower()]
    if not found:
        await message.answer(f"Ничего не найдено по «{q}».")
        return
    lines = [f"🔍 Найдено: {len(found)}", ""]
    for n in found[:20]:
        lines.append(f"#{n['id']} {n['text'][:80]}")
    await message.answer("\n".join(lines))


# ── /note_edit <id> <текст> ───────────────────────────────

@bot.on.message(text=["/note_edit <args>", "/note_edit@* <args>"])
async def cmd_note_edit(message: Message, args: str = "") -> None:
    parts = args.strip().split(None, 1)
    if len(parts) < 2 or not parts[0].isdigit():
        await message.answer("Формат: /note_edit 42 Новый текст")
        return
    nid, new_text = int(parts[0]), parts[1]
    key = resolve_user_key(message.from_id)
    notes = _load(key)
    note = _find_note(notes, nid)
    if not note:
        await message.answer(f"Заметка #{nid} не найдена.")
        return
    note["text"] = new_text
    note["tags"] = _extract_tags(new_text)
    _save(key, notes)
    await message.answer(f"✅ Заметка #{nid} обновлена.")


# ── /note_del <id> ────────────────────────────────────────

@bot.on.message(text=["/note_del <args>", "/note_del@* <args>"])
async def cmd_note_del(message: Message, args: str = "") -> None:
    if not args.strip().isdigit():
        await message.answer("Формат: /note_del 42")
        return
    nid = int(args.strip())
    key = resolve_user_key(message.from_id)
    notes = _load(key)
    before = len(notes)
    notes = [n for n in notes if n.get("id") != nid]
    if len(notes) == before:
        await message.answer(f"Заметка #{nid} не найдена.")
        return
    _save(key, notes)
    await message.answer(f"🗑 Заметка #{nid} удалена.")


# ── /note_pin <id> ────────────────────────────────────────

@bot.on.message(text=["/note_pin <args>", "/note_pin@* <args>"])
async def cmd_note_pin(message: Message, args: str = "") -> None:
    if not args.strip().isdigit():
        await message.answer("Формат: /note_pin 42")
        return
    nid = int(args.strip())
    key = resolve_user_key(message.from_id)
    notes = _load(key)
    note = _find_note(notes, nid)
    if not note:
        await message.answer(f"Заметка #{nid} не найдена.")
        return
    note["pinned"] = not note.get("pinned", False)
    _save(key, notes)
    icon = "📌" if note["pinned"] else "📝"
    action = "закреплена" if note["pinned"] else "откреплена"
    await message.answer(f"{icon} Заметка #{nid} {action}.")


# ── /note_tags ────────────────────────────────────────────

@bot.on.message(text=["/note_tags", "/note_tags@*"])
async def cmd_note_tags(message: Message) -> None:
    key = resolve_user_key(message.from_id)
    notes = _load(key)
    tags: dict[str, int] = {}
    for n in notes:
        for t in n.get("tags", []):
            tags[t] = tags.get(t, 0) + 1
    if not tags:
        await message.answer("Тегов нет.")
        return
    lines = ["🏷 Теги:", ""]
    for tag, cnt in sorted(tags.items(), key=lambda x: -x[1]):
        lines.append(f"#{tag} ({cnt})")
    await message.answer("\n".join(lines))
