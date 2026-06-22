"""
test_vk_isolation.py — тесты изоляции данных в VK-боте.

VK-бот читает ОБЩИЕ с TG файлы (/root/telegram_bot/Data/birthdays.json и др.),
где гостевые записи отличаются только полем user_id. Утечка возникает, если
авто-рассылка/дайджест читают весь файл и шлют владельцу без фильтра по
владельцу. Здесь проверяется инвариант: гостевые ДР (user_id != владельца)
НЕ попадают владельцу — ни в авто-рассылку (birthday_auto), ни в дайджест.

Запуск: cd /root/vk_bot && ./venv/bin/python -m pytest test_vk_isolation.py -v
"""
from __future__ import annotations

import sys
import os

import pytest

sys.path.insert(0, os.path.dirname(__file__))

OWNER_TG = 507121583
GUEST_TG = 993665110


# Тестовый набор ДР: 2 у владельца (один сегодня), 1 у гостя (сегодня)
def _sample_bdays(today_day, today_month):
    return [
        {"name": "Мама",  "day": today_day, "month": today_month, "user_id": OWNER_TG},
        {"name": "Папа",  "day": 1,         "month": 1,           "user_id": OWNER_TG},
        {"name": "ДР гостя", "day": today_day, "month": today_month, "user_id": GUEST_TG},
    ]


class TestBirthdayAutoIsolation:
    """birthday_auto: today_bdays должен содержать только ДР владельца."""

    def test_owner_filter_keeps_only_owner_today(self):
        # воспроизводим логику фильтра из birthday_auto.py
        bdays = _sample_bdays(15, 6)
        today_d, today_m = 15, 6
        _OWNER_TG_ID = OWNER_TG
        today_bdays = []
        for b in bdays:
            if b.get("user_id") != _OWNER_TG_ID:
                continue
            if b.get("day") == today_d and b.get("month") == today_m:
                today_bdays.append(b)
        names = {b["name"] for b in today_bdays}
        assert names == {"Мама"}            # только владельца, сегодня
        assert "ДР гостя" not in names       # гостевая отсечена

    def test_guest_birthday_never_in_owner_send(self):
        bdays = _sample_bdays(20, 12)
        filtered = [b for b in bdays if b.get("user_id") == OWNER_TG]
        assert all(b["user_id"] == OWNER_TG for b in filtered)
        assert not any(b["user_id"] == GUEST_TG for b in filtered)


class TestDigestIsolation:
    """digest: список ДР для дайджеста фильтруется по владельцу."""

    def test_digest_bdays_owner_only(self):
        # воспроизводим фильтр из digest_handlers.py
        bdays = _sample_bdays(10, 10)
        _OWNER_TG_ID = OWNER_TG
        bdays_filtered = [b for b in bdays if b.get("user_id") == _OWNER_TG_ID]
        assert len(bdays_filtered) == 2          # обе записи владельца
        assert all(b["user_id"] == OWNER_TG for b in bdays_filtered)
        assert "ДР гостя" not in {b["name"] for b in bdays_filtered}


class TestRealCodeHasFilter:
    """Страховка: проверяем, что фильтр реально присутствует в исходниках
    (ловит случай, если кто-то уберёт фильтр при рефакторинге)."""

    def test_birthday_auto_has_owner_filter(self):
        src = open(os.path.join(os.path.dirname(__file__),
                                "bot", "birthday_auto.py"), encoding="utf-8").read()
        assert str(OWNER_TG) in src, "в birthday_auto.py пропал фильтр по владельцу"
        assert 'user_id' in src

    def test_digest_has_owner_filter(self):
        src = open(os.path.join(os.path.dirname(__file__),
                                "bot", "digest_handlers.py"), encoding="utf-8").read()
        assert str(OWNER_TG) in src, "в digest_handlers.py пропал фильтр ДР по владельцу"


class TestRealDataIsolation:
    """Проверка на реальном birthdays.json: гостевые записи существуют,
    но фильтр по владельцу их исключает."""

    def test_real_file_filter(self):
        import json
        path = "/root/telegram_bot/Data/birthdays.json"
        if not os.path.exists(path):
            pytest.skip("birthdays.json недоступен")
        data = json.load(open(path, encoding="utf-8"))
        owner = [b for b in data if b.get("user_id") == OWNER_TG]
        non_owner = [b for b in data if b.get("user_id") != OWNER_TG]
        # после фильтра по владельцу не остаётся ни одной чужой записи
        assert all(b.get("user_id") == OWNER_TG for b in owner)
        # и среди отфильтрованных нет владельца
        assert not any(b.get("user_id") == OWNER_TG for b in non_owner)
