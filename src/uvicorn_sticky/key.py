"""Разбор первой строки HTTP-запроса: проверка формата и извлечение ключа привязки."""

import re

# "GET /путь HTTP/1.1\r\n": метод заглавными буквами, путь без пробелов, версия 1.0 или 1.1
REQUEST_LINE_RE = re.compile(rb"^[A-Z]{1,16} \S{1,2000} HTTP/1\.[01]\r\n")


def is_request_line(head: bytes) -> bool:
    """Похоже ли начало соединения на HTTP/1.x-запрос с полной первой строкой."""
    return REQUEST_LINE_RE.match(head) is not None


DEFAULT_PREFIX = "/wr/"  # начало пути, сразу после которого стоит ключ


def key_pattern(prefix: str) -> re.Pattern[bytes]:
    """
    Шаблон для поиска ключа под заданным префиксом.
    Ключ — часть пути сразу после префикса: буквы, цифры, "_" и "-", не длиннее 64 символов.
    """
    return re.compile(rb"^[A-Z]+ " + re.escape(prefix.encode("ascii")) + rb"([0-9A-Za-z_-]{1,64})[ ?/]")


KEY_RE = key_pattern(DEFAULT_PREFIX)


def extract_key(head: bytes, pattern: re.Pattern[bytes] = KEY_RE) -> str | None:
    """Ключ привязки из первой строки запроса или None, если его там нет."""
    m = pattern.match(head)
    return m.group(1).decode("ascii") if m else None
