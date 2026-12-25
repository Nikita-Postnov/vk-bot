"""Scoped access to TG/MiniApp flat JSON shared with the VK bot.

Use the same .quick.lock as the existing TG/Dashboard writer. Never turn
unreadable data into an empty list or overwrite a concurrent change.
"""
from contextvars import ContextVar
from pathlib import Path
import fcntl
import json
import os
import stat
import tempfile

_snapshots = ContextVar("vk_flat_snapshots", default=None)


def _raw(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _decode(raw):
    records = [] if raw is None else json.loads(raw)
    if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
        raise ValueError("Неверный формат общего хранилища; данные не изменены")
    return records


def _owned(row, uid, legacy_owner):
    owner = row.get("user_id")
    return owner == uid or (owner is None and uid == legacy_owner)


def read_owned(path, uid, *, legacy_owner=None):
    path = Path(path).absolute()
    raw = _raw(path)
    records = _decode(raw)
    snapshots = dict(_snapshots.get() or {})
    snapshots[path] = raw
    _snapshots.set(snapshots)
    return [row for row in records if _owned(row, uid, legacy_owner)]


def _replace(path, raw, payload):
    metadata = path.stat() if raw is not None else None
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".vk-save-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(payload)
            file.flush()
            os.fchmod(file.fileno(), stat.S_IMODE(metadata.st_mode) if metadata else 0o600)
            if metadata and hasattr(os, "fchown"):
                os.fchown(file.fileno(), metadata.st_uid, metadata.st_gid)
            os.fsync(file.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


def save_owned(path, uid, records, *, legacy_owner=None):
    path = Path(path).absolute()
    if not all(isinstance(row, dict) and _owned(row, uid, legacy_owner) for row in records):
        raise ValueError("Попытка записи чужих данных")
    snapshots = _snapshots.get() or {}
    if path not in snapshots:
        raise RuntimeError("Обнови список перед сохранением")
    with open(str(path) + ".quick.lock", "a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        raw = _raw(path)
        if raw != snapshots[path]:
            raise RuntimeError("Список уже изменился. Обнови и повтори")
        old = _decode(raw)
        replacement = iter(records)
        merged = []
        for row in old:
            if _owned(row, uid, legacy_owner):
                value = next(replacement, None)
                if value is not None:
                    merged.append(value)
            else:
                merged.append(row)
        merged.extend(replacement)
        payload = json.dumps(merged, ensure_ascii=False, indent=2).encode("utf-8")
        _replace(path, raw, payload)
        updated = dict(snapshots)
        updated[path] = payload
        _snapshots.set(updated)


def allocate_note_id(notes_path):
    """The same monotonic counter and lock used by Telegram and Dashboard."""
    path = Path(notes_path).absolute()
    sequence = path.with_name("notes_seq.txt")
    with open(str(sequence) + ".lock", "a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        records = _decode(_raw(path))
        maximum = max((row["id"] for row in records if type(row.get("id")) is int), default=0)
        raw = _raw(sequence)
        saved = int(raw) if raw is not None else 0
        if saved < 0:
            raise ValueError("Некорректный счётчик номеров заметок")
        result = max(0, maximum, saved) + 1
        _replace(sequence, raw, str(result).encode("ascii"))
        return result


def _todo_map(raw):
    data = {} if raw is None else json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Неверный формат общего списка задач")
    return data


def _validate_lists(lists):
    if not isinstance(lists, dict) or not all(
        isinstance(name, str) and isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
        for name, rows in lists.items()
    ):
        raise ValueError("Повреждён список задач; данные не изменены")


def read_todos(path, uid, *, legacy_owner=507121583):
    path = Path(path).absolute()
    raw = _raw(path)
    data = _todo_map(raw)
    lists = data.get(str(uid), {})
    _validate_lists(lists)
    snapshots = dict(_snapshots.get() or {})
    snapshots[path] = raw
    _snapshots.set(snapshots)
    # Legacy root lists belonged to the owner, not to guests. Keep them
    # read-only until the established Dashboard migration has run.
    if uid == legacy_owner:
        merged = dict(lists)
        for name, rows in data.items():
            if isinstance(rows, list):
                merged[name] = list(merged.get(name, [])) + rows
        _validate_lists(merged)
        lists = merged
    return lists


def save_todos(path, uid, lists):
    _validate_lists(lists)
    path = Path(path).absolute()
    snapshots = _snapshots.get() or {}
    if path not in snapshots:
        raise RuntimeError("Обнови список перед сохранением")
    with open(str(path) + ".quick.lock", "a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        raw = _raw(path)
        if raw != snapshots[path]:
            raise RuntimeError("Список уже изменился. Обнови и повтори")
        data = _todo_map(raw)
        if any(isinstance(rows, list) for rows in data.values()):
            raise ValueError("Старый формат задач: требуется миграция через MiniApp")
        data[str(uid)] = lists
        payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        _replace(path, raw, payload)
        updated = dict(snapshots)
        updated[path] = payload
        _snapshots.set(updated)


def next_todo_id(db, uid, lists):
    """Match MiniApp's owner-wide ID allocation, including recoverable items."""
    import sqlite3
    from contextlib import closing
    maximum = max((row["id"] for rows in lists.values() for row in rows if type(row.get("id")) is int), default=0)
    path = Path(db).resolve()
    if path.is_file():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as connection:
            if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='np_personal_trash'").fetchone():
                stored = connection.execute(
                    "SELECT COALESCE(MAX(rid),0) FROM np_personal_trash WHERE uid=? AND kind='todo'",
                    (uid,),
                ).fetchone()
                maximum = max(maximum, int(stored[0]))
    return maximum + 1
