from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time

try:
    from vkbottle import GroupEventType, GroupTypes
except ImportError:  # раскладка импортов зависит от версии vkbottle
    from vkbottle import GroupEventType
    from vkbottle_types.events import GroupTypes

from bot.state import bot as vk_bot
from bot.models import ALLOWED_USER_ID

log = logging.getLogger(__name__)

# База общая с Telegram-ботом: гашение видно в обоих.
_DB = "/root/telegram_bot/Data/reminders.db"


def _proxy_url():
    """Telegram доступен только через прокси — берём его из proxychains."""
    try:
        with open("/etc/proxychains4.conf", encoding="utf-8") as f:
            for line in f:
                p = line.split()
                if len(p) >= 3 and p[0].startswith("socks"):
                    if len(p) >= 5:
                        return "socks5h://%s:%s@%s:%s" % (p[3], p[4], p[1], p[2])
                    return "socks5h://%s:%s" % (p[1], p[2])
    except Exception as e:
        log.warning("vk done: proxy read failed: %r", e)
    return None


def _tg_cleanup(rid: int) -> int:
    """Гасит сообщения этого напоминания в Telegram: у оригинала снимает
    кнопки, повторы удаляет. Таблица rem_msgs общая с TG-ботом."""
    try:
        import httpx
    except Exception as e:
        log.warning("vk done: httpx missing: %r", e)
        return 0
    try:
        with open("/root/telegram_bot/Data/bot_token.txt", encoding="utf-8") as f:
            token = f.read().strip()
    except Exception as e:
        log.warning("vk done: no tg token: %r", e)
        return 0
    if not token:
        return 0
    conn = sqlite3.connect(_DB)
    try:
        rows = conn.execute(
            "SELECT chat_id, msg_id FROM rem_msgs WHERE rem_id=? "
            "ORDER BY ts ASC, msg_id ASC", (rid,)).fetchall()
    except Exception as e:
        log.warning("vk done: rem_msgs select failed: %r", e)
        rows = []
    finally:
        conn.close()
    if not rows:
        return 0
    base = "https://api.telegram.org/bot%s/" % token
    ok = 0
    try:
        with httpx.Client(proxy=_proxy_url(), timeout=15) as c:
            for i, (cid, mid) in enumerate(rows):
                act = "editMessageReplyMarkup" if i == 0 else "deleteMessage"
                try:
                    r = c.post(base + act, json={"chat_id": cid, "message_id": mid})
                    if r.status_code == 200:
                        ok += 1
                    else:
                        log.warning("vk done: tg %s mid=%s -> %s %s",
                                    act, mid, r.status_code, r.text[:150])
                except Exception as e:
                    log.warning("vk done: tg %s mid=%s err=%r", act, mid, e)
    except Exception as e:
        log.warning("vk done: tg client failed: %r", e)
    conn = sqlite3.connect(_DB)
    try:
        conn.execute("DELETE FROM rem_msgs WHERE rem_id=?", (rid,))
        conn.commit()
    except Exception as e:
        log.warning("vk done: rem_msgs delete failed: %r", e)
    finally:
        conn.close()
    log.info("vk done: tg cleanup rid=%s ok=%s/%s", rid, ok, len(rows))
    return ok


def _mark_done(rid: int) -> bool:
    """Гасит напоминание так же, как кнопка «Сделано» в Telegram."""
    conn = sqlite3.connect(_DB)
    try:
        row = conn.execute(
            "SELECT kind, interval_seconds FROM reminders WHERE id=?",
            (rid,)).fetchone()
        if not row:
            return False
        kind, interval = str(row[0] or ""), row[1]
        now = int(time.time())
        if kind == "once":
            conn.execute(
                "UPDATE reminders SET enabled=0, escalate_count=0 WHERE id=?",
                (rid,))
        elif kind == "every" and interval:
            conn.execute(
                "UPDATE reminders SET next_run_utc_ts=?, enabled=1, "
                "escalate_count=0 WHERE id=?", (now + int(interval), rid))
        else:
            # Расписание пересчитает поллер, нам важно оборвать эскалацию.
            conn.execute(
                "UPDATE reminders SET escalate_count=0 WHERE id=?", (rid,))
        conn.commit()
        return True
    except Exception as e:
        log.warning("vk done: db failed rid=%s err=%r", rid, e)
        return False
    finally:
        conn.close()


def _vk_rows(rid: int):
    try:
        conn = sqlite3.connect(_DB)
        rows = conn.execute(
            "SELECT peer_id, msg_id FROM rem_vk_msgs WHERE rem_id=? "
            "ORDER BY ts ASC, msg_id ASC", (int(rid),)).fetchall()
        conn.close()
        return rows
    except Exception as e:
        log.debug("vk done: rows failed rid=%s err=%r", rid, e)
        return []


def _vk_rows_clear(rid: int) -> None:
    try:
        conn = sqlite3.connect(_DB)
        conn.execute("DELETE FROM rem_vk_msgs WHERE rem_id=?", (int(rid),))
        conn.commit()
        conn.close()
    except Exception as e:
        log.debug("vk done: rows clear failed rid=%s err=%r", rid, e)


async def _vk_cleanup(rid: int) -> None:
    """У оригинала снимаем кнопки, повторы удаляем."""
    rows = await asyncio.to_thread(_vk_rows, rid)
    if not rows:
        return
    empty_kb = json.dumps({"inline": True, "buttons": []})
    for i, (pid, mid) in enumerate(rows):
        try:
            if i == 0:
                got = await vk_bot.api.messages.get_by_id(message_ids=[mid])
                text = got.items[0].text if got.items else ""
                await vk_bot.api.messages.edit(
                    peer_id=pid, message_id=mid,
                    message=(text + "\n\n\u2705 \u0421\u0434\u0435\u043b\u0430\u043d\u043e").strip(),
                    keyboard=empty_kb)
            else:
                await vk_bot.api.messages.delete(
                    message_ids=[mid], delete_for_all=True, peer_id=pid)
        except Exception as e:
            log.warning("vk done: cleanup mid=%s err=%r", mid, e)
    await asyncio.to_thread(_vk_rows_clear, rid)
    log.info("vk done: vk cleanup rid=%s msgs=%s", rid, len(rows))


@vk_bot.on.raw_event(GroupEventType.MESSAGE_EVENT, dataclass=GroupTypes.MessageEvent)
async def on_done_pressed(event: GroupTypes.MessageEvent) -> None:
    obj = event.object
    payload = obj.payload or {}
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            payload = {}
    if not isinstance(payload, dict) or payload.get("a") != "done":
        return
    if obj.user_id != ALLOWED_USER_ID:
        log.warning("vk done: foreign user_id=%s", obj.user_id)
        return
    try:
        rid = int(payload.get("rid") or 0)
    except Exception:
        rid = 0
    ok = await asyncio.to_thread(_mark_done, rid) if rid else False
    log.info("vk done | rid=%s ok=%s", rid, ok)
    if ok:
        await asyncio.to_thread(_tg_cleanup, rid)

    # Ответ на событие обязателен, иначе кнопка «зависает» в загрузке.
    try:
        await vk_bot.api.messages.send_message_event_answer(
            event_id=obj.event_id,
            user_id=obj.user_id,
            peer_id=obj.peer_id,
            event_data=json.dumps(
                {"type": "show_snackbar",
                 "text": "\u2705 \u0421\u0434\u0435\u043b\u0430\u043d\u043e"
                         if ok else "\u274c \u041d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u043e"},
                ensure_ascii=False),
        )
    except Exception as e:
        log.warning("vk done: event answer failed rid=%s err=%r", rid, e)

    if not ok:
        return
    await _vk_cleanup(rid)
