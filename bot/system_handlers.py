"""
bot/system_handlers.py — системные команды (/server, /log).
"""
from __future__ import annotations

import asyncio
import logging

from vkbottle.bot import Message

from .format_adapter import split_message
from .state import state, bot

log = logging.getLogger(__name__)


async def _run(cmd: str) -> str:
    try:
        proc = await asyncio.create_subprocess_shell(
            cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
        return stdout.decode("utf-8", errors="replace").strip()
    except Exception as e:
        return f"Ошибка: {e}"


@bot.on.message(text=["/server", "/server@*"])
async def cmd_server(message: Message) -> None:
    disk = await _run("df -h / | tail -1 | awk '{print $3\"/\"$2\" (\"$5\")\"}'")
    ram = await _run("free -h | awk '/Mem/{print $3\"/\"$2}'")
    uptime = await _run("uptime -p")
    load = await _run("cat /proc/loadavg | awk '{print $1, $2, $3}'")
    services = await _run(
        "systemctl is-active united_bot.service vk_bot.service watchdog.service 2>/dev/null"
    )
    svc_names = ["united_bot", "vk_bot", "watchdog"]
    svc_lines = []
    for name, status in zip(svc_names, services.splitlines()):
        icon = "✅" if status.strip() == "active" else "❌"
        svc_lines.append(f"  {icon} {name}: {status.strip()}")

    await message.answer("\n".join([
        "🖥 Сервер",
        "─────────────",
        f"💾 Диск: {disk}",
        f"🧠 RAM: {ram}",
        f"⏰ Uptime: {uptime}",
        f"📊 Load: {load}",
        "",
        "Сервисы:",
        *svc_lines,
    ]))


@bot.on.message(text=["/log", "/log@*", "/log <args>", "/log@* <args>"])
async def cmd_log(message: Message, args: str = "") -> None:
    n = 20
    if args.strip().isdigit():
        n = min(int(args.strip()), 50)
    output = await _run(f"tail -n {n} /root/telegram_bot/run.log")
    if not output:
        output = "Лог пуст."
    for part in split_message(f"📋 Последние {n} строк TG лога:\n\n{output}"):
        await message.answer(part)


@bot.on.message(text=["/vklog", "/vklog@*", "/vklog <args>", "/vklog@* <args>"])
async def cmd_vklog(message: Message, args: str = "") -> None:
    n = 20
    if args.strip().isdigit():
        n = min(int(args.strip()), 50)
    output = await _run(f"tail -n {n} /root/vk_bot/Data/vk_bot.log")
    if not output:
        output = "Лог пуст."
    for part in split_message(f"📋 Последние {n} строк VK лога:\n\n{output}"):
        await message.answer(part)


@bot.on.message(text=["/backup", "/backup@*"])
async def cmd_backup(message: Message) -> None:
    """Отправить БД и JSON-файлы как документы."""
    import os
    from pathlib import Path

    files = [
        Path("/root/telegram_bot/Data/reminders.db"),
        Path("/root/telegram_bot/Data/notes.json"),
        Path("/root/telegram_bot/Data/todos.json"),
        Path("/root/telegram_bot/Data/birthdays.json"),
    ]

    sent = 0
    for fp in files:
        if not fp.exists():
            continue
        try:
            # VK: загрузить через docs.getMessagesUploadServer
            upload_server = await bot.api.docs.get_messages_upload_server(
                type="doc", peer_id=message.peer_id
            )
            import aiohttp
            async with aiohttp.ClientSession() as session:
                with open(fp, "rb") as f:
                    data = aiohttp.FormData()
                    data.add_field("file", f, filename=fp.name)
                    async with session.post(upload_server.upload_url, data=data) as resp:
                        result = await resp.json()
                        file_str = result.get("file")

            if file_str:
                doc = await bot.api.docs.save(file=file_str, title=fp.name)
                await bot.api.messages.send(
                    peer_id=message.peer_id,
                    attachment=f"doc{doc.doc.owner_id}_{doc.doc.id}",
                    message=f"📎 {fp.name} ({fp.stat().st_size // 1024}KB)",
                    random_id=0,
                )
                sent += 1
        except Exception as e:
            await message.answer(f"⚠️ Ошибка отправки {fp.name}: {e}")

    await message.answer(f"✅ Бэкап: {sent} файлов отправлено.")


@bot.on.message(text=["/game", "/game@*"])
async def cmd_game(message: Message) -> None:
    await message.answer("🎮 NP Runner — бесконечный раннер!\nИграй: http://45.15.252.19:8080/")
