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
import datetime as _dt
import time as _time
from typing import Optional

from vkbottle.bot import Message

from .data_files import NOTES_PATH, read_json, write_json, resolve_user_key
from .format_adapter import split_message
from zoneinfo import ZoneInfo
from .state import state, bot

log = logging.getLogger(__name__)


_OWNER_TG_ID = 507121583


def _load(user_key: str) -> list[dict]:
    """notes.json — ПЛОСКИЙ СПИСОК (так его читают TG-бот и дашборд).
    Словарь {user_key: [...]} поддерживаем только на чтение, на случай
    если файл когда-то остался в старом виде."""
    data = read_json(NOTES_PATH)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        out = []
        for v in data.values():
            if isinstance(v, list):
                out.extend(v)
        return out
    return []


def _save(user_key: str, notes: list[dict]) -> None:
    """Пишем СПИСКОМ. Раньше писали {user_key: [...]} — после одной
    команды /note из VK файл становился dict и TG-бот переставал
    видеть заметки вообще."""
    write_json(NOTES_PATH, notes)


def _next_id(notes: list[dict]) -> int:
    return max((n.get("id", 0) for n in notes), default=0) + 1


def _find_note(notes: list[dict], nid: int) -> Optional[dict]:
    return next((n for n in notes if n.get("id") == nid), None)


_TAG_ABBR_PATH = "/root/telegram_bot/Data/tag_abbreviations.json"
_TAG_ABBR_FALLBACK = {"тмс": "ТМС", "1с": "1С", "скд": "СКД", "tid": "TID",
                      "rrn": "RRN", "mid": "MID", "pos": "POS", "api": "API",
                      "url": "URL", "sql": "SQL", "qa": "QA"}
_tag_abbr_cache = None


def _load_tag_abbr() -> dict:
    """Тот же словарь, что у TG-бота (notes_storage._load_tag_abbr).
    Файл общий, поэтому канон совпадает и DOCTOR не ругается."""
    global _tag_abbr_cache
    if _tag_abbr_cache is not None:
        return _tag_abbr_cache
    try:
        import json as _j
        with open(_TAG_ABBR_PATH, encoding="utf-8") as f:
            raw = _j.load(f)
        _tag_abbr_cache = {k.casefold(): v for k, v in raw.items()}
    except Exception:
        _tag_abbr_cache = dict(_TAG_ABBR_FALLBACK)
    return _tag_abbr_cache


def _normalize_tag(tag: str) -> str:
    """Копия notes_storage.normalize_tag: аббревиатуры по словарю,
    иначе первая буква заглавная, хвост как есть."""
    t = (tag or "").lstrip("#").strip()
    if not t:
        return t
    abbr = _load_tag_abbr()
    if t.casefold() in abbr:
        return abbr[t.casefold()]
    return t[:1].upper() + t[1:]


def _canon_tags(tags) -> list[str]:
    """Копия notes_storage.dedupe_note_tags: канон + дедуп по casefold."""
    seen, out = set(), []
    for t in tags or []:
        n = _normalize_tag(t)
        key = n.casefold()
        if key and key not in seen:
            seen.add(key)
            out.append(n)
    return out


def _extract_tags(text: str) -> list[str]:
    return _canon_tags(re.findall(r"#(\w+)", text))



async def _ai_suggest_tags(text: str) -> list[str]:
    """Предлагает теги через Groq (proxychains) если пользователь не указал их сам."""
    try:
        from .ai_client import groq_complete
        system = (
            "Придумай 1-3 коротких тега на русском языке для заметки. "
            "Теги — одно слово, строчными буквами, без #. "
            "Верни ТОЛЬКО теги через запятую, без пояснений. "
            "Пример: работа, задача, срочно"
        )
        raw = await groq_complete(text[:500], system=system, max_tokens=30, temperature=0.3)
        tags = [t.strip().lower().replace("#", "").replace(" ", "_")
                for t in raw.split(",") if t.strip()]
        return _canon_tags([t for t in tags if t and len(t) <= 30][:3])
    except Exception as _e:
        log.warning("_ai_suggest_tags error: %r", _e)
        return []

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
    tags = _extract_tags(text)
    notes.append({
        "id": nid,
        "text": text,
        "tags": tags,
        "pinned": False,
        "ts": int(_time.time()),
        # created_at в формате TG-бота: по нему сортирует Mini App.
        "created_at": _dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "user_id": _OWNER_TG_ID,
    })
    _save(key, notes)
    if tags:
        tags_str = " ".join(f"#{t}" for t in tags)
        await message.answer(f"📝 Заметка #{nid} сохранена.\nТеги: {tags_str}")
    else:
        sent_text = f"📝 Заметка #{nid} сохранена.\nТеги: определяю..."
        await message.answer(sent_text)
        ai_tags = await _ai_suggest_tags(text)
        if ai_tags:
            notes2 = _load(key)
            for n in notes2:
                if n["id"] == nid:
                    n["tags"] = ai_tags
                    break
            _save(key, notes2)
            tags_str = " ".join(f"#{t}" for t in ai_tags)
            import random
            try:
                await bot.api.messages.send(
                    peer_id=message.peer_id,
                    message=f"📝 Заметка #{nid}: теги — {tags_str} ✨",
                    random_id=random.randint(0, 2**31),
                )
            except Exception as _e:
                log.exception("autotag send error: %r", _e)
                await message.answer(f"📝 Заметка #{nid}: теги — {tags_str} ✨")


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


# ── /note_upgrade <id> <текст> ────────────────────────────

@bot.on.message(text=["/note_upgrade <args>", "/note_upgrade@* <args>"])
async def cmd_note_upgrade(message: Message, args: str = "") -> None:
    parts = args.strip().split(None, 1)
    if len(parts) < 2 or not parts[0].isdigit():
        await message.answer("Формат: /note_upgrade 42 текст для добавления")
        return
    nid, extra = int(parts[0]), parts[1]
    key = resolve_user_key(message.from_id)
    notes = _load(key)
    note = _find_note(notes, nid)
    if not note:
        await message.answer(f"Заметка #{nid} не найдена.")
        return
    note["text"] = (note.get("text", "") + "\n" + extra).strip()
    note["tags"] = _extract_tags(note["text"])
    _save(key, notes)
    await message.answer(f"✅ Заметка #{nid} дополнена.")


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


# ── /note_archive <id> ──────────────────────────────────
@bot.on.message(text=["/note_archive <args>", "/note_archive@* <args>"])
async def cmd_note_archive(message: Message, args: str = "") -> None:
    """Архивировать заметку (мягкое удаление)."""
    if not args.strip().isdigit():
        await message.answer("Формат: /note_archive 42")
        return
    nid = int(args.strip())
    key = resolve_user_key(message.from_id)
    notes = _load(key)
    note = _find_note(notes, nid)
    if not note:
        await message.answer(f"Заметка #{nid} не найдена.")
        return
    tz = ZoneInfo("Europe/Moscow")
    note["archived_at"] = datetime.now(tz=tz).strftime("%Y-%m-%d %H:%M")
    _save(key, notes)
    await message.answer(f"📦 Заметка #{nid} архивирована (без потери данных).")


# ── /note_restore <id> ───────────────────────────────────
@bot.on.message(text=["/note_restore <args>", "/note_restore@* <args>"])
async def cmd_note_restore(message: Message, args: str = "") -> None:
    """Восстановить архивированную заметку."""
    if not args.strip().isdigit():
        await message.answer("Формат: /note_restore 42")
        return
    nid = int(args.strip())
    key = resolve_user_key(message.from_id)
    notes = _load(key)
    note = _find_note(notes, nid)
    if not note:
        await message.answer(f"Заметка #{nid} не найдена.")
        return
    if "archived_at" not in note:
        await message.answer(f"Заметка #{nid} не архивирована.")
        return
    del note["archived_at"]
    _save(key, notes)
    await message.answer(f"✅ Заметка #{nid} восстановлена.")


# ── /notes_renumber ───────────────────────────────────────
@bot.on.message(text=["/notes_renumber", "/notes_renumber@*"])
async def cmd_notes_renumber(message: Message) -> None:
    key = resolve_user_key(message.from_id)
    notes = _load(key)
    if not notes:
        await message.answer("Заметок нет.")
        return
    notes.sort(key=lambda x: x.get("id", 0))
    for i, x in enumerate(notes, start=1):
        x["id"] = i
    _save(key, notes)
    await message.answer(f"♻️ Перенумеровано: {len(notes)} заметок (1..{len(notes)}).")
