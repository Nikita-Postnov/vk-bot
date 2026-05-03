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
    # Напоминания
    "напомни": "rem",
    "напомнить": "rem",
    "напоминание": "rem",
    "не забудь": "rem",
    "скажи мне": "rem",
    "напомнишь": "rem",
    "список напоминаний": "list",
    "покажи напоминания": "list",
    "все напоминания": "list_all",
    "ближайшие напоминания": "next",
    "план на сегодня": "today_plan",
    "план на неделю": "week",
    "удали напоминание": "del",
    "удалить напоминание": "del",
    # Заметки
    "заметка": "note",
    "запиши": "note",
    "записать": "note",
    "запомни": "note",
    "сохрани": "note",
    "покажи заметки": "notes",
    "мои заметки": "notes",
    "все заметки": "notes",
    "удали заметку": "note_del",
    "удалить заметку": "note_del",
    "найди заметку": "note_find",
    # Задачи
    "покажи задачи": "todo",
    "мои задачи": "todo",
    "список задач": "todo",
    "добавь задачу": "todo_add",
    "новая задача": "todo_add",
    "удали задачу": "todo_del",
    "выполни задачу": "todo_done",
    "задача готова": "todo_done",
    "выполнено": "todo_done",
    "готово": "todo_done",
    # Погода, курсы, дайджест
    "погода": "weather",
    "дайджест": "digest",
    "digest": "digest",
    "курс": "rate",
    "курсы": "rate",
    "конвертируй": "exchange",
    "обменяй": "exchange",
    # AI
    "переведи": "translate",
    "перевод": "translate",
    "перепиши": "rewrite",
    "переписать": "rewrite",
    "резюме": "summarize",
    "суммаризируй": "summarize",
    "спроси": "ask",
    # Утилиты
    "таймер": "timer",
    "поставь таймер": "timer",
    "засеки": "timer",
    "рассчитай": "calc",
    "посчитай": "calc",
    "вычисли": "calc",
    "случайный выбор": "random",
    "выбери случайно": "random",
    # Голос и медиа
    "озвучь": "tts",
    "скажи голосом": "tts",
    "произнеси": "tts",
    "сгенерируй код": "code",
    "напиши код": "code",
    "сгенерируй картинку": "photo_edit",
    "нарисуй": "photo_edit",
    "нарисую": "photo_edit",
    "рисуй": "photo_edit",
    "на рисуй": "photo_edit",
    "на рисую": "photo_edit",
    # Дни рождения
    "день рождения": "birthday_add",
    "дни рождения": "birthdays",
    "все дни рождения": "birthdays",
    # Словарь
    "словарь": "words",
    "мои слова": "words",
    "новое слово": "word",
    "добавь слово": "word",
    # Система
    "статус": "server",
    "сервер": "server",
    "статистика": "stats",
    "uptime": "uptime",
    "аптайм": "uptime",
    "бэкап": "backup",
    "сделай бэкап": "backup",
    # Тихие часы
    "тихие часы": "quieton",
    "включи тихие часы": "quieton",
    "отключи тихие часы": "quietoff",
}


# Маппинг команд голосового диспетчера → (модуль, функция)
COMMAND_MAP: dict[str, tuple[str, str]] = {
    "list": ("bot.handlers", "cmd_list"),
    "list_all": ("bot.handlers", "cmd_list_all"),
    "next": ("bot.extra_handlers", "cmd_next_all"),
    "today_plan": ("bot.extra_handlers", "cmd_today_plan"),
    "week": ("bot.extra_handlers", "cmd_week"),
    "del": ("bot.handlers", "cmd_del"),
    "notes": ("bot.notes_handlers", "cmd_notes"),
    "note_del": ("bot.notes_handlers", "cmd_note_del"),
    "note_find": ("bot.notes_handlers", "cmd_note_find"),
    "todo": ("bot.todo_handlers", "cmd_todo"),
    "todo_add": ("bot.todo_handlers", "cmd_todo_add"),
    "todo_del": ("bot.todo_handlers", "cmd_todo_del"),
    "todo_done": ("bot.todo_handlers", "cmd_todo_done"),
    "rate": ("bot.info_handlers", "cmd_rate"),
    "exchange": ("bot.extra_handlers", "cmd_exchange"),
    "translate": ("bot.gpt_handlers", "cmd_translate"),
    "rewrite": ("bot.extra_handlers", "cmd_rewrite"),
    "summarize": ("bot.extra_handlers", "cmd_summarize"),
    "ask": ("bot.extra_handlers", "cmd_ask"),
    "timer": ("bot.extra_handlers", "cmd_timer"),
    "calc": ("bot.extra_handlers", "cmd_calc"),
    "smart_del": ("bot.voice_smart_handlers", "cmd_smart_del"),
    "smart_edit": ("bot.voice_smart_handlers", "cmd_smart_edit"),
    "random": ("bot.extra_handlers", "cmd_random"),
    "tts": ("bot.tts_handlers", "cmd_tts"),
    "code": ("bot.tts_handlers", "cmd_code"),
    "photo_edit": ("bot.tts_handlers", "cmd_photo_edit"),
    "birthday_add": ("bot.birthday_handlers", "cmd_birthday_add"),
    "birthdays": ("bot.birthday_handlers", "cmd_birthdays"),
    "words": ("bot.word_handlers", "cmd_words"),
    "word": ("bot.word_handlers", "cmd_word"),
    "server": ("bot.system_handlers", "cmd_server"),
    "stats": ("bot.extra_handlers", "cmd_stats"),
    "uptime": ("bot.extra_handlers", "cmd_uptime"),
    "backup": ("bot.system_handlers", "cmd_backup"),
    "quieton": ("bot.extra_handlers", "cmd_quieton"),
    "quietoff": ("bot.extra_handlers", "cmd_quietoff"),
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
        elif cmd in COMMAND_MAP:
            # Универсальный диспетчер: определяет сигнатуру через inspect
            mod_name, fn_name = COMMAND_MAP[cmd]
            try:
                import importlib, inspect
                mod = importlib.import_module(mod_name)
                fn = getattr(mod, fn_name, None)
                if fn:
                    sig = inspect.signature(fn)
                    params = list(sig.parameters.keys())
                    if len(params) >= 2:
                        await fn(message, rest)
                    else:
                        # Хендлер принимает только message — сохраним rest в message.text
                        if rest:
                            message.text = f"/{cmd} {rest}"
                        await fn(message)
                else:
                    log.warning("voice dispatcher: %s.%s not found", mod_name, fn_name)
                    await message.answer(f"⚠️ Обработчик {cmd} не найден")
            except Exception as e:
                log.exception("voice dispatcher error (%s): %r", cmd, e)
                await message.answer(f"⚠️ Ошибка: {e}")
            return
        elif cmd is None:
            # ─── AI-роутер v2: определяет команду из любой фразы ───
            try:
                from .voice_ai_router import ai_route_command
                ai_cmds = await ai_route_command(text)
                if ai_cmds:
                    log.info("VOICE | AI route | %s", ai_cmds)
                    await message.answer(f"⚡ AI определил: {' | '.join(ai_cmds)}")
                    # Выполняем команды по очереди через COMMAND_MAP
                    import importlib, inspect
                    for ai_cmd in ai_cmds:
                        try:
                            parts = ai_cmd.split(None, 1)
                            cmd_name = parts[0].lstrip("/")
                            cmd_args = parts[1] if len(parts) > 1 else ""
                            # Спец-кейсы: rem обрабатывается отдельно (требует парсинга времени)
                            if cmd_name == "rem" and cmd_args:
                                # Имитация уже существующего блока rem
                                from .parsers import parse_natural_when_and_text
                                from .models import UTC
                                from .utils import now_utc_ts
                                user_tz = state.get_user_tz(message.from_id)
                                try:
                                    dt_local, reminder_text = parse_natural_when_and_text(
                                        cmd_args.split(), default_text="", require_text=True, user_tz=user_tz,
                                    )
                                    next_utc = int(dt_local.astimezone(UTC).timestamp())
                                    if next_utc <= now_utc_ts():
                                        raise ValueError("past time")
                                    rid = await state.db.add_once(
                                        message.peer_id, message.from_id, reminder_text, next_utc, now_utc_ts(),
                                    )
                                    await state.poller_wake.bump()
                                    await message.answer(f"✅ Напоминание #{rid} создано.\nСработает: {dt_local.strftime('%Y-%m-%d %H:%M')}")
                                except (ValueError, KeyError):
                                    from .ai_client import ai_parse_reminder
                                    result = await ai_parse_reminder(cmd_args, str(user_tz))
                                    if result:
                                        from datetime import datetime as dt
                                        dt_parsed = dt.fromisoformat(result["datetime_str"])
                                        if dt_parsed.tzinfo is None:
                                            dt_parsed = dt_parsed.replace(tzinfo=user_tz)
                                        next_utc = int(dt_parsed.astimezone(UTC).timestamp())
                                        rid = await state.db.add_once(
                                            message.peer_id, message.from_id, result["text"], next_utc, now_utc_ts(),
                                        )
                                        await state.poller_wake.bump()
                                        await message.answer(f"✅ Напоминание #{rid}.\n{dt_parsed.strftime('%Y-%m-%d %H:%M')}")
                                continue
                            # Стандартные команды через COMMAND_MAP
                            if cmd_name in COMMAND_MAP:
                                mod_name, fn_name = COMMAND_MAP[cmd_name]
                                mod = importlib.import_module(mod_name)
                                fn = getattr(mod, fn_name, None)
                                if fn is None:
                                    log.warning("ai_route: %s.%s not found", mod_name, fn_name)
                                    continue
                                # Эмулируем сообщение с args
                                sig = inspect.signature(fn)
                                params = list(sig.parameters.keys())
                                # Подменяем text сообщения чтобы handler получил cmd_args
                                original_text = message.text
                                try:
                                    message.text = f"/{cmd_name} {cmd_args}".strip()
                                except Exception:
                                    pass
                                try:
                                    if "args" in params:
                                        await fn(message, cmd_args)
                                    else:
                                        await fn(message)
                                except Exception as ex:
                                    log.error("ai_route exec %s error: %r", cmd_name, ex)
                                finally:
                                    try:
                                        message.text = original_text
                                    except Exception:
                                        pass
                            else:
                                log.warning("ai_route: cmd %r not in COMMAND_MAP", cmd_name)
                        except Exception as ex:
                            log.exception("ai_route cmd %r error: %r", ai_cmd, ex)
                    return
            except Exception as e:
                log.warning("ai_route fallback error: %r", e)

            # ─── Старый умный catchall: AI классификация ───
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
