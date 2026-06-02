#!/usr/bin/env python3
"""smoke_vk.py — pre-push проверка VK-бота: синтаксис + импорт всех модулей + счёт хендлеров."""
import ast
import importlib
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
BOT_DIR = os.path.join(ROOT, "bot")
# smoke не должен зависеть от VK-токена: иначе state.load_token() убивает процесс.
# env проверяется раньше файла, dummy-токен не делает сетевых вызовов до polling.
os.environ.setdefault("VK_TOKEN", "smoke-ci-dummy")

# Порядок регистрации хендлеров — как в vk_bot.py (декораторы регистрируются на импорте)
HANDLER_ORDER = [
    "digest_handlers", "system_handlers", "info_handlers", "search_handlers",
    "gpt_handlers", "word_handlers", "birthday_handlers", "todo_handlers",
    "notes_handlers", "voice_handlers", "file_handlers", "extra_handlers",
    "tts_handlers", "extras_handlers", "archive_handlers", "macro_handlers",
    "meet_handlers", "route_handlers", "qa_onec_handlers", "handlers",
]

print("=== SMOKE VK (pre-push) ===")
ok = True

# [1] синтаксис
py_files = sorted(f for f in os.listdir(BOT_DIR) if f.endswith(".py"))
syn_err = 0
for f in py_files:
    path = os.path.join(BOT_DIR, f)
    try:
        ast.parse(open(path, encoding="utf-8").read(), filename=path)
    except SyntaxError as e:
        syn_err += 1
        print(f"  [x] синтаксис bot/{f}: {e}")
vk_entry = os.path.join(ROOT, "vk_bot.py")
n_files = len(py_files)
if os.path.exists(vk_entry):
    n_files += 1
    try:
        ast.parse(open(vk_entry, encoding="utf-8").read(), filename=vk_entry)
    except SyntaxError as e:
        syn_err += 1
        print(f"  [x] синтаксис vk_bot.py: {e}")
print(f"[1] Синтаксис: {n_files} файлов, ошибок: {syn_err}")
if syn_err:
    ok = False

# [2] импорт модулей
all_mods = [f[:-3] for f in py_files if f != "__init__.py"]
ordered = [m for m in HANDLER_ORDER if m in all_mods]
rest = [m for m in all_mods if m not in HANDLER_ORDER]
imp_err = 0
imported = 0
for m in ordered + rest:
    try:
        importlib.import_module(f"bot.{m}")
        imported += 1
    except Exception:
        imp_err += 1
        print(f"  [x] импорт bot/{m}.py:")
        traceback.print_exc()
print(f"[2] Импорт модулей: {imported} ок, ошибок: {imp_err}")
if imp_err:
    ok = False

# [3] счёт хендлеров (best-effort)
try:
    from bot.state import bot as vk_bot
    n = len(vk_bot.labeler.message_view.handlers)
    print(f"[3] message-хендлеров зарегистрировано: {n}")
except Exception as e:
    print(f"[3] счёт хендлеров пропущен: {e!r}")

print("==========================================")
if ok:
    print("РЕЗУЛЬТАТ: ВСЁ ОК")
    sys.exit(0)
print("РЕЗУЛЬТАТ: ЕСТЬ ОШИБКИ")
sys.exit(1)