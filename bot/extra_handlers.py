"""
bot/extra_handlers.py — дополнительные команды для паритета с TG-ботом.
calc, random, timer, exchange, tomorrow, today_plan, week,
stats, uptime, quieton/quietoff, next_all, ask, summarize.
"""
from __future__ import annotations
import re, math, random as _random, logging, json, time
from datetime import datetime, timedelta, time as dt_time
from zoneinfo import ZoneInfo
from vkbottle.bot import Message
from .state import bot, state
from .utils import now_utc_ts, render_rows_text, UTC, _format_interval
from .ai_client import groq_complete
from .data_files import TODOS_PATH, read_json, shared_user_key
from .notes_handlers import _load as load_owned_notes

log = logging.getLogger(__name__)

WEEKDAYS_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
MONTHS_RU = {1:"января",2:"февраля",3:"марта",4:"апреля",5:"мая",6:"июня",
             7:"июля",8:"августа",9:"сентября",10:"октября",11:"ноября",12:"декабря"}

# ── /calc ──

def _calc(expr: str) -> str:
    """Безопасный калькулятор."""
    e = expr.lower().strip()
    # "15% от 50000" -> 50000 * 15 / 100
    m = re.match(r"([\d.,]+)\s*%\s*(?:от|of|from)\s*([\d.,]+)", e)
    if m:
        pct = float(m.group(1).replace(",", "."))
        base = float(m.group(2).replace(",", "."))
        result = base * pct / 100
        return f"{expr} = {result:,.2f}"
    # "50000 + 20%" -> 50000 * 1.2
    m2 = re.match(r"([\d.,]+)\s*([+\-])\s*([\d.,]+)\s*%", e)
    if m2:
        base = float(m2.group(1).replace(",", "."))
        op = m2.group(2)
        pct = float(m2.group(3).replace(",", "."))
        if op == "+":
            result = base * (1 + pct / 100)
        else:
            result = base * (1 - pct / 100)
        return f"{expr} = {result:,.2f}"
    # Обычное выражение
    e = e.replace(",", ".").replace("^", "**")
    e = re.sub(r"\b(sqrt|sin|cos|tan|log|abs|round|ceil|floor)\b",
               lambda m: f"math.{m.group(1)}", e)
    e = re.sub(r"\bpi\b", "math.pi", e)
    e = re.sub(r"\be\b", "math.e", e)
    allowed = set("0123456789.+-*/()%** mathsqrtincologabsroundceilfloorpe,")
    if not all(c in allowed or c.isspace() for c in e):
        return "Недопустимые символы в выражении."
    try:
        result = eval(e, {"__builtins__": {}, "math": math}, {})
        if isinstance(result, float) and result == int(result):
            result = int(result)
        return f"{expr} = {result:,}" if isinstance(result, int) else f"{expr} = {result:,.4f}"
    except Exception as ex:
        return f"Ошибка: {ex}"


@bot.on.message(text=["/calc <args>", "/calc@* <args>"])
async def cmd_calc(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    expr = args.strip()
    if not expr:
        await message.answer(
            "Использование: /calc выражение\n\n"
            "Примеры:\n/calc 15% от 50000\n/calc 50000 + 20%\n/calc 1500 * 12\n/calc sqrt(144)"
        )
        return
    await message.answer(f"🧮 {_calc(expr)}")


@bot.on.message(text=["/calc", "/calc@*"])
async def cmd_calc_empty(message: Message) -> None:
    await message.answer(
        "Использование: /calc выражение\n\nПримеры:\n/calc 15% от 50000\n/calc 1500 * 12"
    )


# ── /random ──

@bot.on.message(text=["/random <args>", "/random@* <args>"])
async def cmd_random(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    text = args.strip()
    if not text:
        await message.answer("Использование:\n/random пицца|суши|бургер\n/random да|нет")
        return
    if "|" in text:
        options = [o.strip() for o in text.split("|") if o.strip()]
    elif "," in text:
        options = [o.strip() for o in text.split(",") if o.strip()]
    else:
        options = text.split()
    if len(options) < 2:
        await message.answer("Нужно минимум 2 варианта. Разделяй через | или запятую.")
        return
    choice = _random.choice(options)
    await message.answer(f"🎲 {choice}")


@bot.on.message(text=["/random", "/random@*"])
async def cmd_random_empty(message: Message) -> None:
    await message.answer("Использование:\n/random пицца|суши|бургер\n/random да|нет")


# ── /timer ──

@bot.on.message(text=["/timer <args>", "/timer@* <args>"])
async def cmd_timer(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    text = args.strip().lower()
    if not text:
        await message.answer("Использование:\n/timer 25 — 25 минут\n/timer 1ч30м\n/timer 90")
        return
    text = text.replace("минут","м").replace("минуты","м").replace("мин","м")
    text = text.replace("часов","ч").replace("часа","ч").replace("час","ч")
    text = text.replace("секунд","с").replace("секунды","с").replace("сек","с")
    text = text.replace(" ", "")
    total = 0
    m_h = re.search(r"(\d+)[чh]", text)
    if m_h: total += int(m_h.group(1)) * 3600
    m_m = re.search(r"(\d+)[мm]", text)
    if m_m: total += int(m_m.group(1)) * 60
    m_s = re.search(r"(\d+)[сs]", text)
    if m_s: total += int(m_s.group(1))
    if total == 0 and re.match(r"^\d+$", text):
        total = int(text) * 60
    if total <= 0:
        await message.answer("Не удалось распознать время.")
        return
    # Создаём напоминание через total секунд
    user_tz = state.get_user_tz(message.from_id)
    next_utc = now_utc_ts() + total
    created = now_utc_ts()
    parts = []
    if total >= 3600: parts.append(f"{total // 3600}ч")
    rem = total % 3600
    if rem >= 60: parts.append(f"{rem // 60}м")
    if total % 60: parts.append(f"{total % 60}с")
    label = " ".join(parts) or f"{total}с"
    timer_text = f"⏱ Таймер на {label} — время вышло!"
    rid = await state.db.add_once(
        message.peer_id, message.from_id, timer_text, next_utc, created
    )
    await state.poller_wake.bump()
    dt_local = datetime.fromtimestamp(next_utc, tz=UTC).astimezone(ZoneInfo(user_tz))
    await message.answer(f"⏱ Таймер на {label} запущен.\nСработает в {dt_local.strftime('%H:%M:%S')}")


@bot.on.message(text=["/timer", "/timer@*"])
async def cmd_timer_empty(message: Message) -> None:
    await message.answer("Использование:\n/timer 25 — 25 минут\n/timer 1ч30м\n/timer 90")


# ── /exchange ──

def _get_cbr_rates() -> dict:
    """Получаем курсы ЦБ РФ."""
    import subprocess, xml.etree.ElementTree as ET
    try:
        r = subprocess.run(
            ["curl", "-s", "https://www.cbr.ru/scripts/XML_daily.asp"],
            capture_output=True, text=True, timeout=15
        )
        root = ET.fromstring(r.stdout)
        rates = {}
        for v in root.findall("Valute"):
            code = v.find("CharCode").text
            nominal = float(v.find("Nominal").text.replace(",", "."))
            value = float(v.find("Value").text.replace(",", "."))
            rates[code] = value / nominal
        return rates
    except Exception as e:
        log.warning("CBR rates error: %r", e)
        return {}


@bot.on.message(text=["/exchange <args>", "/exchange@* <args>"])
async def cmd_exchange(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    text = args.strip().upper()
    m = re.match(r"([\d.,]+)\s+([A-Z]{3})(?:\s+([A-Z]{3}))?", text)
    if not m:
        await message.answer(
            "Использование:\n/exchange 100 USD — в рубли\n"
            "/exchange 100 USD EUR — перевод\n/exchange 5000 RUB USD"
        )
        return
    amount = float(m.group(1).replace(",", "."))
    from_cur = m.group(2)
    to_cur = m.group(3) or "RUB"
    rates = _get_cbr_rates()
    if not rates:
        await message.answer("❌ Не удалось получить курсы.")
        return
    if from_cur == "RUB":
        amount_rub = amount
    elif from_cur in rates:
        amount_rub = amount * rates[from_cur]
    else:
        await message.answer(f"❌ Валюта «{from_cur}» не найдена.")
        return
    if to_cur == "RUB":
        result = amount_rub
    elif to_cur in rates:
        result = amount_rub / rates[to_cur]
    else:
        await message.answer(f"❌ Валюта «{to_cur}» не найдена.")
        return
    await message.answer(f"💱 {amount:,.2f} {from_cur} = {result:,.2f} {to_cur}")


@bot.on.message(text=["/exchange", "/exchange@*"])
async def cmd_exchange_empty(message: Message) -> None:
    await message.answer("Использование:\n/exchange 100 USD\n/exchange 100 USD EUR")


# ── /tomorrow ──

@bot.on.message(text=["/tomorrow", "/tomorrow@*"])
async def cmd_tomorrow(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    user_tz = state.get_user_tz(message.from_id)
    tz = ZoneInfo(user_tz)
    tomorrow = datetime.now(tz=tz) + timedelta(days=1)
    weekday = WEEKDAYS_RU[tomorrow.weekday()]
    month = MONTHS_RU[tomorrow.month]
    await message.answer(
        f"📋 {weekday}, {tomorrow.day} {month} {tomorrow.year}\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "До созвона:\n1. \n2. \n3. \n\n"
        "После созвона:\n1. \n2. \n3. "
    )


# ── /today_plan ──

@bot.on.message(text=["/today_plan", "/today_plan@*"])
async def cmd_today_plan(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    user_tz_str = state.get_user_tz(message.from_id)
    tz = ZoneInfo(user_tz_str)
    now = datetime.now(tz=tz)
    # Начало и конец дня
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    start_ts = int(start.astimezone(UTC).timestamp())
    end_ts = int(end.astimezone(UTC).timestamp())
    rows = await state.db.list_enabled_by_peer(message.peer_id)
    today_rows = [r for r in rows if start_ts <= r.next_run_utc_ts < end_ts]
    today_rows.sort(key=lambda r: r.next_run_utc_ts)
    weekday = WEEKDAYS_RU[now.weekday()]
    date_str = now.strftime("%d.%m.%Y")
    lines = [f"📋 План на сегодня — {weekday}, {date_str}", ""]
    if not today_rows:
        lines.append("Напоминаний на сегодня нет 🎉")
    else:
        morning = [r for r in today_rows if datetime.fromtimestamp(r.next_run_utc_ts, tz=UTC).astimezone(tz).hour < 12]
        afternoon = [r for r in today_rows if 12 <= datetime.fromtimestamp(r.next_run_utc_ts, tz=UTC).astimezone(tz).hour < 18]
        evening = [r for r in today_rows if datetime.fromtimestamp(r.next_run_utc_ts, tz=UTC).astimezone(tz).hour >= 18]
        for label, group in [("🌅 Утро:", morning), ("☀️ День:", afternoon), ("🌙 Вечер:", evening)]:
            if group:
                lines.append(label)
                for r in group:
                    dt = datetime.fromtimestamp(r.next_run_utc_ts, tz=UTC).astimezone(tz)
                    lines.append(f"  {dt.strftime('%H:%M')} — {r.text}")
                lines.append("")
        lines.append(f"Всего: {len(today_rows)}")
    await message.answer("\n".join(lines))


# ── /week ──

@bot.on.message(text=["/week", "/week@*"])
async def cmd_week(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    user_tz_str = state.get_user_tz(message.from_id)
    tz = ZoneInfo(user_tz_str)
    now = datetime.now(tz=tz)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=7)
    start_ts = int(start.astimezone(UTC).timestamp())
    end_ts = int(end.astimezone(UTC).timestamp())
    rows = await state.db.list_enabled_by_peer(message.peer_id)
    week_rows = [r for r in rows if start_ts <= r.next_run_utc_ts < end_ts]
    week_rows.sort(key=lambda r: r.next_run_utc_ts)
    lines = [f"📅 Напоминания на неделю ({now.strftime('%d.%m')} — {(now + timedelta(days=6)).strftime('%d.%m')})", ""]
    if not week_rows:
        lines.append("На этой неделе напоминаний нет 🎉")
    else:
        by_day = {}
        for r in week_rows:
            dt = datetime.fromtimestamp(r.next_run_utc_ts, tz=UTC).astimezone(tz)
            key = dt.strftime("%Y-%m-%d")
            by_day.setdefault(key, []).append(r)
        for day_key in sorted(by_day):
            day_rows = by_day[day_key]
            dt = datetime.strptime(day_key, "%Y-%m-%d").replace(tzinfo=tz)
            wd = WEEKDAYS_RU[dt.weekday()]
            month = MONTHS_RU[dt.month]
            is_today = day_key == now.strftime("%Y-%m-%d")
            suffix = " (сегодня)" if is_today else ""
            lines.append(f"── {wd} {dt.day} {month}{suffix} ──")
            for r in day_rows:
                rt = datetime.fromtimestamp(r.next_run_utc_ts, tz=UTC).astimezone(tz)
                lines.append(f"  {rt.strftime('%H:%M')} — {r.text}")
            lines.append("")
        lines.append(f"Всего: {len(week_rows)}")
    await message.answer("\n".join(lines))


# ── /next_all ──

@bot.on.message(text=["/next_all", "/next_all@*"])
async def cmd_next_all(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    user_tz = state.get_user_tz(message.from_id)
    rows = await state.db.list_enabled_by_peer(message.peer_id)
    rows.sort(key=lambda r: r.next_run_utc_ts)
    rows = rows[:5]
    if not rows:
        await message.answer("Активных напоминаний нет.")
        return
    tz = ZoneInfo(user_tz)
    await message.answer("⏰ Ближайшие 5:\n\n" + render_rows_text(rows, 5, tz))


# ── /stats ──

@bot.on.message(text=["/stats", "/stats@*"])
async def cmd_stats(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    active = await state.db.list_enabled_by_peer(message.peer_id)
    paused = await state.db.list_paused_by_peer(message.peer_id)
    notes = load_owned_notes(shared_user_key(message.from_id))
    try:
        with open(TODOS_PATH, encoding="utf-8") as f:
            todos = json.load(f)
        own = todos.get(shared_user_key(message.from_id), {}) if isinstance(todos, dict) else {}
        todo_count = len(own) if isinstance(own, list) else sum(len(v) for v in own.values() if isinstance(v, list)) if isinstance(own, dict) else 0
    except Exception:
        todo_count = 0
    lines = [
        "📊 Статистика",
        "",
        f"Напоминаний активных: {len(active)}",
        f"На паузе: {len(paused)}",
        f"Заметок: {len(notes)}",
        f"Задач: {todo_count}",
    ]
    await message.answer("\n".join(lines))


# ── /uptime ──

@bot.on.message(text=["/uptime", "/uptime@*"])
async def cmd_uptime(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    import subprocess
    try:
        r = subprocess.run(
            ["systemctl", "status", "united_bot", "vk_bot", "--no-pager"],
            capture_output=True, text=True, timeout=5
        )
        lines = []
        for line in r.stdout.splitlines():
            if "Active:" in line or ".service" in line:
                lines.append(line.strip())
        await message.answer("🖥 Статус сервисов:\n\n" + "\n".join(lines))
    except Exception as e:
        await message.answer(f"Ошибка: {e}")


# ── /quieton, /quietoff ──

@bot.on.message(text=["/quieton <args>", "/quieton@* <args>"])
async def cmd_quieton(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    parts = args.strip().split()
    if len(parts) < 2:
        await message.answer("Использование: /quieton 23:00 08:00")
        return
    try:
        from .data_files import QUIET_PATH
        data = {"from": parts[0], "to": parts[1], "enabled": True}
        with open(QUIET_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        await message.answer(f"🔕 Тихие часы включены: {parts[0]} — {parts[1]}")
    except Exception as e:
        await message.answer(f"Ошибка: {e}")


@bot.on.message(text=["/quietoff", "/quietoff@*"])
async def cmd_quietoff(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    try:
        from .data_files import QUIET_PATH
        data = {"enabled": False}
        with open(QUIET_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        await message.answer("🔔 Тихие часы выключены.")
    except Exception as e:
        await message.answer(f"Ошибка: {e}")


# ── /ask ──

@bot.on.message(text=["/ask <args>", "/ask@* <args>"])
async def cmd_ask(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    question = args.strip()
    if not question:
        await message.answer("Использование: /ask вопрос")
        return
    try:
        answer = await groq_complete(question)
        await message.answer(answer[:4000])
    except Exception as e:
        await message.answer(f"Ошибка AI: {e}")


@bot.on.message(text=["/ask", "/ask@*"])
async def cmd_ask_empty(message: Message) -> None:
    await message.answer("Использование: /ask вопрос")


# ── /summarize ──

@bot.on.message(text=["/summarize <args>", "/summarize@* <args>", "/tldr <args>", "/tldr@* <args>"])
async def cmd_summarize(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    text = args.strip()
    if not text:
        await message.answer("Использование:\n/summarize длинный текст\nИли /summarize https://...")
        return
    if text.startswith("http://") or text.startswith("https://"):
        url = text.split()[0]
        await message.answer("⏳ Загружаю страницу...")
        try:
            import aiohttp, re as _re
            headers = {"User-Agent": "Mozilla/5.0"}
            async with aiohttp.ClientSession(headers=headers) as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                    html = await resp.text(errors="ignore")
            html = _re.sub(r"<(script|style)[^>]*>.*?</(script|style)>", "", html, flags=_re.S|_re.I)
            text = _re.sub(r"<[^>]+>", " ", html)
            text = _re.sub(r"[ \t]{2,}", " ", text)
            text = _re.sub(r"\n{3,}", "\n\n", text).strip()[:6000]
            if len(text) < 100:
                await message.answer("❌ Не удалось извлечь текст со страницы.")
                return
        except Exception as e:
            await message.answer(f"❌ Ошибка загрузки: {e}")
            return
    elif len(text) < 100:
        await message.answer("Текст слишком короткий для резюме.")
        return
    prompt = (
        "Сделай краткое резюме на русском. Выдели главную мысль и ключевые факты. "
        f"Максимум 3-5 предложений:\n\n{text[:4000]}"
    )
    try:
        answer = await groq_complete(prompt)
        orig_len = len(text)
        await message.answer(f"📝 Резюме ({orig_len} → {len(answer)} симв.):\n\n{answer[:4000]}")
    except Exception as e:
        await message.answer(f"Ошибка: {e}")


@bot.on.message(text=["/summarize", "/summarize@*", "/tldr", "/tldr@*"])
async def cmd_summarize_empty(message: Message) -> None:
    await message.answer("Использование: /summarize текст")


# ── /note_show ──

@bot.on.message(text=["/note_show <args>", "/note_show@* <args>"])
async def cmd_note_show(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    try:
        note_id = int(args.strip())
    except ValueError:
        await message.answer("Формат: /note_show ID")
        return
    notes = load_owned_notes(shared_user_key(message.from_id))
    note = next((n for n in notes if n.get("id") == note_id), None)
    if not note:
        await message.answer("Заметка не найдена.")
        return
    text = note["text"]
    tags = " ".join(f"#{t}" for t in note.get("tags", []))
    pinned = "📌 " if note.get("pinned") else ""
    created = note.get("created", "?")
    await message.answer(f"{pinned}Заметка #{note_id}\n\n{text}\n\n{tags}\nСоздана: {created}")


# ── /export_ics ──

@bot.on.message(text=["/export_ics <args>", "/export_ics@*", "/export_ics"])
async def cmd_export_ics(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    await message.answer("📅 Экспорт .ics доступен только в Telegram-боте (нужна отправка файлов).")


# ── /upd_templates, /upd_values ──

@bot.on.message(text=["/upd_templates", "/upd_templates@*"])
async def cmd_upd_templates(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    from .data_files import UPD_TEMPLATES_PATH
    try:
        with open(UPD_TEMPLATES_PATH, encoding="utf-8") as f:
            templates = json.load(f)
        if not templates:
            await message.answer("Шаблонов нет.")
            return
        lines = ["📋 UPD-шаблоны:", ""]
        for i, t in enumerate(templates, 1):
            name = t.get("name", f"Шаблон {i}")
            is_default = " ⭐" if t.get("default") else ""
            lines.append(f"{i}. {name}{is_default}")
        await message.answer("\n".join(lines))
    except FileNotFoundError:
        await message.answer("Файл шаблонов не найден.")
    except Exception as e:
        await message.answer(f"Ошибка: {e}")


@bot.on.message(text=["/upd_values", "/upd_values@*"])
async def cmd_upd_values(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    from .data_files import UPD_VALUES_PATH
    try:
        with open(UPD_VALUES_PATH, encoding="utf-8") as f:
            values = json.load(f)
        if not values:
            await message.answer("Сохранённых значений нет.")
            return
        lines = ["📊 UPD-значения:", ""]
        for key, val in values.items():
            lines.append(f"  {key}: {val}")
        await message.answer("\n".join(lines)[:4000])
    except FileNotFoundError:
        await message.answer("Файл значений не найден.")
    except Exception as e:
        await message.answer(f"Ошибка: {e}")


# ─── /remind — AI-парсинг напоминания на естественном языке ───────────────────
_REMIND_SYSTEM = (
    "You are a date/time parser for reminders. The user writes in Russian or English.\n"
    "Current datetime: {now}\nTimezone: {tz}\n\n"
    "Parse the user message and return ONLY valid JSON (no markdown, no backticks):\n"
    '{{"text": "reminder text", "year": YYYY, "month": MM, "day": DD, "hour": HH, "minute": MM}}\n\n'
    "Rules:\n"
    '- "text" is what to remind about, cleaned up in the same language as input\n'
    "- If no time specified, use 09:00\n"
    "- tomorrow/zavtra = next day\n"
    "- cherez X chasov = add X hours to current time\n"
    "- cherez X minut = add X minutes\n"
    "- weekday mentioned = next occurrence\n"
    "- vecherom/evening = 19:00, utrom/morning = 09:00, v obed/lunch = 13:00\n"
    "- All dates must be in the future\n"
    "- Return ONLY JSON, nothing else"
)

@bot.on.message(text=["/remind", "/remind@*"])
async def cmd_remind_empty(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    await message.answer(
        "Использование: /remind текст\n\n"
        "Примеры:\n"
        "/remind завтра в 9 позвонить маме\n"
        "/remind через 2 часа проверить почту\n"
        "/remind в пятницу вечером купить продукты"
    )

@bot.on.message(text=["/remind <args>", "/remind@* <args>"])
async def cmd_remind(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    args = args.strip()
    if not args:
        await cmd_remind_empty(message)
        return
    _tz = state.get_user_tz(message.from_id)
    if isinstance(_tz, str):
        user_tz = ZoneInfo(_tz)
        user_tz_str = _tz
    else:
        user_tz = _tz
        user_tz_str = str(_tz)
    now_local = datetime.now(tz=user_tz)
    system = _REMIND_SYSTEM.format(
        now=now_local.strftime("%Y-%m-%d %H:%M %A"), tz=user_tz_str
    )
    try:
        raw = await groq_complete(args, system=system, max_tokens=200, temperature=0)
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0]
        data = json.loads(raw)
        text = data["text"]
        dt_local = datetime(
            year=data["year"], month=data["month"], day=data["day"],
            hour=data["hour"], minute=data["minute"], tzinfo=user_tz
        )
        if dt_local <= now_local:
            dt_local += timedelta(days=1)
        dt_utc_ts = int(dt_local.astimezone(UTC).timestamp())
        created = now_utc_ts()
        rid = await state.db.add_once(
            message.peer_id, message.from_id, text,
            dt_utc_ts, created
        )
        await state.poller_wake.bump()
        dt_display = dt_local.strftime("%d.%m.%Y %H:%M")
        await message.answer(f"✅ Напоминание #{rid}:\n{dt_display} ({user_tz_str})\n{text}")
    except json.JSONDecodeError:
        await message.answer(
            "Не удалось распознать. Попробуйте:\n"
            "/remind завтра в 9 позвонить маме\n\n"
            "Или используйте /rem для точного формата."
        )
    except Exception as e:
        logging.exception("cmd_remind error: %r", e)
        await message.answer(f"Ошибка: {e}")


# ─── /note_remind — напоминание из заметки ───────────────────────────────────
@bot.on.message(text=["/note_remind", "/note_remind@*"])
async def cmd_note_remind_empty(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    await message.answer(
        "Использование:\n"
        "/note_remind 5 09:00 — завтра в 09:00\n"
        "/note_remind 5 09:00 2026-04-01"
    )

@bot.on.message(text=["/note_remind <args>", "/note_remind@* <args>"])
async def cmd_note_remind(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    parts = args.strip().split()
    if len(parts) < 2:
        await cmd_note_remind_empty(message)
        return
    try:
        note_id = int(parts[0])
    except ValueError:
        await message.answer("ID должен быть числом.")
        return
    notes = load_owned_notes(shared_user_key(message.from_id))
    note = next((n for n in notes if n.get("id") == note_id), None)
    if not note:
        await message.answer(f"Заметка #{note_id} не найдена.")
        return
    rem_text = " ".join(parts[1:]) + " " + note["text"]
    # Переиспользуем cmd_rem
    from .handlers import cmd_rem
    message.text = f"/rem {rem_text}"
    await cmd_rem(message, rem_text)


# ─── /upd_del_template — удаление шаблона /upd ──────────────────────────────
@bot.on.message(text=["/upd_del_template", "/upd_del_template@*"])
async def cmd_upd_del_template_empty(message: Message) -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    await message.answer("Использование: /upd_del_template Название")

@bot.on.message(text=["/upd_del_template <args>", "/upd_del_template@* <args>"])
async def cmd_upd_del_template(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    name = args.strip()
    if not name:
        await cmd_upd_del_template_empty(message)
        return
    if name == "Основной":
        await message.answer("❌ Основной шаблон нельзя удалить.")
        return
    from .data_files import UPD_TEMPLATES_PATH
    try:
        with open(UPD_TEMPLATES_PATH, encoding="utf-8") as f:
            templates = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        templates = []
    before = len(templates)
    templates = [t for t in templates if t.get("name") != name]
    if len(templates) == before:
        await message.answer(f"Шаблон «{name}» не найден.")
        return
    with open(UPD_TEMPLATES_PATH, "w", encoding="utf-8") as f:
        json.dump(templates, f, ensure_ascii=False, indent=2)
    await message.answer(f"🗑 Шаблон «{name}» удалён.")
