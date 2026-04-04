"""
bot/info_handlers.py — информация (/weather, /rate, /rates).
Использует открытые API.
"""
from __future__ import annotations

import logging

import aiohttp
from vkbottle.bot import Message

from .state import state, bot

log = logging.getLogger(__name__)

_HTTP_TIMEOUT = aiohttp.ClientTimeout(total=10)

# ── /weather [город] ─────────────────────────────────────

@bot.on.message(text=["/weather", "/weather@*", "/weather <args>", "/weather@* <args>"])
async def cmd_weather(message: Message, args: str = "") -> None:
    city = args.strip() or "Moscow"
    try:
        async with aiohttp.ClientSession(timeout=_HTTP_TIMEOUT) as s:
            async with s.get(f"https://wttr.in/{city}?format=4&lang=ru") as resp:
                if resp.status != 200:
                    await message.answer(f"⚠️ Не удалось получить погоду для {city}")
                    return
                text = (await resp.text()).strip()
        await message.answer(f"🌤 {text}")
    except Exception as e:
        await message.answer(f"⚠️ Ошибка: {e}")


# ── /rate <валюта> ────────────────────────────────────────

@bot.on.message(text=["/rate", "/rate@*", "/rate <args>", "/rate@* <args>"])
async def cmd_rate(message: Message, args: str = "") -> None:
    currency = args.strip().upper() or "USD"
    try:
        async with aiohttp.ClientSession(timeout=_HTTP_TIMEOUT) as s:
            async with s.get("https://www.cbr-xml-daily.ru/daily_json.js") as resp:
                data = await resp.json(content_type=None)
        valutes = data.get("Valute", {})
        if currency in valutes:
            v = valutes[currency]
            await message.answer(
                f"💱 {v['Name']}\n"
                f"{v['Nominal']} {currency} = {v['Value']:.2f} ₽\n"
                f"Изменение: {v['Value'] - v['Previous']:.4f}"
            )
        else:
            available = ", ".join(sorted(valutes.keys())[:15])
            await message.answer(f"Валюта {currency} не найдена.\nДоступные: {available}...")
    except Exception as e:
        await message.answer(f"⚠️ Ошибка: {e}")


# ── /rates ────────────────────────────────────────────────

@bot.on.message(text=["/rates", "/rates@*"])
async def cmd_rates(message: Message) -> None:
    try:
        async with aiohttp.ClientSession(timeout=_HTTP_TIMEOUT) as s:
            async with s.get("https://www.cbr-xml-daily.ru/daily_json.js") as resp:
                data = await resp.json(content_type=None)
        valutes = data.get("Valute", {})
        top = ["USD", "EUR", "GBP", "CNY", "TRY", "KZT"]
        lines = ["💱 Курсы ЦБ РФ", ""]
        for code in top:
            if code in valutes:
                v = valutes[code]
                diff = v["Value"] - v["Previous"]
                arrow = "↑" if diff > 0 else ("↓" if diff < 0 else "→")
                lines.append(f"{v['Nominal']} {code} = {v['Value']:.2f} ₽ {arrow} {abs(diff):.2f}")
        await message.answer("\n".join(lines))
    except Exception as e:
        await message.answer(f"⚠️ Ошибка: {e}")
