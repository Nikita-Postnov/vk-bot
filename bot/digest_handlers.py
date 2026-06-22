"""
bot/digest_handlers.py — ежедневный дайджест (/digest, /digest_on, /digest_off, /digest_time, /digest_status).
Конфиг: /root/vk_bot/Data/vk_digest_config.json

Для автоматической отправки: в scheduler.py добавить вызов check_digest() каждую минуту.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from vkbottle.bot import Message

from .data_files import (
    NOTES_PATH, TODOS_PATH, BIRTHDAYS_PATH,
    read_json, write_json, resolve_user_key,
)
from .format_adapter import split_message
from .models import TZ, ENABLED_ACTIVE, ALLOWED_USER_ID, RU_MONTHS_GEN
from .utils import utc_ts_to_local_str
from .state import state, bot

log = logging.getLogger(__name__)

_CONFIG_PATH = Path("/root/vk_bot/Data/vk_digest_config.json")
import aiohttp
_DEFAULT_CONFIG = {"enabled": False, "time": "09:30", "peer_id": None, "last_sent": "", "city": "Москва"}
_WEATHER_TIMEOUT = aiohttp.ClientTimeout(total=8)

async def _digest_weather(city: str) -> str:
    """Компактная погода через wttr.in (как в /weather)."""
    try:
        async with aiohttp.ClientSession(timeout=_WEATHER_TIMEOUT) as _s:
            async with _s.get(f"https://wttr.in/{city}?format=4&lang=ru") as resp:
                if resp.status != 200:
                    return ""
                return (await resp.text()).strip()
    except Exception:
        return ""


def _load_config() -> dict:
    if _CONFIG_PATH.exists():
        try:
            return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return dict(_DEFAULT_CONFIG)


def _save_config(cfg: dict) -> None:
    _CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    _CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


async def _build_digest(user_id: int) -> str:
    """Собрать текст дайджеста."""
    user_key = resolve_user_key(user_id)
    user_tz = state.get_user_tz(user_id)
    now = datetime.now(tz=user_tz)
    today_str = f"{now.day} {RU_MONTHS_GEN.get(now.month, '')} {now.year}"

    lines = [f"📋 Дайджест на {today_str}", "═══════════════════════", ""]
    # Погода
    try:
        _cfg = _load_config()
        _w = await _digest_weather(_cfg.get("city", "Москва"))
        if _w:
            lines.append(f"🌤 {_w}")
            lines.append("")
    except Exception:
        pass

    # Напоминания на сегодня
    try:
        rows = await state.db.list_all_global(user_id)
        today_rows = []
        for r in rows:
            if r.enabled == ENABLED_ACTIVE:
                r_dt = datetime.fromtimestamp(r.next_run_utc_ts, tz=user_tz)
                if r_dt.date() == now.date():
                    today_rows.append(r)
        if today_rows:
            lines.append(f"🔔 Напоминания сегодня ({len(today_rows)}):")
            for r in today_rows[:10]:
                t = datetime.fromtimestamp(r.next_run_utc_ts, tz=user_tz).strftime("%H:%M")
                src = "[VK]" if getattr(r, "source", "") == "vk" else "[TG]"
                lines.append(f"  {t} {src} {r.text[:50]}")
            lines.append("")
    except Exception:
        pass

    # Активные задачи
    todos_data = read_json(TODOS_PATH).get(user_key, {})
    if isinstance(todos_data, list):
        todos_data = {"default": todos_data}
    active_todos = []
    for items in todos_data.values():
        active_todos.extend(t for t in items if not t.get("done"))
    if active_todos:
        lines.append(f"📋 Задачи ({len(active_todos)}):")
        for t in active_todos[:10]:
            lines.append(f"  ☐ {t['text'][:60]}")
        lines.append("")

    # Ближайшие дни рождения
    _bdata = read_json(BIRTHDAYS_PATH)
    bdays = _bdata if isinstance(_bdata, list) else _bdata.get(user_key, [])
    # birthdays.json — плоский список с TG user_id в каждой записи. В дайджест
    # владельцу включаем ТОЛЬКО его ДР, гостевые (другой user_id) отсекаем,
    # иначе гостевые дни рождения утекают владельцу в VK-дайджест.
    _OWNER_TG_ID = 507121583
    bdays = [b for b in bdays if b.get("user_id") == _OWNER_TG_ID]
    import re
    upcoming = []
    for b in bdays:
        m = re.match(r"(\d{1,2})\.(\d{1,2})", b.get("date", ""))
        if m:
            d, mo = int(m.group(1)), int(m.group(2))
            from datetime import date
            this_year = date(now.year, mo, d)
            if this_year < now.date():
                this_year = date(now.year + 1, mo, d)
            days = (this_year - now.date()).days
            if days <= 14:
                upcoming.append((days, b))
    if upcoming:
        upcoming.sort()
        lines.append("🎂 Ближайшие дни рождения:")
        for days, b in upcoming[:5]:
            when = "сегодня!" if days == 0 else f"через {days} дн."
            lines.append(f"  {b['name']} — {b.get('date', '?')} [{when}]")
        lines.append("")

    if len(lines) <= 3:
        lines.append("Всё чисто — ничего запланированного.")

    return "\n".join(lines)


# ── /digest ───────────────────────────────────────────────

@bot.on.message(text=["/digest", "/digest@*"])
async def cmd_digest(message: Message) -> None:
    text = await _build_digest(message.from_id)
    for part in split_message(text):
        await message.answer(part)


# ── /digest_on ────────────────────────────────────────────

@bot.on.message(text=["/digest_on", "/digest_on@*"])
async def cmd_digest_on(message: Message) -> None:
    cfg = _load_config()
    cfg["enabled"] = True
    cfg["peer_id"] = message.peer_id
    _save_config(cfg)
    await message.answer(f"✅ Дайджест включён. Время: {cfg['time']}")


# ── /digest_off ───────────────────────────────────────────

@bot.on.message(text=["/digest_off", "/digest_off@*"])
async def cmd_digest_off(message: Message) -> None:
    cfg = _load_config()
    cfg["enabled"] = False
    _save_config(cfg)
    await message.answer("⏸ Дайджест выключен.")


# ── /digest_time <HH:MM> ─────────────────────────────────

@bot.on.message(text=["/digest_time <args>", "/digest_time@* <args>"])
async def cmd_digest_time(message: Message, args: str = "") -> None:
    t = args.strip()
    if not t or len(t) != 5 or t[2] != ":":
        await message.answer("Формат: /digest_time 09:30")
        return
    cfg = _load_config()
    cfg["time"] = t
    _save_config(cfg)
    await message.answer(f"✅ Время дайджеста: {t}")


# ── /digest_status ────────────────────────────────────────

@bot.on.message(text=["/digest_status", "/digest_status@*"])
async def cmd_digest_status(message: Message) -> None:
    cfg = _load_config()
    status = "✅ Включён" if cfg.get("enabled") else "⏸ Выключен"
    await message.answer(
        f"📋 Дайджест: {status}\n"
        f"Время: {cfg.get('time', '09:30')}\n"
        f"Город: {cfg.get('city', 'Москва')}\n"
        f"Последняя отправка: {cfg.get('last_sent', 'никогда')}"
    )


@bot.on.message(text=["/digest_city", "/digest_city@*", "/digest_city <args>", "/digest_city@* <args>"])
async def cmd_digest_city(message: Message, args: str = "") -> None:
    city = args.strip()
    cfg = _load_config()
    if not city:
        cur = cfg.get("city", "Москва")
        await message.answer(f"🏙 Город прогноза: {cur}\nЧтобы изменить: /digest_city Город")
        return
    cfg["city"] = city
    _save_config(cfg)
    await message.answer(f"✅ Город прогноза: {city}")


# ── Функция для вызова из scheduler.py ────────────────────

async def check_and_send_digest() -> None:
    """Вызывать из poller_loop каждую минуту."""
    cfg = _load_config()
    if not cfg.get("enabled") or not cfg.get("peer_id"):
        return
    now = datetime.now(tz=TZ)
    current_time = now.strftime("%H:%M")
    today_str = now.strftime("%Y-%m-%d")
    if current_time != cfg.get("time"):
        return
    if cfg.get("last_sent", "").startswith(today_str):
        return
    try:
        text = await _build_digest(ALLOWED_USER_ID)
        await bot.api.messages.send(
            peer_id=cfg["peer_id"],
            message=text,
            random_id=0,
        )
        cfg["last_sent"] = f"{today_str} {current_time}"
        _save_config(cfg)
        log.info("digest sent | peer_id=%s", cfg["peer_id"])
    except Exception as e:
        log.error("digest send error: %r", e)
