"""
test_parsers.py — unit-тесты для VK bot parsers.
Запуск: cd /root/vk_bot && /root/vk_bot/venv/bin/python -m pytest test_parsers.py -v
"""
from __future__ import annotations
import pytest
from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo
import sys, os
sys.path.insert(0, os.path.dirname(__file__))

TZ = ZoneInfo("Europe/Moscow")

def _now():
    return datetime.now(tz=TZ)

from bot.parsers import (
    parse_hhmm, parse_time_token, parse_multi_weekdays,
    parse_every_interval_and_text, parse_weekly_weekday_time_and_text,
    parse_multi_weekly_time_and_text, parse_monthly_day_time_and_text,
    parse_yearly_spec_and_text, parse_natural_when_and_text,
)

# ── parse_hhmm ───────────────────────────
class TestParseHhmm:
    def test_normal(self):
        assert parse_hhmm("09:30") == time(9, 30)
    def test_midnight(self):
        assert parse_hhmm("00:00") == time(0, 0)
    def test_evening(self):
        assert parse_hhmm("23:59") == time(23, 59)

# ── parse_time_token ─────────────────────
class TestParseTimeToken:
    def test_hhmm(self):
        assert parse_time_token("14:00") == time(14, 0)

# ── parse_multi_weekdays ─────────────────
class TestParseMultiWeekdays:
    def test_mon_wed_fri(self):
        result = parse_multi_weekdays("пн,ср,пт")
        assert sorted(result) == [0, 2, 4]
    def test_single(self):
        result = parse_multi_weekdays("вс")
        assert result == [6]

# ── parse_natural_when_and_text ──────────
class TestParseNaturalOnce:
    def test_iso_date_time(self):
        dt, text = parse_natural_when_and_text(
            ["2026-12-31", "23:59", "Новый", "год"],
            default_text="", require_text=True, user_tz=TZ,
        )
        assert dt.year == 2026 and dt.month == 12 and dt.day == 31
        assert dt.hour == 23 and dt.minute == 59
        assert text == "Новый год"

    def test_through_minutes(self):
        before = _now()
        dt, text = parse_natural_when_and_text(
            ["через", "30", "минут", "тест"],
            default_text="", require_text=True, user_tz=TZ,
        )
        diff = (dt - before).total_seconds()
        assert 1790 < diff < 1810
        assert text == "тест"

    def test_through_hours(self):
        before = _now()
        dt, text = parse_natural_when_and_text(
            ["через", "2", "часа", "встреча"],
            default_text="", require_text=True, user_tz=TZ,
        )
        diff = (dt - _now()).total_seconds()
        assert 7100 < diff < 7300
        assert text == "встреча"

    def test_through_week(self):
        before = _now()
        dt, text = parse_natural_when_and_text(
            ["через", "неделю", "проверка"],
            default_text="", require_text=True, user_tz=TZ,
        )
        diff = (dt - before).total_seconds()
        assert 604700 < diff < 604900
        assert text == "проверка"

    def test_empty_args_raises(self):
        with pytest.raises(ValueError):
            parse_natural_when_and_text(
                [], default_text="", require_text=True, user_tz=TZ,
            )

    def test_default_text_used(self):
        dt, text = parse_natural_when_and_text(
            ["через", "5", "минут"],
            default_text="fallback", require_text=True, user_tz=TZ,
        )
        assert text == "fallback"

# ── parse_every_interval_and_text ────────
class TestParseEveryInterval:
    def test_every_30_minutes(self):
        sec, anchor, text = parse_every_interval_and_text(
            ["каждые", "30", "минут", "пить", "воду"],
            default_text="", require_text=True,
        )
        assert sec == 1800
        assert text == "пить воду"

    def test_every_hour(self):
        sec, anchor, text = parse_every_interval_and_text(
            ["каждый", "час", "разминка"],
            default_text="", require_text=True,
        )
        assert sec == 3600
        assert text == "разминка"

    def test_every_day(self):
        sec, anchor, text = parse_every_interval_and_text(
            ["каждый", "день", "зарядка"],
            default_text="", require_text=True,
        )
        assert sec == 86400
        assert text == "зарядка"

# ── parse_weekly ─────────────────────────
class TestParseWeekly:
    def test_sunday(self):
        wd, t, text = parse_weekly_weekday_time_and_text(
            ["каждое", "воскресенье", "10:00", "уборка"],
            default_text="", require_text=True,
        )
        assert wd == 6
        assert t == time(10, 0)
        assert text == "уборка"

    def test_monday_short(self):
        wd, t, text = parse_weekly_weekday_time_and_text(
            ["каждый", "пн", "09:00", "планёрка"],
            default_text="", require_text=True,
        )
        assert wd == 0
        assert t == time(9, 0)
        assert text == "планёрка"

# ── parse_multi_weekly ───────────────────
class TestParseMultiWeekly:
    def test_mon_wed_fri(self):
        weekdays, t, text = parse_multi_weekly_time_and_text(
            ["каждые", "пн,ср,пт", "09:00", "тренировка"],
            default_text="", require_text=True,
        )
        assert sorted(weekdays) == [0, 2, 4]
        assert t == time(9, 0)
        assert text == "тренировка"

# ── parse_monthly ────────────────────────
class TestParseMonthly:
    def test_15th(self):
        day, t, text = parse_monthly_day_time_and_text(
            ["каждый", "15", "числа", "10:00", "аренда"],
            default_text="", require_text=True,
        )
        assert day == 15
        assert t == time(10, 0)
        assert text == "аренда"

# ── parse_yearly ─────────────────────────
class TestParseYearly:
    def test_new_year(self):
        mo, day, t, text = parse_yearly_spec_and_text(
            ["каждый", "год", "1", "января", "12:00", "Новый", "год"],
            default_text="", require_text=True,
        )
        assert mo == 1 and day == 1
        assert t == time(12, 0)
        assert text == "Новый год"

    def test_march_8(self):
        mo, day, t, text = parse_yearly_spec_and_text(
            ["каждый", "год", "8", "марта", "09:00", "поздравить"],
            default_text="", require_text=True,
        )
        assert mo == 3 and day == 8
        assert t == time(9, 0)
        assert text == "поздравить"
