"""
bot/keyboards.py — фабрики клавиатур ВКонтакте.
"""
from __future__ import annotations

from vkbottle import Keyboard, KeyboardButtonColor, Text


def make_snooze_keyboard(rid: int) -> str:
    """Кнопки «Отложить напоминание»."""
    kb = Keyboard(inline=True)
    kb.add(Text("⏱ 5м", payload={"action": "snooze", "rid": rid, "delta": 300}))
    kb.add(Text("⏱ 15м", payload={"action": "snooze", "rid": rid, "delta": 900}))
    kb.add(Text("⏱ 30м", payload={"action": "snooze", "rid": rid, "delta": 1800}))
    kb.row()
    kb.add(Text("⏱ +1ч",  payload={"action": "snooze", "rid": rid, "delta": 3600}))
    kb.add(Text("⏱ +3ч",  payload={"action": "snooze", "rid": rid, "delta": 10800}))
    kb.row()
    kb.add(Text("📅 Завтра 9:00", payload={"action": "tomorrow", "rid": rid, "hour": 9}))
    kb.add(Text("📅 14:00", payload={"action": "tomorrow", "rid": rid, "hour": 14}))
    kb.add(Text("📅 20:00", payload={"action": "tomorrow", "rid": rid, "hour": 20}))
    kb.row()
    kb.add(
        Text("✅ Готово", payload={"action": "dismiss", "rid": rid}),
        color=KeyboardButtonColor.POSITIVE,
    )
    return kb.get_json()


def make_reminder_actions_keyboard(rid: int) -> str:
    """Кнопки управления напоминанием."""
    kb = Keyboard(inline=True)
    kb.add(
        Text("🗑 Удалить", payload={"action": "del",   "rid": rid}),
        color=KeyboardButtonColor.NEGATIVE,
    )
    kb.add(Text("⏸ Пауза",   payload={"action": "pause", "rid": rid}))
    kb.add(Text("✏️ Текст",   payload={"action": "edit",  "rid": rid}))
    kb.row()
    kb.add(Text("−1ч", payload={"action": "shift", "rid": rid, "delta": -3600}))
    kb.add(Text("+1ч", payload={"action": "shift", "rid": rid, "delta": 3600}))
    kb.add(Text("+1д", payload={"action": "shift", "rid": rid, "delta": 86400}))
    return kb.get_json()


def make_resume_keyboard(rid: int) -> str:
    """Кнопки для возобновления паузы."""
    kb = Keyboard(inline=True)
    kb.add(
        Text("▶️ Возобновить", payload={"action": "resume", "rid": rid}),
        color=KeyboardButtonColor.POSITIVE,
    )
    kb.add(
        Text("🗑 Удалить", payload={"action": "del", "rid": rid}),
        color=KeyboardButtonColor.NEGATIVE,
    )
    return kb.get_json()
