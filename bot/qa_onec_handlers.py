"""qa_onec_handlers.py — VK: /1c, /checklist, /testcase, /gift_idea (AI, паритет с TG)."""
from __future__ import annotations
import logging
from vkbottle.bot import Message
from .state import bot

log = logging.getLogger(__name__)

_1C_SYSTEM = (
    "Ты — наставник по 1С:Предприятие 8.3 для НАЧИНАЮЩИХ (уровень курса Яндекс.Практикум). "
    "Помогаешь со всем: код на встроенном языке (BSL), объяснение готового кода, "
    "язык запросов, СКД, работа в Конфигураторе. "
    "Объясняй простым языком, раскрывай термины при первом упоминании. "
    "Код давай на русском встроенном языке 1С. "
    "Не выдумывай несуществующие методы платформы. Отвечай по-русски, кратко и по делу."
)
_CHECKLIST_SYSTEM = (
    "Ты — senior QA-инженер. По описанию фичи составь чек-лист тестирования. "
    "Раздели по разделам: Функциональные, Негативные, Граничные значения, UI/UX, "
    "Безопасность, Производительность. Каждый пункт — короткая проверяемая формулировка с '- '. "
    "Только релевантные разделы. Без вступлений и заключений. Отвечай по-русски."
)
_TESTCASE_SYSTEM = (
    "Ты — senior QA-инженер. По описанию составь 4-8 детальных тест-кейсов. "
    "Формат каждого: TC-N: краткое название / Приоритет (High/Medium/Low) / Предусловия / "
    "Шаги (нумерованные) / Ожидаемый результат. Между кейсами — разделитель. "
    "Позитивные, негативные, граничные. Конкретно, без воды. Отвечай по-русски."
)
_GIFT_SYSTEM = (
    "Ты помогаешь выбрать подарок. По описанию человека (имя, возраст, хобби, повод) "
    "предложи 5 конкретных идей подарков с кратким пояснением, почему подойдёт. "
    "Отвечай по-русски, без воды."
)


async def _ai_reply(message, args, system, header, hint, max_tokens=1100):
    body = args.strip()
    if not body:
        await message.answer(hint)
        return
    await message.answer("⏳ Генерирую...")
    try:
        from .ai_client import groq_complete
        out = await groq_complete(body, system=system, max_tokens=max_tokens, temperature=0.3)
        await message.answer(f"{header}\n\n{out}")
    except Exception as e:
        log.warning("ai_reply error (%s): %r", header, e)
        await message.answer(f"❌ Ошибка генерации: {e}")


@bot.on.message(text=["/1c <args>", "/1c@* <args>", "/1c", "/1c@*"])
async def cmd_1c(message: Message, args: str = "") -> None:
    body = args.strip()
    if not body:
        await message.answer("Использование: /1c как создать справочник Клиенты с реквизитом Телефон")
        return
    await message.answer("⏳ Думаю над 1С...")
    try:
        from .ai_client import groq_complete
        out = await groq_complete(body, system=_1C_SYSTEM, max_tokens=1400, temperature=0.3)
        await message.answer(
            f"🟡 1С:Предприятие\n\n{out}\n\n⚠️ AI может ошибаться — сверяй код с платформой/учебником.")
    except Exception as e:
        log.warning("1c error: %r", e)
        await message.answer(f"❌ Ошибка генерации: {e}")


@bot.on.message(text=["/checklist <args>", "/checklist@* <args>", "/checklist", "/checklist@*"])
async def cmd_checklist(message: Message, args: str = "") -> None:
    await _ai_reply(message, args, _CHECKLIST_SYSTEM, "📋 Чек-лист тестирования",
                    "Использование: /checklist Форма авторизации с email и паролем", 900)


@bot.on.message(text=["/testcase <args>", "/testcase@* <args>", "/testcase", "/testcase@*"])
async def cmd_testcase(message: Message, args: str = "") -> None:
    await _ai_reply(message, args, _TESTCASE_SYSTEM, "🧪 Тест-кейсы",
                    "Использование: /testcase Загрузка аватара (jpg/png, до 5МБ)", 1100)


@bot.on.message(text=["/gift_idea <args>", "/gift_idea@* <args>", "/gift_idea", "/gift_idea@*"])
async def cmd_gift_idea(message: Message, args: str = "") -> None:
    await _ai_reply(message, args, _GIFT_SYSTEM, "🎁 Идеи подарков",
                    "Использование: /gift_idea Маша 25 любит йогу и кофе", 900)
