"""Раннер следит за загрузкой воркеров и предупреждает о долгом перегрузе."""

import time


def test_overloaded_worker_is_reported(start_runner):
    r = start_runner(workers=1, app="tests.apps.busy:app", cpu_limit=50, cpu_limit_seconds=1)
    line = r.wait_for("загружен на", timeout=15)
    assert line.startswith("WARNING:")
    assert "воркер W0" in line


def test_idle_worker_is_not_reported(start_runner):
    r = start_runner(workers=1, cpu_limit=50, cpu_limit_seconds=1)
    r.wait_for("на связи 1/1")
    time.sleep(4)
    assert "загружен на" not in r.output


def test_debug_level_shows_load_of_every_worker(start_runner):
    r = start_runner(workers=2, log_level="debug")
    line = r.wait_for("загрузка:", timeout=15)
    assert "W0" in line and "W1" in line
