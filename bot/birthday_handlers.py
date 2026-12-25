"""
bot/birthday_handlers.py — дни рождения.
Данные: /root/telegram_bot/Data/birthdays.json
Формат: [{name, day, month, birth_year, reminder_text, chat_id, thread_id, user_id}]
"""
from __future__ import annotations

import logging
from datetime import datetime, date

from vkbottle.bot import Message

from .data_files import BIRTHDAYS_PATH, shared_user_key
from .flat_records import read_owned, save_owned
from .state import state, bot
from .models import TZ

log = logging.getLogger(__name__)


def _load_all(uid: int) -> list[dict]:
    return read_owned(BIRTHDAYS_PATH, uid)


def _save_all(uid: int, bdays: list[dict]) -> None:
    save_owned(BIRTHDAYS_PATH, uid, bdays)


def _days_until(d: int, mo: int, today: date) -> int:
    try:
        this_year = date(today.year, mo, d)
    except ValueError:
        return 999
    if this_year < today:
        try:
            this_year = date(today.year + 1, mo, d)
        except ValueError:
            return 999
    return (this_year - today).days


def _age_str(birth_year, d: int, mo: int, today: date) -> str:
    if not birth_year:
        return ""
    try:
        next_bday = date(today.year, mo, d)
        if next_bday < today:
            next_bday = date(today.year + 1, mo, d)
        age = next_bday.year - birth_year
        return f" ({age} лет)"
    except ValueError:
        return ""


RU_MONTHS = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля",
    5: "мая", 6: "июня", 7: "июля", 8: "августа",
    9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
}


# ── /birthday_add <имя> <дд.мм> [год] ────────────────────

@bot.on.message(text=["/birthday_add <args>", "/birthday_add@* <args>"])
async def cmd_birthday_add(message: Message, args: str = "") -> None:
    import re
    parts = args.strip().split()
    if len(parts) < 2:
        await message.answer("Формат: /birthday_add Имя 25.03 [1990]")
        return
    name = parts[0]
    m = re.match(r"^(\d{1,2})[.\-/](\d{1,2})$", parts[1])
    if not m:
        await message.answer("Неверный формат даты. Пример: 25.03")
        return
    d, mo = int(m.group(1)), int(m.group(2))
    try:
        date(2000, mo, d)
    except ValueError:
        await message.answer("Неверная дата.")
        return
    birth_year = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else None

    uid = int(shared_user_key(message.from_id))
    bdays = _load_all(uid)
    bdays.append({
        "name": name,
        "day": d,
        "month": mo,
        "birth_year": birth_year,
        "reminder_text": f"🎂 День рождения: {name} — {d} {RU_MONTHS.get(mo, '')}",
        "chat_id": None,
        "thread_id": None,
        "user_id": uid,
    })
    _save_all(uid, bdays)
    await message.answer(f"🎂 День рождения добавлен: {name} — {d:02d}.{mo:02d}")


# ── /birthdays ────────────────────────────────────────────

@bot.on.message(text=["/birthdays", "/birthdays@*"])
async def cmd_birthdays(message: Message) -> None:
    uid = int(shared_user_key(message.from_id))
    bdays = _load_all(uid)
    if not bdays:
        await message.answer("Дней рождения нет. Добавить: /birthday_add Имя 25.03")
        return
    today = datetime.now(tz=TZ).date()
    sorted_b = sorted(bdays, key=lambda b: _days_until(b.get("day", 1), b.get("month", 1), today))
    lines = [f"🎂 Дни рождения ({len(bdays)} шт.)", ""]
    for i, b in enumerate(sorted_b):
        d = b.get("day", 1)
        mo = b.get("month", 1)
        days = _days_until(d, mo, today)
        age = _age_str(b.get("birth_year"), d, mo, today)
        icon = "🔔" if days <= 7 else "🎂"
        when = "СЕГОДНЯ!" if days == 0 else f"через {days} дн."
        lines.append(f"{icon} {b.get('name', '?')} — {d:02d}.{mo:02d}{age} [{when}]")
    await message.answer("\n".join(lines))


# ── /birthday_del <имя или индекс> ───────────────────────

@bot.on.message(text=["/birthday_del <args>", "/birthday_del@* <args>"])
async def cmd_birthday_del(message: Message, args: str = "") -> None:
    q = args.strip().lower()
    if not q:
        await message.answer("Формат: /birthday_del Имя")
        return
    uid = int(shared_user_key(message.from_id))
    bdays = _load_all(uid)
    new_bdays = [b for b in bdays if q not in b.get("name", "").lower()]
    if len(new_bdays) == len(bdays):
        await message.answer(f"День рождения с именем «{args.strip()}» не найден.")
        return
    removed = len(bdays) - len(new_bdays)
    _save_all(uid, new_bdays)
    await message.answer(f"🗑 Удалено: {removed} запись(ей).")


# ── /birthday_edit ────────────────────────────────────────

@bot.on.message(text=["/birthday_edit <args>", "/birthday_edit@* <args>"])
async def cmd_birthday_edit(message: Message, args: str = "") -> None:
    await message.answer("Для редактирования: удали /birthday_del и добавь заново /birthday_add")


# ── /birthday_remind ──────────────────────────────────────

@bot.on.message(text=["/birthday_remind", "/birthday_remind@*"])
async def cmd_birthday_remind(message: Message) -> None:
    uid = int(shared_user_key(message.from_id))
    bdays = _load_all(uid)
    if not bdays:
        await message.answer("Дней рождения нет.")
        return
    today = datetime.now(tz=TZ).date()
    upcoming = []
    for b in bdays:
        d = b.get("day", 1)
        mo = b.get("month", 1)
        days = _days_until(d, mo, today)
        if days <= 30:
            upcoming.append((days, b))
    if not upcoming:
        await message.answer("В ближайшие 30 дней дней рождения нет.")
        return
    upcoming.sort(key=lambda x: x[0])
    lines = ["🔔 Ближайшие дни рождения:", ""]
    for days, b in upcoming:
        when = "СЕГОДНЯ!" if days == 0 else ("завтра" if days == 1 else f"через {days} дн.")
        lines.append(f"🎂 {b.get('name', '?')} — {b.get('day', 0):02d}.{b.get('month', 0):02d} [{when}]")
    await message.answer("\n".join(lines))


# ── /birthday_test — превью ближайших ДР ──────────────────

@bot.on.message(text=["/birthday_test", "/birthday_test@*"])
async def cmd_birthday_test(message: Message) -> None:
    from datetime import datetime, timedelta
    uid = int(shared_user_key(message.from_id))
    bdays = _load_all(uid)
    now = datetime.now(tz=TZ)
    labels = {0: "🎂 Сегодня", 1: "⏰ Завтра", 2: "📅 Послезавтра",
              3: "📅 Через 3 дня", 4: "📅 Через 4 дня"}
    out = ["🔎 Проверка ДР (ближайшие 4 дня):", ""]
    found = False
    for delta in range(5):
        d = (now + timedelta(days=delta)).date()
        hits = [x for x in bdays if x.get("day") == d.day and x.get("month") == d.month]
        if hits:
            found = True
            out.append(f"{labels[delta]} ({d.day:02d}.{d.month:02d}):")
            for x in hits:
                yr = x.get("birth_year")
                age = f" ({d.year - yr})" if yr else ""
                out.append(f"  🎂 {x.get('name', '?')}{age}")
    if not found:
        out.append("Нет ДР в ближайшие 4 дня.")
    await message.answer("\n".join(out))
