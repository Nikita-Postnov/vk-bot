"""Actual VK commands and synthetic cross-platform flat storage, no network."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from bot import flat_records as store
from bot import data_files


def test_foreign_records_and_concurrent_write_are_preserved(tmp_path):
    p = tmp_path / "notes.json"
    initial = [{"id": 1, "user_id": 11, "text": "owner"}, {"id": 2, "user_id": 22, "text": "guest"}]
    p.write_text(json.dumps(initial))
    rows = store.read_owned(p, 11)
    assert rows == [initial[0]]
    rows[0]["text"] = "updated"
    store.save_owned(p, 11, rows)
    assert json.loads(p.read_text()) == [rows[0], initial[1]]
    rows = store.read_owned(p, 11)
    changed = [rows[0], {**initial[1], "text": "new guest"}]
    p.write_text(json.dumps(changed))
    with pytest.raises(RuntimeError, match="изменился"):
        store.save_owned(p, 11, [])
    assert json.loads(p.read_text()) == changed


def test_corrupt_storage_never_becomes_empty(tmp_path):
    p = tmp_path / "birthdays.json"
    p.write_text("{bad")
    with pytest.raises(ValueError):
        store.read_owned(p, 11)
    assert p.read_text() == "{bad"


def test_note_id_uses_global_counter_and_other_users(tmp_path):
    p = tmp_path / "notes.json"
    p.write_text(json.dumps([{"id": 87, "user_id": 22}]))
    assert store.allocate_note_id(p) == 88
    assert store.allocate_note_id(p) == 89
    assert (tmp_path / "notes_seq.txt").read_text() == "89"


def test_shared_user_id_requires_map(monkeypatch):
    monkeypatch.setattr(data_files, "get_tg_user_id", lambda _: None)
    with pytest.raises(ValueError, match="не настроена"):
        data_files.shared_user_key(123)
    monkeypatch.setattr(data_files, "get_tg_user_id", lambda _: 11)
    assert data_files.shared_user_key(123) == "11"


@pytest.fixture
def handlers(monkeypatch, tmp_path):
    monkeypatch.setenv("VK_TOKEN", "synthetic-token-for-offline-tests")
    from bot import birthday_handlers as B, notes_handlers as N
    monkeypatch.setattr(B, "shared_user_key", lambda _: "11")
    monkeypatch.setattr(N, "shared_user_key", lambda _: "11")
    bdays = tmp_path / "birthdays.json"
    notes = tmp_path / "notes.json"
    monkeypatch.setattr(B, "BIRTHDAYS_PATH", bdays)
    monkeypatch.setattr(N, "NOTES_PATH", notes)
    return B, N, bdays, notes


def message():
    return SimpleNamespace(from_id=123, peer_id=123, answer=AsyncMock())


def test_birthday_commands_preserve_foreign_rows_and_flat_schema(handlers):
    B, _, p, _ = handlers
    foreign = {"name":"same", "day":12, "month":5, "user_id":22}
    p.write_text(json.dumps([foreign]))
    m = message()
    asyncio.run(B.cmd_birthday_add(m, "same 12.05"))
    rows = json.loads(p.read_text())
    assert rows[0] == foreign and rows[1]["user_id"] == 11
    asyncio.run(B.cmd_birthdays(m))
    assert "(1 шт.)" in m.answer.await_args.args[0]
    asyncio.run(B.cmd_birthday_del(m, "same"))
    assert json.loads(p.read_text()) == [foreign]


def test_note_commands_hide_and_do_not_delete_foreign_notes(handlers):
    _, N, _, p = handlers
    owner = {"id":1, "text":"mine", "user_id":11}
    foreign = {"id":2, "text":"private guest", "user_id":22}
    p.write_text(json.dumps([owner, foreign]))
    m = message()
    asyncio.run(N.cmd_notes(m))
    assert "private guest" not in m.answer.await_args.args[0]
    asyncio.run(N.cmd_note_del(m, "2"))
    assert json.loads(p.read_text()) == [owner, foreign]
    asyncio.run(N.cmd_note_archive(m, "1"))
    changed = json.loads(p.read_text())
    assert "archived_at" in changed[0] and changed[1] == foreign


def test_voice_note_helper_and_search_use_shared_schema(handlers, monkeypatch, tmp_path):
    _, N, bdays, notes = handlers
    from bot import search_handlers as S
    monkeypatch.setattr(S, "NOTES_PATH", notes)
    monkeypatch.setattr(S, "BIRTHDAYS_PATH", bdays)
    monkeypatch.setattr(S, "TODOS_PATH", tmp_path/"todos.json")
    notes.write_text(json.dumps([{"id":99,"user_id":22,"text":"needle guest"}]))
    bdays.write_text(json.dumps([{"name":"needle birthday guest","day":1,"month":1,"user_id":22},{"name":"needle own","day":2,"month":1,"user_id":11}]))
    nid, tags = N.create_note_record("11", "needle #tag")
    assert nid == 100 and tags
    result = asyncio.run(S._search_all("11",123,"needle"))
    assert len(result)==2 and all("guest" not in label for _,label in result)


def test_smart_delete_never_offers_or_deletes_foreign_notes(handlers, monkeypatch):
    _, N, _, notes = handlers
    from bot import voice_smart_handlers as smart
    monkeypatch.setattr(smart, "_admin_check", lambda _: True)
    monkeypatch.setattr(smart, "shared_user_key", lambda _: "11")
    monkeypatch.setattr(smart.state, "db", SimpleNamespace(list_all_by_user=AsyncMock(return_value=[])))
    original=[{"id":1,"user_id":11,"text":"mine"},{"id":2,"user_id":22,"text":"private guest"}]
    notes.write_text(json.dumps(original))
    async def malicious_model(prompt, items, action):
        assert [x["id"] for x in items] == ["note:1"]
        return {"id":"note:2"}
    monkeypatch.setattr(smart, "_groq_decide", malicious_model)
    asyncio.run(smart.cmd_smart_del(message(),"delete note"))
    assert json.loads(notes.read_text()) == original


def test_todo_commands_keep_other_owner_and_avoid_renumber(handlers, monkeypatch, tmp_path):
    import sqlite3
    from bot import todo_handlers as T
    path = tmp_path / "todos.json"
    db = tmp_path / "reminders.db"
    with sqlite3.connect(db) as connection:
        connection.execute("CREATE TABLE np_personal_trash(uid INTEGER, kind TEXT, rid INTEGER)")
        connection.execute("INSERT INTO np_personal_trash VALUES(11,'todo',19)")
    guest={"default":[{"id":99,"text":"guest","done":False}]}
    original={"11":{"home":[{"id":2,"text":"mine","done":False}]},"22":guest}
    path.write_text(json.dumps(original))
    monkeypatch.setattr(T,"TODOS_PATH",path)
    monkeypatch.setattr(T,"SHARED_DB_PATH",db)
    monkeypatch.setattr(T,"shared_user_key",lambda _:"11")
    m=message()
    asyncio.run(T.cmd_todo_add(m,"new"))
    added=json.loads(path.read_text())
    assert added["11"]["default"][0]["id"]==20
    assert added["22"]==guest
    asyncio.run(T.cmd_todo_del(m,"99"))
    asyncio.run(T.cmd_todos_renumber(m))
    assert json.loads(path.read_text())==added
    asyncio.run(T.cmd_todo_done(m,"2"))
    asyncio.run(T.cmd_todo_done(m,"2"))
    assert json.loads(path.read_text())["11"]["home"][0]["done"] is True


def test_todos_refuse_concurrent_write_and_legacy_migration(tmp_path):
    p=tmp_path/"todos.json"
    p.write_text(json.dumps({"11":{"main":[]}}))
    rows=store.read_todos(p,11)
    other={"11":{"main":[]},"22":{"main":[{"id":1}]}}
    p.write_text(json.dumps(other))
    with pytest.raises(RuntimeError):
        store.save_todos(p,11,rows)
    assert json.loads(p.read_text())==other
    legacy={"old":[{"id":3}]}
    p.write_text(json.dumps(legacy))
    assert store.read_todos(p,22)=={}
    rows=store.read_todos(p,507121583)
    assert rows["old"][0]["id"]==3
    with pytest.raises(ValueError,match="миграция"):
        store.save_todos(p,507121583,rows)
    assert json.loads(p.read_text())==legacy


def test_todo_deadline_parser_writes_an_iso_timestamp(handlers, monkeypatch, tmp_path):
    from datetime import datetime,timedelta
    from zoneinfo import ZoneInfo
    from bot import todo_handlers as T
    path = tmp_path / "todos.json"
    path.write_text(json.dumps({"11":{"main":[{"id":1,"text":"task"}]}}))
    monkeypatch.setattr(T,"TODOS_PATH",path)
    monkeypatch.setattr(T,"shared_user_key",lambda _:"11")
    zone=ZoneInfo("Europe/Moscow")
    monkeypatch.setattr(T.state,"get_user_tz",lambda _:zone)
    goal=(datetime.now(zone)+timedelta(days=2)).replace(hour=18,minute=0,second=0,microsecond=0)
    m=message()
    asyncio.run(T.cmd_todo_deadline(m,"1 "+goal.strftime("%Y-%m-%d %H:%M")))
    assert json.loads(path.read_text())["11"]["main"][0]["deadline_at"]==goal.isoformat()


def test_note_renumber_must_not_change_global_identity(handlers):
    _, N, _, p = handlers
    rows = [{"id":87, "text":"mine", "user_id":11}, {"id":1, "text":"guest", "user_id":22}]
    p.write_text(json.dumps(rows))
    initial = p.read_bytes()
    seq = p.with_name("notes_seq.txt")
    seq.write_text("87")
    m = message()
    asyncio.run(N.cmd_notes_renumber(m))
    assert p.read_bytes() == initial
    assert seq.read_text() == "87"
    assert "отключена" in m.answer.await_args.args[0]


def test_note_duplicate_ids_are_not_mutated(handlers):
    _, N, _, p = handlers
    rows = [{"id":7, "text":"one", "user_id":11}, {"id":7, "text":"two", "user_id":11}]
    p.write_text(json.dumps(rows))
    initial = p.read_bytes()
    m = message()
    asyncio.run(N.cmd_note_upgrade(m, "7 addition"))
    assert p.read_bytes() == initial
    asyncio.run(N.cmd_note_del(m, "7"))
    assert p.read_bytes() == initial


def test_note_archive_restore_matches_telegram_contract(handlers):
    _, N, _, p = handlers
    rows = [{"id":7, "text":"mine", "user_id":11, "archived_at":None}]
    p.write_text(json.dumps(rows))
    initial = p.read_bytes()
    m = message()
    asyncio.run(N.cmd_note_restore(m, "7"))
    assert p.read_bytes() == initial
    assert "не архивирована" in m.answer.await_args.args[0]
    asyncio.run(N.cmd_note_archive(m, "7"))
    first = json.loads(p.read_text())[0]["archived_at"]
    from datetime import datetime
    assert datetime.fromisoformat(first).utcoffset() is not None
    archived = p.read_bytes()
    asyncio.run(N.cmd_note_archive(m, "7"))
    assert p.read_bytes() == archived
    asyncio.run(N.cmd_note_restore(m, "7"))
    assert json.loads(p.read_text()) == rows


def test_smart_delete_refuses_duplicate_note_ids(handlers, monkeypatch):
    _, _, _, notes = handlers
    from bot import voice_smart_handlers as smart
    monkeypatch.setattr(smart, "_admin_check", lambda _: True)
    monkeypatch.setattr(smart, "shared_user_key", lambda _: "11")
    monkeypatch.setattr(smart.state, "db", SimpleNamespace(list_all_by_user=AsyncMock(return_value=[])))
    original = [{"id":7,"user_id":11,"text":"same"}, {"id":7,"user_id":11,"text":"same"}]
    notes.write_text(json.dumps(original))
    initial = notes.read_bytes()
    model = AsyncMock(return_value={"id":"note:7"})
    monkeypatch.setattr(smart,"_groq_decide",model)
    asyncio.run(smart.cmd_smart_del(message(),"delete note"))
    assert notes.read_bytes() == initial
    model.assert_not_awaited()
