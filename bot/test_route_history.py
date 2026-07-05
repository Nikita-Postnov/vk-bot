"""Тесты VK route_history (чистое ядро, без vkbottle)."""
import json
import tempfile
import pathlib
import sys
sys.path.insert(0, "bot")
import route_history_core as C

NOW = 1783200000


def test_ago_all_branches():
    assert C._format_ago(NOW - 30, NOW) == "30\u0441 \u043d\u0430\u0437\u0430\u0434"
    assert C._format_ago(NOW - 600, NOW) == "10\u043c \u043d\u0430\u0437\u0430\u0434"
    assert C._format_ago(NOW - 7200, NOW) == "2\u0447 \u043d\u0430\u0437\u0430\u0434"
    assert C._format_ago(NOW - 259200, NOW) == "3\u0434 \u043d\u0430\u0437\u0430\u0434"
    assert C._format_ago(NOW + 100, NOW) == "0\u0441 \u043d\u0430\u0437\u0430\u0434"


def test_render_empty():
    assert "\u043f\u0443\u0441\u0442\u0430" in C.render_history([])


def test_render_real_format():
    entries = [{"a": {"display": "\u0414\u043e\u043c"}, "b": {"display": "\u0420\u0430\u0431\u043e\u0442\u0430"}, "ts": NOW - 30}]
    out = C.render_history(entries, NOW)
    assert "1. \u0414\u043e\u043c \u2192 \u0420\u0430\u0431\u043e\u0442\u0430" in out


def test_render_limit_5():
    entries = [{"a": {"display": f"A{i}"}, "b": {"display": f"B{i}"}, "ts": NOW} for i in range(10)]
    assert C.render_history(entries, NOW).count("\u2192") == 5


def test_render_missing_display():
    assert "? \u2192 ?" in C.render_history([{"a": {}, "b": {}, "ts": NOW}], NOW)


def test_load_owner_default():
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "h.json"
        p.write_text(json.dumps({"507121583": [{"a": {"display": "X"}, "b": {"display": "Y"}, "ts": NOW}]}), encoding="utf-8")
        assert len(C.load_history(path=str(p))) == 1


def test_load_missing_file():
    assert C.load_history(path="/nonexistent.json") == []
