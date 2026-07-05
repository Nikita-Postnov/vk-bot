"""VK route_stats core — статистика geocode-кэша из общей reminders.db."""
import sqlite3
import time

_DB_PATH = "/root/telegram_bot/Data/reminders.db"
_TTL = {"photon": 30 * 86400, "ors": 1 * 86400, "pelias": 30 * 86400, "dadata_fwd": 30 * 86400}


def load_stats(db_path=_DB_PATH):
    result = {}
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        try:
            rows = conn.execute(
                "SELECT kind, COUNT(*), MIN(created_at), MAX(created_at) "
                "FROM geocode_cache GROUP BY kind"
            ).fetchall()
        finally:
            conn.close()
        for kind, count, oldest, newest in rows:
            result[kind] = {"count": count, "oldest": oldest, "newest": newest}
    except Exception:
        return {}
    return result


def _fmt_ago(ts, now=None):
    if not ts:
        return "\u2014"
    now = now if now is not None else int(time.time())
    d = max(0, int(now - ts))
    if d < 3600:
        return f"{d // 60}\u043c"
    if d < 86400:
        return f"{d // 3600}\u0447"
    return f"{d // 86400}\u0434"


def render_stats(stats, now=None):
    if not stats:
        return "\U0001f4ca \u041a\u044d\u0448 \u0433\u0435\u043e\u043a\u043e\u0434\u0438\u043d\u0433\u0430 \u043f\u0443\u0441\u0442."
    lines = ["\U0001f4ca \u0421\u0442\u0430\u0442\u0438\u0441\u0442\u0438\u043a\u0430 geocode-\u043a\u044d\u0448\u0430:"]
    total = 0
    for kind in sorted(stats):
        s = stats[kind]
        total += s["count"]
        ttl_d = _TTL.get(kind, 86400) // 86400
        lines.append(
            f"\u2022 {kind}: {s['count']} \u0437\u0430\u043f\u0438\u0441\u0435\u0439 "
            f"(\u0441\u0432\u0435\u0436\u0430\u044f {_fmt_ago(s['newest'], now)}, "
            f"\u0441\u0442\u0430\u0440\u0430\u044f {_fmt_ago(s['oldest'], now)}, TTL {ttl_d}\u0434)"
        )
    lines.append(f"\u0418\u0442\u043e\u0433\u043e: {total} \u0437\u0430\u043f\u0438\u0441\u0435\u0439")
    return "\n".join(lines)
