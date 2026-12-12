"""
Размещение новых ключей: sticky_uuid() выдаёт ключ, который приведёт в менее занятый воркер.

Роутер выбирает воркер расчётом по ключу и занятость не видит. Поэтому идём с другой стороны:
перебираем случайные ключи, пока расчёт не укажет на нужный воркер. Роутер при этом не меняется
и ничего не запоминает.

Занятость — число открытых соединений. Каждый воркер раз в секунду пишет своё число в файл
во временной папке сервера, остальные воркеры эти файлы читают.
"""

import contextlib
import os
import random
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from .balancing import pick_worker

MAX_AGE = 3.0  # файл старше этого — воркер его не обновляет, значит, воркера сейчас нет


def write_load(run_dir: str, label: str, connections: int) -> None:
    """Воркер сообщает, сколько у него открытых соединений."""
    path = os.path.join(run_dir, f"{label}.load")
    with contextlib.suppress(OSError):  # папку могли уже убрать при остановке сервера
        with open(path + ".tmp", "w") as f:
            f.write(str(connections))
        os.replace(path + ".tmp", path)  # замена целиком: читатель не увидит недописанный файл


def read_loads(run_dir: str, labels: list[str]) -> dict[str, int]:
    """Занятость воркеров, которые сейчас на связи: {имя: число соединений}."""
    loads = {}
    now = time.time()
    for label in labels:
        path = os.path.join(run_dir, f"{label}.load")
        try:
            if now - os.path.getmtime(path) > MAX_AGE:
                continue
            with open(path) as f:
                loads[label] = int(f.read())
        except (OSError, ValueError):
            continue
    return loads


def choose_target(loads: dict[str, int], limit: int | None = None) -> str | None:
    """
    Кому отдать новый ключ. Берём двух воркеров наугад и из них менее занятого.

    Почему не просто самого свободного: цифры обновляются раз в секунду, и все ключи,
    созданные за эту секунду, достались бы одному воркеру.
    """
    if not loads:
        return None
    free = {label: n for label, n in loads.items() if limit is None or n < limit}
    if not free:  # заполнены все: берём наименее занятого, дальше решает предел соединений
        return min(loads, key=lambda label: loads[label])
    pair = random.sample(sorted(free), min(2, len(free)))
    return min(pair, key=lambda label: free[label])


def make_key(target: str, labels: list[str]) -> str:
    """Случайный ключ, для которого расчёт роутера даёт воркер target."""
    while True:
        key = uuid.uuid4().hex
        if pick_worker(key, labels) == target:
            return key


@dataclass(frozen=True)
class Place:
    """Что воркер знает о сервере, чтобы подбирать ключи."""

    labels: list[str]  # имена всех воркеров
    run_dir: str  # временная папка сервера с файлами занятости
    label: str  # имя этого воркера
    connections: Callable[[], int]  # сколько соединений открыто у него прямо сейчас
    limit: int | None  # предел соединений на воркер, если задан


_place: Place | None = None


def _setup(place: Place | None) -> None:
    global _place
    _place = place


def sticky_uuid() -> str:
    """
    Ключ для новой комнаты, сессии и т. п. — вместо uuid.uuid4().hex.

    Под uvicorn-sticky ключ подобран так, что приведёт в менее занятый воркер.
    Под обычным Uvicorn это просто случайный UUID.
    """
    place = _place
    if place is None:
        return uuid.uuid4().hex
    loads = read_loads(place.run_dir, place.labels)
    loads[place.label] = place.connections()  # про себя воркер знает точнее, чем из файла
    target = choose_target(loads, place.limit)
    return make_key(target or place.label, place.labels)
