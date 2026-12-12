"""Разбор первой строки запроса: это HTTP? какой в ней ключ привязки?"""

import pytest

from uvicorn_sticky.key import extract_key, is_request_line, key_pattern


@pytest.mark.parametrize(
    "head, key",
    [
        (b"GET /wr/abc HTTP/1.1\r\nHost: x\r\n\r\n", "abc"),
        (b"GET /wr/abc?color=red HTTP/1.1\r\n", "abc"),  # query не мешает
        (b"GET /wr/abc/state HTTP/1.1\r\n", "abc"),  # вложенный путь
        (b"POST /wr/room-42_a HTTP/1.1\r\n", "room-42_a"),  # любой метод, дефис и _
        (b"GET /wr/" + b"k" * 64 + b" HTTP/1.1\r\n", "k" * 64),  # предельная длина
    ],
)
def test_key_found(head, key):
    assert extract_key(head) == key


@pytest.mark.parametrize(
    "head",
    [
        b"GET /docs HTTP/1.1\r\n",  # путь без ключа
        b"GET /wr/ HTTP/1.1\r\n",  # пустой ключ
        b"GET /wr/" + b"k" * 65 + b" HTTP/1.1\r\n",  # слишком длинный
        b"GET /wr/a.b HTTP/1.1\r\n",  # недопустимый символ
        b"GET /api/wr/abc HTTP/1.1\r\n",  # /wr/ не в начале пути
        b"",
    ],
)
def test_no_key(head):
    assert extract_key(head) is None


@pytest.mark.parametrize(
    "head",
    [
        b"GET / HTTP/1.1\r\nHost: x\r\n\r\n",
        b"POST /wr/abc HTTP/1.0\r\n",
        b"DELETE /a/b?c=d HTTP/1.1\r\n",
    ],
)
def test_looks_like_http(head):
    assert is_request_line(head)


@pytest.mark.parametrize(
    "head",
    [
        b"",
        b"HELLO\r\n\r\n",  # не HTTP
        b"GET /wr/abc",  # строка не дошла целиком
        b"get / HTTP/1.1\r\n",  # метод не заглавными
        b"GET / HTTP/2.0\r\n",  # HTTP/2 не поддерживаем
        b"\x16\x03\x01\x02\x00\x01\x00",  # начало TLS: кто-то пришёл по https
    ],
)
def test_not_http(head):
    assert not is_request_line(head)


# ---------- свой префикс ----------


@pytest.mark.parametrize(
    "prefix, head, key",
    [
        ("/rooms/", b"GET /rooms/abc HTTP/1.1\r\n", "abc"),
        ("/api/v1/game/", b"GET /api/v1/game/abc/state HTTP/1.1\r\n", "abc"),  # префикс из нескольких частей
        ("/", b"GET /abc/anything HTTP/1.1\r\n", "abc"),  # ключ — самая первая часть пути
    ],
)
def test_key_found_with_custom_prefix(prefix, head, key):
    assert extract_key(head, key_pattern(prefix)) == key


def test_default_prefix_is_not_a_key_under_custom_prefix():
    assert extract_key(b"GET /wr/abc HTTP/1.1\r\n", key_pattern("/rooms/")) is None


def test_prefix_is_taken_literally():
    """Точка в префиксе — это точка, а не «любой символ» регулярного выражения."""
    assert extract_key(b"GET /aXb/abc HTTP/1.1\r\n", key_pattern("/a.b/")) is None
    assert extract_key(b"GET /a.b/abc HTTP/1.1\r\n", key_pattern("/a.b/")) == "abc"
