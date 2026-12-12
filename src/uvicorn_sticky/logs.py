"""
Логи библиотеки: стандартный logging под именем "uvicorn_sticky".

Формат повторяет Uvicorn ("INFO:     текст"), чтобы строки раннера, роутера и самого
Uvicorn в терминале выглядели единообразно. После уровня идёт источник: [runner], [router], [worker].
"""

import logging

LOGGER_NAME = "uvicorn_sticky"

# Те же названия уровней, что принимает Uvicorn. "trace" у нас равен "debug".
LEVELS = {
    "critical": logging.CRITICAL,
    "error": logging.ERROR,
    "warning": logging.WARNING,
    "info": logging.INFO,
    "debug": logging.DEBUG,
    "trace": logging.DEBUG,
}


class _Formatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        level = f"{record.levelname}:"
        source = record.name.rsplit(".", 1)[-1]
        line = f"{level:<9} [{source}] {record.getMessage()}"
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


class _Handler(logging.StreamHandler):  # type: ignore[type-arg]
    """Отдельный класс нужен только затем, чтобы узнавать свой обработчик и не добавлять второй."""


def setup_logging(level: str) -> None:
    """Включить вывод логов библиотеки на заданном уровне. Повторный вызов только меняет уровень."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(LEVELS[level.lower()])
    logger.propagate = False  # не дублировать строки через корневой логгер приложения
    if not any(isinstance(h, _Handler) for h in logger.handlers):
        handler = _Handler()  # пишет в stderr, как и Uvicorn
        handler.setFormatter(_Formatter())
        logger.addHandler(handler)


def get_logger(source: str) -> logging.Logger:
    """Логгер части библиотеки: get_logger("router") -> "uvicorn_sticky.router"."""
    return logging.getLogger(f"{LOGGER_NAME}.{source}")
