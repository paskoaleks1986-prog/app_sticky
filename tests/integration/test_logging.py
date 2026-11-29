"""Логи раннера и роутера подчиняются log_level из конфига."""

import os
import re
import signal
import time

LIBRARY_LINE = re.compile(r"^(DEBUG|INFO|WARNING|ERROR|CRITICAL):\s+\[(runner|router|worker)\] ")


def wait_until_serving(r) -> dict:
    """Дождаться первого ответа, не опираясь на строки лога."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            return r.get("/health")
        except OSError:
            time.sleep(0.1)
    raise AssertionError(f"сервер не поднялся. Вывод:\n{r.output}")


def test_info_level_reports_workers(start_runner):
    r = start_runner(workers=2, log_level="info")
    r.wait_for("на связи 2/2: W0, W1")
    assert sorted(r.worker_pids()) == ["W0", "W1"]


def test_every_library_line_has_a_level(start_runner):
    """В библиотеке не осталось print: каждая её строка начинается с уровня."""
    r = start_runner(workers=2, log_level="debug")
    r.wait_for("на связи 2/2")
    r.get("/ws/aaa")
    r.stop()
    ours = [line for line in r.lines if re.search(r"\[(runner|router|worker)\]", line)]
    assert len(ours) >= 6
    assert all(LIBRARY_LINE.match(line) for line in ours), [x for x in ours if not LIBRARY_LINE.match(x)]


def test_warning_level_is_quiet_until_something_goes_wrong(start_runner):
    r = start_runner(workers=2, log_level="warning")
    answer = wait_until_serving(r)
    for _ in range(5):
        r.get("/ws/aaa")
    # При нормальной работе библиотека и Uvicorn молчат (свои print приложение пишет само).
    assert not [line for line in r.lines if re.match(r"^[A-Z]+:\s", line)]

    mark = r.mark()
    os.kill(answer["pid"], signal.SIGKILL)
    line = r.wait_for("перезапускаю (1/5)", since=mark)  # а о падении сообщаем
    assert line.startswith("WARNING:")
    assert "на связи" not in r.output


def test_debug_level_shows_routing_decisions(start_runner):
    r = start_runner(workers=2, log_level="debug")
    r.wait_for("на связи 2/2")
    worker = r.get("/ws/aaa")["worker"]
    line = r.wait_for("ключ aaa")
    assert line == f"DEBUG:    [router] ключ aaa -> {worker}"


def test_giving_up_is_an_error(start_runner):
    r = start_runner(workers=1, app="tests.apps.crashy:app", log_level="warning")
    line = r.wait_for("больше не перезапускаю", timeout=30)
    assert line.startswith("ERROR:")
    assert r.wait_for("все воркеры завершились").startswith("ERROR:")
