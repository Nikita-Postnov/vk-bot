"""
bot/tts_handlers.py — /tts, /voice_set, /code, /photo_edit для VK-бота.
"""
from __future__ import annotations
import logging, os, re, subprocess, tempfile
from vkbottle.bot import Message
from .state import bot, state
from .ai_client import groq_complete

log = logging.getLogger(__name__)
_VOICE = "ru-RU-SvetlanaNeural"

_TRANSLIT = {
    "interface": "интерфейс", "application": "апликейшн",
    "programming": "программинг", "service": "сервис",
    "server": "сервер", "database": "датабейс",
    "framework": "фреймворк", "function": "функция",
    "request": "реквест", "response": "респонс",
}

def _clean_for_tts(text: str) -> str:
    clean = re.sub(r'\([A-Za-z\s]+\)', '', text)
    clean = re.sub(r'[A-Za-z]{4,}', lambda m: _TRANSLIT.get(m.group().lower(), m.group()), clean)
    return re.sub(r'\s{2,}', ' ', clean).strip() or text

async def _tts(text: str) -> str | None:
    try:
        import edge_tts
        tmp = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
        tmp.close()
        communicate = edge_tts.Communicate(_clean_for_tts(text), _VOICE)
        await communicate.save(tmp.name)
        if os.path.getsize(tmp.name) < 100:
            os.unlink(tmp.name)
            return None
        return tmp.name
    except Exception as e:
        log.exception("TTS error: %r", e)
        return None

@bot.on.message(text=["/tts <args>", "/tts@* <args>"])
async def _tts_to_attachment(text: str, message) -> str | None:
    """Озвучивает текст через edge-tts, загружает в VK, возвращает attachment string."""
    import json, asyncio, os as _os
    path = await _tts(text)
    if not path:
        return None
    try:
        server = await message.ctx_api.request(
            "docs.getMessagesUploadServer",
            {"type": "audio_message", "peer_id": message.peer_id}
        )
        upload_url = server["response"]["upload_url"]
        cmd = [
            "proxychains4", "-q", "curl", "-s",
            "-X", "POST", upload_url,
            "-F", f"file=@{path};type=audio/mpeg",
            "--max-time", "30",
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=35)
        upload_data = json.loads(stdout.decode())
        saved = await message.ctx_api.request(
            "docs.save",
            {"file": upload_data["file"], "title": "voice.mp3"}
        )
        doc = saved["response"]
        doc_type = doc["type"]
        return f"doc{doc[doc_type]['owner_id']}_{doc[doc_type]['id']}"
    finally:
        try: _os.unlink(path)
        except: pass


async def cmd_tts(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    text = args.strip()[:2000]
    if not text:
        await message.answer("Использование: /tts текст")
        return
    await message.answer("🔊 Генерирую голос...")
    path = await _tts(text)
    if not path:
        await message.answer("❌ Не удалось озвучить.")
        return
    try:
        import json, asyncio
        # Шаг 1: получаем upload_url
        server = await message.ctx_api.request(
            "docs.getMessagesUploadServer",
            {"type": "audio_message", "peer_id": message.peer_id}
        )
        upload_url = server["response"]["upload_url"]
        # Шаг 2: загружаем через proxychains curl
        cmd = [
            "proxychains4", "-q", "curl", "-s",
            "-X", "POST", upload_url,
            "-F", f"file=@{path};type=audio/mpeg",
            "--max-time", "30",
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=35)
        upload_data = json.loads(stdout.decode())
        # Шаг 3: сохраняем документ
        saved = await message.ctx_api.request(
            "docs.save",
            {"file": upload_data["file"], "title": "voice.mp3"}
        )
        doc = saved["response"]
        doc_type = doc["type"]
        owner_id = doc[doc_type]["owner_id"]
        doc_id = doc[doc_type]["id"]
        attachment = f"doc{owner_id}_{doc_id}"
        await message.answer(f"🔊 {text[:50]}...", attachment=attachment)
    except Exception as e:
        await message.answer(f"❌ Ошибка отправки: {e}")
    finally:
        try: os.unlink(path)
        except: pass

@bot.on.message(text=["/tts", "/tts@*"])
async def cmd_tts_empty(message: Message) -> None:
    await message.answer("Использование: /tts текст")

@bot.on.message(text=["/voice_set <args>", "/voice_set@* <args>"])
async def cmd_voice_set(message: Message, args: str = "") -> None:
    global _VOICE
    arg = args.strip().lower()
    if arg in ("м", "m", "male"):
        _VOICE = "ru-RU-DmitryNeural"
        await message.answer("🔊 Голос: Дмитрий (мужской)")
    elif arg in ("ж", "f", "female"):
        _VOICE = "ru-RU-SvetlanaNeural"
        await message.answer("🔊 Голос: Светлана (женский)")
    else:
        current = "Светлана" if "Svetlana" in _VOICE else "Дмитрий"
        await message.answer(f"Текущий голос: {current}\n/voice_set м — мужской\n/voice_set ж — женский")

@bot.on.message(text=["/voice_set", "/voice_set@*"])
async def cmd_voice_set_empty(message: Message) -> None:
    current = "Светлана" if "Svetlana" in _VOICE else "Дмитрий"
    await message.answer(f"Текущий голос: {current}\n/voice_set м — мужской\n/voice_set ж — женский")

_CODE_SYSTEM = """Ты senior-разработчик. Отвечай кратко и по делу.
Если просят сгенерировать код — давай готовый рабочий код с комментариями.
Если просят проверить код — найди баги, предложи улучшения.
Язык ответа — русский, код — как в запросе."""

@bot.on.message(text=["/code <args>", "/code@* <args>"])
async def cmd_code(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    question = args.strip()
    if not question:
        await message.answer("Использование: /code описание задачи")
        return
    await message.answer("⚡ Генерирую...")
    try:
        answer = await groq_complete(question, system=_CODE_SYSTEM)
        for i in range(0, len(answer), 4000):
            await message.answer(answer[i:i+4000])
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")

@bot.on.message(text=["/code", "/code@*"])
async def cmd_code_empty(message: Message) -> None:
    await message.answer("Использование: /code описание задачи")

def _get_stability_key() -> str:
    try:
        return open("/root/telegram_bot/Data/stability_key.txt").read().strip()
    except: return ""

async def _stability_generate(prompt: str) -> bytes | None:
    key = _get_stability_key()
    if not key: return None
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        out_path = tmp.name
    try:
        cmd = [
            "proxychains4", "-q", "curl", "-s", "-X", "POST",
            "https://api.stability.ai/v2beta/stable-image/generate/core",
            "-H", f"Authorization: Bearer {key}",
            "-H", "Accept: image/*",
            "-F", f"prompt={prompt}",
            "-F", "output_format=png",
            "-o", out_path, "--max-time", "60",
        ]
        subprocess.run(cmd, capture_output=True, timeout=65)
        if os.path.getsize(out_path) > 500:
            return open(out_path, "rb").read()
        return None
    except Exception as e:
        log.exception("Stability error: %r", e)
        return None
    finally:
        try: os.unlink(out_path)
        except: pass

@bot.on.message(text=["/photo_edit <args>", "/photo_edit@* <args>", "/pe <args>", "/pe@* <args>"])
async def cmd_photo_edit(message: Message, args: str = "") -> None:
    if not state.rate_limiter.check(message.from_id):
        return
    prompt = args.strip()
    if not prompt:
        await message.answer("Использование: /photo_edit описание")
        return
    if not _get_stability_key():
        await message.answer("❌ Нет ключа Stability AI.")
        return
    await message.answer("🎨 Генерирую изображение...")
    result = await _stability_generate(prompt)
    if not result:
        await message.answer("❌ Не удалось сгенерировать.")
        return
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp.write(result)
        out_path = tmp.name
    try:
        from vkbottle import PhotoMessageUploader
        photo = await PhotoMessageUploader(message.ctx_api).upload(out_path)
        await message.answer(f"🎨 {prompt[:100]}", attachment=photo)
    except Exception as e:
        await message.answer(f"❌ Ошибка отправки: {e}")
    finally:
        try: os.unlink(out_path)
        except: pass

@bot.on.message(text=["/photo_edit", "/photo_edit@*", "/pe", "/pe@*"])
async def cmd_photo_edit_empty(message: Message) -> None:
    await message.answer("Использование: /photo_edit описание")
