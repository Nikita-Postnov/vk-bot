"""
vk_bot.py — полная адаптация бота напоминаний для ВКонтакте.

Аналог United_script.py (Telegram) → ВКонтакте через vkbottle.

Установка зависимостей:
    pip install vkbottle

Конфигурация:
    Создай файл Data/vk_token.txt с токеном группы ВКонтакте
    (или задай переменную окружения VK_TOKEN).

Команды:
    /help          — справка
    /rem <когда> <текст>  — создать напоминание
    /rem_every <N> <ед> <текст>  — повторяющееся по интервалу
    /rem_weekdays <HH:MM> <текст> — по будням
    /list          — активные напоминания
    /list_all      — все (активные + на паузе)
    /next          — ближайшие 5
    /del <ID>      — удалить
    /del_all       — удалить все свои
    /pause <ID>    — поставить на паузу
    /resume [ID]   — возобновить
    /clone <ID>    — дублировать
    /info <ID>     — подробности
    /export        — экспорт всех напоминаний
    /tz [пояс]     — часовой пояс
    /status        — статистика
    /ping          — проверка связи
    /start_timer   — запустить счётчик
    /stop_timer    — остановить счётчик
"""
from __future__ import annotations

import asyncio
import calendar
import json
import logging
import os
import re
import signal
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from vkbottle.bot import Bot, Message
from vkbottle import Keyboard, Text, KeyboardButtonColor, EMPTY_KEYBOARD

# ═══════════════════════════════════════════════════════════
#  Константы
# ═══════════════════════════════════════════════════════════

BASE_DIR = Path(__file__).resolve().parent / "Data"
BASE_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH        = BASE_DIR / "reminders.db"
LOG_PATH       = BASE_DIR / "vk_bot.log"
TOKEN_PATH     = BASE_DIR / "vk_token.txt"

DEFAULT_TZ_KEY          = "Europe/Moscow"
TZ                      = ZoneInfo(DEFAULT_TZ_KEY)
UTC                     = ZoneInfo("UTC")
BOT_START_TIME: datetime = datetime.now(tz=UTC)

POLL_INTERVAL_SECONDS = 10
IDLE_SLEEP_SECONDS    = 300
MAX_SLEEP_SECONDS     = 3600
DEFAULT_REMINDER_TIME = time(12, 0)

ENABLED_DISABLED = 0
ENABLED_ACTIVE   = 1
ENABLED_PAUSED   = 2

KIND_ONCE         = "once"
KIND_EVERY        = "every"
KIND_WEEKDAYS     = "weekdays"
KIND_WEEKLY       = "weekly"
KIND_MONTHLY      = "monthly"
KIND_YEARLY       = "yearly"
KIND_MULTI_WEEKLY = "multi_weekly"

# ═══════════════════════════════════════════════════════════
#  Регулярки (скопированы из оригинала без изменений)
# ═══════════════════════════════════════════════════════════

RE_DATE                = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$")
RE_TIME                = re.compile(r"^\d{2}:\d{2}$")
RE_TIME_HH             = re.compile(r"^\d{1,2}$")
RE_TIME_HHMM           = re.compile(r"^\d{3,4}$")
RE_IN_ENG              = re.compile(r"^(in)$", re.IGNORECASE)
RE_IN_RU               = re.compile(r"^(через)$", re.IGNORECASE)
RE_TOMORROW            = re.compile(r"^(tomorrow|завтра)$", re.IGNORECASE)
RE_TODAY               = re.compile(r"^(today|сегодня)$", re.IGNORECASE)
RE_NOW                 = re.compile(r"^(now|сейчас)$", re.IGNORECASE)
RE_EVERY_EN            = re.compile(r"^(every)$", re.IGNORECASE)
RE_EVERY_RU            = re.compile(r"^кажд(ый|ая|ое|ые|ую|ое|е|и)?$", re.IGNORECASE)
RE_WEEKDAY_RU          = re.compile(
    r"^(понедельник|пн|вторник|вт|среда|ср|четверг|чт|пятница|пт|суббота|сб|воскресенье|вс)$",
    re.IGNORECASE,
)
RE_WEEKDAY_EN          = re.compile(
    r"^(monday|mon|tuesday|tue|tues|wednesday|wed|thursday|thu|thur|thurs|friday|fri|saturday|sat|sunday|sun)$",
    re.IGNORECASE,
)
RE_AT_RU               = re.compile(r"^(в)$", re.IGNORECASE)
RE_AT_EN               = re.compile(r"^(at)$", re.IGNORECASE)
RE_DAY_AFTER_TOMORROW_RU = re.compile(r"^(послезавтра)$", re.IGNORECASE)
RE_DAY_AFTER_TOMORROW_EN = re.compile(r"^(overmorrow)$", re.IGNORECASE)
RE_HALF_RU             = re.compile(r"^(полчаса|пол-?часа)$", re.IGNORECASE)
RE_HALF_HOUR_EN        = re.compile(r"^(half)$", re.IGNORECASE)
RE_WEEK_RU             = re.compile(r"^(неделю|недели|недель)$", re.IGNORECASE)
RE_WEEK_EN             = re.compile(r"^(week|weeks)$", re.IGNORECASE)
RE_MONTH_UNIT_RU       = re.compile(r"^(месяц|месяца|месяцев)$", re.IGNORECASE)
RE_MONTH_UNIT_EN       = re.compile(r"^(month|months)$", re.IGNORECASE)
RE_ONE_AND_HALF_RU     = re.compile(r"^(полтора)$", re.IGNORECASE)
RE_MONTHLY_RU          = re.compile(r"^числа?$", re.IGNORECASE)
RE_YEARLY_RU           = re.compile(r"^(год|года|лет)$", re.IGNORECASE)
RE_YEARLY_EN           = re.compile(r"^(year|years|yearly|annually)$", re.IGNORECASE)
RE_MULTI_WEEKDAY_RU    = re.compile(
    r"^((?:пн|вт|ср|чт|пт|сб|вс)(?:[,/](?:пн|вт|ср|чт|пт|сб|вс))+)$", re.IGNORECASE,
)
RE_MULTI_WEEKDAY_EN    = re.compile(
    r"^((?:mon|tue|wed|thu|fri|sat|sun)(?:[,/](?:mon|tue|wed|thu|fri|sat|sun))+)$", re.IGNORECASE,
)

WEEKDAYS_RU_MAP: dict[str, int] = {
    "понедельник": 0, "пн": 0,
    "вторник": 1,    "вт": 1,
    "среда": 2,      "ср": 2,
    "четверг": 3,    "чт": 3,
    "пятница": 4,    "пт": 4,
    "суббота": 5,    "сб": 5,
    "воскресенье": 6,"вс": 6,
}
WEEKDAYS_EN_MAP: dict[str, int] = {
    "monday": 0,   "mon": 0,
    "tuesday": 1,  "tue": 1, "tues": 1,
    "wednesday": 2,"wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4,   "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6,   "sun": 6,
}
RU_MONTHS_GEN = {
    1: "января",   2: "февраля",  3: "марта",    4: "апреля",
    5: "мая",      6: "июня",     7: "июля",     8: "августа",
    9: "сентября", 10: "октября", 11: "ноября",  12: "декабря",
}
RU_MONTHS_MAP: dict[str, int] = {
    "январь": 1, "января": 1, "янв": 1, "янв.": 1,
    "февраль": 2, "февраля": 2, "фев": 2, "фев.": 2,
    "март": 3, "марта": 3, "мар": 3, "мар.": 3,
    "апрель": 4, "апреля": 4, "апр": 4, "апр.": 4,
    "май": 5, "мая": 5,
    "июнь": 6, "июня": 6, "июн": 6, "июн.": 6,
    "июль": 7, "июля": 7, "июл": 7, "июл.": 7,
    "август": 8, "августа": 8, "авг": 8, "авг.": 8,
    "сентябрь": 9, "сентября": 9, "сен": 9, "сен.": 9, "сент": 9, "сент.": 9,
    "октябрь": 10, "октября": 10, "окт": 10, "окт.": 10,
    "ноябрь": 11, "ноября": 11, "ноя": 11, "ноя.": 11,
    "декабрь": 12, "декабря": 12, "дек": 12, "дек.": 12,
}
UNITS_MAP: dict[str, int] = {
    "second": 1, "seconds": 1, "sec": 1, "s": 1,
    "с": 1, "сек": 1, "сек.": 1,
    "секунда": 1, "секунды": 1, "секунд": 1, "секунду": 1,
    "minute": 60, "minutes": 60, "min": 60, "m": 60,
    "м": 60, "мин": 60, "минута": 60, "минут": 60, "минуты": 60, "минуту": 60,
    "hour": 3600, "hours": 3600, "h": 3600,
    "ч": 3600, "час": 3600, "часа": 3600, "часов": 3600,
    "day": 86400, "days": 86400, "d": 86400,
    "д": 86400, "день": 86400, "дня": 86400, "дней": 86400,
    "week": 604800, "weeks": 604800, "w": 604800,
    "неделя": 604800, "неделю": 604800, "недели": 604800, "недель": 604800, "нед": 604800,
}

RU_WD_NAMES = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

# ═══════════════════════════════════════════════════════════
#  Утилиты времени и форматирования
# ═══════════════════════════════════════════════════════════

def now_utc_ts() -> int:
    return int(datetime.now(tz=UTC).timestamp())


def utc_ts_to_local_str(utc_ts: int, tz: ZoneInfo = TZ) -> str:
    dt = datetime.fromtimestamp(utc_ts, tz=UTC).astimezone(tz)
    return dt.strftime("%Y-%m-%d %H:%M")


def _format_interval(seconds: int) -> str:
    if seconds % 604800 == 0 and seconds >= 604800:
        return f"{seconds // 604800}нед"
    if seconds % 86400 == 0:
        return f"{seconds // 86400}д"
    if seconds % 3600 == 0:
        return f"{seconds // 3600}ч"
    if seconds % 60 == 0:
        return f"{seconds // 60}мин"
    return f"{seconds}с"


def format_duration_hm(delta: timedelta) -> str:
    total_seconds = max(0, int(delta.total_seconds()))
    total_minutes = total_seconds // 60
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours}h{minutes:02d}m"


def preview_btn(s: str, max_len: int = 18) -> str:
    t = re.sub(r"\s+", " ", s.strip().replace("\n", " "))
    if not t:
        return "…"
    return t if len(t) <= max_len else t[: max_len - 1] + "…"

# ═══════════════════════════════════════════════════════════
#  Парсеры времени (скопированы из оригинала без изменений)
# ═══════════════════════════════════════════════════════════

def normalize_time_token(token: str) -> str:
    s = token.strip()
    if RE_TIME.match(s):
        return s
    if RE_TIME_HHMM.match(s):
        digits = s.zfill(4)
        hh, mm = int(digits[:2]), int(digits[2:])
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError("time")
        return f"{hh:02d}:{mm:02d}"
    if RE_TIME_HH.match(s):
        hh = int(s)
        if not (0 <= hh <= 23):
            raise ValueError("time")
        return f"{hh:02d}:00"
    raise ValueError("time")


def _looks_like_time_token(token: str) -> bool:
    try:
        normalize_time_token(token)
        return True
    except ValueError:
        return False


def parse_hhmm(time_s: str) -> time:
    return datetime.strptime(time_s, "%H:%M").time()


def parse_time_token(token: str) -> time:
    return parse_hhmm(normalize_time_token(token))


def normalize_iso_date_token(token: str) -> str:
    s = token.strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if not m:
        raise ValueError("date")
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        datetime(y, mo, d)
    except ValueError:
        raise ValueError("date")
    return f"{y}-{mo:02d}-{d:02d}"


def normalize_unit_token(unit: str) -> str:
    s = unit.strip().lower().replace("ё", "е")
    s = re.sub(r"[\s.]", "", s)
    if s in UNITS_MAP:
        return s
    if s.startswith("мин") or s.startswith("минут"):
        return "минут"
    if s.startswith("час"):
        return "час"
    if s.startswith("дн") or s.startswith("ден"):
        return "день"
    if s.startswith("недел") or s.startswith("нед"):
        return "неделю"
    return s


def _normalize_weekday_token(token: str) -> str:
    return token.strip().lower().replace("ё", "е").replace(".", "")


def weekday_number(token: str) -> int:
    key = _normalize_weekday_token(token)
    if key in WEEKDAYS_RU_MAP:
        return WEEKDAYS_RU_MAP[key]
    if key in WEEKDAYS_EN_MAP:
        return WEEKDAYS_EN_MAP[key]
    raise ValueError("weekday")


def parse_multi_weekdays(token: str) -> list[int]:
    parts = re.split(r"[,/]", token.strip().lower())
    result = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        result.append(weekday_number(p))
    if not result:
        raise ValueError("multi_weekday")
    return sorted(set(result))


def month_number_from_ru(token: str) -> int:
    key = token.strip().lower().replace("ё", "е")
    m = RU_MONTHS_MAP.get(key)
    if m is None:
        raise ValueError("month")
    return int(m)


def normalize_args_optional_at(args: list[str]) -> list[str]:
    if not args:
        return args
    out = list(args)
    scan_upto = min(3, len(out) - 1)
    for i in range(scan_upto):
        if (RE_AT_RU.match(out[i]) or RE_AT_EN.match(out[i])) and _looks_like_time_token(out[i + 1]):
            del out[i]
            break
    return out


def interval_seconds(n: int, unit: str) -> int:
    u = normalize_unit_token(unit)
    if u in UNITS_MAP:
        return int(n) * int(UNITS_MAP[u])
    if u == "минут":
        return int(n) * 60
    if u == "час":
        return int(n) * 3600
    if u == "день":
        return int(n) * 86400
    if u == "неделю":
        return int(n) * 604800
    raise ValueError("unit")


def parse_date_time_local(date_s: str, time_s: str, tz: ZoneInfo = TZ) -> datetime:
    d = datetime.strptime(date_s, "%Y-%m-%d").date()
    t = datetime.strptime(time_s, "%H:%M").time()
    return datetime.combine(d, t, tzinfo=tz)


def parse_ru_day_month_year(
    day_s: str, month_s: str, year_s: Optional[str], tz: ZoneInfo = TZ,
) -> tuple[int, int, int, bool]:
    day = int(day_s)
    month = month_number_from_ru(month_s)
    if year_s is not None:
        return int(year_s), month, day, True
    return datetime.now(tz=tz).year, month, day, False


def _is_year_token(token: str, now_year: int) -> bool:
    s = token.strip()
    if not (s.isdigit() and len(s) == 4):
        return False
    if _looks_like_time_token(s):
        return False
    y = int(s)
    return 1900 <= y <= 2100

# ═══════════════════════════════════════════════════════════
#  Вычисление дат (скопированы из оригинала без изменений)
# ═══════════════════════════════════════════════════════════

def next_weekday_at(now_local: datetime, target_weekday: int, target_t: time) -> datetime:
    tz = now_local.tzinfo or TZ
    base = datetime.combine(now_local.date(), target_t, tzinfo=tz)
    days_ahead = (int(target_weekday) - int(now_local.weekday())) % 7
    candidate = base + timedelta(days=days_ahead)
    if candidate <= now_local:
        candidate += timedelta(days=7)
    return candidate


def next_weekday_occurrence(now_local: datetime, target_t: time) -> datetime:
    tz = now_local.tzinfo or TZ
    base = datetime.combine(now_local.date(), target_t, tzinfo=tz)
    candidate = base if base > now_local else base + timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def next_multi_weekday_at(now_local: datetime, weekdays: list[int], target_t: time) -> datetime:
    tz = now_local.tzinfo or TZ
    best: Optional[datetime] = None
    for wd in weekdays:
        candidate = next_weekday_at(now_local, wd, target_t)
        if best is None or candidate < best:
            best = candidate
    assert best is not None
    return best


def next_monthly_at(now_local: datetime, day_of_month: int, target_t: time) -> datetime:
    tz = now_local.tzinfo or TZ
    year, month = now_local.year, now_local.month
    for _ in range(13):
        max_day = calendar.monthrange(year, month)[1]
        actual_day = min(day_of_month, max_day)
        candidate = datetime(year, month, actual_day, target_t.hour, target_t.minute, tzinfo=tz)
        if candidate > now_local:
            return candidate
        month += 1
        if month > 12:
            month = 1
            year += 1
    raise ValueError("monthly: could not find next occurrence")


def next_yearly_at(now_local: datetime, month: int, day: int, target_t: time) -> datetime:
    tz = now_local.tzinfo or TZ
    year = now_local.year
    for _ in range(5):
        max_day = calendar.monthrange(year, month)[1]
        actual_day = min(day, max_day)
        candidate = datetime(year, month, actual_day, target_t.hour, target_t.minute, tzinfo=tz)
        if candidate > now_local:
            return candidate
        year += 1
    raise ValueError("yearly: could not find next occurrence")


def encode_weekly_spec(weekday: int, hhmm: str) -> str:
    return f"{int(weekday)}|{hhmm}"

def decode_weekly_spec(spec: str) -> tuple[int, time]:
    m = re.match(r"^([0-6])\|(\d{2}:\d{2})$", spec.strip())
    if not m:
        raise ValueError("weekly_spec")
    return int(m.group(1)), parse_time_token(m.group(2))

def encode_multi_weekly_spec(weekdays: list[int], hhmm: str) -> str:
    wd_str = ",".join(str(w) for w in sorted(set(weekdays)))
    return f"{wd_str}|{hhmm}"

def decode_multi_weekly_spec(spec: str) -> tuple[list[int], time]:
    m = re.match(r"^([\d,]+)\|(\d{2}:\d{2})$", spec.strip())
    if not m:
        raise ValueError("multi_weekly_spec")
    weekdays = [int(w) for w in m.group(1).split(",")]
    return weekdays, parse_time_token(m.group(2))

def encode_monthly_spec(day_of_month: int, hhmm: str) -> str:
    return f"{day_of_month}|{hhmm}"

def decode_monthly_spec(spec: str) -> tuple[int, time]:
    m = re.match(r"^(\d{1,2})\|(\d{2}:\d{2})$", spec.strip())
    if not m:
        raise ValueError("monthly_spec")
    return int(m.group(1)), parse_time_token(m.group(2))

def encode_yearly_spec(month: int, day: int, hhmm: str) -> str:
    return f"{month}-{day}|{hhmm}"

def decode_yearly_spec(spec: str) -> tuple[int, int, time]:
    m = re.match(r"^(\d{1,2})-(\d{1,2})\|(\d{2}:\d{2})$", spec.strip())
    if not m:
        raise ValueError("yearly_spec")
    return int(m.group(1)), int(m.group(2)), parse_time_token(m.group(3))

# ═══════════════════════════════════════════════════════════
#  Парсеры команд (скопированы из оригинала без изменений)
# ═══════════════════════════════════════════════════════════

def parse_every_interval_and_text(
    args: list[str], *, default_text: str, require_text: bool,
) -> tuple[int, Optional[str], str]:
    if not args:
        raise ValueError("args")
    if not (RE_EVERY_EN.match(args[0]) or RE_EVERY_RU.match(args[0])):
        raise ValueError("not_every")
    rest = args[1:]

    def _finalize(sec: int, text_tokens: list[str]) -> tuple[int, Optional[str], str]:
        anchor_hhmm: Optional[str] = None
        if text_tokens and _looks_like_time_token(text_tokens[0]):
            anchor_hhmm = normalize_time_token(text_tokens[0])
            text_tokens = text_tokens[1:]
        text = " ".join(text_tokens).strip() or default_text.strip()
        if require_text and not text:
            raise ValueError("text")
        return sec, anchor_hhmm, text

    if len(rest) >= 2 and rest[0].isdigit():
        n = int(rest[0])
        if n <= 0:
            raise ValueError("n")
        return _finalize(interval_seconds(n, rest[1]), rest[2:])
    if len(rest) >= 1:
        return _finalize(interval_seconds(1, rest[0]), rest[1:])
    raise ValueError("format")


def parse_weekly_weekday_time_and_text(
    args: list[str], *, default_text: str, require_text: bool,
) -> tuple[int, time, str]:
    if not args:
        raise ValueError("args")
    args = normalize_args_optional_at(args)
    if not (RE_EVERY_EN.match(args[0]) or RE_EVERY_RU.match(args[0])):
        raise ValueError("not_every")
    if len(args) < 2:
        raise ValueError("format")
    if not (RE_WEEKDAY_RU.match(args[1]) or RE_WEEKDAY_EN.match(args[1])):
        raise ValueError("not_weekday")
    wd = weekday_number(args[1])
    if len(args) >= 3 and _looks_like_time_token(args[2]):
        hhmm = normalize_time_token(args[2])
        t = parse_hhmm(hhmm)
        text_tokens = args[3:]
    else:
        t = DEFAULT_REMINDER_TIME
        text_tokens = args[2:]
    text = " ".join(text_tokens).strip() or default_text.strip()
    if require_text and not text:
        raise ValueError("text")
    return wd, t, text


def parse_multi_weekly_time_and_text(
    args: list[str], *, default_text: str, require_text: bool,
) -> tuple[list[int], time, str]:
    if not args:
        raise ValueError("args")
    args = normalize_args_optional_at(args)
    if not (RE_EVERY_EN.match(args[0]) or RE_EVERY_RU.match(args[0])):
        raise ValueError("not_every")
    if len(args) < 2:
        raise ValueError("format")
    if not (RE_MULTI_WEEKDAY_RU.match(args[1]) or RE_MULTI_WEEKDAY_EN.match(args[1])):
        raise ValueError("not_multi_weekday")
    weekdays = parse_multi_weekdays(args[1])
    if len(args) >= 3 and _looks_like_time_token(args[2]):
        hhmm = normalize_time_token(args[2])
        t = parse_hhmm(hhmm)
        text_tokens = args[3:]
    else:
        t = DEFAULT_REMINDER_TIME
        text_tokens = args[2:]
    text = " ".join(text_tokens).strip() or default_text.strip()
    if require_text and not text:
        raise ValueError("text")
    return weekdays, t, text


def parse_monthly_day_time_and_text(
    args: list[str], *, default_text: str, require_text: bool,
) -> tuple[int, time, str]:
    if not args:
        raise ValueError("args")
    args = normalize_args_optional_at(args)
    if not (RE_EVERY_EN.match(args[0]) or RE_EVERY_RU.match(args[0])):
        raise ValueError("not_every")
    if len(args) < 2:
        raise ValueError("format")
    day_token = args[1].rstrip("thstndr")
    if not day_token.isdigit():
        raise ValueError("not_day")
    day = int(day_token)
    if not (1 <= day <= 31):
        raise ValueError("day_range")
    idx = 2
    if idx < len(args) and RE_MONTHLY_RU.match(args[idx]):
        idx += 1
    if idx < len(args) and _looks_like_time_token(args[idx]):
        hhmm = normalize_time_token(args[idx])
        t = parse_hhmm(hhmm)
        idx += 1
    else:
        t = DEFAULT_REMINDER_TIME
    text = " ".join(args[idx:]).strip() or default_text.strip()
    if require_text and not text:
        raise ValueError("text")
    return day, t, text


def parse_yearly_spec_and_text(
    args: list[str], *, default_text: str, require_text: bool,
) -> tuple[int, int, time, str]:
    if not args:
        raise ValueError("args")
    args = normalize_args_optional_at(args)
    if not (RE_EVERY_EN.match(args[0]) or RE_EVERY_RU.match(args[0])):
        raise ValueError("not_every")
    if len(args) < 2:
        raise ValueError("format")
    idx = 1
    if idx < len(args) and (RE_YEARLY_RU.match(args[idx]) or RE_YEARLY_EN.match(args[idx])):
        idx += 1
    else:
        raise ValueError("not_yearly")
    if idx + 1 >= len(args):
        raise ValueError("format")
    if not args[idx].isdigit():
        raise ValueError("not_day")
    day = int(args[idx])
    idx += 1
    month = month_number_from_ru(args[idx])
    idx += 1
    if idx < len(args) and _looks_like_time_token(args[idx]):
        hhmm = normalize_time_token(args[idx])
        t = parse_hhmm(hhmm)
        idx += 1
    else:
        t = DEFAULT_REMINDER_TIME
    text = " ".join(args[idx:]).strip() or default_text.strip()
    if require_text and not text:
        raise ValueError("text")
    return month, day, t, text


def parse_natural_when_and_text(
    args: list[str], *, default_text: str, require_text: bool, user_tz: ZoneInfo = TZ,
) -> tuple[datetime, str]:
    if not args:
        raise ValueError("args")
    args = normalize_args_optional_at(args)
    now_local = datetime.now(tz=user_tz)

    def _finalize(dt_local: datetime, text_tokens: list[str]) -> tuple[datetime, str]:
        text = " ".join(text_tokens).strip() or default_text.strip()
        if require_text and not text:
            raise ValueError("text")
        return dt_local, text

    def _default_time_str() -> str:
        return f"{DEFAULT_REMINDER_TIME.hour:02d}:{DEFAULT_REMINDER_TIME.minute:02d}"

    if len(args) >= 1 and RE_DATE.match(args[0]):
        date_s = normalize_iso_date_token(args[0])
        if len(args) >= 2 and _looks_like_time_token(args[1]):
            return _finalize(parse_date_time_local(date_s, normalize_time_token(args[1]), user_tz), args[2:])
        return _finalize(parse_date_time_local(date_s, _default_time_str(), user_tz), args[1:])

    if len(args) >= 2 and (RE_IN_ENG.match(args[0]) or RE_IN_RU.match(args[0])):
        if RE_HALF_RU.match(args[1]):
            return _finalize(now_local + timedelta(minutes=30), args[2:])
        if RE_HALF_HOUR_EN.match(args[1]):
            if len(args) >= 4 and args[2].lower() == "an" and args[3].lower() == "hour":
                return _finalize(now_local + timedelta(minutes=30), args[4:])
            if len(args) >= 3 and args[2].lower() == "hour":
                return _finalize(now_local + timedelta(minutes=30), args[3:])
        if RE_ONE_AND_HALF_RU.match(args[1]) and len(args) >= 3:
            unit_lower = args[2].lower()
            if unit_lower.startswith("час"):
                return _finalize(now_local + timedelta(minutes=90), args[3:])
            if unit_lower.startswith("мин"):
                return _finalize(now_local + timedelta(seconds=90), args[3:])
        if RE_WEEK_RU.match(args[1]) or RE_WEEK_EN.match(args[1]):
            return _finalize(now_local + timedelta(weeks=1), args[2:])
        if RE_MONTH_UNIT_RU.match(args[1]) or RE_MONTH_UNIT_EN.match(args[1]):
            return _finalize(now_local + timedelta(days=30), args[2:])

    if len(args) >= 3 and (RE_IN_ENG.match(args[0]) or RE_IN_RU.match(args[0])):
        if args[1].isdigit():
            n = int(args[1])
            if n <= 0:
                raise ValueError("n")
            if RE_WEEK_RU.match(args[2]) or RE_WEEK_EN.match(args[2]):
                return _finalize(now_local + timedelta(weeks=n), args[3:])
            if RE_MONTH_UNIT_RU.match(args[2]) or RE_MONTH_UNIT_EN.match(args[2]):
                return _finalize(now_local + timedelta(days=n * 30), args[3:])
            sec = interval_seconds(n, args[2])
            return _finalize(now_local + timedelta(seconds=sec), args[3:])

    if len(args) >= 1 and (RE_DAY_AFTER_TOMORROW_RU.match(args[0]) or RE_DAY_AFTER_TOMORROW_EN.match(args[0])):
        base_date = now_local.date() + timedelta(days=2)
        if len(args) >= 2 and _looks_like_time_token(args[1]):
            t = parse_hhmm(normalize_time_token(args[1]))
            return _finalize(datetime.combine(base_date, t, tzinfo=user_tz), args[2:])
        return _finalize(datetime.combine(base_date, DEFAULT_REMINDER_TIME, tzinfo=user_tz), args[1:])

    if len(args) >= 1 and (RE_TOMORROW.match(args[0]) or RE_TODAY.match(args[0])):
        base_date = now_local.date()
        if RE_TOMORROW.match(args[0]):
            base_date += timedelta(days=1)
        if len(args) >= 2 and _looks_like_time_token(args[1]):
            t = parse_hhmm(normalize_time_token(args[1]))
            dt_local = datetime.combine(base_date, t, tzinfo=user_tz)
            if dt_local <= now_local:
                dt_local += timedelta(days=1)
            return _finalize(dt_local, args[2:])
        dt_local = datetime.combine(base_date, DEFAULT_REMINDER_TIME, tzinfo=user_tz)
        if dt_local <= now_local:
            dt_local += timedelta(days=1)
        return _finalize(dt_local, args[1:])

    if len(args) >= 1 and (RE_WEEKDAY_RU.match(args[0]) or RE_WEEKDAY_EN.match(args[0])):
        wd = weekday_number(args[0])
        if len(args) >= 2 and _looks_like_time_token(args[1]):
            t = parse_hhmm(normalize_time_token(args[1]))
            return _finalize(next_weekday_at(now_local, wd, t), args[2:])
        return _finalize(next_weekday_at(now_local, wd, DEFAULT_REMINDER_TIME), args[1:])

    if len(args) >= 2 and args[0].isdigit():
        try:
            m_num = month_number_from_ru(args[1])
        except ValueError:
            m_num = None
        if m_num is not None:
            now_year = datetime.now(tz=user_tz).year
            if len(args) >= 4 and _is_year_token(args[2], now_year):
                year_s: Optional[str] = args[2]
                explicit_year = True
                after_year = args[3:]
            else:
                year_s = None
                explicit_year = False
                after_year = args[2:]
            if after_year and _looks_like_time_token(after_year[0]):
                t = parse_hhmm(normalize_time_token(after_year[0]))
                year, month, day, _ = parse_ru_day_month_year(args[0], args[1], year_s, user_tz)
                dt_local = datetime(year, month, day, t.hour, t.minute, tzinfo=user_tz)
                if not explicit_year and dt_local <= now_local:
                    dt_local = dt_local.replace(year=dt_local.year + 1)
                return _finalize(dt_local, after_year[1:])
            year, month, day, _ = parse_ru_day_month_year(args[0], args[1], year_s, user_tz)
            dt_local = datetime(year, month, day, DEFAULT_REMINDER_TIME.hour, DEFAULT_REMINDER_TIME.minute, tzinfo=user_tz)
            if not explicit_year and dt_local <= now_local:
                dt_local = dt_local.replace(year=dt_local.year + 1)
            return _finalize(dt_local, after_year)

    if len(args) >= 1:
        try:
            t = parse_time_token(args[0])
        except ValueError:
            t = None
        if t is not None:
            dt_local = datetime.combine(now_local.date(), t, tzinfo=user_tz)
            if dt_local <= now_local:
                dt_local += timedelta(days=1)
            return _finalize(dt_local, args[1:])

    if len(args) >= 1 and RE_NOW.match(args[0]):
        return _finalize(now_local + timedelta(minutes=1), args[1:])

    raise ValueError("format")

# ═══════════════════════════════════════════════════════════
#  Модель данных
# ═══════════════════════════════════════════════════════════

@dataclass(frozen=True)
class ReminderRow:
    id: int
    peer_id: int          # аналог chat_id — peer_id в ВКонтакте
    user_id: int
    text: str
    kind: str
    interval_seconds: Optional[int]
    weekday_time_hhmm: Optional[str]
    next_run_utc_ts: int
    enabled: int
    created_at_utc_ts: int

# ═══════════════════════════════════════════════════════════
#  База данных
# ═══════════════════════════════════════════════════════════

class Db:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._conn = sqlite3.connect(str(self._path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = asyncio.Lock()

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        return self._conn.execute(sql, params)

    def _exec_commit(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        cur = self._conn.execute(sql, params)
        self._conn.commit()
        return cur

    @staticmethod
    def _row_to_model(r: sqlite3.Row) -> ReminderRow:
        return ReminderRow(
            id=int(r["id"]),
            peer_id=int(r["peer_id"]),
            user_id=int(r["user_id"]),
            text=str(r["text"]),
            kind=str(r["kind"]),
            interval_seconds=int(r["interval_seconds"]) if r["interval_seconds"] is not None else None,
            weekday_time_hhmm=str(r["weekday_time_hhmm"]) if r["weekday_time_hhmm"] is not None else None,
            next_run_utc_ts=int(r["next_run_utc_ts"]),
            enabled=int(r["enabled"]),
            created_at_utc_ts=int(r["created_at_utc_ts"]),
        )

    def _fetchall(self, sql: str, params: tuple) -> list:
        return self._conn.execute(sql, params).fetchall()

    def _fetchone(self, sql: str, params: tuple):
        return self._conn.execute(sql, params).fetchone()

    async def _fetch_rows(self, sql: str, params: tuple = ()) -> list[ReminderRow]:
        async with self._lock:
            data = await asyncio.to_thread(self._fetchall, sql, params)
        return [self._row_to_model(r) for r in data]

    async def _fetch_scalar(self, sql: str, params: tuple = ()) -> Optional[int]:
        async with self._lock:
            row = await asyncio.to_thread(self._fetchone, sql, params)
        if row is None or row[0] is None:
            return None
        return int(row[0])

    async def _insert(self, sql: str, params: tuple) -> int:
        async with self._lock:
            cur = await asyncio.to_thread(self._exec_commit, sql, params)
            return int(cur.lastrowid)

    async def _update(self, sql: str, params: tuple) -> int:
        async with self._lock:
            cur = await asyncio.to_thread(self._exec_commit, sql, params)
            return int(cur.rowcount)

    async def init(self) -> None:
        async with self._lock:
            await asyncio.to_thread(self._exec, "PRAGMA journal_mode=WAL;")
            await asyncio.to_thread(self._exec, "PRAGMA synchronous=NORMAL;")
            await asyncio.to_thread(self._exec, """
                CREATE TABLE IF NOT EXISTS reminders (
                    id                INTEGER PRIMARY KEY AUTOINCREMENT,
                    peer_id           INTEGER NOT NULL,
                    user_id           INTEGER NOT NULL,
                    text              TEXT NOT NULL,
                    kind              TEXT NOT NULL,
                    interval_seconds  INTEGER NULL,
                    weekday_time_hhmm TEXT NULL,
                    next_run_utc_ts   INTEGER NOT NULL,
                    enabled           INTEGER NOT NULL DEFAULT 1,
                    created_at_utc_ts INTEGER NOT NULL
                );
            """)
            await asyncio.to_thread(self._exec,
                "CREATE INDEX IF NOT EXISTS idx_rem_due ON reminders(enabled, next_run_utc_ts);"
            )
            await asyncio.to_thread(self._exec,
                "CREATE INDEX IF NOT EXISTS idx_rem_peer ON reminders(peer_id, enabled);"
            )
            await asyncio.to_thread(self._exec, """
                CREATE TABLE IF NOT EXISTS user_settings (
                    user_id  INTEGER PRIMARY KEY,
                    timezone TEXT NOT NULL DEFAULT 'Europe/Moscow'
                );
            """)
            await asyncio.to_thread(self._conn.commit)

    async def aclose(self) -> None:
        async with self._lock:
            await asyncio.to_thread(self._conn.close)

    # ── timezone ──────────────────────────────────────────────

    async def get_user_tz(self, user_id: int) -> str:
        async with self._lock:
            cur = await asyncio.to_thread(
                self._exec, "SELECT timezone FROM user_settings WHERE user_id = ?;", (user_id,)
            )
            row = await asyncio.to_thread(cur.fetchone)
        return str(row[0]) if row else DEFAULT_TZ_KEY

    async def set_user_tz(self, user_id: int, tz_key: str) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._exec_commit,
                "INSERT OR REPLACE INTO user_settings (user_id, timezone) VALUES (?, ?);",
                (user_id, tz_key),
            )

    async def load_all_user_tz(self) -> dict[int, str]:
        async with self._lock:
            cur = await asyncio.to_thread(self._exec, "SELECT user_id, timezone FROM user_settings;")
            rows = await asyncio.to_thread(cur.fetchall)
        return {int(r[0]): str(r[1]) for r in rows}

    # ── reads ─────────────────────────────────────────────────

    async def get_due(self, now_ts: int, limit: int) -> list[ReminderRow]:
        return await self._fetch_rows(
            "SELECT * FROM reminders WHERE enabled = ? AND next_run_utc_ts <= ? "
            "ORDER BY next_run_utc_ts ASC, id ASC LIMIT ?;",
            (ENABLED_ACTIVE, now_ts, limit),
        )

    async def get_by_id(self, rid: int) -> Optional[ReminderRow]:
        rows = await self._fetch_rows("SELECT * FROM reminders WHERE id = ? LIMIT 1;", (rid,))
        return rows[0] if rows else None

    async def list_enabled_by_peer(self, peer_id: int) -> list[ReminderRow]:
        return await self._fetch_rows(
            "SELECT * FROM reminders WHERE peer_id = ? AND enabled = ? ORDER BY next_run_utc_ts ASC LIMIT 200;",
            (peer_id, ENABLED_ACTIVE),
        )

    async def list_paused_by_peer(self, peer_id: int) -> list[ReminderRow]:
        return await self._fetch_rows(
            "SELECT * FROM reminders WHERE peer_id = ? AND enabled = ? ORDER BY next_run_utc_ts ASC LIMIT 200;",
            (peer_id, ENABLED_PAUSED),
        )

    async def list_all_active_paused_by_peer(self, peer_id: int) -> list[ReminderRow]:
        return await self._fetch_rows(
            "SELECT * FROM reminders WHERE peer_id = ? AND enabled IN (?, ?) "
            "ORDER BY next_run_utc_ts ASC LIMIT 200;",
            (peer_id, ENABLED_ACTIVE, ENABLED_PAUSED),
        )

    async def list_all_by_user(self, user_id: int) -> list[ReminderRow]:
        return await self._fetch_rows(
            "SELECT * FROM reminders WHERE user_id = ? AND enabled IN (?, ?) "
            "ORDER BY next_run_utc_ts ASC LIMIT 500;",
            (user_id, ENABLED_ACTIVE, ENABLED_PAUSED),
        )

    async def get_next_enabled_run_utc_ts(self) -> Optional[int]:
        return await self._fetch_scalar(
            "SELECT MIN(next_run_utc_ts) FROM reminders WHERE enabled = ?;",
            (ENABLED_ACTIVE,),
        )

    async def count_active_by_peer(self, peer_id: int) -> int:
        v = await self._fetch_scalar(
            "SELECT COUNT(*) FROM reminders WHERE peer_id = ? AND enabled = ?;",
            (peer_id, ENABLED_ACTIVE),
        )
        return v or 0

    async def count_active_global(self) -> int:
        v = await self._fetch_scalar(
            "SELECT COUNT(*) FROM reminders WHERE enabled = ?;", (ENABLED_ACTIVE,)
        )
        return v or 0

    async def get_next_enabled_run_utc_ts_by_peer(self, peer_id: int) -> Optional[int]:
        return await self._fetch_scalar(
            "SELECT MIN(next_run_utc_ts) FROM reminders WHERE peer_id = ? AND enabled = ?;",
            (peer_id, ENABLED_ACTIVE),
        )

    # ── writes ────────────────────────────────────────────────

    _INSERT_SQL = (
        "INSERT INTO reminders "
        "(peer_id, user_id, text, kind, interval_seconds, weekday_time_hhmm, "
        "next_run_utc_ts, enabled, created_at_utc_ts) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?);"
    )

    async def add_once(self, peer_id: int, user_id: int, text: str,
                       next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (peer_id, user_id, text, KIND_ONCE, None, None, next_run_utc_ts, created_at_utc_ts))

    async def add_every(self, peer_id: int, user_id: int, text: str,
                        interval_seconds: int, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (peer_id, user_id, text, KIND_EVERY, interval_seconds, None, next_run_utc_ts, created_at_utc_ts))

    async def add_weekdays(self, peer_id: int, user_id: int, text: str,
                           weekday_time_hhmm: str, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (peer_id, user_id, text, KIND_WEEKDAYS, None, weekday_time_hhmm, next_run_utc_ts, created_at_utc_ts))

    async def add_weekly(self, peer_id: int, user_id: int, text: str,
                         weekly_spec: str, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (peer_id, user_id, text, KIND_WEEKLY, None, weekly_spec, next_run_utc_ts, created_at_utc_ts))

    async def add_monthly(self, peer_id: int, user_id: int, text: str,
                          monthly_spec: str, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (peer_id, user_id, text, KIND_MONTHLY, None, monthly_spec, next_run_utc_ts, created_at_utc_ts))

    async def add_yearly(self, peer_id: int, user_id: int, text: str,
                         yearly_spec: str, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (peer_id, user_id, text, KIND_YEARLY, None, yearly_spec, next_run_utc_ts, created_at_utc_ts))

    async def add_multi_weekly(self, peer_id: int, user_id: int, text: str,
                               multi_weekly_spec: str, next_run_utc_ts: int, created_at_utc_ts: int) -> int:
        return await self._insert(self._INSERT_SQL,
            (peer_id, user_id, text, KIND_MULTI_WEEKLY, None, multi_weekly_spec, next_run_utc_ts, created_at_utc_ts))

    async def disable_by_id_for_user(self, peer_id: int, user_id: int, rid: int) -> bool:
        cnt = await self._update(
            "UPDATE reminders SET enabled = ? WHERE id = ? AND peer_id = ? AND user_id = ? AND enabled IN (?, ?);",
            (ENABLED_DISABLED, rid, peer_id, user_id, ENABLED_ACTIVE, ENABLED_PAUSED),
        )
        return cnt > 0

    async def disable_all_for_user(self, peer_id: int, user_id: int) -> int:
        return await self._update(
            "UPDATE reminders SET enabled = ? WHERE peer_id = ? AND user_id = ? AND enabled IN (?, ?);",
            (ENABLED_DISABLED, peer_id, user_id, ENABLED_ACTIVE, ENABLED_PAUSED),
        )

    async def pause_by_id_for_user(self, peer_id: int, user_id: int, rid: int) -> bool:
        cnt = await self._update(
            "UPDATE reminders SET enabled = ? WHERE id = ? AND peer_id = ? AND user_id = ? AND enabled = ?;",
            (ENABLED_PAUSED, rid, peer_id, user_id, ENABLED_ACTIVE),
        )
        return cnt > 0

    async def resume_by_id_for_user(self, peer_id: int, user_id: int,
                                    rid: int, next_run_utc_ts: int) -> bool:
        cnt = await self._update(
            "UPDATE reminders SET enabled = ?, next_run_utc_ts = ? "
            "WHERE id = ? AND peer_id = ? AND user_id = ? AND enabled = ?;",
            (ENABLED_ACTIVE, next_run_utc_ts, rid, peer_id, user_id, ENABLED_PAUSED),
        )
        return cnt > 0

    async def snooze_by_id_for_user(self, peer_id: int, user_id: int,
                                    rid: int, delta_seconds: int) -> bool:
        next_ts = now_utc_ts() + max(1, delta_seconds)
        cnt = await self._update(
            "UPDATE reminders SET next_run_utc_ts = ?, enabled = ? "
            "WHERE id = ? AND peer_id = ? AND user_id = ? AND enabled IN (?, ?);",
            (next_ts, ENABLED_ACTIVE, rid, peer_id, user_id, ENABLED_ACTIVE, ENABLED_PAUSED),
        )
        return cnt > 0

    async def update_text_by_id_for_user(self, peer_id: int, user_id: int,
                                         rid: int, new_text: str) -> bool:
        cnt = await self._update(
            "UPDATE reminders SET text = ? WHERE id = ? AND peer_id = ? AND user_id = ?;",
            (new_text, rid, peer_id, user_id),
        )
        return cnt > 0

    async def update_next_or_disable(self, rid: int, next_run_utc_ts: Optional[int], enabled: int) -> None:
        await self._update(
            "UPDATE reminders SET next_run_utc_ts = COALESCE(?, next_run_utc_ts), enabled = ? WHERE id = ?;",
            (next_run_utc_ts, enabled, rid),
        )

# ═══════════════════════════════════════════════════════════
#  Рендеринг напоминаний
# ═══════════════════════════════════════════════════════════

def render_kind(r: ReminderRow) -> str:
    if r.kind == KIND_ONCE:
        return "once"
    if r.kind == KIND_EVERY:
        interval_str = _format_interval(r.interval_seconds) if r.interval_seconds else "?"
        return f"каждые {interval_str}"
    if r.kind == KIND_WEEKDAYS:
        return f"будни {r.weekday_time_hhmm}"
    if r.kind == KIND_WEEKLY and r.weekday_time_hhmm:
        try:
            wd, t = decode_weekly_spec(r.weekday_time_hhmm)
            return f"еженед {RU_WD_NAMES[wd]} {t.strftime('%H:%M')}"
        except ValueError:
            return f"weekly {r.weekday_time_hhmm}"
    if r.kind == KIND_MONTHLY and r.weekday_time_hhmm:
        try:
            day, t = decode_monthly_spec(r.weekday_time_hhmm)
            return f"ежемес {day}-е {t.strftime('%H:%M')}"
        except ValueError:
            return f"monthly {r.weekday_time_hhmm}"
    if r.kind == KIND_YEARLY and r.weekday_time_hhmm:
        try:
            month, day, t = decode_yearly_spec(r.weekday_time_hhmm)
            return f"ежегод {day} {RU_MONTHS_GEN.get(month, '?')} {t.strftime('%H:%M')}"
        except ValueError:
            return f"yearly {r.weekday_time_hhmm}"
    if r.kind == KIND_MULTI_WEEKLY and r.weekday_time_hhmm:
        try:
            wds, t = decode_multi_weekly_spec(r.weekday_time_hhmm)
            wd_str = ",".join(RU_WD_NAMES[w] for w in wds)
            return f"еженед {wd_str} {t.strftime('%H:%M')}"
        except ValueError:
            return f"multi_weekly {r.weekday_time_hhmm}"
    return r.kind

def render_rows_text(rows: list[ReminderRow], limit: int, tz: ZoneInfo = TZ) -> str:
    lines: list[str] = []
    for i, r in enumerate(rows[:limit], start=1):
        status = "⏸" if r.enabled == ENABLED_PAUSED else "✅"
        clean_text = re.sub(r"\s+", " ", r.text.strip()) or "Без текста"
        lines.append(
            f"{i}) {status} #{r.id} [{utc_ts_to_local_str(r.next_run_utc_ts, tz)}] "
            f"({render_kind(r)})\n   {clean_text}"
        )
    return "\n".join(lines)

def resolve_resume_next_run_utc_ts(reminder: Optional[ReminderRow], user_tz: ZoneInfo) -> int:
    """Вычислить корректный next_run при возобновлении паузы."""
    if reminder is None:
        return now_utc_ts() + 60
    now_local = datetime.now(tz=user_tz)
    try:
        if reminder.kind == KIND_ONCE:
            return max(reminder.next_run_utc_ts, now_utc_ts() + 60)
        if reminder.kind == KIND_EVERY and reminder.interval_seconds:
            return now_utc_ts() + reminder.interval_seconds
        if reminder.kind == KIND_WEEKDAYS and reminder.weekday_time_hhmm:
            t = parse_hhmm(reminder.weekday_time_hhmm)
            nxt = next_weekday_occurrence(now_local, t)
            return int(nxt.astimezone(UTC).timestamp())
        if reminder.kind == KIND_WEEKLY and reminder.weekday_time_hhmm:
            wd, t = decode_weekly_spec(reminder.weekday_time_hhmm)
            nxt = next_weekday_at(now_local, wd, t)
            return int(nxt.astimezone(UTC).timestamp())
        if reminder.kind == KIND_MONTHLY and reminder.weekday_time_hhmm:
            day, t = decode_monthly_spec(reminder.weekday_time_hhmm)
            nxt = next_monthly_at(now_local, day, t)
            return int(nxt.astimezone(UTC).timestamp())
        if reminder.kind == KIND_YEARLY and reminder.weekday_time_hhmm:
            mo, d, t = decode_yearly_spec(reminder.weekday_time_hhmm)
            nxt = next_yearly_at(now_local, mo, d, t)
            return int(nxt.astimezone(UTC).timestamp())
        if reminder.kind == KIND_MULTI_WEEKLY and reminder.weekday_time_hhmm:
            wds, t = decode_multi_weekly_spec(reminder.weekday_time_hhmm)
            nxt = next_multi_weekday_at(now_local, wds, t)
            return int(nxt.astimezone(UTC).timestamp())
    except Exception:
        pass
    return max(reminder.next_run_utc_ts, now_utc_ts() + 60)


def build_date_header_text(now_local: datetime) -> str:
    date_str = now_local.strftime("%d.%m.%Y")
    return f"═══ {date_str} ═══"


def build_shop_text(now_local: datetime) -> str:
    date_str = now_local.strftime("%d.%m.%Y")
    header = f"═══ {date_str} ═══"
    items = "\n".join(f"{i}." for i in range(1, 11))
    return f"{header}\n{items}"


def build_today_text(now_local: datetime) -> str:
    date_str = now_local.strftime("%d.%m.%Y")
    return "\n".join(
        [
            date_str,
            "",
            "До созвона:",
            "1. ",
            "2. ",
            "3. ",
            "4. ",
            "5. ",
            "",
            "После созвона:",
            "1. ",
            "2. ",
            "3. ",
            "4. ",
            "5. ",
        ]
    )


def build_upd_text(now_local: datetime) -> str:
    date_str = now_local.strftime("%d.%m.%Y")
    return "\n".join(
        [
            f"UPD {date_str}",
            "База: ",
            "Пользователь проверки: ",
            "Проблема: ",
            "Результат: ",
            "Детали: ",
        ]
    )


class PollerWake:
    def __init__(self) -> None:
        self._cond = asyncio.Condition()
        self._token = 0

    def token(self) -> int:
        return self._token

    async def bump(self) -> None:
        async with self._cond:
            self._token += 1
            self._cond.notify_all()

    async def wait(self, last_token: int, timeout: float) -> int:
        async with self._cond:
            if self._token != last_token:
                return self._token
            try:
                await asyncio.wait_for(
                    self._cond.wait_for(lambda: self._token != last_token),
                    timeout=max(0.0, float(timeout)),
                )
            except asyncio.TimeoutError:
                pass
            return self._token

# ═══════════════════════════════════════════════════════════
#  Глобальное состояние приложения
# ═══════════════════════════════════════════════════════════

class AppState:
    """Хранит всё состояние бота (аналог bot_data/context в PTB)."""
    def __init__(self) -> None:
        self.db: Db = None               # type: ignore
        self.poller_wake: PollerWake = PollerWake()
        self.user_tz: dict[int, str] = {}
        # pending_edit[user_id] = {"rid": int, "at": int, "peer_id": int}
        self.pending_edit: dict[int, dict] = {}
        # pending_snooze[user_id] = {"rid": int, "at": int, "peer_id": int}
        self.pending_snooze: dict[int, dict] = {}
        # timers[user_id] = datetime
        self.timers: dict[int, datetime] = {}

    def get_user_tz(self, user_id: int) -> ZoneInfo:
        tz_key = self.user_tz.get(user_id, DEFAULT_TZ_KEY)
        try:
            return ZoneInfo(tz_key)
        except Exception:
            return ZoneInfo(DEFAULT_TZ_KEY)


state = AppState()

# ═══════════════════════════════════════════════════════════
#  Клавиатуры ВКонтакте
# ═══════════════════════════════════════════════════════════
#  Вместо InlineKeyboardMarkup используются кнопки с payload.
#  Payload — это JSON-строка, которую вернёт VK при нажатии.

def make_snooze_keyboard(rid: int) -> str:
    """Кнопки отложить напоминание (аналог fired_reminder_kb)."""
    kb = Keyboard(inline=True)
    kb.add(Text("⏱ +10м", payload={"action": "snooze", "rid": rid, "delta": 600}))
    kb.add(Text("⏱ +30м", payload={"action": "snooze", "rid": rid, "delta": 1800}))
    kb.row()
    kb.add(Text("⏱ +1ч",  payload={"action": "snooze", "rid": rid, "delta": 3600}))
    kb.add(Text("⏱ +3ч",  payload={"action": "snooze", "rid": rid, "delta": 10800}))
    kb.row()
    kb.add(Text("✅ ОК",   payload={"action": "dismiss", "rid": rid}),
           color=KeyboardButtonColor.POSITIVE)
    return kb.get_json()


def make_reminder_actions_keyboard(rid: int) -> str:
    """Кнопки управления напоминанием (аналог reminder_actions_kb)."""
    kb = Keyboard(inline=True)
    kb.add(Text("🗑 Удалить", payload={"action": "del",   "rid": rid}),
           color=KeyboardButtonColor.NEGATIVE)
    kb.add(Text("⏸ Пауза",   payload={"action": "pause", "rid": rid}))
    kb.add(Text("✏️ Текст",   payload={"action": "edit",  "rid": rid}))
    return kb.get_json()


def make_resume_keyboard(rid: int) -> str:
    """Кнопки для паузы."""
    kb = Keyboard(inline=True)
    kb.add(Text("▶️ Возобновить", payload={"action": "resume", "rid": rid}),
           color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("🗑 Удалить",     payload={"action": "del",    "rid": rid}),
           color=KeyboardButtonColor.NEGATIVE)
    return kb.get_json()

# ═══════════════════════════════════════════════════════════
#  Инициализация бота
# ═══════════════════════════════════════════════════════════

def load_token() -> str:
    env_token = os.environ.get("VK_TOKEN", "").strip()
    if env_token:
        return env_token
    if TOKEN_PATH.exists():
        token = TOKEN_PATH.read_text(encoding="utf-8").strip()
        if token:
            return token
    token = input("Введи токен группы ВКонтакте: ").strip()
    TOKEN_PATH.write_text(token + "\n", encoding="utf-8")
    TOKEN_PATH.chmod(0o600)
    return token


bot = Bot(token=load_token())

# ═══════════════════════════════════════════════════════════
#  Планировщик (Poller)
# ═══════════════════════════════════════════════════════════

async def poller_loop() -> None:
    """Фоновый цикл: отправляет напоминания и перепланирует их."""
    token = state.poller_wake.token()
    while True:
        try:
            ts = now_utc_ts()
            due = await state.db.get_due(ts, limit=50)
            for r in due:
                # Отправляем напоминание с кнопками отложить
                is_recurring = r.kind in (
                    KIND_EVERY, KIND_WEEKDAYS, KIND_WEEKLY,
                    KIND_MONTHLY, KIND_YEARLY, KIND_MULTI_WEEKLY,
                )
                try:
                    kb = make_snooze_keyboard(r.id) if is_recurring else make_snooze_keyboard(r.id)
                    await bot.api.messages.send(
                        peer_id=r.peer_id,
                        message=f"🔔 {r.text}",
                        keyboard=kb,
                        random_id=0,
                    )
                    logging.info("fire | id=%s peer_id=%s kind=%s", r.id, r.peer_id, r.kind)
                except Exception as e:
                    logging.exception("fire error | id=%s err=%r", r.id, e)

                # Перепланирование
                try:
                    u_tz = state.get_user_tz(r.user_id)
                    now_u = datetime.now(tz=u_tz)
                    if r.kind == KIND_ONCE:
                        await state.db.update_next_or_disable(r.id, None, ENABLED_DISABLED)
                    elif r.kind == KIND_EVERY and r.interval_seconds:
                        next_ts = max(r.next_run_utc_ts + r.interval_seconds, ts + 1)
                        await state.db.update_next_or_disable(r.id, next_ts, ENABLED_ACTIVE)
                    elif r.kind == KIND_WEEKDAYS and r.weekday_time_hhmm:
                        t = parse_hhmm(r.weekday_time_hhmm)
                        nxt = next_weekday_occurrence(now_u, t)
                        await state.db.update_next_or_disable(r.id, int(nxt.astimezone(UTC).timestamp()), ENABLED_ACTIVE)
                    elif r.kind == KIND_WEEKLY and r.weekday_time_hhmm:
                        wd, t = decode_weekly_spec(r.weekday_time_hhmm)
                        nxt = next_weekday_at(now_u, wd, t)
                        await state.db.update_next_or_disable(r.id, int(nxt.astimezone(UTC).timestamp()), ENABLED_ACTIVE)
                    elif r.kind == KIND_MONTHLY and r.weekday_time_hhmm:
                        day, t = decode_monthly_spec(r.weekday_time_hhmm)
                        nxt = next_monthly_at(now_u, day, t)
                        await state.db.update_next_or_disable(r.id, int(nxt.astimezone(UTC).timestamp()), ENABLED_ACTIVE)
                    elif r.kind == KIND_YEARLY and r.weekday_time_hhmm:
                        mo, d, t = decode_yearly_spec(r.weekday_time_hhmm)
                        nxt = next_yearly_at(now_u, mo, d, t)
                        await state.db.update_next_or_disable(r.id, int(nxt.astimezone(UTC).timestamp()), ENABLED_ACTIVE)
                    elif r.kind == KIND_MULTI_WEEKLY and r.weekday_time_hhmm:
                        wds, t = decode_multi_weekly_spec(r.weekday_time_hhmm)
                        nxt = next_multi_weekday_at(now_u, wds, t)
                        await state.db.update_next_or_disable(r.id, int(nxt.astimezone(UTC).timestamp()), ENABLED_ACTIVE)
                    else:
                        await state.db.update_next_or_disable(r.id, None, ENABLED_DISABLED)
                except Exception as e:
                    logging.exception("reschedule error | id=%s err=%r", r.id, e)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            logging.exception("poller error | err=%r", e)

        try:
            ts = now_utc_ts()
            next_ts = await state.db.get_next_enabled_run_utc_ts()
            if next_ts is None:
                timeout = float(IDLE_SLEEP_SECONDS)
            else:
                timeout = float(max(1, min(MAX_SLEEP_SECONDS, int(next_ts) - int(ts))))
        except Exception:
            timeout = float(POLL_INTERVAL_SECONDS)

        token = await state.poller_wake.wait(token, timeout)

# ═══════════════════════════════════════════════════════════
#  Обработчик нажатий кнопок
# ═══════════════════════════════════════════════════════════

@bot.on.message(payload_contains={"action": "snooze"})
async def on_snooze(message: Message) -> None:
    payload = json.loads(message.payload or "{}")
    rid   = int(payload.get("rid", 0))
    delta = int(payload.get("delta", 600))
    peer_id = message.peer_id
    user_id = message.from_id
    ok = await state.db.snooze_by_id_for_user(peer_id, user_id, rid, delta)
    if ok:
        await state.poller_wake.bump()
    mins = delta // 60
    await message.answer(
        f"⏱ Отложено на {mins} мин." if ok else "Напоминание не найдено или не твоё.",
        keyboard=EMPTY_KEYBOARD,
    )


@bot.on.message(payload_contains={"action": "dismiss"})
async def on_dismiss(message: Message) -> None:
    await message.answer("✅ Понял!", keyboard=EMPTY_KEYBOARD)


@bot.on.message(payload_contains={"action": "del"})
async def on_cb_del(message: Message) -> None:
    payload = json.loads(message.payload or "{}")
    rid = int(payload.get("rid", 0))
    ok = await state.db.disable_by_id_for_user(message.peer_id, message.from_id, rid)
    if ok:
        await state.poller_wake.bump()
    await message.answer(
        f"🗑 Напоминание #{rid} удалено." if ok else "Не найдено.",
        keyboard=EMPTY_KEYBOARD,
    )


@bot.on.message(payload_contains={"action": "pause"})
async def on_cb_pause(message: Message) -> None:
    payload = json.loads(message.payload or "{}")
    rid = int(payload.get("rid", 0))
    ok = await state.db.pause_by_id_for_user(message.peer_id, message.from_id, rid)
    if ok:
        await state.poller_wake.bump()
    await message.answer(
        f"⏸ Напоминание #{rid} на паузе." if ok else "Не найдено.",
        keyboard=EMPTY_KEYBOARD,
    )


@bot.on.message(payload_contains={"action": "resume"})
async def on_cb_resume(message: Message) -> None:
    payload = json.loads(message.payload or "{}")
    rid = int(payload.get("rid", 0))
    reminder = await state.db.get_by_id(rid)
    user_tz = state.get_user_tz(message.from_id)
    next_ts = resolve_resume_next_run_utc_ts(reminder, user_tz)
    ok = await state.db.resume_by_id_for_user(message.peer_id, message.from_id, rid, next_ts)
    if ok:
        await state.poller_wake.bump()
    await message.answer(
        f"▶️ Напоминание #{rid} возобновлено." if ok else "Не найдено.",
        keyboard=EMPTY_KEYBOARD,
    )


@bot.on.message(payload_contains={"action": "edit"})
async def on_cb_edit(message: Message) -> None:
    payload = json.loads(message.payload or "{}")
    rid = int(payload.get("rid", 0))
    user_id = message.from_id
    state.pending_edit[user_id] = {
        "rid": rid,
        "at": now_utc_ts(),
        "peer_id": message.peer_id,
    }
    state.pending_snooze.pop(user_id, None)
    await message.answer(
        f"✏️ Отправь новый текст для напоминания #{rid} следующим сообщением.\n"
        "(Или напиши /cancel чтобы отменить)",
        keyboard=EMPTY_KEYBOARD,
    )

# ═══════════════════════════════════════════════════════════
#  Команды — справка
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/help", "/help@*"])
async def cmd_help(message: Message) -> None:
    text = "\n".join([
        "📖 Справка по командам",
        "═══════════════════════",
        "",
        "🔔 Одноразовое напоминание (/rem):",
        "/rem завтра 09:00 Текст",
        "/rem послезавтра 14:00 Текст",
        "/rem через 30 минут Текст",
        "/rem через полчаса Текст",
        "/rem через неделю Текст",
        "/rem через полтора часа Текст",
        "/rem 2026-01-15 10:00 Текст",
        "/rem понедельник 09:00 Текст",
        "/rem 1 января 12:00 Текст",
        "",
        "🔄 Повторяющиеся напоминания:",
        "/rem каждые 30 минут Текст",
        "/rem каждый час Текст",
        "/rem every 2 hours Text",
        "/rem каждое воскресенье 10:00 Текст",
        "/rem каждые пн,ср,пт 09:00 Текст",
        "/rem каждый 15 числа 10:00 Текст",
        "/rem каждый год 1 января 12:00 Текст",
        "",
        "/rem_every N минут|часов|дней|недель ТЕКСТ",
        "/rem_weekdays HH:MM ТЕКСТ — по будням",
        "",
        "📋 Списки:",
        "/list — активные напоминания",
        "/list_all — активные + на паузе",
        "/next — ближайшие 5",
        "",
        "🛠 Управление:",
        "/del ID — удалить напоминание",
        "/del_all — удалить все свои",
        "/pause ID — поставить на паузу",
        "/resume [ID] — возобновить",
        "/clone ID — дублировать",
        "/info ID — подробности",
        "",
        "⚙️ Настройки:",
        "/tz Часовой_пояс — задать часовой пояс",
        "  Пример: /tz Europe/Moscow, /tz Asia/Tokyo",
        "/tz — показать текущий часовой пояс",
        "",
        "📊 Прочее:",
        "/status — статистика и uptime",
        "/ping — проверить связь",
        "/export — экспорт напоминаний",
        "",
        "⏱ Счётчик:",
        "/start_timer — запустить",
        "/stop_timer — показать прошедшее время",
        "",
        "💡 При срабатывании напоминания появятся кнопки отложить.",
    ])
    await message.answer(text)

@bot.on.message(text=["/today", "/today@*"])
async def cmd_today(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    now_local = datetime.now(tz=user_tz)
    await message.answer(build_today_text(now_local))


@bot.on.message(text=["/upd", "/upd@*"])
async def cmd_upd(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    now_local = datetime.now(tz=user_tz)
    await message.answer(build_upd_text(now_local))


@bot.on.message(text=["/data", "/data@*"])
async def cmd_data(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    now_local = datetime.now(tz=user_tz)
    await message.answer(build_date_header_text(now_local))


@bot.on.message(text=["/shop", "/shop@*"])
async def cmd_shop(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    now_local = datetime.now(tz=user_tz)
    await message.answer(build_shop_text(now_local))

# ═══════════════════════════════════════════════════════════
#  Команды — /ping, /status
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/ping", "/ping@*"])
async def cmd_ping(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    now_local = datetime.now(tz=user_tz)
    now_utc   = datetime.now(tz=UTC)
    await message.answer("\n".join([
        "✅ OK",
        f"Local: {now_local.strftime('%Y-%m-%d %H:%M:%S')} ({user_tz.key})",
        f"UTC:   {now_utc.strftime('%Y-%m-%d %H:%M:%S')} (UTC)",
    ]))


@bot.on.message(text=["/status", "/status@*"])
async def cmd_status(message: Message) -> None:
    try:
        peer_id = message.peer_id
        count = await state.db.count_active_by_peer(peer_id)
        count_global = await state.db.count_active_global()
        next_ts = await state.db.get_next_enabled_run_utc_ts_by_peer(peer_id)
        ts = now_utc_ts()

        uptime_delta = datetime.now(tz=UTC) - BOT_START_TIME
        total_min = int(uptime_delta.total_seconds()) // 60
        uptime_h, uptime_m = divmod(total_min, 60)
        uptime_d, uptime_h = divmod(uptime_h, 24)
        if uptime_d > 0:
            uptime_str = f"{uptime_d}д {uptime_h}ч {uptime_m}мин"
        elif uptime_h > 0:
            uptime_str = f"{uptime_h}ч {uptime_m}мин"
        else:
            uptime_str = f"{uptime_m}мин"

        user_tz = state.get_user_tz(message.from_id)
        lines = [
            "📊 Статус бота",
            "─────────────────",
            f"⏰ Активных в этом чате: {count}",
            f"🌍 Активных всего: {count_global}",
        ]
        if next_ts is not None:
            secs_until = next_ts - ts
            next_dt = datetime.fromtimestamp(next_ts, tz=UTC).astimezone(user_tz)
            next_str = f"{next_dt.day:02d} {RU_MONTHS_GEN[next_dt.month]} {next_dt.strftime('%H:%M')}"
            if secs_until <= 0:
                lines.append(f"⚡ Следующее: прямо сейчас — {next_str}")
            else:
                h, m = divmod(secs_until // 60, 60)
                when_str = f"через {h}ч {m}мин" if h > 0 else f"через {m}мин"
                lines.append(f"⚡ Следующее: {when_str} — {next_str}")
        else:
            lines.append("😴 Нет запланированных напоминаний")
        lines.append(f"🤖 Uptime: {uptime_str}")
        await message.answer("\n".join(lines))
    except Exception as e:
        await message.answer(f"⚠️ Ошибка: {e}")

# ═══════════════════════════════════════════════════════════
#  Команда /tz
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/tz", "/tz@*", "/tz <tz_key>", "/tz@* <tz_key>"])
async def cmd_tz(message: Message, tz_key: str = "") -> None:
    user_id = message.from_id
    tz_key = tz_key.strip()
    if not tz_key:
        current = await state.db.get_user_tz(user_id)
        now_local = datetime.now(tz=ZoneInfo(current))
        await message.answer(
            f"Твой часовой пояс: {current}\n"
            f"Текущее время: {now_local.strftime('%Y-%m-%d %H:%M:%S')}"
        )
        return
    try:
        test_tz = ZoneInfo(tz_key)
        _ = datetime.now(tz=test_tz)
    except Exception:
        await message.answer(
            f"Неизвестный часовой пояс: {tz_key}\n"
            "Примеры: Europe/Moscow, US/Eastern, Asia/Tokyo, UTC"
        )
        return
    await state.db.set_user_tz(user_id, tz_key)
    state.user_tz[user_id] = tz_key
    now_local = datetime.now(tz=ZoneInfo(tz_key))
    await message.answer(
        f"Часовой пояс установлен: {tz_key}\n"
        f"Текущее время: {now_local.strftime('%Y-%m-%d %H:%M:%S')}"
    )

# ═══════════════════════════════════════════════════════════
#  Команда /rem
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/rem <args>", "/rem@* <args>"])
async def cmd_rem(message: Message, args: str = "") -> None:
    peer_id = message.peer_id
    user_id = message.from_id
    created = now_utc_ts()
    user_tz = state.get_user_tz(user_id)
    tokens = args.strip().split()

    if not tokens:
        await message.answer(
            "Форматы /rem:\n"
            "/rem завтра 09:00 Текст\n"
            "/rem через 30 минут Текст\n"
            "/rem каждое воскресенье 10:00 Текст\n"
            "/rem каждые пн,ср,пт 09:00 Текст\n"
            "/rem каждые 2 часа Текст\n"
            "/rem каждый 15 числа 10:00 Текст\n"
            "/rem каждый год 1 января 12:00 Текст"
        )
        return

    is_every = bool(tokens) and (RE_EVERY_EN.match(tokens[0]) or RE_EVERY_RU.match(tokens[0]))

    if is_every:
        # Попытки по убыванию специфичности: yearly > monthly > multi_weekly > weekly > interval

        # Ежегодно
        try:
            mo, day, t, text = parse_yearly_spec_and_text(
                tokens, default_text="", require_text=True,
            )
            now_local = datetime.now(tz=user_tz)
            next_local = next_yearly_at(now_local, mo, day, t)
            next_utc = int(next_local.astimezone(UTC).timestamp())
            spec = encode_yearly_spec(mo, day, t.strftime("%H:%M"))
            rid = await state.db.add_yearly(peer_id, user_id, text, spec, next_utc, created)
            await state.poller_wake.bump()
            await message.answer(
                f"✅ Ежегодное напоминание #{rid} создано "
                f"({day} {RU_MONTHS_GEN.get(mo, '?')} в {t.strftime('%H:%M')}).\n"
                f"Ближайшее: {next_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
                keyboard=make_reminder_actions_keyboard(rid),
            )
            return
        except (ValueError, KeyError):
            pass

        # Ежемесячно
        try:
            day, t, text = parse_monthly_day_time_and_text(
                tokens, default_text="", require_text=True,
            )
            now_local = datetime.now(tz=user_tz)
            next_local = next_monthly_at(now_local, day, t)
            next_utc = int(next_local.astimezone(UTC).timestamp())
            spec = encode_monthly_spec(day, t.strftime("%H:%M"))
            rid = await state.db.add_monthly(peer_id, user_id, text, spec, next_utc, created)
            await state.poller_wake.bump()
            await message.answer(
                f"✅ Ежемесячное напоминание #{rid} создано (каждое {day}-е число в {t.strftime('%H:%M')}).\n"
                f"Ближайшее: {next_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
                keyboard=make_reminder_actions_keyboard(rid),
            )
            return
        except (ValueError, KeyError):
            pass

        # По нескольким дням недели
        try:
            weekdays, t, text = parse_multi_weekly_time_and_text(
                tokens, default_text="", require_text=True,
            )
            now_local = datetime.now(tz=user_tz)
            next_local = next_multi_weekday_at(now_local, weekdays, t)
            next_utc = int(next_local.astimezone(UTC).timestamp())
            spec = encode_multi_weekly_spec(weekdays, t.strftime("%H:%M"))
            rid = await state.db.add_multi_weekly(peer_id, user_id, text, spec, next_utc, created)
            await state.poller_wake.bump()
            wd_str = ",".join(RU_WD_NAMES[w] for w in weekdays)
            await message.answer(
                f"✅ Еженедельное напоминание #{rid} создано ({wd_str} в {t.strftime('%H:%M')}).\n"
                f"Ближайшее: {next_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
                keyboard=make_reminder_actions_keyboard(rid),
            )
            return
        except (ValueError, KeyError):
            pass

        # По одному дню недели
        try:
            wd, t, text = parse_weekly_weekday_time_and_text(
                tokens, default_text="", require_text=True,
            )
            now_local = datetime.now(tz=user_tz)
            next_local = next_weekday_at(now_local, wd, t)
            next_utc = int(next_local.astimezone(UTC).timestamp())
            spec = encode_weekly_spec(wd, t.strftime("%H:%M"))
            rid = await state.db.add_weekly(peer_id, user_id, text, spec, next_utc, created)
            await state.poller_wake.bump()
            await message.answer(
                f"✅ Еженедельное напоминание #{rid} создано.\n"
                f"Ближайшее: {next_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
                keyboard=make_reminder_actions_keyboard(rid),
            )
            return
        except (ValueError, KeyError):
            pass

        # Интервальное
        try:
            sec, anchor_hhmm, text = parse_every_interval_and_text(
                tokens, default_text="", require_text=True,
            )
        except (ValueError, KeyError):
            await message.answer(
                "Не удалось распознать формат.\n"
                "Примеры:\n"
                "/rem каждые 30 минут Текст\n"
                "/rem каждый час Текст\n"
                "/rem каждое воскресенье 10:00 Текст\n"
                "/rem каждые пн,ср,пт 09:00 Текст\n"
                "/rem каждый 15 числа 10:00 Текст"
            )
            return

        now_local = datetime.now(tz=user_tz)
        if anchor_hhmm is not None:
            t = parse_hhmm(anchor_hhmm)
            dt_anchor = datetime.combine(now_local.date(), t, tzinfo=user_tz)
            if dt_anchor <= now_local:
                dt_anchor += timedelta(days=1)
            next_utc = int(dt_anchor.astimezone(UTC).timestamp())
        else:
            next_utc = now_utc_ts() + sec

        rid = await state.db.add_every(peer_id, user_id, text, sec, next_utc, created)
        await state.poller_wake.bump()
        next_local = datetime.fromtimestamp(next_utc, tz=UTC).astimezone(user_tz)
        await message.answer(
            f"✅ Повторяющееся напоминание #{rid} создано (каждые {_format_interval(sec)}).\n"
            f"Ближайшее: {next_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
            keyboard=make_reminder_actions_keyboard(rid),
        )
        return

    # Одноразовое
    try:
        dt_local, text = parse_natural_when_and_text(
            tokens, default_text="", require_text=True, user_tz=user_tz,
        )
    except (ValueError, KeyError):
        await message.answer(
            "Не удалось распознать дату/время.\n"
            "Примеры:\n"
            "/rem завтра 09:00 Текст\n"
            "/rem через 2 часа Текст\n"
            "/rem 2026-03-20 10:00 Текст\n"
            "/rem пятница 15:00 Текст"
        )
        return

    next_utc = int(dt_local.astimezone(UTC).timestamp())
    if next_utc <= now_utc_ts():
        await message.answer("Указанное время уже прошло.")
        return

    rid = await state.db.add_once(peer_id, user_id, text, next_utc, created)
    await state.poller_wake.bump()
    await message.answer(
        f"✅ Напоминание #{rid} создано.\n"
        f"Сработает: {dt_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
        keyboard=make_reminder_actions_keyboard(rid),
    )

# ═══════════════════════════════════════════════════════════
#  /rem_every, /rem_weekdays
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/rem_every <args>", "/rem_every@* <args>"])
async def cmd_rem_every(message: Message, args: str = "") -> None:
    tokens = ["каждые"] + args.strip().split()
    peer_id = message.peer_id
    user_id = message.from_id
    user_tz = state.get_user_tz(user_id)
    try:
        sec, anchor_hhmm, text = parse_every_interval_and_text(
            tokens, default_text="", require_text=True,
        )
    except (ValueError, KeyError):
        await message.answer("Формат: /rem_every N минут|часов|дней|недель ТЕКСТ")
        return
    if anchor_hhmm:
        t = parse_hhmm(anchor_hhmm)
        now_local = datetime.now(tz=user_tz)
        dt_anchor = datetime.combine(now_local.date(), t, tzinfo=user_tz)
        if dt_anchor <= now_local:
            dt_anchor += timedelta(days=1)
        next_utc = int(dt_anchor.astimezone(UTC).timestamp())
    else:
        next_utc = now_utc_ts() + sec
    created = now_utc_ts()
    rid = await state.db.add_every(peer_id, user_id, text, sec, next_utc, created)
    await state.poller_wake.bump()
    next_local = datetime.fromtimestamp(next_utc, tz=UTC).astimezone(user_tz)
    await message.answer(
        f"✅ Напоминание #{rid} каждые {_format_interval(sec)}.\n"
        f"Ближайшее: {next_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
        keyboard=make_reminder_actions_keyboard(rid),
    )


@bot.on.message(text=["/rem_weekdays <args>", "/rem_weekdays@* <args>"])
async def cmd_rem_weekdays(message: Message, args: str = "") -> None:
    tokens = args.strip().split()
    if len(tokens) < 2:
        await message.answer("Формат: /rem_weekdays HH:MM текст")
        return
    try:
        hhmm = normalize_time_token(tokens[0])
        t = parse_hhmm(hhmm)
    except ValueError:
        await message.answer("Не удалось распознать время. Формат HH:MM, например 09:00")
        return
    text = " ".join(tokens[1:]).strip()
    if not text:
        await message.answer("Текст напоминания не может быть пустым.")
        return
    peer_id = message.peer_id
    user_id = message.from_id
    user_tz = state.get_user_tz(user_id)
    now_local = datetime.now(tz=user_tz)
    next_local = next_weekday_occurrence(now_local, t)
    next_utc = int(next_local.astimezone(UTC).timestamp())
    created = now_utc_ts()
    rid = await state.db.add_weekdays(peer_id, user_id, text, hhmm, next_utc, created)
    await state.poller_wake.bump()
    await message.answer(
        f"✅ Напоминание #{rid} по будням в {hhmm}.\n"
        f"Ближайшее: {next_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
        keyboard=make_reminder_actions_keyboard(rid),
    )

# ═══════════════════════════════════════════════════════════
#  /list, /list_all, /next
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/list", "/list@*"])
async def cmd_list(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    rows = await state.db.list_enabled_by_peer(message.peer_id)
    if not rows:
        await message.answer("Активных напоминаний нет.")
        return
    await message.answer("✅ Активные напоминания:\n\n" + render_rows_text(rows, 30, user_tz))


@bot.on.message(text=["/list_all", "/list_all@*"])
async def cmd_list_all(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    active = await state.db.list_enabled_by_peer(message.peer_id)
    paused = await state.db.list_paused_by_peer(message.peer_id)
    if not active and not paused:
        await message.answer("Напоминаний нет.")
        return
    parts = []
    if active:
        parts.append("✅ Активные:\n" + render_rows_text(active, 30, user_tz))
    if paused:
        parts.append("⏸ На паузе:\n" + render_rows_text(paused, 30, user_tz))
    await message.answer("\n\n".join(parts))


@bot.on.message(text=["/next", "/next@*"])
async def cmd_next(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    rows = await state.db.list_enabled_by_peer(message.peer_id)
    rows = rows[:5]
    if not rows:
        await message.answer("Активных напоминаний нет.")
        return
    await message.answer("⏰ Ближайшие 5:\n\n" + render_rows_text(rows, 5, user_tz))

# ═══════════════════════════════════════════════════════════
#  /del, /del_all, /pause, /resume
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/del <rid>", "/del@* <rid>"])
async def cmd_del(message: Message, rid: str = "") -> None:
    try:
        rid_int = int(rid)
        assert rid_int > 0
    except (ValueError, AssertionError):
        await message.answer("ID должен быть числом > 0. Формат: /del 42")
        return
    ok = await state.db.disable_by_id_for_user(message.peer_id, message.from_id, rid_int)
    if ok:
        await state.poller_wake.bump()
    await message.answer(
        f"🗑 Напоминание #{rid_int} удалено." if ok
        else "Не найдено (или создано не тобой)."
    )


@bot.on.message(text=["/del_all", "/del_all@*"])
async def cmd_del_all(message: Message) -> None:
    count = await state.db.disable_all_for_user(message.peer_id, message.from_id)
    if count > 0:
        await state.poller_wake.bump()
    await message.answer(f"Удалено напоминаний: {count}")


@bot.on.message(text=["/pause <rid>", "/pause@* <rid>"])
async def cmd_pause(message: Message, rid: str = "") -> None:
    try:
        rid_int = int(rid)
        assert rid_int > 0
    except (ValueError, AssertionError):
        await message.answer("Формат: /pause 42")
        return
    ok = await state.db.pause_by_id_for_user(message.peer_id, message.from_id, rid_int)
    if ok:
        await state.poller_wake.bump()
    await message.answer(
        f"⏸ Напоминание #{rid_int} на паузе. Возобновить: /resume {rid_int}" if ok
        else "Не найдено (или создано не тобой)."
    )


@bot.on.message(text=["/resume", "/resume@*"])
async def cmd_resume_list(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    paused = await state.db.list_paused_by_peer(message.peer_id)
    if not paused:
        await message.answer("Нет напоминаний на паузе. Формат: /resume 42")
        return
    await message.answer("⏸ На паузе:\n\n" + render_rows_text(paused, 20, user_tz))


@bot.on.message(text=["/resume <rid>", "/resume@* <rid>"])
async def cmd_resume(message: Message, rid: str = "") -> None:
    try:
        rid_int = int(rid)
        assert rid_int > 0
    except (ValueError, AssertionError):
        await message.answer("Формат: /resume 42")
        return
    reminder = await state.db.get_by_id(rid_int)
    user_tz = state.get_user_tz(message.from_id)
    next_ts = resolve_resume_next_run_utc_ts(reminder, user_tz)
    ok = await state.db.resume_by_id_for_user(message.peer_id, message.from_id, rid_int, next_ts)
    if ok:
        await state.poller_wake.bump()
    await message.answer(
        f"▶️ Напоминание #{rid_int} возобновлено." if ok
        else "Не найдено (или создано не тобой)."
    )

# ═══════════════════════════════════════════════════════════
#  /clone, /info, /export
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/clone <rid>", "/clone@* <rid>"])
async def cmd_clone(message: Message, rid: str = "") -> None:
    try:
        rid_int = int(rid)
        assert rid_int > 0
    except (ValueError, AssertionError):
        await message.answer("Формат: /clone 42")
        return
    orig = await state.db.get_by_id(rid_int)
    if orig is None or orig.user_id != message.from_id:
        await message.answer("Напоминание не найдено или создано не тобой.")
        return
    peer_id = message.peer_id
    user_id = message.from_id
    created = now_utc_ts()
    user_tz = state.get_user_tz(user_id)
    now_local = datetime.now(tz=user_tz)
    try:
        if orig.kind == KIND_ONCE:
            new_id = await state.db.add_once(peer_id, user_id, orig.text,
                max(orig.next_run_utc_ts, now_utc_ts() + 60), created)
        elif orig.kind == KIND_EVERY and orig.interval_seconds:
            new_id = await state.db.add_every(peer_id, user_id, orig.text,
                orig.interval_seconds, now_utc_ts() + orig.interval_seconds, created)
        elif orig.kind == KIND_WEEKDAYS and orig.weekday_time_hhmm:
            t = parse_hhmm(orig.weekday_time_hhmm)
            nxt = next_weekday_occurrence(now_local, t)
            new_id = await state.db.add_weekdays(peer_id, user_id, orig.text,
                orig.weekday_time_hhmm, int(nxt.astimezone(UTC).timestamp()), created)
        elif orig.kind == KIND_WEEKLY and orig.weekday_time_hhmm:
            wd, t = decode_weekly_spec(orig.weekday_time_hhmm)
            nxt = next_weekday_at(now_local, wd, t)
            new_id = await state.db.add_weekly(peer_id, user_id, orig.text,
                orig.weekday_time_hhmm, int(nxt.astimezone(UTC).timestamp()), created)
        elif orig.kind == KIND_MONTHLY and orig.weekday_time_hhmm:
            day, t = decode_monthly_spec(orig.weekday_time_hhmm)
            nxt = next_monthly_at(now_local, day, t)
            new_id = await state.db.add_monthly(peer_id, user_id, orig.text,
                orig.weekday_time_hhmm, int(nxt.astimezone(UTC).timestamp()), created)
        elif orig.kind == KIND_YEARLY and orig.weekday_time_hhmm:
            mo, d, t = decode_yearly_spec(orig.weekday_time_hhmm)
            nxt = next_yearly_at(now_local, mo, d, t)
            new_id = await state.db.add_yearly(peer_id, user_id, orig.text,
                orig.weekday_time_hhmm, int(nxt.astimezone(UTC).timestamp()), created)
        elif orig.kind == KIND_MULTI_WEEKLY and orig.weekday_time_hhmm:
            wds, t = decode_multi_weekly_spec(orig.weekday_time_hhmm)
            nxt = next_multi_weekday_at(now_local, wds, t)
            new_id = await state.db.add_multi_weekly(peer_id, user_id, orig.text,
                orig.weekday_time_hhmm, int(nxt.astimezone(UTC).timestamp()), created)
        else:
            new_id = await state.db.add_once(peer_id, user_id, orig.text,
                max(orig.next_run_utc_ts, now_utc_ts() + 60), created)
    except Exception as e:
        await message.answer(f"Ошибка клонирования: {e}")
        return
    await state.poller_wake.bump()
    await message.answer(
        f"Напоминание #{rid_int} скопировано → #{new_id}.",
        keyboard=make_reminder_actions_keyboard(new_id),
    )


@bot.on.message(text=["/info <rid>", "/info@* <rid>"])
async def cmd_info(message: Message, rid: str = "") -> None:
    try:
        rid_int = int(rid)
    except ValueError:
        await message.answer("Формат: /info 42")
        return
    r = await state.db.get_by_id(rid_int)
    if r is None or r.user_id != message.from_id or r.peer_id != message.peer_id:
        await message.answer("Напоминание не найдено.")
        return
    user_tz = state.get_user_tz(message.from_id)
    status_map = {ENABLED_ACTIVE: "✅ Активно", ENABLED_PAUSED: "⏸ На паузе", ENABLED_DISABLED: "🗑 Удалено"}
    lines = [
        f"📌 Напоминание #{r.id}",
        f"Статус: {status_map.get(r.enabled, str(r.enabled))}",
        f"Тип: {render_kind(r)}",
        f"Текст: {r.text}",
        f"Следующее: {utc_ts_to_local_str(r.next_run_utc_ts, user_tz)}",
        f"Создано: {utc_ts_to_local_str(r.created_at_utc_ts, user_tz)}",
        f"peer_id: {r.peer_id} | user_id: {r.user_id}",
    ]
    if r.interval_seconds:
        lines.append(f"Интервал: {_format_interval(r.interval_seconds)}")
    if r.weekday_time_hhmm:
        lines.append(f"Спецификация: {r.weekday_time_hhmm}")
    await message.answer("\n".join(lines))


@bot.on.message(text=["/export", "/export@*"])
async def cmd_export(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    rows = await state.db.list_all_by_user(message.from_id)
    if not rows:
        await message.answer("Нет активных или приостановленных напоминаний.")
        return
    lines = [f"📋 Экспорт напоминаний ({len(rows)} шт.)", ""]
    for i, r in enumerate(rows, start=1):
        status = "⏸" if r.enabled == ENABLED_PAUSED else "✅"
        lines.append(
            f"{i}. {status} #{r.id} | {render_kind(r)} | "
            f"след: {utc_ts_to_local_str(r.next_run_utc_ts, user_tz)}\n   {r.text}"
        )
    text = "\n".join(lines)
    # Разбиваем на части по 4000 символов (лимит VK — 4096)
    for i in range(0, len(text), 4000):
        await message.answer(text[i:i + 4000])

# ═══════════════════════════════════════════════════════════
#  Счётчик
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/start_timer", "/start_timer@*"])
async def cmd_start_timer(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    state.timers[message.from_id] = datetime.now(tz=user_tz)
    await message.answer("⏱ Счётчик запущен.")


@bot.on.message(text=["/stop_timer", "/stop_timer@*"])
async def cmd_stop_timer(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    started = state.timers.get(message.from_id)
    if started is None:
        await message.answer("Сначала запусти счётчик командой /start_timer")
        return
    delta = datetime.now(tz=user_tz) - started
    await message.answer(f"⏱ Прошло: {format_duration_hm(delta)}")

# ═══════════════════════════════════════════════════════════
#  /cancel — сброс ожидающего ввода
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/cancel", "/cancel@*"])
async def cmd_cancel(message: Message) -> None:
    uid = message.from_id
    was = state.pending_edit.pop(uid, None) or state.pending_snooze.pop(uid, None)
    await message.answer("Ввод отменён." if was else "Нечего отменять.")

# ═══════════════════════════════════════════════════════════
#  Обработчик произвольного текста (edit / snooze flow)
# ═══════════════════════════════════════════════════════════

@bot.on.message()
async def on_text(message: Message) -> None:
    """Обрабатывает ответные сообщения при ожидании ввода (edit/snooze)."""
    user_id = message.from_id
    text_value = (message.text or "").strip()

    # Пропускаем команды — их обработают выше
    if text_value.startswith("/"):
        return

    # ── Ожидание нового текста напоминания (edit flow) ────────────
    pending = state.pending_edit.get(user_id)
    if pending is not None:
        if (now_utc_ts() - pending["at"]) > 300:
            state.pending_edit.pop(user_id, None)
            await message.answer("Время ожидания истекло. Нажми кнопку ещё раз.")
            return
        if not text_value:
            await message.answer("Текст не может быть пустым. Попробуй ещё раз.")
            return
        rid = pending["rid"]
        state.pending_edit.pop(user_id, None)
        ok = await state.db.update_text_by_id_for_user(
            pending["peer_id"], user_id, rid, text_value
        )
        if ok:
            await message.answer(
                f"✅ Текст напоминания #{rid} обновлён:\n{text_value}",
                keyboard=make_reminder_actions_keyboard(rid),
            )
        else:
            await message.answer("Не удалось обновить — напоминание не найдено.")
        return

    # ── Ожидание минут для snooze ─────────────────────────────────
    pending_s = state.pending_snooze.get(user_id)
    if pending_s is not None:
        if (now_utc_ts() - pending_s["at"]) > 300:
            state.pending_snooze.pop(user_id, None)
            await message.answer("Время ожидания истекло. Нажми кнопку ещё раз.")
            return
        if not text_value.isdigit():
            await message.answer("Введи целое число минут, например: 25")
            return
        minutes = int(text_value)
        if minutes <= 0:
            await message.answer("Количество минут должно быть больше нуля.")
            return
        if minutes > 10080:
            await message.answer("Максимум — 10080 минут (7 дней).")
            return
        rid = pending_s["rid"]
        state.pending_snooze.pop(user_id, None)
        ok = await state.db.snooze_by_id_for_user(
            pending_s["peer_id"], user_id, rid, minutes * 60
        )
        if ok:
            await state.poller_wake.bump()
            await message.answer(f"⏱ Напоминание #{rid} отложено на {minutes} мин.")
        else:
            await message.answer("Не удалось отложить — напоминание не найдено.")
        return

# ═══════════════════════════════════════════════════════════
#  Запуск
# ═══════════════════════════════════════════════════════════

async def on_startup() -> None:
    """Инициализация при старте — вызывается внутри loop_wrapper vkbottle."""
    logging.info("VK bot starting…")
    state.db = Db(DB_PATH)
    await state.db.init()
    state.user_tz = await state.db.load_all_user_tz()
    logging.info("DB ready | user_tz loaded (%d entries)", len(state.user_tz))


async def on_shutdown() -> None:
    """Завершение — вызывается при остановке."""
    if state.db is not None:
        await state.db.aclose()
    logging.info("VK bot stopped.")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(LOG_PATH, encoding="utf-8"),
        ],
        force=True,
    )

    bot.loop_wrapper.on_startup.append(on_startup())
    bot.loop_wrapper.on_shutdown.append(on_shutdown())
    bot.loop_wrapper.add_task(poller_loop())
    bot.run_forever()
