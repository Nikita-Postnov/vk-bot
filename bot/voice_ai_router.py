"""AI-роутер для голосовых команд VK (паритет с TG voice_addon)."""
import json
import logging
import subprocess
import shlex
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("voice_ai_router")
TZ = ZoneInfo("Europe/Moscow")
GROQ_KEY_PATH = "/root/telegram_bot/Data/groq_key.txt"


async def ai_route_command(text: str) -> list[str] | None:
    """Определяет какую команду вызвать. Возвращает список '/cmd args' или None."""
    try:
        key = Path(GROQ_KEY_PATH).read_text("utf-8").strip()
    except Exception as e:
        log.error("groq_key read error: %r", e)
        return None

    now_local = datetime.now(tz=TZ).strftime("%Y-%m-%d %H:%M %A")

    system_prompt = f"""Ты роутер команд бота. Текущее время Москвы: {now_local}.
Возвращай ТОЛЬКО JSON: {{"commands": [{{"command": "...", "args": "..."}}]}} или {{"none": "причина"}}.

Доступные команды:
- rem (создать напоминание): "rem", "напомни через час позвонить"
- list (список напоминаний): "list", "покажи напоминания"
- next (ближайшие): "next"
- today_plan (план на сегодня): "today_plan"
- week (план на неделю): "week"
- del (удалить по ID): "del 123"
- smart_del (удалить по описанию): "smart_del барбершоп"
- smart_edit (изменить напоминание): "smart_edit перенеси барбершоп на 18:00"
- pause / resume (пауза/возобновить ID)
- note (заметка): "note текст заметки"
- notes (список заметок)
- search (поиск): "search ключевое слово"
- todo (список задач) / todo_add / todo_del / todo_done
- birthday_add (добавить ДР): "birthday_add Имя ДД.ММ"
- birthdays (все ДР)
- weather (погода): "weather Москва"
- rate / exchange (курсы валют)
- gpt / ask (вопрос ИИ)
- digest (дайджест)
- translate / rewrite / summarize
- tts (озвучить): "tts текст"
- code (генерация кода): "code напиши скрипт"
- photo_edit (редактировать/генерировать фото)
- timer (таймер): "timer 15"
- calc (калькулятор): "calc 2+2"
- random (случайное): "random 1 100"
- stats / uptime / server / backup
- quieton / quietoff (тихие часы)
- read (озвучка статьи): "read URL"
- youtube / debate / paper (URL)

Multi-action: если фраза содержит несколько действий ("что сегодня и погода") — верни массив из 2+ команд.

Few-shot:
User: "что у меня сегодня и погода"
→ {{"commands": [{{"command": "today_plan", "args": ""}}, {{"command": "weather", "args": "Москва"}}]}}

User: "сделай бэкап и покажи статистику"
→ {{"commands": [{{"command": "backup", "args": ""}}, {{"command": "stats", "args": ""}}]}}

User: "перенеси барбершоп на 15:00"
→ {{"commands": [{{"command": "smart_edit", "args": "перенеси барбершоп на 15:00"}}]}}

User: "удали тренировку"
→ {{"commands": [{{"command": "smart_del", "args": "тренировку"}}]}}

User: "поставь таймер на 15 минут"
→ {{"commands": [{{"command": "timer", "args": "15"}}]}}

User: "какая погода в Питере"
→ {{"commands": [{{"command": "weather", "args": "Санкт-Петербург"}}]}}

User: "напомни через час позвонить маме"
→ {{"commands": [{{"command": "rem", "args": "через час позвонить маме"}}]}}

User: "запиши идею про мобильное приложение"
→ {{"commands": [{{"command": "note", "args": "идея про мобильное приложение"}}]}}

User: "переведи на английский привет"
→ {{"commands": [{{"command": "translate", "args": "привет"}}]}}

User: "Добавь сегодня день рождения Люда" (если сегодня {now_local[:10]})
→ {{"commands": [{{"command": "birthday_add", "args": "Люда DD.MM"}}]}}
ВАЖНО: для birthday_add при словах "сегодня"/"завтра"/"послезавтра" ВСЕГДА вычисли реальную дату DD.MM из now_local выше.

User: "ДР Маша завтра"
→ {{"commands": [{{"command": "birthday_add", "args": "Маша DD.MM"}}]}}

User: "Добавь день рождения Иван 15 марта"
→ {{"commands": [{{"command": "birthday_add", "args": "Иван 15.03"}}]}}

User: "Добавь день рождения папы 1 января 1960"
→ {{"commands": [{{"command": "birthday_add", "args": "папы 01.01.1960"}}]}}

User: "Спроси у ИИ что такое REST API"
→ {{"commands": [{{"command": "gpt", "args": "что такое REST API"}}]}}

User: "Доброе утро как дела"
→ {{"none": "это болтовня, не команда"}}

ВАЖНО: возвращай ТОЛЬКО валидный JSON без markdown-обёртки."""

    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text},
        ],
        "temperature": 0.0,
        "max_tokens": 300,
        "response_format": {"type": "json_object"},
    }

    try:
        proc = subprocess.run(
            [
                "proxychains4", "-q", "curl", "-s",
                "--max-time", "20",
                "https://api.groq.com/openai/v1/chat/completions",
                "-H", f"Authorization: Bearer {key}",
                "-H", "Content-Type: application/json",
                "-d", json.dumps(payload, ensure_ascii=False),
            ],
            capture_output=True, text=True, timeout=25,
        )
        if proc.returncode != 0 or not proc.stdout:
            log.warning("ai_route curl failed: %r", proc.stderr[:200])
            return None
        resp = json.loads(proc.stdout)
        content = resp["choices"][0]["message"]["content"]
        result = json.loads(content)
    except Exception as e:
        log.warning("ai_route error: %r", e)
        return None

    if "none" in result:
        log.info("ai_route | no command | reason=%r", result.get("none"))
        return None

    commands = result.get("commands", [])
    if not commands:
        return None

    out = []
    for c in commands:
        cmd = c.get("command", "").strip()
        args = c.get("args", "").strip()
        if not cmd:
            continue
        out.append(f"/{cmd} {args}".rstrip())
    log.info("ai_route | text=%r | result=%r", text, out)
    return out or None
