"""
bot/birthday_auto.py — ежедневная проверка дней рождения в 09:00.
Отправляет поздравление если сегодня у кого-то ДР.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from .data_files import BIRTHDAYS_PATH, read_json
from .models import TZ, ALLOWED_USER_ID
from .state import bot

log = logging.getLogger(__name__)

_CONFIG_PATH = Path("/root/vk_bot/Data/birthday_auto.json")
_DEFAULT = {"last_checked": ""}


def _load_state() -> dict:
    if _CONFIG_PATH.exists():
        try:
            return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return dict(_DEFAULT)


def _save_state(st: dict) -> None:
    _CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    _CONFIG_PATH.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")


RU_MONTHS = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля",
    5: "мая", 6: "июня", 7: "июля", 8: "августа",
    9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
}


async def check_birthdays() -> None:
    now = datetime.now(tz=TZ)
    current_time = now.strftime("%H:%M")
    today_str = now.strftime("%Y-%m-%d")

    # Проверяем только в 09:00
    if current_time != "09:00":
        return

    st = _load_state()
    if st.get("last_checked", "").startswith(today_str):
        return

    bdays = read_json(BIRTHDAYS_PATH)
    if not isinstance(bdays, list):
        return

    # ДР хранятся в общем birthdays.json (с TG-ботом). Поле user_id — TG-айди.
    # Шлём в VK владельцу ТОЛЬКО его дни рождения, гостевые (другой user_id) — нет,
    # иначе гостевые ДР утекают владельцу в VK.
    _OWNER_TG_ID = 507121583
    today_bdays = []
    for b in bdays:
        if b.get("user_id") != _OWNER_TG_ID:
            continue
        d = b.get("day", 0)
        m = b.get("month", 0)
        if d == now.day and m == now.month:
            today_bdays.append(b)

    if today_bdays:
        lines = ["\U0001f382 Сегодня:", ""]
        for b in today_bdays:
            name = b.get("name", "?")
            year = b.get("birth_year")
            age_str = ""
            if year:
                age = now.year - year
                age_str = f" ({age} лет)"
            lines.append(f"\U0001f382 {name}{age_str}")

        try:
            await bot.api.messages.send(
                peer_id=ALLOWED_USER_ID,
                message="\n".join(lines),
                random_id=0,
            )
            log.info("birthday auto | sent %d birthdays", len(today_bdays))
        except Exception as e:
            log.error("birthday auto send error: %r", e)

    st["last_checked"] = f"{today_str} {current_time}"
    _save_state(st)
