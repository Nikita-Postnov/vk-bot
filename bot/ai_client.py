"""
bot/ai_client.py — Groq API через proxychains (subprocess).
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from .data_files import get_groq_key

log = logging.getLogger(__name__)

_API_URL = "https://api.groq.com/openai/v1/chat/completions"
_DEFAULT_MODEL = "llama-3.3-70b-versatile"


async def groq_complete(
    prompt: str,
    *,
    system: str = "",
    model: str = _DEFAULT_MODEL,
    max_tokens: int = 2048,
    temperature: float = 0.3,
    history: Optional[list[dict]] = None,
) -> str:
    key = get_groq_key()
    if not key:
        raise RuntimeError("Groq API key not found")

    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": prompt})

    payload = json.dumps({
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    })

    cmd = [
        "proxychains4", "-q", "curl", "-s",
        "-X", "POST", _API_URL,
        "-H", f"Authorization: Bearer {key}",
        "-H", "Content-Type: application/json",
        "-d", payload,
        "--max-time", "30",
    ]

    for attempt in range(2):
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=35)
            raw = stdout.decode("utf-8", errors="replace").strip()
            if not raw:
                log.warning("Groq empty response | attempt=%d | stderr=%s", attempt, stderr.decode()[:200])
                if attempt == 0:
                    continue
                raise RuntimeError("Groq API returned empty response")
            data = json.loads(raw)
            if "error" in data:
                raise RuntimeError(f"Groq API: {data['error'].get('message', data['error'])}")
            return data["choices"][0]["message"]["content"].strip()
        except (json.JSONDecodeError, KeyError, asyncio.TimeoutError) as e:
            log.warning("Groq request failed | attempt=%d | %r", attempt, e)
            if attempt == 0:
                continue
            raise RuntimeError(f"Groq API error: {e}")

    raise RuntimeError("Groq API failed after retries")


async def ai_parse_reminder(user_text: str, user_tz_name: str) -> Optional[dict]:
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo as _ZI
    try:
        _now = _dt.now(tz=_ZI(user_tz_name)).strftime("%Y-%m-%d %H:%M %A")
    except Exception:
        _now = "unknown"
    system = (
        f"Ты парсер напоминаний. Текущее время: {_now}. Часовой пояс: {user_tz_name}.\n"
        "Извлеки: text (текст), datetime_str (ISO с TZ), kind ('once').\n"
        "Правила: вечером=19:00, утром=09:00, в обед/днём=13:00, ночью=23:00, "
        "ближе к вечеру/под вечер/к вечеру=17:00, ближе к обеду=12:00, "
        "поздно вечером=22:00, рано утром=07:00.\n"
        "Ответь ТОЛЬКО JSON. Если не можешь — {\"error\": \"reason\"}."
    )
    try:
        raw = await groq_complete(user_text, system=system, temperature=0.1, max_tokens=256)
        raw = raw.strip().removeprefix("```json").removesuffix("```").strip()
        data = json.loads(raw)
        if "error" in data:
            return None
        if "text" in data and "datetime_str" in data:
            return data
        return None
    except Exception as e:
        log.debug("ai_parse_reminder failed: %r", e)
        return None
