"""macro_handlers.py — VK: макросы.
Макрос = именованный список команд, исполняемых по очереди через COMMAND_MAP.
Хранилище: /root/vk_bot/Data/voice_macros.json = {имя: ["/cmd1 args", "/cmd2"]}.
Команды: /macros, /macro_add, /macro_del, /macro_show, /macro <имя> (запуск).
"""
from __future__ import annotations
import json
import logging
import importlib
import inspect
from pathlib import Path
from vkbottle.bot import Message
from .state import bot

log = logging.getLogger(__name__)
_MACROS_PATH = Path("/root/vk_bot/Data/voice_macros.json")


def _load() -> dict:
    try:
        d = json.loads(_MACROS_PATH.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {}


def _save(d: dict) -> None:
    _MACROS_PATH.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


async def _run_one(message: Message, cmd_string: str) -> bool:
    from .voice_handlers import COMMAND_MAP
    s = cmd_string.strip().lstrip("/")
    if not s:
        return False
    parts = s.split(None, 1)
    cmd = parts[0]
    rest = parts[1] if len(parts) > 1 else ""
    if cmd not in COMMAND_MAP:
        log.warning("macro: cmd %r not in COMMAND_MAP", cmd)
        return False
    mod_name, fn_name = COMMAND_MAP[cmd]
    try:
        mod = importlib.import_module(mod_name)
        fn = getattr(mod, fn_name, None)
        if fn is None:
            return False
        params = list(inspect.signature(fn).parameters.keys())
        original_text = message.text
        try:
            message.text = f"/{cmd} {rest}".strip()
        except Exception:
            pass
        try:
            if "args" in params:
                await fn(message, rest)
            else:
                await fn(message)
        finally:
            try:
                message.text = original_text
            except Exception:
                pass
        return True
    except Exception as ex:
        log.error("macro run %r error: %r", cmd, ex)
        return False


@bot.on.message(text=["/macros", "/macros@*"])
async def cmd_macros(message: Message) -> None:
    macros = _load()
    if not macros:
        await message.answer("Макросов нет.\nСоздать: /macro_add имя | /cmd1 | /cmd2")
        return
    lines = ["🔁 Макросы:", ""]
    for name, cmds in macros.items():
        lines.append(f"• {name}: {' → '.join(cmds)}")
    lines.append("")
    lines.append("Запустить: /macro имя")
    await message.answer("\n".join(lines))


@bot.on.message(text=["/macro_add <args>", "/macro_add@* <args>"])
async def cmd_macro_add(message: Message, args: str = "") -> None:
    parts = [p.strip() for p in args.strip().split("|")]
    if len(parts) < 2 or not parts[0]:
        await message.answer("Формат: /macro_add имя | /cmd1 args | /cmd2")
        return
    name = parts[0].lower()
    cmds = [p for p in parts[1:] if p]
    if not cmds:
        await message.answer("Не хватает команд.")
        return
    macros = _load()
    macros[name] = cmds
    _save(macros)
    await message.answer(f"✅ Макрос «{name}» сохранён ({len(cmds)} команд).\nЗапуск: /macro {name}")


@bot.on.message(text=["/macro_del <args>", "/macro_del@* <args>"])
async def cmd_macro_del(message: Message, args: str = "") -> None:
    name = args.strip().lower()
    if not name:
        await message.answer("Укажи имя: /macro_del утро")
        return
    macros = _load()
    if name not in macros:
        await message.answer(f"Макрос «{name}» не найден.")
        return
    macros.pop(name, None)
    _save(macros)
    await message.answer(f"🗑 Макрос «{name}» удалён.")


@bot.on.message(text=["/macro_show <args>", "/macro_show@* <args>"])
async def cmd_macro_show(message: Message, args: str = "") -> None:
    name = args.strip().lower()
    macros = _load()
    cmds = macros.get(name)
    if not cmds:
        await message.answer(f"Макрос «{name}» не найден.")
        return
    lines = [f"🔁 Макрос «{name}»:", ""]
    for i, c in enumerate(cmds, 1):
        lines.append(f"{i}. {c}")
    await message.answer("\n".join(lines))


@bot.on.message(text=["/macro <args>", "/macro@* <args>"])
async def cmd_macro_run(message: Message, args: str = "") -> None:
    name = args.strip().lower()
    macros = _load()
    cmds = macros.get(name)
    if not cmds:
        await message.answer(f"Макрос «{name}» не найден.\nСписок: /macros")
        return
    await message.answer(f"▶️ Запускаю «{name}» ({len(cmds)} команд)...")
    ok = 0
    failed = []
    for c in cmds:
        if await _run_one(message, c):
            ok += 1
        else:
            failed.append(c)
    if failed:
        await message.answer(f"⚠️ Выполнено {ok}/{len(cmds)}. Не удалось: {', '.join(failed)}")
