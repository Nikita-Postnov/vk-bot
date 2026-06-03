"""
bot/utils.py — утилиты времени, форматирование, рендер строк напоминаний,
               шаблоны текстовых сообщений.

Улучшения:
  • Добавлен compute_next_run_utc_ts() — единая точка вычисления следующего запуска.
    Используется и в scheduler.py, и в resolve_resume_next_run_utc_ts().
    Устраняет дублирование большого if/elif блока в двух местах.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Optional
from zoneinfo import ZoneInfo

from .models import (
    UTC, TZ, RU_MONTHS_GEN, RU_WD_NAMES,
    ENABLED_ACTIVE, ENABLED_DISABLED, ENABLED_PAUSED,
    KIND_ONCE, KIND_EVERY, KIND_WEEKDAYS, KIND_WEEKLY,
    KIND_MONTHLY, KIND_YEARLY, KIND_MULTI_WEEKLY,
)

if TYPE_CHECKING:
    from .models import ReminderRow

# ═══════════════════════════════════════════════════════════
#  Время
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
    total_seconds  = max(0, int(delta.total_seconds()))
    total_minutes  = total_seconds // 60
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours}h{minutes:02d}m"


def preview_btn(s: str, max_len: int = 18) -> str:
    t = re.sub(r"\s+", " ", s.strip().replace("\n", " "))
    if not t:
        return "…"
    return t if len(t) <= max_len else t[: max_len - 1] + "…"

# ═══════════════════════════════════════════════════════════
#  Вычисление следующего запуска — единая функция
# ═══════════════════════════════════════════════════════════

def compute_next_run_utc_ts(
    r: "ReminderRow",
    now_local: datetime,
    current_ts: int,
) -> tuple[Optional[int], int]:
    """Вернуть (next_run_utc_ts, новый_статус_enabled) после срабатывания напоминания.

    Для KIND_ONCE возвращает (None, ENABLED_DISABLED).
    Для KIND_EVERY учитывает current_ts, чтобы не назначать прошедшее время.
    Используется в scheduler.py (перепланирование) и
    resolve_resume_next_run_utc_ts() (возобновление паузы).
    """
    from .parsers import (
        parse_hhmm, decode_weekly_spec, decode_monthly_spec,
        decode_yearly_spec, decode_multi_weekly_spec,
    )
    from .schedule_helpers import (
        next_weekday_occurrence, next_weekday_at,
        next_monthly_at, next_yearly_at, next_multi_weekday_at,
    )

    if r.kind == KIND_ONCE:
        return None, ENABLED_DISABLED

    if r.kind == KIND_EVERY and r.interval_seconds:
        next_ts = max(r.next_run_utc_ts + r.interval_seconds, current_ts + 1)
        return next_ts, ENABLED_ACTIVE

    if r.kind == KIND_WEEKDAYS and r.weekday_time_hhmm:
        t   = parse_hhmm(r.weekday_time_hhmm)
        nxt = next_weekday_occurrence(now_local, t)
        return int(nxt.astimezone(UTC).timestamp()), ENABLED_ACTIVE

    if r.kind == KIND_WEEKLY and r.weekday_time_hhmm:
        wd, t = decode_weekly_spec(r.weekday_time_hhmm)
        nxt   = next_weekday_at(now_local, wd, t)
        return int(nxt.astimezone(UTC).timestamp()), ENABLED_ACTIVE

    if r.kind == KIND_MONTHLY and r.weekday_time_hhmm:
        day, t = decode_monthly_spec(r.weekday_time_hhmm)
        nxt    = next_monthly_at(now_local, day, t)
        return int(nxt.astimezone(UTC).timestamp()), ENABLED_ACTIVE

    if r.kind == KIND_YEARLY and r.weekday_time_hhmm:
        mo, d, t = decode_yearly_spec(r.weekday_time_hhmm)
        nxt      = next_yearly_at(now_local, mo, d, t)
        return int(nxt.astimezone(UTC).timestamp()), ENABLED_ACTIVE

    if r.kind == KIND_MULTI_WEEKLY and r.weekday_time_hhmm:
        wds, t = decode_multi_weekly_spec(r.weekday_time_hhmm)
        nxt    = next_multi_weekday_at(now_local, wds, t)
        return int(nxt.astimezone(UTC).timestamp()), ENABLED_ACTIVE

    # Неизвестный тип — отключаем
    return None, ENABLED_DISABLED

# ═══════════════════════════════════════════════════════════
#  Рендер напоминаний
# ═══════════════════════════════════════════════════════════

def render_kind(r: "ReminderRow") -> str:
    if r.kind == KIND_ONCE:
        return "once"
    if r.kind == KIND_EVERY:
        interval_str = _format_interval(r.interval_seconds) if r.interval_seconds else "?"
        return f"каждые {interval_str}"
    if r.kind == KIND_WEEKDAYS:
        return f"будни {r.weekday_time_hhmm}"
    if r.kind == KIND_WEEKLY and r.weekday_time_hhmm:
        from .parsers import decode_weekly_spec
        try:
            wd, t = decode_weekly_spec(r.weekday_time_hhmm)
            return f"еженед {RU_WD_NAMES[wd]} {t.strftime('%H:%M')}"
        except ValueError:
            return f"weekly {r.weekday_time_hhmm}"
    if r.kind == KIND_MONTHLY and r.weekday_time_hhmm:
        from .parsers import decode_monthly_spec
        try:
            day, t = decode_monthly_spec(r.weekday_time_hhmm)
            return f"ежемес {day}-е {t.strftime('%H:%M')}"
        except ValueError:
            return f"monthly {r.weekday_time_hhmm}"
    if r.kind == KIND_YEARLY and r.weekday_time_hhmm:
        from .parsers import decode_yearly_spec
        try:
            month, day, t = decode_yearly_spec(r.weekday_time_hhmm)
            return f"ежегод {day} {RU_MONTHS_GEN.get(month, '?')} {t.strftime('%H:%M')}"
        except ValueError:
            return f"yearly {r.weekday_time_hhmm}"
    if r.kind == KIND_MULTI_WEEKLY and r.weekday_time_hhmm:
        from .parsers import decode_multi_weekly_spec
        try:
            wds, t = decode_multi_weekly_spec(r.weekday_time_hhmm)
            wd_str = ",".join(RU_WD_NAMES[w] for w in wds)
            return f"еженед {wd_str} {t.strftime('%H:%M')}"
        except ValueError:
            return f"multi_weekly {r.weekday_time_hhmm}"
    return r.kind


def render_rows_text(rows: list["ReminderRow"], limit: int, tz: ZoneInfo = TZ, start: int = 1) -> str:
    lines: list[str] = []
    for i, r in enumerate(rows[:limit], start=start):
        status     = "⏸" if r.enabled == ENABLED_PAUSED else "✅"
        clean_text = re.sub(r"\s+", " ", r.text.strip()) or "Без текста"
        lines.append(
            f"{i}) {status} #{r.id} [{utc_ts_to_local_str(r.next_run_utc_ts, tz)}] "
            f"({render_kind(r)})\n   {clean_text}"
        )
    return "\n".join(lines)


def resolve_resume_next_run_utc_ts(reminder: "ReminderRow | None", user_tz: ZoneInfo) -> int:
    """Вычислить корректный next_run при возобновлении паузы.

    Делегирует вычисление compute_next_run_utc_ts().
    Для KIND_EVERY при возобновлении паузы всегда использует «now + interval»,
    а не «last_fire + interval», что более интуитивно.
    """
    if reminder is None:
        return now_utc_ts() + 60

    now_local  = datetime.now(tz=user_tz)
    current_ts = now_utc_ts()

    try:
        if reminder.kind == KIND_ONCE:
            # Одноразовое: если время ещё не прошло — оставить, иначе +60с
            return max(reminder.next_run_utc_ts, current_ts + 60)

        if reminder.kind == KIND_EVERY and reminder.interval_seconds:
            # При возобновлении паузы — отсчёт от текущего момента
            return current_ts + reminder.interval_seconds

        next_ts, _ = compute_next_run_utc_ts(reminder, now_local, current_ts)
        if next_ts is not None:
            return next_ts

    except Exception:
        pass

    return max(reminder.next_run_utc_ts, now_utc_ts() + 60)

# ═══════════════════════════════════════════════════════════
#  Шаблоны текстовых сообщений
# ═══════════════════════════════════════════════════════════

def build_date_header_text(now_local: datetime) -> str:
    return f"═══ {now_local.strftime('%d.%m.%Y')} ═══"


def build_shop_text(now_local: datetime) -> str:
    header = f"═══ {now_local.strftime('%d.%m.%Y')} ═══"
    items  = "\n".join(f"{i}." for i in range(1, 11))
    return f"{header}\n{items}"


def build_today_text(now_local: datetime) -> str:
    date_str = now_local.strftime("%d.%m.%Y")
    return "\n".join([
        date_str, "",
        "До созвона:",
        "1. ", "2. ", "3. ", "4. ", "5. ",
        "",
        "После созвона:",
        "1. ", "2. ", "3. ", "4. ", "5. ",
    ])


def build_upd_text(now_local: datetime) -> str:
    date_str = now_local.strftime("%d.%m.%Y")
    return "\n".join([
        f"UPD {date_str}",
        "База: ",
        "Пользователь проверки: ",
        "Проблема: ",
        "Результат: ",
        "Детали: ",
    ])
