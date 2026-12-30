"""smart_del и smart_edit для VK — изменение/удаление напоминаний по описанию через AI."""
import json
import logging
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from vkbottle.bot import Message

from .state import state
from .data_files import shared_user_key
from .notes_handlers import _load as load_owned_notes, _save as save_owned_notes
from .models import UTC, ENABLED_ACTIVE, ENABLED_DISABLED
from .utils import now_utc_ts

log = logging.getLogger("voice_smart")
TZ = ZoneInfo("Europe/Moscow")
GROQ_KEY = Path("/root/telegram_bot/Data/groq_key.txt")
ADMIN_ID = 507121583


def _admin_check(message: Message) -> bool:
    try:
        m = Path("/root/telegram_bot/Data/user_id_map.txt").read_text("utf-8").strip()
        for line in m.splitlines():
            if "=" in line:
                tg_id, vk_id = line.split("=")
                if str(message.from_id) == vk_id.strip() and tg_id.strip() == str(ADMIN_ID):
                    return True
    except Exception:
        pass
    return message.from_id == ADMIN_ID


async def _groq_decide(prompt: str, items: list[dict], action: str) -> dict | None:
    try:
        key = GROQ_KEY.read_text("utf-8").strip()
    except Exception:
        return None

    now_local = datetime.now(tz=TZ).strftime("%Y-%m-%d %H:%M")
    catalog = "\n".join(f"  #{i['id']}: {i['text'][:60]} ({i.get('when', '?')})" for i in items)

    system = f"""Сейчас Москва: {now_local}.
Пользователь хочет {action} напоминание из этого списка:
{catalog}

Верни JSON. Если действие — удалить: {{"id": <число>}}.
Если действие — изменить: {{"id": <число>, "new_datetime": "YYYY-MM-DD HH:MM" или null, "new_text": "новый текст" или null}}.
Если ничего не подходит: {{"none": "причина"}}.
ТОЛЬКО JSON, без markdown."""

    payload = {
        "model": "openai/gpt-oss-120b",
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        "temperature": 0.0,
        "max_tokens": 200,
        "response_format": {"type": "json_object"},
    }

    try:
        proc = subprocess.run(
            ["curl", "-s", "--max-time", "20",
             "https://api.groq.com/openai/v1/chat/completions",
             "-H", f"Authorization: Bearer {key}", "-H", "Content-Type: application/json",
             "-d", json.dumps(payload, ensure_ascii=False)],
            capture_output=True, text=True, timeout=25,
        )
        if proc.returncode != 0:
            return None
        return json.loads(json.loads(proc.stdout)["choices"][0]["message"]["content"])
    except Exception as e:
        log.warning("groq_decide error: %r", e)
        return None


async def cmd_smart_del(message: Message, args: str = "") -> None:
    if not _admin_check(message):
        return
    if not args:
        await message.answer("Использование: /smart_del <описание>")
        return

    items = []
    rems = await state.db.list_all_by_user(message.from_id)
    for r in rems:
        if r.enabled != ENABLED_ACTIVE:
            continue
        when = datetime.fromtimestamp(r.next_run_utc_ts, tz=TZ).strftime("%d.%m %H:%M")
        items.append({"id": r.id, "text": r.text, "when": when, "kind": "reminder"})

    note_key = None
    note_snapshots = {}
    try:
        note_key = shared_user_key(message.from_id)
        from collections import Counter
        owned_notes = load_owned_notes(note_key)
        counts = Counter(n.get("id") for n in owned_notes)
        for n in owned_notes:
            if counts[n.get("id")] != 1:
                continue
            note_snapshots[n["id"]] = dict(n)
            items.append({"id": f"note:{n['id']}", "text": n["text"][:80], "when": "заметка", "kind": "note"})
    except (OSError, ValueError):
        pass

    if not items:
        await message.answer("Нет объектов для удаления.")
        return

    decision = await _groq_decide(args, items, "удалить")
    if not isinstance(decision, dict) or not decision or "none" in decision:
        await message.answer(f"Не нашёл подходящее. {decision.get('none', '') if isinstance(decision,dict) else ''}")
        return

    target_id = decision.get("id")
    if type(target_id) not in (int,str) or target_id not in {item["id"] for item in items}:
        await message.answer("AI не определил доступную запись для удаления.")
        return

    if isinstance(target_id, str) and target_id.startswith("note:"):
        note_id = int(target_id.split(":")[1])
        try:
            notes = load_owned_notes(note_key)
            matches = [n for n in notes if n.get("id") == note_id]
            if len(matches) != 1 or matches[0] != note_snapshots.get(note_id):
                await message.answer("Заметка изменилась. Повтори команду.")
                return
            notes.remove(matches[0])
            save_owned_notes(note_key, notes)
            await message.answer(f"🗑 Заметка #{note_id} удалена.")
        except (OSError, ValueError, RuntimeError):
            await message.answer("Не удалось подтвердить сохранение. Проверь список.")
    else:
        try:
            await state.db.disable_by_id_for_user(message.peer_id, message.from_id, int(target_id))
            await state.poller_wake.bump()
            await message.answer(f"🗑 Напоминание #{target_id} удалено.")
        except Exception as e:
            await message.answer(f"Ошибка: {e}")


async def cmd_smart_edit(message: Message, args: str = "") -> None:
    if not _admin_check(message):
        return
    if not args:
        await message.answer("Использование: /smart_edit <описание>")
        return

    rems = await state.db.list_all_by_user(message.from_id)
    items = []
    for r in rems:
        if r.enabled != ENABLED_ACTIVE:
            continue
        when = datetime.fromtimestamp(r.next_run_utc_ts, tz=TZ).strftime("%d.%m %H:%M")
        items.append({"id": r.id, "text": r.text, "when": when})

    if not items:
        await message.answer("Нет активных напоминаний.")
        return

    decision = await _groq_decide(args, items, "изменить")
    if not isinstance(decision, dict) or not decision or "none" in decision:
        await message.answer(f"Не нашёл подходящее. {decision.get('none', '') if isinstance(decision,dict) else ''}")
        return

    target_id = decision.get("id")
    new_dt_str = decision.get("new_datetime")
    new_text = decision.get("new_text")

    target = next((i for i in items if i["id"] == target_id), None)
    if not target:
        await message.answer("Не нашёл напоминание.")
        return

    changes = []
    if new_text:
        try:
            await state.db.update_text_by_id_for_user(message.peer_id, message.from_id, target_id, new_text)
            changes.append(f"📝 текст → «{new_text[:50]}»")
        except Exception as e:
            log.warning("update_text error: %r", e)

    if new_dt_str:
        try:
            new_dt_local = datetime.strptime(new_dt_str.replace("T", " "), "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
            new_ts = int(new_dt_local.astimezone(timezone.utc).timestamp())
            old_when = target.get("when", "?")
            await state.db.update_next_or_disable(target_id, next_run_utc_ts=new_ts, enabled=ENABLED_ACTIVE)
            changes.append(f"🕐 {old_when} → {new_dt_local.strftime('%d.%m %H:%M')}")
        except Exception as e:
            log.warning("update_dt error: %r", e)

    if not changes:
        await message.answer("Ничего не изменено.")
        return

    await state.poller_wake.bump()
    await message.answer(f"✅ Изменено напоминание #{target_id}\n" + "\n".join(changes))
