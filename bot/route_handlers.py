"""route_handlers.py — VK: /route ОТ to ДО → дип-линки Яндекс/Google.
Упрощённый порт TG route_addon: геокодинг Photon (komoot), без алиасов/кэша/БД.
"""
from __future__ import annotations
import os
import logging
import aiohttp
from vkbottle.bot import Message
from .state import bot

log = logging.getLogger(__name__)
_MSK_LAT, _MSK_LON = 55.7558, 37.6173
_UA = "Mozilla/5.0 (compatible; NPostnovBot/1.0)"
_SEPS = [" to ", " To ", " TO ", " до ", "→", "->", ";"]


def _parse_args(text: str):
    t = (text or "").strip()
    for sep in _SEPS:
        if sep in t:
            a, b = t.split(sep, 1)
            a, b = a.strip(), b.strip()
            if a and b:
                return a, b
    return None


async def _geocode(query: str):
    url = "https://photon.komoot.io/api/"
    params = {"q": query, "limit": "1", "lat": str(_MSK_LAT), "lon": str(_MSK_LON)}
    proxy = os.environ.get("ALL_PROXY") or None
    try:
        async with aiohttp.ClientSession(headers={"User-Agent": _UA}) as s:
            async with s.get(url, params=params, proxy=proxy,
                             timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
        feats = data.get("features", [])
        if not feats:
            return None
        f = feats[0]
        lon, lat = f["geometry"]["coordinates"]
        props = f.get("properties", {})
        name = props.get("name") or query
        city = props.get("city") or props.get("state") or ""
        display = f"{name}, {city}" if city and city != name else name
        return {"lat": float(lat), "lon": float(lon), "display": display}
    except Exception as e:
        log.warning("geocode %r failed: %r", query, e)
        return None


def _yandex(a, b):
    return (f"https://yandex.ru/maps/?rtext="
            f"{a['lat']:.6f},{a['lon']:.6f}~{b['lat']:.6f},{b['lon']:.6f}&rtt=auto")


def _google(a, b, mode):
    return (f"https://www.google.com/maps/dir/?api=1"
            f"&origin={a['lat']:.6f},{a['lon']:.6f}"
            f"&destination={b['lat']:.6f},{b['lon']:.6f}&travelmode={mode}")


def _2gis(a, b, rstype):
    return (f"https://2gis.ru/routeSearch/rsType/{rstype}"
            f"/from/{a['lon']:.6f},{a['lat']:.6f}"
            f"/to/{b['lon']:.6f},{b['lat']:.6f}")


@bot.on.message(text=["/route <args>", "/route@* <args>", "/route", "/route@*"])
async def cmd_route(message: Message, args: str = "") -> None:
    parsed = _parse_args(args)
    if not parsed:
        await message.answer(
            "Использование: /route ОТ to ДО\n"
            "Разделители: to, до, →, ->, ;\n"
            "Пример: /route Москва, Тверская 1 to Подольск")
        return
    a_q, b_q = parsed
    await message.answer("🗺 Строю маршрут...")
    a = await _geocode(a_q)
    b = await _geocode(b_q)
    if not a or not b:
        miss = a_q if not a else b_q
        await message.answer(f"❌ Не удалось найти: {miss}")
        return
    await message.answer(
        f"🗺 Маршрут\n📍 {a['display']}\n🏁 {b['display']}\n\n"
        f"🚗 2ГИС (авто):\n{_2gis(a, b, 'car')}\n\n"
        f"🚶 2ГИС (пешком):\n{_2gis(a, b, 'pedestrian')}\n\n"
        f"🚲 2ГИС (велик):\n{_2gis(a, b, 'bicycle')}")
