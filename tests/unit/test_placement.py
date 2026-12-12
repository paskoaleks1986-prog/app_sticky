"""Подбор ключа под наименее занятый воркер."""

import os
import re
import time

from uvicorn_sticky import sticky_uuid
from uvicorn_sticky.balancing import pick_worker
from uvicorn_sticky.placement import choose_target, make_key, read_loads, write_load

LABELS = ["W0", "W1", "W2"]


def test_make_key_gives_a_key_that_leads_to_the_target():
    for target in LABELS:
        key = make_key(target, LABELS)
        assert re.fullmatch(r"[0-9a-f]{32}", key)  # обычный UUID без дефисов
        assert pick_worker(key, LABELS) == target


def test_choose_target_prefers_the_less_busy_of_two():
    assert {choose_target({"W0": 10, "W1": 2}) for _ in range(50)} == {"W1"}


def test_busiest_of_three_is_never_chosen():
    """Из трёх берутся двое наугад, из них — менее занятый. Самый занятый не выигрывает никогда."""
    chosen = {choose_target({"W0": 100, "W1": 0, "W2": 1}) for _ in range(200)}
    assert chosen == {"W1", "W2"}


def test_full_workers_are_skipped_when_there_is_a_limit():
    assert {choose_target({"W0": 5, "W1": 5, "W2": 4}, limit=5) for _ in range(50)} == {"W2"}


def test_when_everyone_is_full_the_least_busy_is_taken():
    assert choose_target({"W0": 9, "W1": 7, "W2": 8}, limit=5) == "W1"


def test_single_worker_and_no_workers():
    assert choose_target({"W0": 3}) == "W0"
    assert choose_target({}) is None


def test_loads_are_written_and_read_back(tmp_path):
    write_load(str(tmp_path), "W0", 7)
    write_load(str(tmp_path), "W1", 0)
    assert read_loads(str(tmp_path), LABELS) == {"W0": 7, "W1": 0}  # W2 ничего не писал: его нет


def test_stale_and_broken_files_are_ignored(tmp_path):
    write_load(str(tmp_path), "W0", 7)
    write_load(str(tmp_path), "W1", 3)
    old = time.time() - 60
    os.utime(tmp_path / "W1.load", (old, old))  # воркер давно не обновлял файл: считаем, что его нет
    (tmp_path / "W2.load").write_text("мусор")
    assert read_loads(str(tmp_path), LABELS) == {"W0": 7}


def test_sticky_uuid_outside_a_worker_is_a_plain_uuid():
    assert re.fullmatch(r"[0-9a-f]{32}", sticky_uuid())
