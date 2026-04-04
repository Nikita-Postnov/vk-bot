"""
bot/undo.py — отмена последнего действия в VK-боте.
"""
from __future__ import annotations
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

log = logging.getLogger("vk_undo")

@dataclass
class UndoAction:
    kind: str
    user_id: int
    data: dict
    timestamp: float = field(default_factory=time.time)
    description: str = ""

_last_action: dict[int, UndoAction] = {}
_UNDO_TTL = 300

def record(user_id: int, kind: str, data: dict, description: str = "") -> None:
    _last_action[user_id] = UndoAction(kind=kind, user_id=user_id, data=data, description=description)
    log.info("undo recorded %s for user=%s: %s", kind, user_id, description)

def pop(user_id: int) -> Optional[UndoAction]:
    action = _last_action.pop(user_id, None)
    if action and (time.time() - action.timestamp) > _UNDO_TTL:
        return None
    return action
