"""
bot/schedule_helpers.py — функции вычисления следующей даты для каждого типа напоминания.
"""
from __future__ import annotations

import calendar
from datetime import datetime, time, timedelta
from typing import Optional

from .models import TZ


def next_weekday_at(now_local: datetime, target_weekday: int, target_t: time) -> datetime:
    tz         = now_local.tzinfo or TZ
    base       = datetime.combine(now_local.date(), target_t, tzinfo=tz)
    days_ahead = (int(target_weekday) - int(now_local.weekday())) % 7
    candidate  = base + timedelta(days=days_ahead)
    if candidate <= now_local:
        candidate += timedelta(days=7)
    return candidate


def next_weekday_occurrence(now_local: datetime, target_t: time) -> datetime:
    tz        = now_local.tzinfo or TZ
    base      = datetime.combine(now_local.date(), target_t, tzinfo=tz)
    candidate = base if base > now_local else base + timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def next_multi_weekday_at(now_local: datetime, weekdays: list[int], target_t: time) -> datetime:
    tz   = now_local.tzinfo or TZ
    best: Optional[datetime] = None
    for wd in weekdays:
        candidate = next_weekday_at(now_local, wd, target_t)
        if best is None or candidate < best:
            best = candidate
    if best is None:
        raise ValueError("next_multi_weekday_at: пустой список дней недели")
    return best


def next_monthly_at(now_local: datetime, day_of_month: int, target_t: time) -> datetime:
    tz    = now_local.tzinfo or TZ
    year  = now_local.year
    month = now_local.month
    for _ in range(13):
        max_day    = calendar.monthrange(year, month)[1]
        actual_day = min(day_of_month, max_day)
        candidate  = datetime(year, month, actual_day, target_t.hour, target_t.minute, tzinfo=tz)
        if candidate > now_local:
            return candidate
        month += 1
        if month > 12:
            month = 1
            year += 1
    raise ValueError("monthly: не удалось найти следующее вхождение")


def next_yearly_at(now_local: datetime, month: int, day: int, target_t: time) -> datetime:
    tz   = now_local.tzinfo or TZ
    year = now_local.year
    for _ in range(5):
        max_day    = calendar.monthrange(year, month)[1]
        actual_day = min(day, max_day)
        candidate  = datetime(year, month, actual_day, target_t.hour, target_t.minute, tzinfo=tz)
        if candidate > now_local:
            return candidate
        year += 1
    raise ValueError("yearly: не удалось найти следующее вхождение")
