"""
bot/gpt_handlers.py — AI-команды (/gpt, /ask, /chat, /chat_clear, /chat_off, /chat_system).
Используют Groq через ai_client.
"""
from __future__ import annotations

import logging

from vkbottle.bot import Message

from .ai_client import groq_complete
from .format_adapter import split_message
from .state import state, bot

log = logging.getLogger(__name__)

# chat_history[user_id] = [{"role": ..., "content": ...}, ...]
_chat_history: dict[int, list[dict]] = {}
_chat_system: dict[int, str] = {}
_chat_mode: set[int] = set()  # user_ids с включённым режимом чата


@bot.on.message(text=["/gpt <args>", "/gpt@* <args>", "/ask <args>", "/ask@* <args>"])
async def cmd_gpt(message: Message, args: str = "") -> None:
    prompt = args.strip()
    if not prompt:
        await message.answer("Формат: /gpt Вопрос")
        return
    try:
        result = await groq_complete(prompt, system="Ты полезный ассистент. Отвечай кратко по-русски.")
        for part in split_message(result):
            await message.answer(part)
    except RuntimeError as e:
        await message.answer(f"⚠️ AI недоступен: {e}")


@bot.on.message(text=["/chat <args>", "/chat@* <args>"])
async def cmd_chat(message: Message, args: str = "") -> None:
    prompt = args.strip()
    if not prompt:
        await message.answer("Формат: /chat Сообщение\nРежим диалога с контекстом.")
        return
    uid = message.from_id
    _chat_mode.add(uid)
    if uid not in _chat_history:
        _chat_history[uid] = []
    _chat_history[uid].append({"role": "user", "content": prompt})
    # Ограничиваем историю последними 20 сообщениями
    if len(_chat_history[uid]) > 20:
        _chat_history[uid] = _chat_history[uid][-20:]
    sys_prompt = _chat_system.get(uid, "Ты полезный ассистент. Отвечай по-русски.")
    try:
        result = await groq_complete(
            prompt, system=sys_prompt,
            history=_chat_history[uid][:-1],  # без последнего (он уже в prompt)
        )
        _chat_history[uid].append({"role": "assistant", "content": result})
        for part in split_message(result):
            await message.answer(part)
    except RuntimeError as e:
        await message.answer(f"⚠️ AI недоступен: {e}")


@bot.on.message(text=["/chat_clear", "/chat_clear@*"])
async def cmd_chat_clear(message: Message) -> None:
    _chat_history.pop(message.from_id, None)
    await message.answer("🗑 Контекст чата очищен.")


@bot.on.message(text=["/chat_off", "/chat_off@*"])
async def cmd_chat_off(message: Message) -> None:
    _chat_mode.discard(message.from_id)
    _chat_history.pop(message.from_id, None)
    await message.answer("Режим чата выключен.")


@bot.on.message(text=["/chat_system <args>", "/chat_system@* <args>"])
async def cmd_chat_system(message: Message, args: str = "") -> None:
    prompt = args.strip()
    if not prompt:
        current = _chat_system.get(message.from_id, "(по умолчанию)")
        await message.answer(f"Системный промпт: {current}\nФормат: /chat_system Ты эксперт по...")
        return
    _chat_system[message.from_id] = prompt
    _chat_history.pop(message.from_id, None)
    await message.answer(f"✅ Системный промпт обновлён. Контекст сброшен.")


@bot.on.message(text=["/gpt_model", "/gpt_model@*"])
async def cmd_gpt_model(message: Message) -> None:
    await message.answer(
        "Текущая модель: llama-3.3-70b-versatile (Groq)\n"
        "Смена модели пока не поддерживается в VK-боте."
    )


@bot.on.message(text=["/translate <args>", "/translate@* <args>"])
async def cmd_translate(message: Message, args: str = "") -> None:
    text = args.strip()
    if not text:
        await message.answer("Формат: /translate Hello world\nИли: /translate en Привет мир")
        return
    # Определить целевой язык
    parts = text.split(None, 1)
    lang_codes = {"en": "английский", "ru": "русский", "de": "немецкий", "fr": "французский",
                  "es": "испанский", "it": "итальянский", "zh": "китайский", "ja": "японский",
                  "ko": "корейский", "ar": "арабский", "pt": "португальский", "tr": "турецкий"}
    if len(parts) >= 2 and parts[0].lower() in lang_codes:
        lang = lang_codes[parts[0].lower()]
        text_to_translate = parts[1]
        prompt = f"Переведи на {lang}: {text_to_translate}"
    else:
        prompt = f"Определи язык и переведи на русский (если текст на русском — переведи на английский): {text}"
    try:
        result = await groq_complete(prompt, system="Ты переводчик. Отвечай ТОЛЬКО переводом, без пояснений.")
        await message.answer(f"🌐 {result}")
    except RuntimeError as e:
        await message.answer(f"⚠️ AI недоступен: {e}")


@bot.on.message(text=["/spell <args>", "/spell@* <args>"])
async def cmd_spell(message: Message, args: str = "") -> None:
    text = args.strip()
    if not text:
        await message.answer("Формат: /spell текст для проверки")
        return
    try:
        result = await groq_complete(
            text,
            system="Ты корректор. Исправь орфографические и грамматические ошибки. "
                   "Если ошибок нет — напиши '✅ Ошибок нет'. "
                   "Если есть — покажи исправленный текст и кратко укажи что исправил."
        )
        await message.answer(f"📝 {result}")
    except RuntimeError as e:
        await message.answer(f"⚠️ AI недоступен: {e}")


REWRITE_STYLES = {
    "формально": "Перепиши текст в формальном деловом стиле. Верни только переписанный текст, без пояснений.",
    "кратко":    "Перепиши текст максимально кратко, сохранив суть. Верни только переписанный текст, без пояснений.",
    "просто":    "Перепиши текст простым понятным языком, как будто объясняешь другу. Верни только переписанный текст, без пояснений.",
}

@bot.on.message(text=["/rewrite <args>", "/rewrite@* <args>"])
async def cmd_rewrite(message: Message, args: str = "") -> None:
    text = args.strip()
    if not text:
        await message.answer("Формат: /rewrite текст")
        return
    import asyncio
    async def do_style(name, prompt):
        for attempt in range(2):
            try:
                result = await groq_complete(text, system=prompt)
                return name, result
            except Exception:
                if attempt == 1:
                    return name, "❌ ошибка"
                await asyncio.sleep(1)
    tasks = [do_style(name, prompt) for name, prompt in REWRITE_STYLES.items()]
    results = await asyncio.gather(*tasks)
    lines = [f"{name.capitalize()}:\n{result}" for name, result in results]
    await message.answer("\n\n".join(lines))


@bot.on.message(text=["/idea <args>", "/idea@* <args>"])
async def cmd_idea(message: Message, args: str = "") -> None:
    topic = args.strip()
    if not topic:
        await message.answer("Формат: /idea тема\nПример: /idea подарок другу на день рождения")
        return
    try:
        result = await groq_complete(
            topic,
            system=(
                "Ты генератор идей. Дай ровно 5 конкретных, практичных и разнообразных идей по теме. "
                "Формат: нумерованный список, каждая идея — одно-два предложения. "
                "Отвечай только по-русски, без вступлений и пояснений."
            )
        )
        await message.answer(f"💡 {topic}\n\n{result}")
    except RuntimeError as e:
        await message.answer(f"⚠️ AI недоступен: {e}")
