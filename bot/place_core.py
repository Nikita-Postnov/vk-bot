"""VK place core — список сохранённых мест из общей reminders.db. Read-only."""
import sqlite3

_DB_PATH = "/root/telegram_bot/Data/reminders.db"
_OWNER_TG_ID = 507121583


def list_places(uid=_OWNER_TG_ID, db_path=_DB_PATH):
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
    except Exception:
        return []
    try:
        rows = conn.execute(
            "SELECT id, name, lat, lon, address, radius_m FROM places "
            "WHERE user_id = ? ORDER BY name",
            (uid,),
        ).fetchall()
        places = [
            {"id": r[0], "name": r[1], "lat": r[2], "lon": r[3],
             "address": r[4], "radius_m": r[5], "aliases": []}
            for r in rows
        ]
        if not places:
            return places
        ids = [p["id"] for p in places]
        ph = ",".join("?" * len(ids))
        alias_rows = conn.execute(
            f"SELECT place_id, alias FROM place_aliases "
            f"WHERE place_id IN ({ph}) ORDER BY alias",
            ids,
        ).fetchall()
        by_place = {}
        for pid, alias in alias_rows:
            by_place.setdefault(pid, []).append(alias)
        for p in places:
            p["aliases"] = by_place.get(p["id"], [])
        return places
    except Exception:
        return []
    finally:
        conn.close()


def render_places(places):
    if not places:
        return "\U0001f4cd \u041d\u0435\u0442 \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u0445 \u043c\u0435\u0441\u0442. \u0414\u043e\u0431\u0430\u0432\u044c \u0447\u0435\u0440\u0435\u0437 /place_add \u0432 \u043e\u0441\u043d\u043e\u0432\u043d\u043e\u043c \u0431\u043e\u0442\u0435."
    lines = [f"\U0001f4cd \u0421\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u0435 \u043c\u0435\u0441\u0442\u0430 ({len(places)}):"]
    for i, p in enumerate(places, 1):
        line = f"{i}. {p['name']}"
        if p.get("address"):
            line += f" \u2014 {p['address'][:60]}"
        meta = []
        if p.get("radius_m"):
            meta.append(f"R{p['radius_m']}\u043c")
        if p.get("aliases"):
            meta.append("\u0430\u043b\u0438\u0430\u0441\u044b: " + ", ".join(p["aliases"][:5]))
        if meta:
            line += f"  ({'; '.join(meta)})"
        lines.append(line)
        lines.append(f"   {p['lat']:.5f}, {p['lon']:.5f}")
    return "\n".join(lines)
