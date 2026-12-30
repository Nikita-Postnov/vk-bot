"""
bot/handlers.py — обработчики команд и callback-кнопок ВКонтакте.

Изменения относительно оригинала:
  • assert заменён на явные проверки ValueError
  • Rate-limiting через state.rate_limiter
  • /del_all требует подтверждения повторной командой в течение 60 сек
"""
from __future__ import annotations
import asyncio

import json
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from vkbottle import EMPTY_KEYBOARD
from vkbottle.bot import Message

from .models import (
    UTC,
    ENABLED_ACTIVE, ENABLED_PAUSED, ENABLED_DISABLED,
    KIND_ONCE, KIND_EVERY, KIND_WEEKDAYS, KIND_WEEKLY,
    KIND_MONTHLY, KIND_YEARLY, KIND_MULTI_WEEKLY,
    RU_MONTHS_GEN, RU_WD_NAMES,
)
from .parsers import (
    parse_hhmm, normalize_time_token,
    encode_weekly_spec, encode_multi_weekly_spec,
    encode_monthly_spec, encode_yearly_spec,
    parse_every_interval_and_text,
    parse_weekly_weekday_time_and_text,
    parse_multi_weekly_time_and_text,
    parse_monthly_day_time_and_text,
    parse_yearly_spec_and_text,
    parse_natural_when_and_text,
    decode_weekly_spec, decode_multi_weekly_spec,
    decode_monthly_spec, decode_yearly_spec,
)
from .schedule_helpers import (
    next_weekday_at, next_weekday_occurrence,
    next_multi_weekday_at, next_monthly_at, next_yearly_at,
)
from .utils import (
    now_utc_ts, utc_ts_to_local_str, _format_interval,
    format_duration_hm, render_kind, render_rows_text,
    resolve_resume_next_run_utc_ts,
    build_date_header_text, build_shop_text, build_today_text, build_upd_text,
)
from .models import BOT_START_TIME, RE_EVERY_EN, RE_EVERY_RU
from .keyboards import make_snooze_keyboard, make_reminder_actions_keyboard, make_resume_keyboard
from .state import state, bot

log = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════
#  Кнопки-события
# ═══════════════════════════════════════════════════════════

@bot.on.message(payload_contains={"action": "snooze"})
async def on_snooze(message: Message) -> None:
    payload = json.loads(message.payload or "{}")
    rid     = int(payload.get("rid",   0))
    delta   = int(payload.get("delta", 600))
    ok = await state.db.snooze_by_id_for_user(message.peer_id, message.from_id, rid, delta)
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




@bot.on.message(payload_contains={"action": "tomorrow"})
async def on_tomorrow(message: Message) -> None:
    payload = json.loads(message.payload or "{}")
    rid     = int(payload.get("rid", 0))
    hour    = int(payload.get("hour", 9))
    user_tz = state.get_user_tz(message.from_id)
    now_local = datetime.now(tz=user_tz)
    tomorrow = now_local.date() + timedelta(days=1)
    from datetime import time as dt_time
    target = datetime.combine(tomorrow, dt_time(hour, 0), tzinfo=user_tz)
    new_ts = int(target.astimezone(ZoneInfo("UTC")).timestamp())
    ok = await state.db._update(
        "UPDATE reminders SET next_run_utc_ts=?, enabled=1 WHERE id=? AND user_id=?;",
        (new_ts, rid, message.from_id),
    )
    if ok:
        await state.poller_wake.bump()
    await message.answer(
        f"📅 Напоминание #{rid} перенесено на завтра {hour}:00." if ok else "Не найдено.",
        keyboard=EMPTY_KEYBOARD,
    )

@bot.on.message(payload_contains={"action": "del"})
async def on_cb_del(message: Message) -> None:
    payload = json.loads(message.payload or "{}")
    rid = int(payload.get("rid", 0))
    _rem_before = await state.db.get_by_id(rid)
    ok  = await state.db.disable_by_id_for_user(message.peer_id, message.from_id, rid)
    if ok and _rem_before:
        from .undo import record as _undo_rec
        _undo_rec(message.from_id, "rem_delete", {"id": rid}, f"#{rid}: {_rem_before.text[:50]}")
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
    ok  = await state.db.pause_by_id_for_user(message.peer_id, message.from_id, rid)
    if ok:
        await state.poller_wake.bump()
    await message.answer(
        f"⏸ Напоминание #{rid} на паузе." if ok else "Не найдено.",
        keyboard=EMPTY_KEYBOARD,
    )


@bot.on.message(payload_contains={"action": "resume"})
async def on_cb_resume(message: Message) -> None:
    payload  = json.loads(message.payload or "{}")
    rid      = int(payload.get("rid", 0))
    reminder = await state.db.get_by_id(rid)
    user_tz  = state.get_user_tz(message.from_id)
    next_ts  = resolve_resume_next_run_utc_ts(reminder, user_tz)
    ok = await state.db.resume_by_id_for_user(message.peer_id, message.from_id, rid, next_ts)
    if ok:
        await state.poller_wake.bump()
    await message.answer(
        f"▶️ Напоминание #{rid} возобновлено." if ok else "Не найдено.",
        keyboard=EMPTY_KEYBOARD,
    )


@bot.on.message(payload_contains={"action": "shift"})
async def on_cb_shift(message: Message) -> None:
    payload = json.loads(message.payload or "{}")
    rid = int(payload.get("rid", 0))
    delta = int(payload.get("delta", 0))
    if delta == 0:
        await message.answer("Некорректный сдвиг.")
        return
    ok = await state.db.shift_by_id_for_user(
        message.peer_id, message.from_id, rid, delta
    )
    if ok:
        await state.poller_wake.bump()
        user_tz = state.get_user_tz(message.from_id)
        r = await state.db.get_by_id(rid)
        if r:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            from .utils import UTC
            dt = datetime.fromtimestamp(r.next_run_utc_ts, tz=UTC).astimezone(ZoneInfo(user_tz))
            from .keyboards import make_reminder_actions_keyboard
            await message.answer(
                f"Новое время: {dt.strftime('%Y-%m-%d %H:%M')}",
                keyboard=make_reminder_actions_keyboard(rid),
            )
        else:
            await message.answer("Время сдвинуто.")
    else:
        await message.answer("Не найдено.")


@bot.on.message(payload_contains={"action": "edit"})
async def on_cb_edit(message: Message) -> None:
    payload = json.loads(message.payload or "{}")
    rid     = int(payload.get("rid", 0))
    user_id = message.from_id
    state.pending_edit[user_id] = {
        "rid":     rid,
        "at":      now_utc_ts(),
        "peer_id": message.peer_id,
    }
    state.pending_snooze.pop(user_id, None)
    await message.answer(
        f"✏️ Отправь новый текст для напоминания #{rid} следующим сообщением.\n"
        "(Или напиши /cancel чтобы отменить)",
        keyboard=EMPTY_KEYBOARD,
    )

# ═══════════════════════════════════════════════════════════
#  /help
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/help", "/help@*"])
async def cmd_help(message: Message) -> None:
    part1 = (
        "📖 СПРАВКА ПО КОМАНДАМ\n"
        "\n"
        "━━━ 🔔 Напоминания ━━━\n"
        "\n"
        "/rem — основная команда:\n"
        "  /rem завтра 09:00 позвонить Ивану\n"
        "  /rem через 30 минут поставить чайник\n"
        "  /rem послезавтра 14:00 встреча\n"
        "  /rem понедельник 09:00 стендап\n"
        "\n"
        "Повторяющиеся:\n"
        "  /rem каждый день 20:00 вечерний обзор\n"
        "  /rem каждые пн,ср,пт 09:00 стендап\n"
        "  /rem_every 2 часа проверить логи\n"
        "  /rem_weekdays 09:00 стендап\n"
        "\n"
        "/remind ближе к вечеру позвонить маме\n"
        "  — AI сам определит дату и время\n"
        "\n"
        "━━━ 📋 Списки и поиск ━━━\n"
        "/list — активные · /list_all — все\n"
        "/next — ближайшие 5 · /next_all — по всем\n"
        "/search встреча — поиск по тексту\n"
        "/today_plan — план на сегодня\n"
        "/week — расписание на неделю\n"
        "/q — создать через кнопки\n"
        "/undo — отменить последнее действие\n"
        "\n"
        "━━━ 🛠 Управление ━━━\n"
        "(число = № из /list, либо реальный #ID)\n"
        "/del 42 — удалить · /del_all — все\n"
        "/pause 42 · /resume 42 — пауза / возобновить\n"
        "/clone 42 — дублировать · /info 42 — подробности\n"
        "/edit 42 завтра 10:00 — изменить время\n"
        "\n"
        "━━━ ⚙️ Настройки ━━━\n"
        "/tz Europe/Moscow — часовой пояс\n"
        "/quieton 23:00 08:00 — тихие часы\n"
        "/quietoff — выключить тихие часы"
    )
    part2 = (
        "━━━ 🤖 AI ━━━\n"
        "\n"
        "/gpt Что такое REST API? — быстрый вопрос\n"
        "/chat — включить режим диалога\n"
        "  (пишешь без /chat, выход: /chat_off)\n"
        "/chat_clear — очистить историю\n"
        "/chat_system Ты senior разработчик\n"
        "/gpt_model — сменить модель\n"
        "\n"
        "/translate Hallo, wie geht es?\n"
        "  — автоопределение → русский\n"
        "/translate en Привет мир — на английский\n"
        "\n"
        "/summarize — резюме (текст или URL)\n"
        "/rewrite текст — 3 варианта переписать\n"
        "/idea подарок девушке — 5 идей\n"
        "/spell привелегия — проверка правописания\n"
        "\n"
        "━━━ 🧪 QA / Тест-дизайн ━━━\n"
        "/bva Возраст: 18..60 — граничные значения\n"
        "/equiv Поле email — классы эквивалентности\n"
        "/pairwise — pairwise-комбинации\n"
        "/testdata Форма регистрации — тестовые данные\n"
        "/bug Кнопка не работает — баг-репорт\n"
        "\n"
        "━━━ 🎤 Голосовые ━━━\n"
        "Голосовое → распознаётся и:\n"
        "  · «напомни завтра...» → напоминание\n"
        "  · «заметка идея...» → заметка\n"
        "  · «погода в Сочи» → погода\n"
        "  · «дайджест» → дайджест\n"
        "  · всё остальное → AI ответ\n"
        "\n"
        "Текст без команды → AI определяет:\n"
        "  заметка / задача / напоминание\n"
        "\n"
        "━━━ 📝 Заметки ━━━\n"
        "/note Идея для проекта #работа — создать\n"
        "/notes — все · /notes #работа — по тегу\n"
        "Номера заметок постоянные и общие для приложений\n"
        "/note_show 5 · /note_find проект\n"
        "/note_edit 5 Новый текст · /note_del 5\n"
        "/note_pin 5 · /note_tags\n"
        "/note_remind 5 09:00 — напоминание из заметки"
    )
    part3 = (
        "━━━ ✅ Задачи ━━━\n"
        "/todo — список · /todo_add Купить молоко\n"
        "/todos_renumber — перенумеровать задачи 1..N\n"
        "/todo_add !Срочный баг — высокий приоритет\n"
        "/todo_done 3 — выполнить · /todo_del 3\n"
        "/todo_lists — все списки\n"
        "\n"
        "━━━ 🎂 Дни рождения ━━━\n"
        "/birthday_add Маша 15.03\n"
        "/birthdays — список\n"
        "/birthday_del Маша · /birthday_edit Маша имя=Мария\n"
        "\n"
        "━━━ 📰 Дайджест ━━━\n"
        "/digest — получить сейчас\n"
        "/digest_on · /digest_off · /digest_time 09:30\n"
        "/digest_status — текущие настройки\n"
        "\n"
        "━━━ 🌤 Погода и курсы ━━━\n"
        "/weather · /weather Сочи\n"
        "/rate USD · /rates · /exchange 100 USD\n"
        "\n"
        "━━━ 🔧 Утилиты ━━━\n"
        "/calc 15% от 50000 — калькулятор\n"
        "/timer 25 — таймер · /timer 1ч30м\n"
        "/random пицца|суши|бургер — случайный выбор\n"
        "/start_timer · /stop_timer — секундомер\n"
        "/export · /export_ics — экспорт данных\n"
        "/game — NP Runner 🎮\n"
        "\n"
        "━━━ 📚 Словарь ━━━\n"
        "/word слово · /words · /words_del ID\n"
        "/word_quiz — тест на запоминание\n"
        "\n"
        "━━━ 📊 UPD и шаблоны ━━━\n"
        "/upd — создать запись\n"
        "/upd_templates · /upd_values\n"
        "/today · /tomorrow · /data · /shop\n"
        "\n"
        "━━━ 🔊 Голос и AI ━━━\n"
        "/tts текст — озвучить текст\n"
        "/voice_set м|ж — сменить голос\n"
        "/code описание — генерация кода\n"
        "/photo_edit описание — генерация изображения\n"
        "\n"
        "━━━ ⚙️ Система ━━━\n"
        "/status · /stats · /backup\n"
        "/server · /uptime · /log · /vklog\n"
        "/ping · /export"
    )
    await message.answer(part1)
    await message.answer(part2)
    await message.answer(part3)

# ═══════════════════════════════════════════════════════════
#  Утилитарные команды
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/today", "/today@*"])
async def cmd_today(message: Message) -> None:
    user_tz   = state.get_user_tz(message.from_id)
    now_local = datetime.now(tz=user_tz)
    await message.answer(build_today_text(now_local))


@bot.on.message(text=["/upd", "/upd@*"])
async def cmd_upd(message: Message) -> None:
    user_tz   = state.get_user_tz(message.from_id)
    now_local = datetime.now(tz=user_tz)
    await message.answer(build_upd_text(now_local))


@bot.on.message(text=["/data", "/data@*"])
async def cmd_data(message: Message) -> None:
    user_tz   = state.get_user_tz(message.from_id)
    now_local = datetime.now(tz=user_tz)
    await message.answer(build_date_header_text(now_local))


@bot.on.message(text=["/shop", "/shop@*"])
async def cmd_shop(message: Message) -> None:
    user_tz   = state.get_user_tz(message.from_id)
    now_local = datetime.now(tz=user_tz)
    await message.answer(build_shop_text(now_local))

# ═══════════════════════════════════════════════════════════
#  /ping, /status
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/ping", "/ping@*"])
async def cmd_ping(message: Message) -> None:
    user_tz   = state.get_user_tz(message.from_id)
    now_local = datetime.now(tz=user_tz)
    now_utc   = datetime.now(tz=UTC)
    now_utc   = datetime.now(tz=UTC)
    import subprocess as _sp
    _raw = _sp.run(["systemctl", "show", "vk_bot", "--property=ActiveEnterTimestamp"],
                   capture_output=True, text=True).stdout.strip()
    _since = _raw.split("=", 1)[-1].strip() if "=" in _raw else "?"
    try:
        _started = datetime.strptime(_since.rsplit(" ", 1)[0], "%a %Y-%m-%d %H:%M:%S")
        _delta = now_local.replace(tzinfo=None) - _started
        _h, _r = divmod(int(_delta.total_seconds()), 3600)
        _up = f"{_h}\u0447 {_r // 60}\u043c"
    except Exception:
        _up = _since
    await message.answer("\n".join([
        "\u2705  OK",
        f"Local: {now_local.strftime('%Y-%m-%d %H:%M:%S')} ({user_tz.key})",
        f"UTC:   {now_utc.strftime('%Y-%m-%d %H:%M:%S')} (UTC)",
        f"Uptime: {_up}",
    ]))

@bot.on.message(text=["/status", "/status@*"])
async def cmd_status(message: Message) -> None:
    try:
        peer_id      = message.peer_id
        count        = await state.db.count_active_by_peer(peer_id)
        count_global = await state.db.count_active_global()
        next_ts      = await state.db.get_next_enabled_run_utc_ts_by_peer(peer_id)
        ts           = now_utc_ts()

        uptime_delta = datetime.now(tz=UTC) - BOT_START_TIME
        total_min    = int(uptime_delta.total_seconds()) // 60
        uptime_h, uptime_m = divmod(total_min, 60)
        uptime_d, uptime_h = divmod(uptime_h, 24)
        if uptime_d > 0:
            uptime_str = f"{uptime_d}д {uptime_h}ч {uptime_m}мин"
        elif uptime_h > 0:
            uptime_str = f"{uptime_h}ч {uptime_m}мин"
        else:
            uptime_str = f"{uptime_m}мин"

        user_tz = state.get_user_tz(message.from_id)
        lines   = [
            "📊 Статус бота",
            "─────────────────",
            f"⏰ Активных в этом чате: {count}",
            f"🌍 Активных всего: {count_global}",
        ]
        if next_ts is not None:
            secs_until = next_ts - ts
            next_dt    = datetime.fromtimestamp(next_ts, tz=UTC).astimezone(user_tz)
            next_str   = (
                f"{next_dt.day:02d} {RU_MONTHS_GEN[next_dt.month]} "
                f"{next_dt.strftime('%H:%M')}"
            )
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
#  /tz
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/tz", "/tz@*", "/tz <tz_key>", "/tz@* <tz_key>"])
async def cmd_tz(message: Message, tz_key: str = "") -> None:
    user_id = message.from_id
    tz_key  = tz_key.strip()
    if not tz_key:
        current   = await state.db.get_user_tz(user_id)
        now_local = datetime.now(tz=ZoneInfo(current))
        await message.answer(
            f"Твой часовой пояс: {current}\n"
            f"Текущее время: {now_local.strftime('%Y-%m-%d %H:%M:%S')}"
        )
        return
    try:
        test_tz = ZoneInfo(tz_key)
        _       = datetime.now(tz=test_tz)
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
#  /rem
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/rem <args>", "/rem@* <args>"])
async def cmd_rem(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return

    peer_id = message.peer_id
    user_id = message.from_id
    created = now_utc_ts()
    user_tz = state.get_user_tz(user_id)
    tokens  = args.strip().split()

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
        # ── Ежегодно ──────────────────────────────────────────
        try:
            mo, day, t, text = parse_yearly_spec_and_text(
                tokens, default_text="", require_text=True,
            )
            now_local  = datetime.now(tz=user_tz)
            next_local = next_yearly_at(now_local, mo, day, t)
            next_utc   = int(next_local.astimezone(UTC).timestamp())
            spec       = encode_yearly_spec(mo, day, t.strftime("%H:%M"))
            rid        = await state.db.add_yearly(peer_id, user_id, text, spec, next_utc, created)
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

        # ── Ежемесячно ────────────────────────────────────────
        try:
            day, t, text = parse_monthly_day_time_and_text(
                tokens, default_text="", require_text=True,
            )
            now_local  = datetime.now(tz=user_tz)
            next_local = next_monthly_at(now_local, day, t)
            next_utc   = int(next_local.astimezone(UTC).timestamp())
            spec       = encode_monthly_spec(day, t.strftime("%H:%M"))
            rid        = await state.db.add_monthly(peer_id, user_id, text, spec, next_utc, created)
            await state.poller_wake.bump()
            await message.answer(
                f"✅ Ежемесячное напоминание #{rid} создано "
                f"(каждое {day}-е число в {t.strftime('%H:%M')}).\n"
                f"Ближайшее: {next_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
                keyboard=make_reminder_actions_keyboard(rid),
            )
            return
        except (ValueError, KeyError):
            pass

        # ── По нескольким дням недели ──────────────────────────
        try:
            weekdays, t, text = parse_multi_weekly_time_and_text(
                tokens, default_text="", require_text=True,
            )
            now_local  = datetime.now(tz=user_tz)
            next_local = next_multi_weekday_at(now_local, weekdays, t)
            next_utc   = int(next_local.astimezone(UTC).timestamp())
            spec       = encode_multi_weekly_spec(weekdays, t.strftime("%H:%M"))
            rid        = await state.db.add_multi_weekly(peer_id, user_id, text, spec, next_utc, created)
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

        # ── По одному дню недели ──────────────────────────────
        try:
            wd, t, text = parse_weekly_weekday_time_and_text(
                tokens, default_text="", require_text=True,
            )
            now_local  = datetime.now(tz=user_tz)
            next_local = next_weekday_at(now_local, wd, t)
            next_utc   = int(next_local.astimezone(UTC).timestamp())
            spec       = encode_weekly_spec(wd, t.strftime("%H:%M"))
            rid        = await state.db.add_weekly(peer_id, user_id, text, spec, next_utc, created)
            await state.poller_wake.bump()
            await message.answer(
                f"✅ Еженедельное напоминание #{rid} создано.\n"
                f"Ближайшее: {next_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
                keyboard=make_reminder_actions_keyboard(rid),
            )
            return
        except (ValueError, KeyError):
            pass

        # ── Интервальное ─────────────────────────────────────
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
            t        = parse_hhmm(anchor_hhmm)
            dt_anc   = datetime.combine(now_local.date(), t, tzinfo=user_tz)
            if dt_anc <= now_local:
                dt_anc += timedelta(days=1)
            next_utc = int(dt_anc.astimezone(UTC).timestamp())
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

    # ── Одноразовое ───────────────────────────────────────────
    try:
        dt_local, text = parse_natural_when_and_text(
            tokens, default_text="", require_text=True, user_tz=user_tz,
        )
        # Fuzzy time hints -> force AI fallback for better accuracy
        _raw_lower = args.strip().lower()
        _fuzzy_hints = ["ближе к", "примерно в", "около", "поздно", "рано утром", "под вечер", "к вечеру", "к обеду", "к утру", "к ночи"]
        if any(h in _raw_lower for h in _fuzzy_hints):
            raise ValueError("fuzzy-time-detected")
    except (ValueError, KeyError):
        # AI fallback
        from .ai_client import ai_parse_reminder
        await message.answer("⏳ Распознаю через AI...")
        try:
            ai_result = await asyncio.wait_for(
                ai_parse_reminder(args.strip(), user_tz.key),
                timeout=18,
            )
        except asyncio.TimeoutError:
            ai_result = None
        if ai_result and "datetime_str" in ai_result and "text" in ai_result:
            try:
                from datetime import datetime as _dt
                dt_local = _dt.fromisoformat(ai_result["datetime_str"])
                if dt_local.tzinfo is None:
                    dt_local = dt_local.replace(tzinfo=user_tz)
                text = ai_result["text"]
                next_utc = int(dt_local.astimezone(UTC).timestamp())
                if next_utc <= now_utc_ts():
                    await message.answer("Указанное время уже прошло.")
                    return
                rid = await state.db.add_once(peer_id, user_id, text, next_utc, created)
                await state.poller_wake.bump()
                await message.answer(
                    f"✅ [AI] Напоминание создано.\n"
                    f"Текст: {text}\n"
                    f"Сработает: {dt_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
                    keyboard=make_reminder_actions_keyboard(rid),
                )
                return
            except Exception:
                pass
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
        # Возможно "2 часа дня" → 02:00 (прошлое) — пробуем AI
        try:
            from .ai_client import ai_parse_reminder
            await message.answer("⏳ Уточняю время через AI...")
            ai_res = await asyncio.wait_for(ai_parse_reminder(args.strip(), user_tz.key), timeout=18)
            if ai_res and "datetime_str" in ai_res and "text" in ai_res:
                from datetime import datetime as _dt
                dt_local = _dt.strptime(ai_res["datetime_str"], "%Y-%m-%d %H:%M").replace(tzinfo=user_tz)
                text = ai_res["text"]
                next_utc = int(dt_local.astimezone(UTC).timestamp())
                if next_utc <= now_utc_ts():
                    await message.answer("Указанное время уже прошло.")
                    return
            else:
                await message.answer("Указанное время уже прошло.")
                return
        except Exception as _e:
            log.warning("ai fallback for past-time failed: %r", _e)
            await message.answer("Указанное время уже прошло.")
            return

    rid = await state.db.add_once(peer_id, user_id, text, next_utc, created)
    from .undo import record as _undo_rec
    _undo_rec(user_id, "rem_create", {"id": rid, "peer_id": peer_id}, f"#{rid}: {text[:50]}")
    await state.poller_wake.bump()
    await message.answer(
        f"✅ Напоминание создано.\n"
        f"Сработает: {dt_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
        keyboard=make_reminder_actions_keyboard(rid),
    )

# ═══════════════════════════════════════════════════════════
#  /rem_every, /rem_weekdays
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/rem_every <args>", "/rem_every@* <args>"])
async def cmd_rem_every(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    tokens  = ["каждые"] + args.strip().split()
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
        t        = parse_hhmm(anchor_hhmm)
        now_local = datetime.now(tz=user_tz)
        dt_anc   = datetime.combine(now_local.date(), t, tzinfo=user_tz)
        if dt_anc <= now_local:
            dt_anc += timedelta(days=1)
        next_utc = int(dt_anc.astimezone(UTC).timestamp())
    else:
        next_utc = now_utc_ts() + sec
    created    = now_utc_ts()
    rid        = await state.db.add_every(peer_id, user_id, text, sec, next_utc, created)
    await state.poller_wake.bump()
    next_local = datetime.fromtimestamp(next_utc, tz=UTC).astimezone(user_tz)
    await message.answer(
        f"✅ Каждые {_format_interval(sec)}.\n"
        f"Ближайшее: {next_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
        keyboard=make_reminder_actions_keyboard(rid),
    )


@bot.on.message(text=["/rem_weekdays <args>", "/rem_weekdays@* <args>"])
async def cmd_rem_weekdays(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    tokens = args.strip().split()
    if len(tokens) < 2:
        await message.answer("Формат: /rem_weekdays HH:MM текст")
        return
    try:
        hhmm = normalize_time_token(tokens[0])
        t    = parse_hhmm(hhmm)
    except ValueError:
        await message.answer("Не удалось распознать время. Формат HH:MM, например 09:00")
        return
    text = " ".join(tokens[1:]).strip()
    if not text:
        await message.answer("Текст напоминания не может быть пустым.")
        return
    peer_id    = message.peer_id
    user_id    = message.from_id
    user_tz    = state.get_user_tz(user_id)
    now_local  = datetime.now(tz=user_tz)
    next_local = next_weekday_occurrence(now_local, t)
    next_utc   = int(next_local.astimezone(UTC).timestamp())
    created    = now_utc_ts()
    rid        = await state.db.add_weekdays(peer_id, user_id, text, hhmm, next_utc, created)
    await state.poller_wake.bump()
    await message.answer(
        f"✅ По будням в {hhmm}.\n"
        f"Ближайшее: {next_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})",
        keyboard=make_reminder_actions_keyboard(rid),
    )

# ═══════════════════════════════════════════════════════════
#  /list, /list_all, /next
# ═══════════════════════════════════════════════════════════


def _filter_birthday_reminders(rows, user_tz):
    """Скрыть birthday-напоминания не текущего месяца."""
    from datetime import datetime
    now_month = datetime.now(tz=user_tz).month
    filtered = []
    for r in rows:
        if "🎂" in r.text or "День рождения" in r.text:
            r_dt = datetime.fromtimestamp(r.next_run_utc_ts, tz=user_tz)
            if r_dt.month != now_month:
                continue
        filtered.append(r)
    return filtered

@bot.on.message(text=["/list", "/list@*", "/remember", "/remember@*"])
async def cmd_list(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    rows    = await state.db.list_enabled_by_peer(message.peer_id)
    rows = _filter_birthday_reminders(rows, user_tz)
    state.set_rem_pos(message.from_id, rows[:30])
    if not rows:
        await message.answer("Активных напоминаний нет.")
        return
    await message.answer("✅ Активные напоминания:\n\n" + render_rows_text(rows, 30, user_tz))


@bot.on.message(text=["/list_all", "/list_all@*", "/remember_all", "/remember_all@*"])
async def cmd_list_all(message: Message) -> None:
    user_tz  = state.get_user_tz(message.from_id)
    all_rows = await state.db.list_all_global(message.from_id)
    active   = _filter_birthday_reminders([r for r in all_rows if r.enabled == 1], user_tz)
    paused   = [r for r in all_rows if r.enabled == 2]
    if not active and not paused:
        await message.answer("Напоминаний нет.")
        return
    parts = []
    combined: list = []
    if active:
        tg_rows = [r for r in active if getattr(r, "source", "vk") == "tg"]
        vk_rows = [r for r in active if getattr(r, "source", "vk") == "vk"]
        if tg_rows:
            parts.append("✅ Активные [TG]:\n" + render_rows_text(tg_rows, 30, user_tz, start=len(combined) + 1))
            combined.extend(tg_rows[:30])
        if vk_rows:
            parts.append("✅ Активные [VK]:\n" + render_rows_text(vk_rows, 30, user_tz, start=len(combined) + 1))
            combined.extend(vk_rows[:30])
    if paused:
        parts.append("⏸ На паузе:\n" + render_rows_text(paused, 30, user_tz, start=len(combined) + 1))
        combined.extend(paused[:30])
    state.set_rem_pos(message.from_id, combined)
    await message.answer("\n\n".join(parts))


@bot.on.message(text=["/next", "/next@*"])
async def cmd_next(message: Message) -> None:
    user_tz = state.get_user_tz(message.from_id)
    rows    = (await state.db.list_enabled_by_peer(message.peer_id))[:5]
    if not rows:
        await message.answer("Активных напоминаний нет.")
        return
    state.set_rem_pos(message.from_id, rows)
    await message.answer("⏰ Ближайшие 5:\n\n" + render_rows_text(rows, 5, user_tz))

# ═══════════════════════════════════════════════════════════
#  /del, /del_all, /pause, /resume
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/del <rid>", "/del@* <rid>"])
async def cmd_del(message: Message, rid: str = "") -> None:
    rid_int = state.resolve_rid(message.from_id, rid)
    if rid_int is None:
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
    """Удаляет все напоминания пользователя — требует двойного подтверждения."""
    user_id    = message.from_id
    now        = now_utc_ts()
    pending_ts = state.pending_del_all.get(user_id)

    if pending_ts is None or (now - pending_ts) > 60:
        # Первый вызов — просим подтверждение
        state.pending_del_all[user_id] = now
        rows = await state.db.list_enabled_by_peer(message.peer_id)
        rows_p = await state.db.list_paused_by_peer(message.peer_id)
        total = len(rows) + len(rows_p)
        await message.answer(
            f"⚠️ Ты собираешься удалить ВСЕ свои напоминания ({total} шт.).\n"
            "Для подтверждения снова отправь /del_all в течение 60 секунд.\n"
            "Это действие необратимо."
        )
        return

    # Второй вызов — выполняем
    state.pending_del_all.pop(user_id, None)
    count = await state.db.disable_all_for_user(message.peer_id, user_id)
    if count > 0:
        await state.poller_wake.bump()
    await message.answer(f"🗑 Удалено напоминаний: {count}")


@bot.on.message(text=["/pause <rid>", "/pause@* <rid>"])
async def cmd_pause(message: Message, rid: str = "") -> None:
    rid_int = state.resolve_rid(message.from_id, rid)
    if rid_int is None:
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
    paused  = await state.db.list_paused_by_peer(message.peer_id)
    if not paused:
        await message.answer("Нет напоминаний на паузе. Формат: /resume 42")
        return
    await message.answer("⏸ На паузе:\n\n" + render_rows_text(paused, 20, user_tz))


@bot.on.message(text=["/resume <rid>", "/resume@* <rid>"])
async def cmd_resume(message: Message, rid: str = "") -> None:
    try:
        rid_int = int(rid)
        if rid_int <= 0:
            raise ValueError("non-positive")
    except ValueError:
        await message.answer("Формат: /resume 42")
        return
    reminder = await state.db.get_by_id(rid_int)
    user_tz  = state.get_user_tz(message.from_id)
    next_ts  = resolve_resume_next_run_utc_ts(reminder, user_tz)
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
        if rid_int <= 0:
            raise ValueError("non-positive")
    except ValueError:
        await message.answer("Формат: /clone 42")
        return
    orig = await state.db.get_by_id(rid_int)
    if orig is None or orig.user_id != message.from_id:
        await message.answer("Напоминание не найдено или создано не тобой.")
        return
    peer_id   = message.peer_id
    user_id   = message.from_id
    created   = now_utc_ts()
    user_tz   = state.get_user_tz(user_id)
    now_local = datetime.now(tz=user_tz)
    try:
        if orig.kind == KIND_ONCE:
            new_id = await state.db.add_once(
                peer_id, user_id, orig.text,
                max(orig.next_run_utc_ts, now_utc_ts() + 60), created,
            )
        elif orig.kind == KIND_EVERY and orig.interval_seconds:
            new_id = await state.db.add_every(
                peer_id, user_id, orig.text,
                orig.interval_seconds, now_utc_ts() + orig.interval_seconds, created,
            )
        elif orig.kind == KIND_WEEKDAYS and orig.weekday_time_hhmm:
            t   = parse_hhmm(orig.weekday_time_hhmm)
            nxt = next_weekday_occurrence(now_local, t)
            new_id = await state.db.add_weekdays(
                peer_id, user_id, orig.text,
                orig.weekday_time_hhmm, int(nxt.astimezone(UTC).timestamp()), created,
            )
        elif orig.kind == KIND_WEEKLY and orig.weekday_time_hhmm:
            wd, t = decode_weekly_spec(orig.weekday_time_hhmm)
            nxt   = next_weekday_at(now_local, wd, t)
            new_id = await state.db.add_weekly(
                peer_id, user_id, orig.text,
                orig.weekday_time_hhmm, int(nxt.astimezone(UTC).timestamp()), created,
            )
        elif orig.kind == KIND_MONTHLY and orig.weekday_time_hhmm:
            day, t = decode_monthly_spec(orig.weekday_time_hhmm)
            nxt    = next_monthly_at(now_local, day, t)
            new_id = await state.db.add_monthly(
                peer_id, user_id, orig.text,
                orig.weekday_time_hhmm, int(nxt.astimezone(UTC).timestamp()), created,
            )
        elif orig.kind == KIND_YEARLY and orig.weekday_time_hhmm:
            mo, d, t = decode_yearly_spec(orig.weekday_time_hhmm)
            nxt      = next_yearly_at(now_local, mo, d, t)
            new_id = await state.db.add_yearly(
                peer_id, user_id, orig.text,
                orig.weekday_time_hhmm, int(nxt.astimezone(UTC).timestamp()), created,
            )
        elif orig.kind == KIND_MULTI_WEEKLY and orig.weekday_time_hhmm:
            wds, t = decode_multi_weekly_spec(orig.weekday_time_hhmm)
            nxt    = next_multi_weekday_at(now_local, wds, t)
            new_id = await state.db.add_multi_weekly(
                peer_id, user_id, orig.text,
                orig.weekday_time_hhmm, int(nxt.astimezone(UTC).timestamp()), created,
            )
        else:
            new_id = await state.db.add_once(
                peer_id, user_id, orig.text,
                max(orig.next_run_utc_ts, now_utc_ts() + 60), created,
            )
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
    rid_int = state.resolve_rid(message.from_id, rid)
    if rid_int is None:
        await message.answer("Формат: /info 42")
        return
    r = await state.db.get_by_id(rid_int)
    if r is None or r.user_id not in state.db._known_uids(message.from_id) or r.peer_id != message.peer_id:
        await message.answer("Напоминание не найдено.")
        return
    user_tz    = state.get_user_tz(message.from_id)
    status_map = {
        ENABLED_ACTIVE:   "✅ Активно",
        ENABLED_PAUSED:   "⏸ На паузе",
        ENABLED_DISABLED: "🗑 Удалено",
    }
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
    rows    = await state.db.list_all_by_user(message.from_id)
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
        await message.answer(text[i : i + 4000])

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



@bot.on.message(text=["/edit <args>", "/edit@* <args>"])
async def cmd_edit_time(message: Message, args: str = "") -> None:
    """Изменить дату/время напоминания: /edit ID 2026-04-01 09:00 или /edit ID завтра 09:00"""
    tokens = args.strip().split(None, 1)
    if len(tokens) < 2 or not tokens[0].isdigit():
        await message.answer(
            "Формат:\n"
            "/edit 42 2026-04-01 09:00\n"
            "/edit 42 завтра 14:00\n"
            "/edit 42 через 2 часа"
        )
        return

    rid = state.resolve_rid(message.from_id, tokens[0])
    if rid is None:
        await message.answer("Неверный № или ID. Сначала /list.")
        return
    time_str = tokens[1].strip()
    user_tz = state.get_user_tz(message.from_id)

    reminder = await state.db.get_by_id(rid)
    if reminder is None or reminder.user_id not in state.db._known_uids(message.from_id):
        await message.answer("Напоминание не найдено или не твоё.")
        return

    # Парсим дату/время
    try:
        from .parsers import parse_natural_when_and_text
        from .models import UTC
        dt_local, _ = parse_natural_when_and_text(
            time_str.split(), default_text=reminder.text, require_text=False, user_tz=user_tz,
        )
        new_ts = int(dt_local.astimezone(UTC).timestamp())
    except (ValueError, KeyError):
        await message.answer("Не удалось распознать дату/время.\nПримеры: 2026-04-01 09:00, завтра 14:00, через 2 часа")
        return

    from .utils import now_utc_ts
    if new_ts <= now_utc_ts():
        await message.answer("Указанное время уже прошло.")
        return

    _uids = state.db._known_uids(message.from_id)
    _ph = ",".join("?" * len(_uids))
    ok = await state.db._update(
        f"UPDATE reminders SET next_run_utc_ts=? WHERE id=? AND user_id IN ({_ph});",
        (new_ts, rid, *_uids),
    )
    if ok:
        await state.poller_wake.bump()
        await message.answer(
            f"✅ Напоминание #{rid} перенесено.\n"
            f"Новое время: {dt_local.strftime('%Y-%m-%d %H:%M')} ({user_tz.key})"
        )
    else:
        await message.answer("Не удалось обновить.")

# ═══════════════════════════════════════════════════════════
#  /undo
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/undo", "/undo@*"])
async def cmd_undo(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    from .undo import pop
    action = pop(message.from_id)
    if not action:
        await message.answer("Нечего отменять (или прошло больше 5 минут).")
        return
    if action.kind == "rem_create":
        rid = action.data["id"]
        ok = await state.db.disable_by_id_for_user(message.peer_id, message.from_id, rid)
        if ok:
            await state.poller_wake.bump()
            await message.answer(f"\u21a9\ufe0f Напоминание #{rid} удалено.\n({action.description})")
        else:
            await message.answer(f"Не удалось отменить #{rid}.")
    elif action.kind == "rem_delete":
        rid = action.data["id"]
        await state.db._update("UPDATE reminders SET enabled=1 WHERE id=? AND user_id=?;", (rid, message.from_id))
        await state.poller_wake.bump()
        await message.answer(f"\u21a9\ufe0f Напоминание #{rid} восстановлено.\n({action.description})")
    else:
        await message.answer(f"Неизвестный тип: {action.kind}")


# ═══════════════════════════════════════════════════════════
#  /quick — быстрое создание напоминания кнопками
# ═══════════════════════════════════════════════════════════

@bot.on.message(text=["/q", "/q@*", "/quick", "/quick@*"])
async def cmd_quick(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    from vkbottle import Keyboard, KeyboardButtonColor, Text
    kb = Keyboard(inline=True)
    kb.add(Text("15 мин", payload={"action": "quick", "delta": 900}), color=KeyboardButtonColor.PRIMARY)
    kb.add(Text("30 мин", payload={"action": "quick", "delta": 1800}), color=KeyboardButtonColor.PRIMARY)
    kb.add(Text("1 час", payload={"action": "quick", "delta": 3600}), color=KeyboardButtonColor.PRIMARY)
    kb.row()
    kb.add(Text("2 часа", payload={"action": "quick", "delta": 7200}), color=KeyboardButtonColor.PRIMARY)
    kb.add(Text("3 часа", payload={"action": "quick", "delta": 10800}), color=KeyboardButtonColor.PRIMARY)
    kb.add(Text("6 часов", payload={"action": "quick", "delta": 21600}), color=KeyboardButtonColor.PRIMARY)
    kb.row()
    kb.add(Text("Завтра 09:00", payload={"action": "quick", "mode": "tomorrow_9"}), color=KeyboardButtonColor.POSITIVE)
    kb.add(Text("Завтра 14:00", payload={"action": "quick", "mode": "tomorrow_14"}), color=KeyboardButtonColor.POSITIVE)
    kb.row()
    kb.add(Text("Через неделю", payload={"action": "quick", "mode": "week"}), color=KeyboardButtonColor.SECONDARY)
    await message.answer("\u26a1 Быстрое напоминание — выбери когда:", keyboard=kb.get_json())


_quick_pending: dict[int, dict] = {}


@bot.on.message(payload_contains={"action": "quick"})
async def on_quick_select(message: Message) -> None:
    payload = json.loads(message.payload or "{}")
    user_id = message.from_id
    user_tz = state.get_user_tz(user_id)
    now_local = datetime.now(tz=user_tz)
    now_ts = int(now_local.astimezone(UTC).timestamp())

    mode = payload.get("mode")
    delta = payload.get("delta", 0)

    if mode == "tomorrow_9":
        t = now_local.replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=1)
        fire_ts = int(t.astimezone(UTC).timestamp())
        label = "завтра в 09:00"
    elif mode == "tomorrow_14":
        t = now_local.replace(hour=14, minute=0, second=0, microsecond=0) + timedelta(days=1)
        fire_ts = int(t.astimezone(UTC).timestamp())
        label = "завтра в 14:00"
    elif mode == "week":
        t = now_local + timedelta(weeks=1)
        fire_ts = int(t.astimezone(UTC).timestamp())
        label = "через неделю"
    elif delta > 0:
        fire_ts = now_ts + delta
        mins = delta // 60
        if mins < 60:
            label = f"через {mins} мин"
        else:
            label = f"через {mins // 60} ч"
    else:
        return

    _quick_pending[user_id] = {
        "fire_ts": fire_ts,
        "label": label,
        "peer_id": message.peer_id,
        "at": now_ts,
    }
    await message.answer(f"\u26a1 Напоминание {label}.\n\nНапиши текст напоминания:")


# on_qa_multiline removed — логика в on_quick_text_catch


@bot.on.message(text="<text>")
async def on_quick_text_catch(message: Message, text: str = "") -> None:
    """Если есть pending quick — создаём напоминание."""
    import logging as _lg
    _lg.getLogger("on_quick_text_catch").info("CALLED | from_id=%s text=%r", message.from_id, (message.text or "")[:50])
    user_id = message.from_id
    pending = _quick_pending.get(user_id)
    if not pending:
        # Нет pending — умный catchall
        text_value = (message.text or "").strip()
        if text_value and not text_value.startswith("/"):
            await _smart_catchall(message, user_id, text_value)
        return
    # Многострочные QA-команды
    if "\n" in (text or ""):
        from bot.gpt_handlers import cmd_bva, cmd_equiv, cmd_testdata, cmd_bug
        _fl = text.split("\n")[0].strip().split()[0].lower() if text else ""
        if _fl == "/bva":
            await cmd_bva(message)
            return
        elif _fl == "/equiv":
            await cmd_equiv(message)
            return
        elif _fl == "/testdata":
            await cmd_testdata(message)
            return
        elif _fl == "/bug":
            await cmd_bug(message)
            return
    if not text or text.startswith("/"):
        return
    # Timeout 5 min
    if now_utc_ts() - pending["at"] > 300:
        _quick_pending.pop(user_id, None)
        return
    _quick_pending.pop(user_id, None)
    rid = await state.db.add_once(
        pending["peer_id"], user_id, text.strip(),
        pending["fire_ts"], now_utc_ts(),
    )
    await state.poller_wake.bump()
    fire_local = datetime.fromtimestamp(pending["fire_ts"], tz=UTC).astimezone(state.get_user_tz(user_id))
    from .keyboards import make_reminder_actions_keyboard
    await message.answer(
        f"\u2705 Напоминание #{rid} создано ({pending['label']}).\n"
        f"Текст: {text.strip()}\n"
        f"Сработает: {fire_local.strftime('%Y-%m-%d %H:%M')}",
        keyboard=make_reminder_actions_keyboard(rid),
    )



async def _smart_catchall(message, user_id: int, text: str) -> None:
    """AI классификация: note/reminder/todo."""
    import logging
    _log = logging.getLogger("smart_catchall")
    _log.info("smart_catchall called | user=%s text=%r", user_id, text[:50])
    import json as _json
    from pathlib import Path as _P

    key_path = _P("/root/telegram_bot/Data/groq_key.txt")
    try:
        key = key_path.read_text(encoding="utf-8").strip()
    except Exception:
        return

    prompt = (
        'Определи тип сообщения. Ответь ТОЛЬКО JSON без пояснений.\n'
        'Правила:\n'
        '- "reminder" — есть время/дата/дедлайн ("напомни", "завтра", "через", "утром")\n'
        '- "todo" — задача/действие без времени ("купить", "сделать", "позвонить")\n'
        '- "note" — всё остальное\n'
        f'Текст: "{text}"\n'
        'Формат: {"type": "note|reminder|todo", "text": "оригинал"}'
    )

    msg_type = "note"
    try:
        _log.info("classifying text...")
        from groq import AsyncGroq
        client = AsyncGroq(api_key=key)
        resp = await client.chat.completions.create(
            model="openai/gpt-oss-120b",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=800, temperature=0.0,
        )
        raw = (resp.choices[0].message.content or "").strip()
        import re as _re
        # gpt-oss (reasoning) может вернуть текст+JSON или ```json обёртку — вытаскиваем последний {...}
        _m = _re.findall(r"\{[^{}]*\}", raw, _re.S)
        result = None
        for _cand in reversed(_m):
            try:
                result = _json.loads(_cand)
                break
            except Exception:
                continue
        # запасной вариант: искать ключевые слова в тексте, если JSON не вышел
        if result is None:
            _low = raw.lower()
            for _t in ("reminder", "todo", "note"):
                if _t in _low:
                    result = {"type": _t}
                    break
        if result and result.get("type") in ("note", "reminder", "todo"):
            msg_type = result["type"]
    except Exception as _e:
        _log.error("classify error: %r", _e)

    _log.info("classified as: %s", msg_type)
    if msg_type == "reminder":
        try:
            from bot.extra_handlers import cmd_remind
            await cmd_remind(message, text)
        except Exception:
            await _save_vk_note(message, user_id, text)
    elif msg_type == "todo":
        try:
            from bot.todo_handlers import cmd_todo_add
            await cmd_todo_add(message, text)
        except Exception:
            await _save_vk_note(message, user_id, text)
    else:
        await _save_vk_note(message, user_id, text)


async def _save_vk_note(message, user_id: int, text: str) -> None:
    """Сохранить как заметку."""
    import json as _json
    from pathlib import Path as _P
    from datetime import datetime

    notes_path = _P("/root/telegram_bot/Data/notes.json")
    try:
        notes = _json.loads(notes_path.read_text(encoding="utf-8"))
    except Exception:
        notes = []

    existing_ids = [n.get("id", 0) for n in notes if isinstance(n.get("id"), int)]
    new_id = max(existing_ids, default=0) + 1
    notes.append({
        "id": new_id,
        "text": text,
        "created_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "tags": [],
        "pinned": False,
        "source": "vk_auto",
        # notes.json общий с TG-ботом: запись без user_id ничья и
        # выпадает из фильтров (инвариант test_notes_invariant).
        "user_id": 507121583,
    })
    notes_path.write_text(_json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")
    preview = text[:60] + ("…" if len(text) > 60 else "")
    await message.answer(f"📝 Заметка:\n{preview}")


async def on_text(message: Message) -> None:
    """Обрабатывает ответные сообщения при ожидании ввода (edit / snooze)."""
    user_id    = message.from_id
    text_value = (message.text or "").strip()

    # Многострочные QA-команды
    from bot.gpt_handlers import cmd_bva, cmd_equiv, cmd_testdata, cmd_bug
    _first_line = text_value.split("\n")[0].strip().split()[0].lower() if text_value else ""
    if "\n" in text_value and _first_line in ("/bva", "/equiv", "/testdata", "/bug"):
        if _first_line == "/bva":
            await cmd_bva(message)
        elif _first_line == "/equiv":
            await cmd_equiv(message)
        elif _first_line == "/testdata":
            await cmd_testdata(message)
        elif _first_line == "/bug":
            await cmd_bug(message)
        return
    # Пропускаем команды — их обработают выше
    if text_value.startswith("/"):
        return

    # ── Ожидание нового текста напоминания (edit flow) ────────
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
        ok  = await state.db.update_text_by_id_for_user(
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

    # ── Ожидание минут для snooze ─────────────────────────────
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
        ok  = await state.db.snooze_by_id_for_user(
            pending_s["peer_id"], user_id, rid, minutes * 60
        )
        if ok:
            await state.poller_wake.bump()
            await message.answer(f"⏱ Напоминание #{rid} отложено на {minutes} мин.")
        else:
            await message.answer("Не удалось отложить — напоминание не найдено.")
        return

# ─── Smart commands (AI-driven delete/edit) ───
from .voice_smart_handlers import cmd_smart_del as _cmd_smart_del, cmd_smart_edit as _cmd_smart_edit


@bot.on.message(text=["/smart_del <args>", "/smart_del@* <args>"])
async def smart_del_handler(message, args: str = ""):
    await _cmd_smart_del(message, args)


@bot.on.message(text=["/smart_edit <args>", "/smart_edit@* <args>"])
async def smart_edit_handler(message, args: str = ""):
    await _cmd_smart_edit(message, args)

