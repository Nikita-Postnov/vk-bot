"""
bot/models.py — константы, маппинги и модель данных ReminderRow.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

# ═══════════════════════════════════════════════════════════
#  Пути
# ═══════════════════════════════════════════════════════════

BASE_DIR   = Path(__file__).resolve().parent.parent / "Data"
BASE_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH    = BASE_DIR / "reminders.db"  # legacy (не используется)
SHARED_DB_PATH = __import__("pathlib").Path("/root/telegram_bot/Data/reminders.db")
LOG_PATH   = BASE_DIR / "vk_bot.log"
TOKEN_PATH = BASE_DIR / "vk_token.txt"

# ═══════════════════════════════════════════════════════════
#  Временны́е зоны и параметры планировщика
# ═══════════════════════════════════════════════════════════

DEFAULT_TZ_KEY = "Europe/Moscow"
TZ             = ZoneInfo(DEFAULT_TZ_KEY)
UTC            = ZoneInfo("UTC")

BOT_START_TIME: datetime = datetime.now(tz=UTC)
ALLOWED_USER_ID: int = 508804553
POLL_INTERVAL_SECONDS = 60    # fallback при ошибках (был 10)
IDLE_SLEEP_SECONDS    = 300
MAX_SLEEP_SECONDS     = 3600
DEFAULT_REMINDER_TIME = time(12, 0)

# ═══════════════════════════════════════════════════════════
#  Статусы напоминаний
# ═══════════════════════════════════════════════════════════

ENABLED_DISABLED = 0
ENABLED_ACTIVE   = 1
ENABLED_PAUSED   = 2

# ═══════════════════════════════════════════════════════════
#  Типы напоминаний
# ═══════════════════════════════════════════════════════════

KIND_ONCE         = "once"
KIND_EVERY        = "every"
KIND_WEEKDAYS     = "weekdays"
KIND_WEEKLY       = "weekly"
KIND_MONTHLY      = "monthly"
KIND_YEARLY       = "yearly"
KIND_MULTI_WEEKLY = "multi_weekly"

# ═══════════════════════════════════════════════════════════
#  Регулярные выражения
# ═══════════════════════════════════════════════════════════

RE_DATE                  = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$")
RE_TIME                  = re.compile(r"^\d{2}:\d{2}$")
RE_TIME_HH               = re.compile(r"^\d{1,2}$")
RE_TIME_HHMM             = re.compile(r"^\d{3,4}$")
RE_IN_ENG                = re.compile(r"^(in)$", re.IGNORECASE)
RE_IN_RU                 = re.compile(r"^(через)$", re.IGNORECASE)
RE_TOMORROW              = re.compile(r"^(tomorrow|завтра)$", re.IGNORECASE)
RE_TODAY                 = re.compile(r"^(today|сегодня)$", re.IGNORECASE)
RE_NOW                   = re.compile(r"^(now|сейчас)$", re.IGNORECASE)
RE_EVERY_EN              = re.compile(r"^(every)$", re.IGNORECASE)
RE_EVERY_RU              = re.compile(r"^кажд(ый|ая|ое|ые|ую|ое|е|и)?$", re.IGNORECASE)
RE_WEEKDAY_RU            = re.compile(
    r"^(понедельник|пн|вторник|вт|среда|ср|четверг|чт|пятница|пт|суббота|сб|воскресенье|вс)$",
    re.IGNORECASE,
)
RE_WEEKDAY_EN            = re.compile(
    r"^(monday|mon|tuesday|tue|tues|wednesday|wed|thursday|thu|thur|thurs|friday|fri|saturday|sat|sunday|sun)$",
    re.IGNORECASE,
)
RE_AT_RU                 = re.compile(r"^(в)$", re.IGNORECASE)
RE_AT_EN                 = re.compile(r"^(at)$", re.IGNORECASE)
RE_DAY_AFTER_TOMORROW_RU = re.compile(r"^(послезавтра)$", re.IGNORECASE)
RE_DAY_AFTER_TOMORROW_EN = re.compile(r"^(overmorrow)$", re.IGNORECASE)
RE_HALF_RU               = re.compile(r"^(полчаса|пол-?часа)$", re.IGNORECASE)
RE_HALF_HOUR_EN          = re.compile(r"^(half)$", re.IGNORECASE)
RE_WEEK_RU               = re.compile(r"^(неделю|недели|недель)$", re.IGNORECASE)
RE_WEEK_EN               = re.compile(r"^(week|weeks)$", re.IGNORECASE)
RE_MONTH_UNIT_RU         = re.compile(r"^(месяц|месяца|месяцев)$", re.IGNORECASE)
RE_MONTH_UNIT_EN         = re.compile(r"^(month|months)$", re.IGNORECASE)
RE_ONE_AND_HALF_RU       = re.compile(r"^(полтора)$", re.IGNORECASE)
RE_MONTHLY_RU            = re.compile(r"^числа?$", re.IGNORECASE)
RE_YEARLY_RU             = re.compile(r"^(год|года|лет)$", re.IGNORECASE)
RE_YEARLY_EN             = re.compile(r"^(year|years|yearly|annually)$", re.IGNORECASE)
RE_MULTI_WEEKDAY_RU      = re.compile(
    r"^((?:пн|вт|ср|чт|пт|сб|вс)(?:[,/](?:пн|вт|ср|чт|пт|сб|вс))+)$", re.IGNORECASE,
)
RE_MULTI_WEEKDAY_EN      = re.compile(
    r"^((?:mon|tue|wed|thu|fri|sat|sun)(?:[,/](?:mon|tue|wed|thu|fri|sat|sun))+)$", re.IGNORECASE,
)

# ═══════════════════════════════════════════════════════════
#  Словари
# ═══════════════════════════════════════════════════════════

WEEKDAYS_RU_MAP: dict[str, int] = {
    "понедельник": 0, "пн": 0,
    "вторник": 1,     "вт": 1,
    "среда": 2,       "ср": 2,
    "четверг": 3,     "чт": 3,
    "пятница": 4,     "пт": 4,
    "суббота": 5,     "сб": 5,
    "воскресенье": 6, "вс": 6,
}
WEEKDAYS_EN_MAP: dict[str, int] = {
    "monday": 0,    "mon": 0,
    "tuesday": 1,   "tue": 1,  "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3,  "thu": 3,  "thur": 3, "thurs": 3,
    "friday": 4,    "fri": 4,
    "saturday": 5,  "sat": 5,
    "sunday": 6,    "sun": 6,
}
RU_MONTHS_GEN: dict[int, str] = {
    1: "января",   2: "февраля",  3: "марта",    4: "апреля",
    5: "мая",      6: "июня",     7: "июля",     8: "августа",
    9: "сентября", 10: "октября", 11: "ноября",  12: "декабря",
}
RU_MONTHS_MAP: dict[str, int] = {
    "январь": 1,   "января": 1,   "янв": 1,   "янв.": 1,
    "февраль": 2,  "февраля": 2,  "фев": 2,   "фев.": 2,
    "март": 3,     "марта": 3,    "мар": 3,   "мар.": 3,
    "апрель": 4,   "апреля": 4,   "апр": 4,   "апр.": 4,
    "май": 5,      "мая": 5,
    "июнь": 6,     "июня": 6,     "июн": 6,   "июн.": 6,
    "июль": 7,     "июля": 7,     "июл": 7,   "июл.": 7,
    "август": 8,   "августа": 8,  "авг": 8,   "авг.": 8,
    "сентябрь": 9, "сентября": 9, "сен": 9,   "сен.": 9,  "сент": 9, "сент.": 9,
    "октябрь": 10, "октября": 10, "окт": 10,  "окт.": 10,
    "ноябрь": 11,  "ноября": 11,  "ноя": 11,  "ноя.": 11,
    "декабрь": 12, "декабря": 12, "дек": 12,  "дек.": 12,
}
UNITS_MAP: dict[str, int] = {
    "second": 1,   "seconds": 1,  "sec": 1,  "s": 1,
    "с": 1,        "сек": 1,      "сек.": 1,
    "секунда": 1,  "секунды": 1,  "секунд": 1, "секунду": 1,
    "minute": 60,  "minutes": 60, "min": 60,  "m": 60,
    "м": 60,       "мин": 60,
    "минута": 60,  "минут": 60,   "минуты": 60, "минуту": 60,
    "hour": 3600,  "hours": 3600, "h": 3600,
    "ч": 3600,     "час": 3600,   "часа": 3600, "часов": 3600,
    "day": 86400,  "days": 86400, "d": 86400,
    "д": 86400,    "день": 86400, "дня": 86400, "дней": 86400,
    "week": 604800, "weeks": 604800, "w": 604800,
    "неделя": 604800, "неделю": 604800, "недели": 604800,
    "недель": 604800, "нед": 604800,
}

RU_WD_NAMES = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

# ═══════════════════════════════════════════════════════════
#  Модель строки напоминания
# ═══════════════════════════════════════════════════════════

@dataclass(frozen=True)
class ReminderRow:
    id: int
    peer_id: int        # = vk_peer_id из единой БД
    user_id: int
    text: str
    kind: str
    interval_seconds: Optional[int]
    weekday_time_hhmm: Optional[str]
    next_run_utc_ts: int
    enabled: int
    created_at_utc_ts: int
    source: str = "vk"
    tg_chat_id: Optional[int] = None
    tg_thread_id: Optional[int] = None
