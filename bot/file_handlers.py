"""
bot/file_handlers.py — обработка документов и фото.
Скачивает файл, анализирует содержимое через Groq.
"""
from __future__ import annotations

import asyncio
import logging
import os
import tempfile

import aiohttp
from vkbottle.bot import Message

from .ai_client import groq_complete
from .format_adapter import split_message
from .state import state, bot

log = logging.getLogger(__name__)


async def _download(url: str, dest: str) -> bool:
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


async def _read_text_file(path: str, max_chars: int = 4000) -> str:
    """Прочитать текстовый файл."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read(max_chars)
    except Exception:
        return ""


@bot.on.message(attachment="doc")
async def on_document(message: Message) -> None:
    """Обработка прикреплённого документа."""
    if not message.attachments:
        return

    for att in message.attachments:
        if not att.doc:
            continue
        doc = att.doc
        url = doc.url
        title = doc.title or "document"
        size = doc.size or 0

        # Ограничение размера — 2 МБ
        if size > 2 * 1024 * 1024:
            await message.answer(f"⚠️ Файл «{title}» слишком большой ({size // 1024}KB). Лимит 2MB.")
            return

        ext = title.rsplit(".", 1)[-1].lower() if "." in title else ""
        text_exts = {"txt", "md", "py", "js", "json", "csv", "xml", "html", "css", "log", "sh", "yaml", "yml", "toml", "ini", "cfg", "conf"}

        if ext not in text_exts:
            await message.answer(f"📎 Получен файл «{title}» ({ext}). Анализ поддерживается для текстовых файлов.")
            return

        with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            ok = await _download(url, tmp_path)
            if not ok:
                await message.answer("⚠️ Не удалось скачать файл.")
                return

            content = await _read_text_file(tmp_path)
            if not content.strip():
                await message.answer("⚠️ Файл пустой.")
                return

            prompt = (
                f"Проанализируй файл «{title}»:\n\n"
                f"```\n{content[:3000]}\n```\n\n"
                "Дай краткое резюме содержимого на русском."
            )

            try:
                result = await groq_complete(prompt, system="Ты анализатор файлов. Отвечай кратко по-русски.")
                for part in split_message(f"📎 Анализ «{title}»:\n\n{result}"):
                    await message.answer(part)
            except RuntimeError as e:
                await message.answer(f"⚠️ AI недоступен: {e}")

        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        return  # обрабатываем только первый документ


@bot.on.message(attachment="photo")
async def on_photo(message: Message) -> None:
    """Обработка фото — пока только уведомление (Groq не поддерживает vision)."""
    # Groq API пока не поддерживает image input
    # Когда появится — добавить анализ изображения
    # Пока просто подтверждаем получение
    if message.text and message.text.strip():
        return  # если есть текст — это может быть команда с фото, не перехватываем
    # Молчим на фото без текста — не спамим
