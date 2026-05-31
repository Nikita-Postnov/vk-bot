"""meet_handlers.py — VK: именованные ссылки на встречи (/meet, /meet_set, /meet_del, /meet_list)."""
from __future__ import annotations
import json
import re
import logging
from pathlib import Path
from vkbottle.bot import Message
from .state import bot

log = logging.getLogger(__name__)
_MEET_JSON = Path("/root/vk_bot/Data/meet_urls.json")


def _load() -> dict:
    try:
        d = json.loads(_MEET_JSON.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            return {str(k): str(v) for k, v in d.items() if v}
    except Exception:
        pass
    return {}


def _save(d: dict) -> None:
    _MEET_JSON.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


@bot.on.message(text=["/meet_list", "/meet_list@*"])
async def cmd_meet_list(message: Message) -> None:
    m = _load()
    if not m:
        await message.answer("Встреч не задано.\nЗадать: /meet_set <url>")
        return
    lines = ["🔗 Сохранённые встречи:", ""]
    for nm, url in m.items():
        lines.append(f"• {nm}: {url}")
    lines.append("")
    lines.append("Открыть: /meet [имя]")
    await message.answer("\n".join(lines))


@bot.on.message(text=["/meet_set <args>", "/meet_set@* <args>"])
async def cmd_meet_set(message: Message, args: str = "") -> None:
    parts = args.strip().split()
    if not parts:
        await message.answer("Использование:\n/meet_set <url> — default\n/meet_set work <url> — именованная")
        return
    if parts[0].lower().startswith("http"):
        name, url = "default", parts[0]
    elif len(parts) >= 2:
        name, url = parts[0].lower(), parts[1]
    else:
        await message.answer(f"Укажи ссылку: /meet_set {parts[0]} <url>")
        return
    if not re.match(r"^https?://", url, re.IGNORECASE):
        await message.answer("Ссылка должна начинаться с http:// или https://")
        return
    m = _load()
    m[name] = url
    _save(m)
    label = "" if name == "default" else f" «{name}»"
    await message.answer(f"✅ Встреча{label} сохранена:\n{url}")


@bot.on.message(text=["/meet_del <args>", "/meet_del@* <args>", "/meet_del", "/meet_del@*"])
async def cmd_meet_del(message: Message, args: str = "") -> None:
    name = args.strip().lower() or "default"
    m = _load()
    if name not in m:
        await message.answer(f"Встреча «{name}» не найдена.")
        return
    m.pop(name, None)
    _save(m)
    await message.answer(f"🗑 Встреча «{name}» удалена.")


@bot.on.message(text=["/meet <args>", "/meet@* <args>", "/meet", "/meet@*"])
async def cmd_meet(message: Message, args: str = "") -> None:
    name = args.strip().lower() or "default"
    m = _load()
    url = m.get(name)
    if not url:
        if name == "default" and m:
            await cmd_meet_list(message)
            return
        hint = "/meet_set <url>" if name == "default" else f"/meet_set {name} <url>"
        await message.answer(f"Встреча «{name}» не задана.\nЗадать: {hint}")
        return
    label = "" if name == "default" else f" «{name}»"
    await message.answer(f"🔗 Встреча{label}:\n{url}")
