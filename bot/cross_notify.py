"""
Отправка TG-уведомлений из VK-бота когда срабатывает VK-напоминание.
"""
from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

log = logging.getLogger("vk_cross_notify")

_TG_TOKEN_PATH  = Path("/root/telegram_bot/Data/bot_token.txt")
_TG_CHAT_PATH   = Path("/root/vk_bot/Data/tg_notify_chat_id.txt")


def _read(path: Path) -> Optional[str]:
    try:
        v = path.read_text(encoding="utf-8").strip()
        return v if v else None
    except FileNotFoundError:
        return None


def send_tg_message_sync(text: str, chat_id: Optional[int] = None) -> bool:
    token = _read(_TG_TOKEN_PATH)
    cid   = chat_id or (_read(_TG_CHAT_PATH) and int(_read(_TG_CHAT_PATH)))
    if not token or not cid:
        log.debug("TG cross-notify skipped: token=%s chat_id=%s", bool(token), cid)
        return False
    try:
        params = urllib.parse.urlencode({
            "chat_id":              cid,
            "text":                 f"🔔 [VK] {text}",
            "disable_web_page_preview": True,
        })
        url = f"https://api.telegram.org/bot{token}/sendMessage?{params}"
        # Telegram API заблокирован для RU IP — идём через SOCKS5 из ALL_PROXY
        import os
        proxy_url = os.environ.get("ALL_PROXY")
        import httpx
        with httpx.Client(proxy=proxy_url, timeout=10.0) as cli:
            resp = cli.get(url)
            resp.raise_for_status()
            data = resp.json()
        if not data.get("ok"):
            log.warning("TG send error: %s", data)
            return False
        log.info("TG cross-notify sent | chat_id=%s", cid)
        return True
    except Exception as e:
        log.warning("TG cross-notify failed: %r", e)
        return False
