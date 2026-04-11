"""
bot/voice_handlers.py — обработка голосовых сообщений.
Скачивает OGG, транскрибирует через Groq Whisper, обрабатывает триггеры.

Триггеры (как в TG-боте):
  "напомни" → /rem
  "заметка" → /note
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile

import aiohttp
from vkbottle.bot import Message

from .data_files import get_groq_key
from .state import state, bot

log = logging.getLogger(__name__)

_WHISPER_URL = "https://api.groq.com/openai/v1/audio/transcriptions"

VOICE_TRIGGERS: dict[str, str] = {
    "напомни": "rem",
    "напомнить": "rem",
    "напоминание": "rem",
    "заметка": "note",
    "запиши": "note",
    "записать": "note",
    "погода": "weather",
    "дайджест": "digest",
    "digest": "digest",
    "список напоминаний": "list",
    "покажи напоминания": "list",
    "ближайшие напоминания": "next",
    "план на сегодня": "today_plan",
    "покажи задачи": "todo",
    "мои задачи": "todo",
    "список задач": "todo",
    "добавь задачу": "todo_add",
    "новая задача": "todo_add",
    "покажи заметки": "notes",
    "мои заметки": "notes",
    "удали заметку": "note_del",
    "удали напоминание": "del",
    "удали задачу": "todo_del",
    "статус": "server",
    "сервер": "server",
    "переведи": "translate",
    "перевод": "translate",
    "перепиши": "rewrite",
    "курс": "rate",
    "курсы": "rate",
}


async def _download_file(url: str, dest: str) -> bool:
    """Скачать файл по URL."""
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                if resp.status != 200:
                    return False
                with open(dest, "wb") as f:
                    f.write(await resp.read())
        return True
    except Exception as e:
        log.warning("download failed: %r", e)
        return False


async def _transcribe_ogg(ogg_path: str) -> str | None:
    """Транскрибировать OGG через Groq Whisper API (proxychains + curl)."""
    key = get_groq_key()
    if not key:
        return None
    cmd = [
        "proxychains4", "-q",
        "curl", "-s",
        "-X", "POST", _WHISPER_URL,
        "-H", f"Authorization: Bearer {key}",
        "-F", f"file=@{ogg_path}",
        "-F", "model=whisper-large-v3",
        "-F", "language=ru",
        "-F", "response_format=json",
        "-F", "prompt=напомни, заметка, дайджест, погода, список, удали, задачи, статус, переведи, перепиши",
        "--max-time", "30",
    ]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=35)
        raw = stdout.decode("utf-8", errors="replace").strip()
        if not raw:
            return None
        data = json.loads(raw)
        return data.get("text", "").strip()
    except Exception as e:
        log.warning("transcribe failed: %r", e)
        return None


def _find_trigger(text: str) -> tuple[str | None, str]:
    """Найти триггер в начале текста. Возвращает (команда, остаток)."""
    lower = text.lower().strip().strip(".-– ")
    for trigger, cmd in VOICE_TRIGGERS.items():
        if lower.startswith(trigger):
            rest = text[len(trigger):].strip().lstrip(",").lstrip(":").strip()
            return cmd, rest
    return None, text


@bot.on.message(attachment="audio_message")
async def on_voice(message: Message) -> None:
    """Обработка голосового сообщения."""
    # Извлечь URL голосового
    audio_url = None
    if message.attachments:
        for att in message.attachments:
            if att.audio_message and att.audio_message.link_ogg:
                audio_url = att.audio_message.link_ogg
                break

    if not audio_url:
        return

    # Скачать во временный файл
    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        ok = await _download_file(audio_url, tmp_path)
        if not ok:
            await message.answer("⚠️ Не удалось скачать голосовое.")
            return

        # Транскрибировать
        text = await _transcribe_ogg(tmp_path)
        if not text:
            await message.answer("⚠️ Не удалось распознать голосовое.")
            return

        await message.answer(f"🎤 Распознано: {text}")

        # Проверить триггеры
        cmd, rest = _find_trigger(text)
        if cmd == "rem" and rest:
            # Эмулируем /rem
            from .parsers import parse_natural_when_and_text
            from .models import UTC
            from .utils import now_utc_ts
            from datetime import datetime

            user_tz = state.get_user_tz(message.from_id)
            try:
                # Fuzzy time -> force AI
                _fuzzy_hints = ["ближе к", "примерно в", "около", "поздно", "рано утром", "под вечер", "к вечеру", "к обеду"]
                if any(h in rest.lower() for h in _fuzzy_hints):
                    raise ValueError("fuzzy-time-detected")
                dt_local, reminder_text = parse_natural_when_and_text(
                    rest.split(), default_text="", require_text=True, user_tz=user_tz,
                )
                next_utc = int(dt_local.astimezone(UTC).timestamp())
                if next_utc <= now_utc_ts():
                    await message.answer("Указанное время уже прошло.")
                    return
                rid = await state.db.add_once(
                    message.peer_id, message.from_id, reminder_text, next_utc, now_utc_ts(),
                )
                await state.poller_wake.bump()
                await message.answer(
                    f"✅ Напоминание #{rid} создано (голосовое).\n"
                    f"Сработает: {dt_local.strftime('%Y-%m-%d %H:%M')}"
                )
            except (ValueError, KeyError):
                # Пробуем AI fallback
                from .ai_client import ai_parse_reminder
                result = await ai_parse_reminder(rest, str(user_tz))
                if result:
                    from datetime import datetime as dt
                    from .models import UTC
                    dt_parsed = dt.fromisoformat(result["datetime_str"])
                    if dt_parsed.tzinfo is None:
                        dt_parsed = dt_parsed.replace(tzinfo=user_tz)
                    next_utc = int(dt_parsed.astimezone(UTC).timestamp())
                    rid = await state.db.add_once(
                        message.peer_id, message.from_id,
                        result["text"], next_utc, now_utc_ts(),
                    )
                    await state.poller_wake.bump()
                    await message.answer(
                        f"✅ Напоминание #{rid} создано (голос+AI).\n"
                        f"Сработает: {dt_parsed.strftime('%Y-%m-%d %H:%M')}"
                    )
                else:
                    await message.answer("Не удалось распознать время в голосовом.")

        elif cmd == "digest":
            log.info("VOICE DIGEST TRIGGERED")
            try:
                from .digest_handlers import _build_digest
                from .format_adapter import split_message as _split
                _dtext = await _build_digest(message.from_id)
                log.info("digest built: %s", _dtext[:80])
                for _part in _split(_dtext):
                    await message.answer(_part)
            except Exception as _e:
                log.error("voice digest error: %r", _e)
                await message.answer(f"⚠️ Ошибка дайджеста: {_e}")
            return
        elif cmd is None:
            # Умный catchall: AI классификация
            import json as _json2
            from pathlib import Path as _P2
            classify_type = "note"
            try:
                _key = _P2("/root/telegram_bot/Data/groq_key.txt").read_text("utf-8").strip()
                _prompt = (
                    'Определи тип. Ответь ТОЛЬКО JSON.\n'
                    '"reminder" — время/дата. "todo" — задача без времени. "note" — остальное.\n'
                    f'Текст: "{text}"\n'
                    '{{"type": "note|reminder|todo"}}'
                )
                from groq import AsyncGroq
                _client = AsyncGroq(api_key=_key)
                _resp = await _client.chat.completions.create(
                    model="llama-3.3-70b-versatile",
                    messages=[{"role": "user", "content": _prompt}],
                    max_tokens=100, temperature=0.0,
                )
                _raw = _resp.choices[0].message.content.strip().strip("`")
                if _raw.startswith("json"): _raw = _raw[4:].strip()
                _res = _json2.loads(_raw)
                if _res.get("type") in ("note", "reminder", "todo"):
                    classify_type = _res["type"]
            except Exception:
                pass

            if classify_type == "reminder":
                from .extra_handlers import cmd_remind
                await cmd_remind(message, text)
            elif classify_type == "todo":
                from .todo_handlers import cmd_todo_add
                await cmd_todo_add(message, text)
            else:
                # Сохранить как заметку
                from .data_files import NOTES_PATH, read_json, write_json, resolve_user_key
                import time as _t
                import re as _re2
                _key2 = resolve_user_key(message.from_id)
                _data = read_json(NOTES_PATH)
                _notes = _data if isinstance(_data, list) else _data.get(_key2, [])
                _nid = max((n.get("id", 0) for n in _notes), default=0) + 1
                _notes.append({"id": _nid, "text": text, "tags": _re2.findall(r"#(\w+)", text), "pinned": False, "ts": int(_t.time())})
                if isinstance(_data, list): write_json(NOTES_PATH, _notes)
                else: _data[_key2] = _notes; write_json(NOTES_PATH, _data)
                await message.answer(f"📝 Заметка #{_nid} (голосовое):\n{text[:60]}")
            return

        elif cmd == "weather":
            import re as _re
            city = _re.sub(r"^в\s+", "", rest, flags=_re.IGNORECASE).strip() if rest else ""
            city = _re.sub(r"[.!?,]+$", "", city).strip()
            if not city:
                city = "Moscow"
            import aiohttp as _aiohttp
            try:
                async with _aiohttp.ClientSession(timeout=_aiohttp.ClientTimeout(total=10)) as s:
                    async with s.get(f"https://wttr.in/{city}?format=4&lang=ru") as resp:
                        if resp.status == 200:
                            weather = (await resp.text()).strip()
                            await message.answer(f"🌤 {weather}")
                        else:
                            await message.answer(f"⚠️ Не удалось получить погоду для {city}")
            except Exception as e:
                await message.answer(f"⚠️ Ошибка: {e}")
            return

        elif cmd == "note" and rest:
            # Эмулируем /note
            from .data_files import NOTES_PATH, read_json, write_json
            import time as _time
            import re

            key = __import__("bot.data_files", fromlist=["resolve_user_key"]).resolve_user_key(message.from_id)
            data = read_json(NOTES_PATH)
            notes = data if isinstance(data, list) else data.get(key, [])
            nid = max((n.get("id", 0) for n in notes), default=0) + 1
            notes.append({
                "id": nid,
                "text": rest,
                "tags": re.findall(r"#(\w+)", rest),
                "pinned": False,
                "ts": int(_time.time()),
            })
            if isinstance(data, list):
                write_json(NOTES_PATH, notes)
            else:
                data[key] = notes
                write_json(NOTES_PATH, data)
            await message.answer(f"📝 Заметка #{nid} сохранена (голосовое).")

    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
