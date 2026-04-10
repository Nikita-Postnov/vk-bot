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

import json as _json
from pathlib import Path as _Path
_CHAT_DB = _Path("/root/telegram_bot/Data/vk_chat_history.json")

def _load_chat_db() -> dict:
    try:
        return _json.loads(_CHAT_DB.read_text(encoding="utf-8"))
    except Exception:
        return {"history": {}, "system": {}}

def _save_chat_db(db: dict) -> None:
    try:
        _CHAT_DB.write_text(_json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass

def _persist_history(uid: int) -> None:
    db = _load_chat_db()
    db["history"][str(uid)] = _chat_history.get(uid, [])
    _save_chat_db(db)

def _restore_history(uid: int) -> list:
    if uid not in _chat_history:
        db = _load_chat_db()
        _chat_history[uid] = db["history"].get(str(uid), [])
    return _chat_history.get(uid, [])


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
    _restore_history(uid)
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
        _persist_history(uid)
        for part in split_message(result):
            await message.answer(part)
    except RuntimeError as e:
        await message.answer(f"⚠️ AI недоступен: {e}")


@bot.on.message(text=["/chat_clear", "/chat_clear@*"])
async def cmd_chat_clear(message: Message) -> None:
    uid = message.from_id
    _chat_history.pop(uid, None)
    db = _load_chat_db()
    db["history"].pop(str(uid), None)
    _save_chat_db(db)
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


# ── QA команды ───────────────────────────────────────────────────────────────
import re as _re_qa

def _parse_range(text: str):
    """Парсит диапазон вида 18..60. Возвращает (field, mn, mx) или None."""
    m = _re_qa.search(r"(-?\d+)\s*\.\.\s*(-?\d+)", text)
    if not m:
        return None
    mn, mx = int(m.group(1)), int(m.group(2))
    field = "Поле"
    fm = _re_qa.search(r"(?:Поле|Field)\s*:\s*(.+)", text, _re_qa.IGNORECASE)
    if fm:
        field = fm.group(1).strip()
    else:
        lm = _re_qa.match(r"^([^:\n]+?)\s*:\s*-?\d+\s*\.\.\s*-?\d+", text.strip())
        if lm:
            c = lm.group(1).strip()
            if c.lower() not in ("тип", "диапазон", "type", "range"):
                field = c
    return field, mn, mx


@bot.on.message(text=["/bva <args>", "/bva@* <args>"])
async def cmd_bva(message: Message, args: str = "") -> None:
    body = (message.text or "").split(None, 1)[1].strip() if " " in (message.text or "") or "\n" in (message.text or "") else args.strip()
    if not body:
        await message.answer("Формат:\n/bva\nВозраст: 18..60")
        return
    parsed = _parse_range(body)
    if parsed is None:
        await message.answer("Ошибка: не удалось распознать диапазон.\nОжидаемый формат:\nВозраст: 18..60")
        return
    field, mn, mx = parsed
    if mn > mx:
        await message.answer("Ошибка: минимальное значение больше максимального.")
        return
    values = sorted(set([mn - 1, mn, mn + 1, mx - 1, mx, mx + 1]))
    lines = [f"Поле: {field}", f"Тип: integer", f"Диапазон: {mn}..{mx}", "", "Граничные значения:"]
    for v in values:
        lines.append(f"- {v}")
    await message.answer("\n".join(lines))


@bot.on.message(text=["/bva", "/bva@*"])
async def cmd_bva_empty(message: Message) -> None:
    await message.answer("Формат:\n/bva\nВозраст: 18..60")


@bot.on.message(text=["/equiv <args>", "/equiv@* <args>"])
async def cmd_equiv(message: Message, args: str = "") -> None:
    body = (message.text or "").split(None, 1)[1].strip() if " " in (message.text or "") or "\n" in (message.text or "") else args.strip()
    if not body:
        await message.answer("Формат:\n/equiv\nВозраст: 18..60")
        return
    parsed = _parse_range(body)
    if parsed is None:
        await message.answer("Ошибка: не удалось распознать диапазон.\nОжидаемый формат:\nВозраст: 18..60")
        return
    field, mn, mx = parsed
    if mn > mx:
        await message.answer("Ошибка: минимальное значение больше максимального.")
        return
    mid = (mn + mx) // 2
    lines = [
        f"Поле: {field}", f"Тип: integer", f"Диапазон: {mn}..{mx}", "",
        "Классы эквивалентности:",
        f"1. Невалидный: значение < {mn}", f"   Пример: {mn - 1}", "",
        f"2. Валидный: значение от {mn} до {mx} включительно", f"   Пример: {mid}", "",
        f"3. Невалидный: значение > {mx}", f"   Пример: {mx + 1}",
    ]
    await message.answer("\n".join(lines))


@bot.on.message(text=["/equiv", "/equiv@*"])
async def cmd_equiv_empty(message: Message) -> None:
    await message.answer("Формат:\n/equiv\nВозраст: 18..60")


@bot.on.message(text=["/testdata <args>", "/testdata@* <args>"])
async def cmd_testdata(message: Message, args: str = "") -> None:
    body = (message.text or "").split(None, 1)[1].strip() if " " in (message.text or "") or "\n" in (message.text or "") else args.strip()
    if not body:
        await message.answer("Формат:\n/testdata\nПоле: email")
        return
    fm = _re_qa.search(r"(?:Поле|Field)\s*:\s*(.+)", body, _re_qa.IGNORECASE)
    if not fm:
        await message.answer("Ошибка: укажите поле.\nФормат:\nПоле: email")
        return
    field = fm.group(1).strip()
    ctx_m = _re_qa.search(r"(?:Контекст|Context)\s*:\s*(.+)", body, _re_qa.IGNORECASE)
    constr_m = _re_qa.search(r"(?:Ограничения|Constraints)\s*:\s*(.+)", body, _re_qa.IGNORECASE)
    context_str = ctx_m.group(1).strip() if ctx_m else ""
    constraints_str = constr_m.group(1).strip() if constr_m else ""
    await message.answer("⏳ Генерирую тестовые данные...")
    system = (
        "Ты генератор тестовых данных. Отвечай СТРОГО по шаблону, без вступлений.\n\n"
        "Шаблон:\nВалидные данные:\n- пример\n\nНевалидные данные:\n- пример\n\n"
        "Граничные данные:\n- пример\n\nОсобые случаи:\n- пример\n\n"
        "Правила: конкретные примеры, не описания. Отвечай по-русски."
    )
    prompt_parts = [f"Поле: {field}"]
    if context_str:
        prompt_parts.append(f"Контекст: {context_str}")
    if constraints_str:
        prompt_parts.append(f"Ограничения: {constraints_str}")
    prompt_parts.append("Сгенерируй тестовые данные по шаблону.")
    try:
        result = await groq_complete("\n".join(prompt_parts), system=system, max_tokens=600, temperature=0.4)
        header = f"Поле: {field}"
        if context_str:
            header += f"\nКонтекст: {context_str}"
        await message.answer(f"{header}\n\n{result}")
    except Exception as e:
        await message.answer(f"Ошибка: {e}")


@bot.on.message(text=["/testdata", "/testdata@*"])
async def cmd_testdata_empty(message: Message) -> None:
    await message.answer("Формат:\n/testdata\nПоле: email")


@bot.on.message(text=["/bug <args>", "/bug@* <args>"])
async def cmd_bug(message: Message, args: str = "") -> None:
    body = (message.text or "").split(None, 1)[1].strip() if " " in (message.text or "") or "\n" in (message.text or "") else args.strip()
    if not body or len(body) < 10:
        await message.answer("Ошибка: недостаточно данных.\nДобавьте описание проблемы или шаги воспроизведения.")
        return
    await message.answer("⏳ Оформляю баг-репорт...")
    system = (
        "Ты помогаешь оформить баг-репорт. Отвечай СТРОГО по шаблону, без вступлений.\n\n"
        "Шаблон:\nSummary:\n<одна строка>\n\nEnvironment:\n<или Не указано>\n\n"
        "Preconditions:\n<или Не указано>\n\nSteps to reproduce:\n1. шаг\n\n"
        "Actual result:\n<что происходит>\n\nExpected result:\n<что должно быть>\n\n"
        "Severity:\nНе указано\n\nPriority:\nНе указано\n\n"
        "Правила: не придумывай факты которых нет. Если данных нет — пиши Не указано. Отвечай по-русски."
    )
    try:
        result = await groq_complete(body, system=system, max_tokens=700, temperature=0.2)
        await message.answer(f"🐛 Bug Report\n\n{result}")
    except Exception as e:
        await message.answer(f"Ошибка: {e}")


@bot.on.message(text=["/bug", "/bug@*"])
async def cmd_bug_empty(message: Message) -> None:
    await message.answer("Формат:\n/bug описание проблемы\nили\n/bug\nКонтекст: ...\nФакт: ...\nОжидание: ...")


@bot.on.message(text=["/pairwise <args>", "/pairwise@* <args>"])
async def cmd_pairwise_vk(message: Message, args: str = "") -> None:
    from itertools import combinations as _combs
    body = args.strip()
    if not body:
        await message.answer("Формат:\n/pairwise\nОС: Windows, Linux\nБраузер: Chrome, Firefox")
        return
    # Парсинг
    if "\n" in body:
        lines = [l.strip() for l in body.splitlines() if l.strip()]
    else:
        lines = [l.strip() for l in body.split("|") if l.strip()]
    params = {}
    for line in lines:
        if ":" not in line:
            continue
        name, _, vals = line.partition(":")
        values = [v.strip() for v in vals.split(",") if v.strip()]
        if name.strip() and len(values) >= 2:
            params[name.strip()] = values
    if len(params) < 2:
        await message.answer("Ошибка: нужно минимум 2 параметра с 2+ значениями каждый.")
        return
    # Greedy all-pairs
    names = list(params.keys())
    n = len(names)
    uncovered = set()
    for i, j in _combs(range(n), 2):
        for vi in params[names[i]]:
            for vj in params[names[j]]:
                uncovered.add((i, vi, j, vj))
    test_cases = []
    while uncovered:
        i, vi, j, vj = next(iter(uncovered))
        tc = {i: vi, j: vj}
        for pi in range(n):
            if pi in tc:
                continue
            best_val, best_score = params[names[pi]][0], -1
            for v in params[names[pi]]:
                score = sum(1 for pj, vj2 in tc.items()
                           if ((min(pi,pj), params[names[min(pi,pj)]][0] if pi<pj else vj2,
                                max(pi,pj), vj2 if pi<pj else params[names[max(pi,pj)]][0])) in uncovered)
                if score > best_score:
                    best_score, best_val = score, v
            tc[pi] = best_val
        for i2, j2 in _combs(range(n), 2):
            uncovered.discard((i2, tc[i2], j2, tc[j2]))
        test_cases.append({names[pi]: tc[pi] for pi in range(n)})
    # Форматирование
    col_w = {name: max(len(name), max(len(v) for v in params[name])) for name in names}
    num_w = len(str(len(test_cases)))
    def row(num, values):
        cells = [v.ljust(col_w[names[i]]) for i, v in enumerate(values)]
        return f"{num.rjust(num_w)} | " + " | ".join(cells)
    header = row("#", names)
    sep = "-" * len(header)
    lines_out = [header, sep]
    for idx, tc in enumerate(test_cases, 1):
        lines_out.append(row(str(idx), [tc[n] for n in names]))
    lines_out.append(sep)
    lines_out.append(f"Тест-кейсов: {len(test_cases)}")
    table = "\n".join(lines_out)
    if len(table) > 4096:
        await message.answer(f"Таблица слишком большая. Тест-кейсов: {len(test_cases)}. Уменьши параметры.")
        return
    await message.answer(table)


@bot.on.message(text=["/pairwise", "/pairwise@*"])
async def cmd_pairwise_vk_empty(message: Message) -> None:
    await message.answer("Формат:\n/pairwise\nОС: Windows, Linux\nБраузер: Chrome, Firefox")
