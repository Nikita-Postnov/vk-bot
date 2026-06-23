"""route_handlers.py — VK: /route ОТ to ДО → дип-линки 2ГИС с выбором точек.
Порт TG route_addon: геокодинг Photon (komoot) + выбор из вариантов кнопками.
"""
from __future__ import annotations
import os
import json
import logging
import aiohttp
from vkbottle import Keyboard, Text
from vkbottle.bot import Message
from .state import bot

log = logging.getLogger(__name__)
_MSK_LAT, _MSK_LON = 55.7558, 37.6173
_UA = "Mozilla/5.0 (compatible; NPostnovBot/1.0)"
_SEPS = [" to ", " To ", " TO ", " до ", "→", "->", ";"]
_TYPE_RU = {
    "attraction": "🎡 достопр.", "playground": "🛝 площадка", "university": "🎓 вуз",
    "college": "🎓 колледж", "school": "🏫 школа", "toilets": "🚻 туалет",
    "neighbourhood": "район", "suburb": "район", "hamlet": "деревня",
    "village": "село", "town": "город", "industrial": "промзона",
    "bus_stop": "🚌 остановка", "station": "🚉 станция", "park": "🌳 парк",
    "museum": "🏛 музей", "hospital": "🏥 больница", "house": "дом",
    "restaurant": "🍴 кафе", "cafe": "☕ кафе", "shop": "🛍 магазин",
}
_pending: dict[int, dict] = {}


def _parse_args(text: str):
    t = (text or "").strip()
    for sep in _SEPS:
        if sep in t:
            a, b = t.split(sep, 1)
            a, b = a.strip(), b.strip()
            if a and b:
                return a, b
    return None


async def _photon_q(query: str, limit: int):
    url = "https://photon.komoot.io/api/"
    params = {"q": query, "limit": str(limit), "lat": str(_MSK_LAT), "lon": str(_MSK_LON)}
    proxy = os.environ.get("ALL_PROXY") or None
    out = []
    try:
        async with aiohttp.ClientSession(headers={"User-Agent": _UA}) as s:
            async with s.get(url, params=params, proxy=proxy,
                             timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    return out
                data = await resp.json()
        for f in data.get("features", []):
            try:
                lon, lat = f["geometry"]["coordinates"]
            except (KeyError, ValueError):
                continue
            props = f.get("properties", {})
            name = props.get("name") or query
            city = props.get("city") or props.get("county") or props.get("locality") or ""
            typ = _TYPE_RU.get(props.get("osm_value", ""), "")
            bits = [name]
            if city and city != name:
                bits.append(city)
            if typ:
                bits.append(typ)
            display = " · ".join(bits)
            out.append({"lat": float(lat), "lon": float(lon), "display": display[:80]})
    except Exception as e:
        log.warning("geocode %r failed: %r", query, e)
    return out


async def _geocode_many(query: str, limit: int = 6):
    ql = query.lower()
    res = await _photon_q(query, limit)
    # короткий запрос — дополняем вариантом "+ Москва"
    if len(query.split()) <= 2 and "москва" not in ql and "moscow" not in ql:
        res = res + await _photon_q(f"{query} Москва", limit)
    # длинный запрос ничего не дал — fallback на первые 2 значимых слова + Москва
    # (напр. "НИУ ВШЭ Покровский бульвар Москва" → "НИУ ВШЭ Москва"):
    # длинный адрес часто мешает Photon найти организацию.
    if not res:
        words = [w for w in query.split() if w.lower() not in ("москва", "moscow")]
        if len(words) > 2:
            short = " ".join(words[:2]) + " Москва"
            res = await _photon_q(short, limit)
    seen, out = set(), []
    for r in res:
        key = (round(r["lat"], 4), round(r["lon"], 4))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out[:6]


def _2gis(a, b, rstype):
    return (f"https://2gis.ru/routeSearch/rsType/{rstype}"
            f"/from/{a['lon']:.6f},{a['lat']:.6f}"
            f"/to/{b['lon']:.6f},{b['lat']:.6f}")


def _pick_kb(side: str, opts: list):
    kb = Keyboard(inline=True)
    for i, o in enumerate(opts[:5]):
        kb.add(Text(o["display"][:38], payload={"action": "rtpick", "side": side, "i": i}))
        kb.row()
    kb.add(Text("❌ Отмена", payload={"action": "rtpick", "side": "x", "i": -1}))
    return kb.get_json()


async def _send_route(message: Message, a: dict, b: dict):
    await message.answer(
        f"🗺 Маршрут\n📍 {a['display']}\n🏁 {b['display']}\n\n"
        f"🚗 2ГИС (авто):\n{_2gis(a, b, 'car')}\n\n"
        f"🚶 2ГИС (пешком):\n{_2gis(a, b, 'pedestrian')}\n\n"
        f"🚲 2ГИС (велик):\n{_2gis(a, b, 'bicycle')}")


@bot.on.message(text=["/route <args>", "/route@* <args>", "/route", "/route@*"])
async def cmd_route(message: Message, args: str = "") -> None:
    parsed = _parse_args(args)
    if not parsed:
        await message.answer(
            "Использование: /route ОТ to ДО\n"
            "Разделители: to, до, →, ->, ;\n"
            "Пример: /route Кремль до МГУ")
        return
    a_q, b_q = parsed
    a_q = _expand_alias(a_q)
    b_q = _expand_alias(b_q)
    await message.answer("🗺 Ищу точки...")
    a_opts = await _geocode_many(a_q)
    b_opts = await _geocode_many(b_q)
    if not a_opts or not b_opts:
        miss = a_q if not a_opts else b_q
        await message.answer(f"❌ Не удалось найти: {miss}")
        return
    _pending[message.from_id] = {"a": a_opts, "b": b_opts, "ac": None}
    if len(a_opts) == 1 and len(b_opts) == 1:
        await _send_route(message, a_opts[0], b_opts[0])
        _pending.pop(message.from_id, None)
        return
    if len(a_opts) > 1:
        await message.answer(f"📍 Откуда «{a_q}»? Выбери А:", keyboard=_pick_kb("a", a_opts))
    else:
        _pending[message.from_id]["ac"] = a_opts[0]
        await message.answer(f"🏁 Куда «{b_q}»? Выбери Б:", keyboard=_pick_kb("b", b_opts))


@bot.on.message(payload_contains={"action": "rtpick"})
async def on_rtpick(message: Message) -> None:
    p = json.loads(message.payload or "{}")
    side = p.get("side")
    i = int(p.get("i", -1))
    st = _pending.get(message.from_id)
    if side == "x" or not st:
        _pending.pop(message.from_id, None)
        await message.answer("Отменено.")
        return
    if side == "a":
        if not (0 <= i < len(st["a"])):
            return
        st["ac"] = st["a"][i]
        if len(st["b"]) > 1:
            await message.answer("🏁 Куда? Выбери Б:", keyboard=_pick_kb("b", st["b"]))
            return
        await _send_route(message, st["ac"], st["b"][0])
        _pending.pop(message.from_id, None)
        return
    if side == "b":
        if not st.get("ac") or not (0 <= i < len(st["b"])):
            _pending.pop(message.from_id, None)
            return
        await _send_route(message, st["ac"], st["b"][i])
        _pending.pop(message.from_id, None)

# ─────────────────────────────────────────────────────────────────────────────
# Алиасы маршрутов (порт из TG route_addon): ключ → расширенный геозапрос.
# Файл общий с TG: /root/telegram_bot/Data/route_aliases.json
# Формат: {"ключ": "расширенный запрос"}, ключи на "_" зарезервированы.
# ─────────────────────────────────────────────────────────────────────────────
_ALIASES_PATH = "/root/telegram_bot/Data/route_aliases.json"


def _load_aliases() -> dict:
    try:
        with open(_ALIASES_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_aliases(data: dict) -> None:
    with open(_ALIASES_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _expand_alias(query: str) -> str:
    """Если query целиком совпадает с ключом алиаса — вернуть расширенный запрос."""
    if not query:
        return query
    key = query.strip().lower()
    aliases = _load_aliases()
    return aliases.get(key, query)


@bot.on.message(text=["/route_alias_add <args>", "/route_alias_add@* <args>"])
async def cmd_route_alias_add(message: Message, args: str = "") -> None:
    raw = (args or "").strip()
    if "|" not in raw:
        await message.answer(
            "📖 Формат:\n"
            "/route_alias_add <ключ> | <расширенный запрос>\n\n"
            "Пример:\n"
            "/route_alias_add бкл | Большая кольцевая линия метро Москва"
        )
        return
    key, expanded = raw.split("|", 1)
    key = key.strip().lower()
    expanded = expanded.strip()
    if not key or not expanded:
        await message.answer("❌ Ключ и значение не должны быть пустыми")
        return
    if key.startswith("_"):
        await message.answer("❌ Ключи на _ зарезервированы")
        return
    if len(key) > 100 or len(expanded) > 300:
        await message.answer("❌ Слишком длинно (max 100/300)")
        return
    data = _load_aliases()
    is_update = key in data
    data[key] = expanded
    _save_aliases(data)
    action = "обновлён" if is_update else "добавлен"
    await message.answer(f"✅ Алиас {action}:\n«{key}» → «{expanded}»")


@bot.on.message(text=["/route_alias_del <args>", "/route_alias_del@* <args>"])
async def cmd_route_alias_del(message: Message, args: str = "") -> None:
    key = (args or "").strip().lower()
    if not key:
        await message.answer("Формат: /route_alias_del <ключ>")
        return
    data = _load_aliases()
    if key not in data:
        await message.answer(f"❌ Алиас «{key}» не найден")
        return
    val = data.pop(key)
    _save_aliases(data)
    await message.answer(f"🗑 Удалён: «{key}» (был → «{val}»)")


@bot.on.message(text=["/route_aliases", "/route_aliases@*"])
async def cmd_route_aliases(message: Message) -> None:
    data = _load_aliases()
    aliases = {k: v for k, v in data.items() if not k.startswith("_")}
    if not aliases:
        await message.answer("Алиасов нет")
        return
    lines = [f"📚 Алиасы /route ({len(aliases)}):", ""]
    for k in sorted(aliases.keys()):
        lines.append(f"• {k} → {aliases[k]}")
    msg = "\n".join(lines)
    # VK режет длинные сообщения — бьём по 4000
    if len(msg) > 4000:
        for i in range(0, len(msg), 4000):
            await message.answer(msg[i:i+4000])
    else:
        await message.answer(msg)
