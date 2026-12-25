"""
bot/data_files.py — потокобезопасное чтение/запись JSON-файлов.
Используется для notes.json, todos.json, birthdays.json и пр.,
которые лежат в /root/telegram_bot/Data/ и расшарены между TG и VK ботами.
"""
from __future__ import annotations

import fcntl
import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

TG_DATA_DIR = Path("/root/telegram_bot/Data")


def read_json(path: Path) -> Any:
    """Прочитать JSON с shared-блокировкой."""
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_SH)
            try:
                data = json.load(f)
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
        return data
    except (json.JSONDecodeError, OSError) as e:
        log.error("read_json error | path=%s err=%r", path, e)
        return {}


def write_json(path: Path, data: Any) -> bool:
    """Записать JSON с exclusive-блокировкой. Запись через tmp → rename."""
    tmp = path.with_suffix(".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                json.dump(data, f, ensure_ascii=False, indent=2)
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
        tmp.rename(path)
        return True
    except OSError as e:
        log.error("write_json error | path=%s err=%r", path, e)
        return False


# ── Пути к общим data-файлам ─────────────────────────────

NOTES_PATH      = TG_DATA_DIR / "notes.json"
TODOS_PATH      = TG_DATA_DIR / "todos.json"
BIRTHDAYS_PATH  = TG_DATA_DIR / "birthdays.json"
UPD_VALUES_PATH = TG_DATA_DIR / "upd_values.json"
GROQ_KEY_PATH   = TG_DATA_DIR / "groq_key.txt"
QUIET_PATH      = TG_DATA_DIR / "quiet_hours.json"
UPD_TEMPLATES_PATH = TG_DATA_DIR / "upd_templates.json"


def get_groq_key() -> str:
    """Прочитать API-ключ Groq."""
    try:
        return GROQ_KEY_PATH.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


# ── Маппинг user_id TG ↔ VK ─────────────────────────────

_USER_MAP_PATH = TG_DATA_DIR / "user_id_map.txt"


def get_tg_user_id(vk_user_id: int) -> int | None:
    """Найти TG user_id по VK user_id."""
    try:
        text = _USER_MAP_PATH.read_text(encoding="utf-8").strip()
        for line in text.splitlines():
            if "=" in line:
                tg_s, vk_s = line.strip().split("=", 1)
                if int(vk_s) == vk_user_id:
                    return int(tg_s)
    except Exception:
        pass
    return None


def resolve_user_key(vk_user_id: int) -> str:
    """Вернуть ключ для JSON-файлов: TG user_id (str) если есть маппинг, иначе VK user_id."""
    tg_id = get_tg_user_id(vk_user_id)
    return str(tg_id) if tg_id else str(vk_user_id)


def shared_user_key(vk_user_id: int) -> str:
    """Shared TG storage requires a verified map, never a coincidental VK ID."""
    tg_id = get_tg_user_id(vk_user_id)
    if type(tg_id) is not int or tg_id <= 0:
        raise ValueError("Связь аккаунтов VK и Telegram не настроена")
    return str(tg_id)
