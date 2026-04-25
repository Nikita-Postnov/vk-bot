"""extras_handlers.py — /read, /youtube, /debate, /paper для VK."""
from __future__ import annotations
import asyncio
import logging
import os
import re
import aiohttp
from vkbottle.bot import Message
from .state import bot

log = logging.getLogger(__name__)
CHUNK_SIZE = 5000
MAX_CHUNKS = 5


async def _fetch_url(url: str) -> str | None:
    try:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; VKBot/1.0)"}
        async with aiohttp.ClientSession(headers=headers) as s:
            async with s.get(url, timeout=aiohttp.ClientTimeout(total=25)) as resp:
                if resp.status != 200:
                    return None
                return await resp.text(errors="ignore")
    except Exception as e:
        log.warning("fetch error: %r", e)
        return None


def _extract_text(html: str, url: str = "") -> str:
    try:
        import trafilatura
        extracted = trafilatura.extract(
            html, url=url, include_comments=False,
            include_tables=False, favor_precision=True,
        )
        if extracted and len(extracted) > 100:
            return extracted.strip()
    except Exception as e:
        log.warning("trafilatura failed: %r", e)
    html = re.sub(r"<(script|style|nav|footer|aside|header|form|noscript)[^>]*>.*?</\1>",
                  " ", html, flags=re.S | re.I)
    html = re.sub(r"<!--.*?-->", " ", html, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", html)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&")
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_into_chunks(text: str, max_size: int = CHUNK_SIZE) -> list[str]:
    chunks = []
    current = ""
    sentences = re.split(r'(?<=[.!?])\s+|\n\n+', text)
    for sent in sentences:
        if not sent.strip():
            continue
        if len(current) + len(sent) + 1 <= max_size:
            current += (" " if current else "") + sent
        else:
            if current:
                chunks.append(current)
            if len(sent) > max_size:
                for i in range(0, len(sent), max_size):
                    chunks.append(sent[i:i+max_size])
                current = ""
            else:
                current = sent
    if current:
        chunks.append(current)
    return chunks


# ═══ /read ═══
@bot.on.message(text=["/read <args>", "/read@* <args>", "/read", "/read@*"])
async def cmd_read(message: Message, args: str = "") -> None:
    url = args.strip()
    if not url and message.reply_message and message.reply_message.text:
        m = re.search(r"https?://\S+", message.reply_message.text)
        if m:
            url = m.group(0)
    if not url or not url.startswith(("http://", "https://")):
        await message.answer("Использование: /read https://example.com")
        return
    await message.answer("⏳ Загружаю страницу...")
    html = await _fetch_url(url)
    if not html:
        await message.answer("❌ Не удалось загрузить.")
        return
    text = _extract_text(html, url)
    if len(text) < 100:
        await message.answer("❌ Текст не найден.")
        return
    chunks = _split_into_chunks(text)[:MAX_CHUNKS]
    total = min(len(_split_into_chunks(text)), MAX_CHUNKS)
    await message.answer(f"🔊 Озвучиваю {total} частей (~{len(text)} симв)...")
    # Используем _generate_tts из tts_handlers VK
    try:
        from .tts_handlers import _tts_to_attachment
        for i, chunk in enumerate(chunks, 1):
            attach = await _tts_to_attachment(chunk, message)
            if attach:
                await message.answer(f"🔊 Часть {i}/{total}", attachment=attach)
            else:
                await message.answer(f"❌ Ошибка на части {i}")
    except Exception as e:
        log.exception("read error: %r", e)
        await message.answer(f"❌ Ошибка: {e}")


# ═══ /youtube ═══
@bot.on.message(text=["/youtube <args>", "/youtube@* <args>", "/youtube", "/youtube@*"])
async def cmd_youtube(message: Message, args: str = "") -> None:
    url = args.strip()
    if not url and message.reply_message and message.reply_message.text:
        m = re.search(r"https?://\S+", message.reply_message.text)
        if m:
            url = m.group(0)
    m_id = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([\w-]{11})", url)
    if not m_id:
        await message.answer("Использование: /youtube https://youtube.com/watch?v=...")
        return
    video_id = m_id.group(1)
    await message.answer("⏳ Загружаю транскрипцию...")
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        transcript = None
        for lang in ["ru", "en"]:
            try:
                transcript = YouTubeTranscriptApi.get_transcript(video_id, languages=[lang])
                break
            except Exception:
                continue
        if not transcript:
            await message.answer("❌ Нет субтитров для этого видео.")
            return
        full_text = " ".join(item["text"] for item in transcript)
    except ImportError:
        await message.answer("❌ youtube-transcript-api не установлен.")
        return
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")
        return
    await message.answer(f"⚡ Делаю резюме ({len(full_text)} симв)...")
    try:
        from .ai_client import groq_complete
        prompt = f"Сделай краткое резюме видео (3-5 ключевых мыслей, на русском):\n\n{full_text[:8000]}"
        summary = await groq_complete(prompt, max_tokens=1024, temperature=0.3)
        await message.answer(f"🎬 Резюме видео\n{url}\n\n{summary}")
    except Exception as e:
        await message.answer(f"❌ AI: {e}")


# ═══ /debate ═══
@bot.on.message(text=["/debate <args>", "/debate@* <args>", "/debate", "/debate@*"])
async def cmd_debate(message: Message, args: str = "") -> None:
    topic = args.strip()
    if not topic:
        await message.answer("Использование: /debate удалёнка vs офис")
        return
    await message.answer("⚖️ Формирую дебаты...")
    try:
        from .ai_client import groq_complete
        prompt = (
            f"Проведи структурированные дебаты по теме: «{topic}».\n\n"
            "Формат:\n"
            "🟢 ЗА (3-4 сильных аргумента)\n"
            "🔴 ПРОТИВ (3-4 сильных аргумента)\n"
            "⚖️ ВЫВОД (1-2 предложения нейтрально)\n\n"
            "Каждый аргумент — 1-2 предложения. Язык русский, без воды."
        )
        answer = await groq_complete(prompt, max_tokens=1024, temperature=0.5)
        await message.answer(f"⚖️ Дебаты: {topic}\n\n{answer}")
    except Exception as e:
        await message.answer(f"❌ {e}")


# ═══ /paper ═══
@bot.on.message(text=["/paper <args>", "/paper@* <args>", "/paper", "/paper@*"])
async def cmd_paper(message: Message, args: str = "") -> None:
    url = args.strip()
    if not url and message.reply_message and message.reply_message.text:
        m = re.search(r"https?://\S+", message.reply_message.text)
        if m:
            url = m.group(0)
    if not url or not url.startswith(("http://", "https://")):
        await message.answer("Использование: /paper https://arxiv.org/abs/...")
        return
    await message.answer("⏳ Загружаю статью...")
    html = await _fetch_url(url)
    if not html:
        await message.answer("❌ Не удалось загрузить.")
        return
    text = _extract_text(html, url)
    if len(text) < 200:
        await message.answer("❌ Текст не найден.")
        return
    await message.answer(f"⚡ Анализирую статью ({len(text)} симв)...")
    try:
        from .ai_client import groq_complete
        prompt = (
            "Проанализируй научную статью и дай структурированное резюме на русском:\n\n"
            "📋 ПРОБЛЕМА (что исследуется)\n"
            "🔬 МЕТОД (как исследуют)\n"
            "📊 КЛЮЧЕВЫЕ РЕЗУЛЬТАТЫ (3-5 пунктов)\n"
            "💡 ВЫВОДЫ (практическое значение)\n"
            "⚠️ ОГРАНИЧЕНИЯ (если видны)\n\n"
            f"Текст статьи:\n{text[:10000]}"
        )
        summary = await groq_complete(prompt, max_tokens=2048, temperature=0.3)
        await message.answer(f"📄 Резюме статьи\n{url}\n\n{summary}")
    except Exception as e:
        await message.answer(f"❌ AI: {e}")
