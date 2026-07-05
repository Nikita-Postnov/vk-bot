"""Тесты VK place (ядро на temp-БД, без vkbottle)."""
import sqlite3
import tempfile
import pathlib
import sys
sys.path.insert(0, "bot")
import place_core as C


def _mkdb(path, places, aliases=()):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE places(id INTEGER PRIMARY KEY, user_id INT, name TEXT, "
              "lat REAL, lon REAL, address TEXT, created_at INT, radius_m INT DEFAULT 200)")
    c.execute("CREATE TABLE place_aliases(id INTEGER PRIMARY KEY, place_id INT, "
              "alias TEXT, alias_lemma TEXT, created_at INT)")
    for p in places:
        c.execute("INSERT INTO places(id,user_id,name,lat,lon,address,created_at,radius_m) "
                  "VALUES(?,?,?,?,?,?,?,?)", p)
    for a in aliases:
        c.execute("INSERT INTO place_aliases(place_id,alias,alias_lemma,created_at) "
                  "VALUES(?,?,?,?)", a)
    c.commit()
    c.close()


def test_list_owner_only_ordered():
    with tempfile.TemporaryDirectory() as d:
        p = str(pathlib.Path(d) / "r.db")
        _mkdb(p, [
            (1, 507121583, "\u0420\u0430\u0431\u043e\u0442\u0430", 55.76, 37.67, "\u041c\u043e\u0441\u043a\u0432\u0430", 0, 200),
            (2, 507121583, "\u0414\u043e\u043c", 55.86, 38.46, "\u041d\u043e\u0433\u0438\u043d\u0441\u043a", 0, 100),
            (3, 999, "\u0427\u0443\u0436\u043e\u0435", 1.0, 2.0, "x", 0, 200),
        ], aliases=[(1, "\u043e\u0444\u0438\u0441", "\u043e\u0444\u0438\u0441", 0)])
        pl = C.list_places(507121583, p)
        assert len(pl) == 2  # owner only
        assert pl[0]["name"] == "\u0414\u043e\u043c" and pl[1]["name"] == "\u0420\u0430\u0431\u043e\u0442\u0430"  # ORDER BY name
        assert pl[1]["aliases"] == ["\u043e\u0444\u0438\u0441"]


def test_list_empty():
    with tempfile.TemporaryDirectory() as d:
        p = str(pathlib.Path(d) / "r.db")
        _mkdb(p, [])
        assert C.list_places(507121583, p) == []


def test_list_no_db():
    assert C.list_places(507121583, "/nonexistent.db") == []


def test_render_empty():
    assert "\u041d\u0435\u0442 \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u0445" in C.render_places([])


def test_render_full():
    places = [{"id": 1, "name": "\u0414\u043e\u043c", "lat": 55.860893, "lon": 38.460704,
               "address": "\u041d\u043e\u0433\u0438\u043d\u0441\u043a", "radius_m": 100, "aliases": ["\u0434\u043e\u043c\u043e\u0439"]}]
    out = C.render_places(places)
    assert "1. \u0414\u043e\u043c \u2014 \u041d\u043e\u0433\u0438\u043d\u0441\u043a" in out
    assert "R100\u043c" in out and "55.86089, 38.46070" in out


def test_render_no_address():
    out = C.render_places([{"id": 1, "name": "X", "lat": 1.0, "lon": 2.0,
                            "address": None, "radius_m": 0, "aliases": []}])
    assert "1. X" in out and "1.00000, 2.00000" in out
