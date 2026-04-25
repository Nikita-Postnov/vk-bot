"""
bot/parsers.py — нормализаторы, парсеры времени/дат, encode/decode спецификаций.
"""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from .models import (
    TZ, DEFAULT_REMINDER_TIME,
    RE_DATE, RE_TIME, RE_TIME_HH, RE_TIME_HHMM,
    RE_IN_ENG, RE_IN_RU, RE_TOMORROW, RE_TODAY, RE_NOW,
    RE_EVERY_EN, RE_EVERY_RU,
    RE_WEEKDAY_RU, RE_WEEKDAY_EN,
    RE_AT_RU, RE_AT_EN,
    RE_DAY_AFTER_TOMORROW_RU, RE_DAY_AFTER_TOMORROW_EN,
    RE_HALF_RU, RE_HALF_HOUR_EN,
    RE_WEEK_RU, RE_WEEK_EN,
    RE_MONTH_UNIT_RU, RE_MONTH_UNIT_EN,
    RE_ONE_AND_HALF_RU, RE_MONTHLY_RU,
    RE_YEARLY_RU, RE_YEARLY_EN,
    RE_MULTI_WEEKDAY_RU, RE_MULTI_WEEKDAY_EN,
    WEEKDAYS_RU_MAP, WEEKDAYS_EN_MAP,
    RU_MONTHS_MAP, UNITS_MAP,
)
from .schedule_helpers import (
    next_weekday_at, next_weekday_occurrence, next_multi_weekday_at,
)

# ═══════════════════════════════════════════════════════════
#  Нормализаторы токенов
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
    parts  = re.split(r"[,/]", token.strip().lower())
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
    m   = RU_MONTHS_MAP.get(key)
    if m is None:
        raise ValueError("month")
    return int(m)


def normalize_args_optional_at(args: list[str]) -> list[str]:
    if not args:
        return args
    out      = list(args)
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
    day   = int(day_s)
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
#  Encode / Decode спецификаций
# ═══════════════════════════════════════════════════════════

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
#  Парсеры команд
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
            anchor_hhmm  = normalize_time_token(text_tokens[0])
            text_tokens  = text_tokens[1:]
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
        hhmm        = normalize_time_token(args[2])
        t           = parse_hhmm(hhmm)
        text_tokens = args[3:]
    else:
        t           = DEFAULT_REMINDER_TIME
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
        hhmm        = normalize_time_token(args[2])
        t           = parse_hhmm(hhmm)
        text_tokens = args[3:]
    else:
        t           = DEFAULT_REMINDER_TIME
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
        t    = parse_hhmm(hhmm)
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
    day   = int(args[idx]);  idx += 1
    month = month_number_from_ru(args[idx]); idx += 1
    if idx < len(args) and _looks_like_time_token(args[idx]):
        hhmm = normalize_time_token(args[idx])
        t    = parse_hhmm(hhmm)
        idx += 1
    else:
        t = DEFAULT_REMINDER_TIME
    text = " ".join(args[idx:]).strip() or default_text.strip()
    if require_text and not text:
        raise ValueError("text")
    return month, day, t, text


def _convert_colloquial_time(args: list[str]) -> list[str]:
    """Преобразует разговорное время в HH:MM.
    Примеры:
      "2 часа дня" → "14:00"
      "7 вечера" → "19:00"
      "9 утра" → "09:00"
      "11 ночи" → "23:00"
      "2 часа дня" → "14:00"
      "в два часа дня" → "в 14:00"
    """
    if not args:
        return args
    text = " ".join(args)
    import re as _re
    NUMBER_WORDS = {
        "один": 1, "одного": 1, "одну": 1,
        "два": 2, "две": 2, "двух": 2,
        "три": 3, "трёх": 3, "трех": 3,
        "четыре": 4, "четырех": 4, "четырёх": 4,
        "пять": 5, "пяти": 5,
        "шесть": 6, "шести": 6,
        "семь": 7, "семи": 7,
        "восемь": 8, "восьми": 8,
        "девять": 9, "девяти": 9,
        "десять": 10, "десяти": 10,
        "одиннадцать": 11, "одиннадцати": 11,
        "двенадцать": 12, "двенадцати": 12,
    }
    PERIOD_SHIFT = {
        "утра": lambda h: h if h < 12 else h - 12,
        "дня": lambda h: h + 12 if h < 12 else h,
        "вечера": lambda h: h + 12 if h < 12 else h,
        "ночи": lambda h: h + 12 if 0 < h < 6 else (0 if h == 12 else h),
    }
    # Паттерн: (число/слово) [час/часа/часов] (утра/дня/вечера/ночи)
    num_pattern = r"(\d{1,2}|" + "|".join(NUMBER_WORDS.keys()) + r")"
    pattern = _re.compile(
        num_pattern + r"\s*(?:час|часа|часов|часу)?\s+(утра|дня|вечера|ночи)\b",
        _re.IGNORECASE
    )
    def _repl(m):
        num_token = m.group(1).lower()
        period = m.group(2).lower()
        try:
            hour = int(num_token) if num_token.isdigit() else NUMBER_WORDS.get(num_token)
        except Exception:
            return m.group(0)
        if hour is None or not (0 <= hour <= 23):
            return m.group(0)
        new_hour = PERIOD_SHIFT[period](hour)
        return f"{new_hour:02d}:00"
    new_text = pattern.sub(_repl, text)
    return new_text.split()


def parse_natural_when_and_text(
    args: list[str], *, default_text: str, require_text: bool, user_tz: ZoneInfo = TZ,
) -> tuple[datetime, str]:
    if not args:
        raise ValueError("args")
    args      = normalize_args_optional_at(args)
    args      = _convert_colloquial_time(args)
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
            t        = parse_hhmm(normalize_time_token(args[1]))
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
                explicit_year         = True
                after_year            = args[3:]
            else:
                year_s        = None
                explicit_year = False
                after_year    = args[2:]
            if after_year and _looks_like_time_token(after_year[0]):
                t = parse_hhmm(normalize_time_token(after_year[0]))
                year, month, day, _ = parse_ru_day_month_year(args[0], args[1], year_s, user_tz)
                dt_local = datetime(year, month, day, t.hour, t.minute, tzinfo=user_tz)
                if not explicit_year and dt_local <= now_local:
                    dt_local = dt_local.replace(year=dt_local.year + 1)
                return _finalize(dt_local, after_year[1:])
            year, month, day, _ = parse_ru_day_month_year(args[0], args[1], year_s, user_tz)
            dt_local = datetime(
                year, month, day,
                DEFAULT_REMINDER_TIME.hour, DEFAULT_REMINDER_TIME.minute,
                tzinfo=user_tz,
            )
            if not explicit_year and dt_local <= now_local:
                dt_local = dt_local.replace(year=dt_local.year + 1)
            return _finalize(dt_local, after_year)

    # RE_NOW проверяется ДО парсинга времени — иначе parse_time_token бросит ValueError
    # и при t=None мы всё равно упадём в raise, минуя этот блок в некоторых путях.
    if len(args) >= 1 and RE_NOW.match(args[0]):
        return _finalize(now_local + timedelta(minutes=1), args[1:])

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

    raise ValueError("format")
