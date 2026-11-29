"""Логи библиотеки: уровни, формат, отсутствие дублей."""

import logging

import pytest

from uvicorn_sticky.logs import LOGGER_NAME, get_logger, setup_logging


@pytest.fixture(autouse=True)
def clean_logger():
    """Каждый тест начинает с ненастроенного логгера."""
    root = logging.getLogger(LOGGER_NAME)
    yield
    for handler in list(root.handlers):
        root.removeHandler(handler)
    root.setLevel(logging.NOTSET)


def test_messages_below_level_are_hidden(capsys):
    setup_logging("warning")
    log = get_logger("runner")
    log.info("обычное сообщение")
    log.warning("предупреждение")
    err = capsys.readouterr().err
    assert "обычное сообщение" not in err
    assert "предупреждение" in err


def test_format_shows_level_and_source(capsys):
    setup_logging("info")
    get_logger("router").info("воркер W0 на связи")
    get_logger("runner").error("всё плохо")
    lines = capsys.readouterr().err.splitlines()
    assert lines == ["INFO:     [router] воркер W0 на связи", "ERROR:    [runner] всё плохо"]


def test_debug_level_shows_everything(capsys):
    setup_logging("debug")
    get_logger("router").debug("ключ abc -> W1")
    assert "DEBUG:    [router] ключ abc -> W1" in capsys.readouterr().err


def test_trace_is_accepted_like_in_uvicorn(capsys):
    setup_logging("trace")
    get_logger("router").debug("подробности")
    assert "подробности" in capsys.readouterr().err


def test_setup_twice_does_not_duplicate_lines(capsys):
    setup_logging("info")
    setup_logging("info")
    get_logger("runner").info("один раз")
    assert capsys.readouterr().err.count("один раз") == 1


def test_setup_again_changes_level(capsys):
    setup_logging("error")
    setup_logging("info")
    get_logger("runner").info("теперь видно")
    assert "теперь видно" in capsys.readouterr().err


def test_library_logs_do_not_leak_into_root_logger():
    setup_logging("info")
    assert logging.getLogger(LOGGER_NAME).propagate is False
