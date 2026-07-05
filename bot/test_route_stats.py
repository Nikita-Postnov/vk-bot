"""Тесты VK route_stats (ядро на temp-БД, без vkbottle)."""
import sqlite3
import tempfile
import pathlib
import sys
sys.path.insert(0, "bot")
import route_stats_core as C

NOW = 1783200000


def _mkdb(path, rows):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE geocode_cache(kind TEXT, cache_key TEXT, "
              "result_json TEXT, created_at INTEGER, PRIMARY KEY(kind,cache_key))")
    for kind, key, ts in rows:
        c.execute("INSERT INTO geocode_cache VALUES(?,?,?,?)", (kind, key, "{}", ts))
    c.commit()
    c.close()


def test_load_groups_by_kind():
    with tempfile.TemporaryDirectory() as d:
        p = str(pathlib.Path(d) / "r.db")
        _mkdb(p, [("photon", "a", NOW - 100), ("photon", "b", NOW - 500), ("ors", "c", NOW - 50)])
        st = C.load_stats(p)
        assert st["photon"]["count"] == 2
        assert st["photon"]["newest"] == NOW - 100 and st["photon"]["oldest"] == NOW - 500
        assert st["ors"]["count"] == 1


def test_load_empty_db():
    with tempfile.TemporaryDirectory() as d:
        p = str(pathlib.Path(d) / "r.db")
        _mkdb(p, [])
        assert C.load_stats(p) == {}


def test_load_no_table():
    assert C.load_stats("/nonexistent.db") == {}


def test_render_empty():
    assert "\u043f\u0443\u0441\u0442" in C.render_stats({})


def test_render_full():
    st = {"photon": {"count": 5, "oldest": NOW - 90 * 86400, "newest": NOW - 3600},
          "ors": {"count": 2, "oldest": NOW - 100, "newest": NOW - 50}}
    out = C.render_stats(st, NOW)
    assert "photon: 5" in out and "ors: 2" in out
    assert "7" in out  # итого
    assert "TTL 30\u0434" in out and "TTL 1\u0434" in out


def test_render_dadata_now_30d():
    # dadata_fwd теперь в _TTL (адреса стабильны) → TTL 30д
    st = {"dadata_fwd": {"count": 4, "oldest": NOW - 100, "newest": NOW - 50}}
    out = C.render_stats(st, NOW)
    assert "dadata_fwd: 4" in out and "TTL 30\u0434" in out


def test_render_truly_unknown_kind_default():
    # kind вне словаря → default 1д (fallback сохранён)
    st = {"mystery": {"count": 1, "oldest": NOW - 100, "newest": NOW - 50}}
    out = C.render_stats(st, NOW)
    assert "mystery: 1" in out and "TTL 1\u0434" in out


def test_fmt_ago():
    assert C._fmt_ago(NOW - 600, NOW) == "10\u043c"
    assert C._fmt_ago(NOW - 7200, NOW) == "2\u0447"
    assert C._fmt_ago(NOW - 259200, NOW) == "3\u0434"
    assert C._fmt_ago(0, NOW) == "\u2014"
    assert C._fmt_ago(None, NOW) == "\u2014"
