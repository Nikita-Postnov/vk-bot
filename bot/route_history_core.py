"""VK route_history core. Данные общие с TG (route_history.json), ключ = TG-id владельца."""
import json
import time
from pathlib import Path

_HISTORY_PATH = "/root/telegram_bot/Data/route_history.json"
_OWNER_TG_ID = 507121583
_LIMIT = 5


def _format_ago(ts, now=None):
    now = now if now is not None else int(time.time())
    delta = max(0, int(now - ts))
    if delta < 60:
        return f"{delta}\u0441 \u043d\u0430\u0437\u0430\u0434"
    if delta < 3600:
        return f"{delta // 60}\u043c \u043d\u0430\u0437\u0430\u0434"
    if delta < 86400:
        return f"{delta // 3600}\u0447 \u043d\u0430\u0437\u0430\u0434"
    return f"{delta // 86400}\u0434 \u043d\u0430\u0437\u0430\u0434"


def load_history(uid=_OWNER_TG_ID, path=_HISTORY_PATH):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return []
    return data.get(str(uid), [])


def render_history(entries, now=None):
    if not entries:
        return "\U0001f5fa \u0418\u0441\u0442\u043e\u0440\u0438\u044f \u043c\u0430\u0440\u0448\u0440\u0443\u0442\u043e\u0432 \u043f\u0443\u0441\u0442\u0430. \u041f\u043e\u0441\u0442\u0440\u043e\u0439 \u043c\u0430\u0440\u0448\u0440\u0443\u0442 \u0447\u0435\u0440\u0435\u0437 /route."
    lines = ["\U0001f5fa \u041f\u043e\u0441\u043b\u0435\u0434\u043d\u0438\u0435 \u043c\u0430\u0440\u0448\u0440\u0443\u0442\u044b:"]
    for i, e in enumerate(entries[:_LIMIT]):
        a = (e.get("a", {}).get("display") or "?")[:50]
        b = (e.get("b", {}).get("display") or "?")[:50]
        lines.append(f"{i + 1}. {a} \u2192 {b}  ({_format_ago(e.get('ts', 0), now)})")
    return "\n".join(lines)
