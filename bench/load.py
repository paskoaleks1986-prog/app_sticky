"""
Генератор нагрузки: пары клиентов (red + blue) в комнатах, red шлёт сообщения в ровном темпе.

Темп фиксированный (сообщение каждые 1/rate секунды), а не «как можно быстрее»:
так меряется время пути сообщения, а не длина очереди захлебнувшегося сервера.

Меряются две разные вещи, и смешивать их нельзя:
    путь        — от реальной отправки сообщения до его прихода к blue (это и есть задержка сервера);
    отставание  — на сколько генератор сам опоздал с отправкой относительно расписания.
Таймер event loop срабатывает с точностью около 1 мс, поэтому отставание — до миллисекунды.
Это шум генератора: в задержку сервера он не входит и показывается отдельно.
"""

import asyncio
import contextlib
import os
import random
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from multiprocessing import get_context

import websockets

CONNECT_AT_ONCE = 50  # одновременно открываемых комнат на один процесс генератора
CONNECT_TIMEOUT = 10.0
DRAIN_TIMEOUT = 2.0  # сколько ждём опоздавшие сообщения после конца замера


@dataclass(frozen=True)
class Plan:
    url: str  # ws://127.0.0.1:8101
    rooms: int  # комнат на один процесс генератора
    rate: float  # сообщений в секунду в каждой комнате
    warmup: float  # секунд прогрева (не считается)
    duration: float  # секунд замера
    core: int | None = None  # ядро, к которому привязать процесс генератора


@dataclass
class Result:
    rooms_ok: int = 0
    rooms_failed: int = 0
    sent: int = 0
    received: int = 0
    latency_ms: list[float] = field(default_factory=list)  # путь сообщения
    lag_ms: list[float] = field(default_factory=list)  # отставание генератора от расписания
    connect_ms: list[float] = field(default_factory=list)  # подключение пары

    def merge(self, other: "Result") -> None:
        self.rooms_ok += other.rooms_ok
        self.rooms_failed += other.rooms_failed
        self.sent += other.sent
        self.received += other.received
        self.latency_ms += other.latency_ms
        self.lag_ms += other.lag_ms
        self.connect_ms += other.connect_ms


async def _room(plan: Plan, res: Result, gate: asyncio.Semaphore, ready: list[int], go: asyncio.Event) -> None:
    room = uuid.uuid4().hex
    red = blue = None
    try:
        async with gate:
            started = time.perf_counter()
            red = await websockets.connect(f"{plan.url}/ws/{room}", open_timeout=CONNECT_TIMEOUT)
            blue = await websockets.connect(f"{plan.url}/ws/{room}", open_timeout=CONNECT_TIMEOUT)
            await asyncio.wait_for(asyncio.gather(red.recv(), blue.recv()), CONNECT_TIMEOUT)  # оба "ready"
            res.connect_ms.append((time.perf_counter() - started) * 1000)
        res.rooms_ok += 1
    except Exception:
        res.rooms_failed += 1
        for sock in (red, blue):
            if sock is not None:
                await sock.close()
        red = blue = None
    finally:
        ready[0] += 1

    await go.wait()  # стартуем все вместе, когда подключились все комнаты
    if red is None or blue is None:
        return

    got = 0

    async def receive() -> None:
        nonlocal got
        async for text in blue:
            kind, _, sent_at = str(text).partition("|")
            if kind == "m":
                res.latency_ms.append((time.perf_counter() - float(sent_at)) * 1000)
                res.received += 1
                got += 1

    receiver = asyncio.create_task(receive())
    interval = 1 / plan.rate
    first = time.perf_counter() + random.random() * interval  # комнаты не шлют все в один и тот же миг
    warm = round(plan.warmup * plan.rate)
    total = warm + round(plan.duration * plan.rate)
    sent = 0
    try:
        for i in range(total):
            due = first + i * interval
            pause = due - time.perf_counter()
            if pause > 0:
                await asyncio.sleep(pause)
            if i < warm:
                await red.send("w|0")
                continue
            now = time.perf_counter()
            res.lag_ms.append((now - due) * 1000)
            await red.send(f"m|{now!r}")
            res.sent += 1
            sent += 1
        deadline = time.perf_counter() + DRAIN_TIMEOUT
        while got < sent and time.perf_counter() < deadline:  # noqa: ASYNC110 — ждём опоздавшие
            await asyncio.sleep(0.02)
    except Exception:  # соединение оборвалось: недошедшее и так посчитано как потеря
        pass
    finally:
        receiver.cancel()
        with contextlib.suppress(Exception):
            await red.close()
            await blue.close()


async def _run(plan: Plan) -> Result:
    res = Result()
    gate = asyncio.Semaphore(CONNECT_AT_ONCE)
    ready = [0]
    go = asyncio.Event()
    tasks = [asyncio.create_task(_room(plan, res, gate, ready, go)) for _ in range(plan.rooms)]
    while ready[0] < plan.rooms:  # noqa: ASYNC110
        await asyncio.sleep(0.02)
    go.set()
    await asyncio.gather(*tasks)
    return res


def _process(plan: Plan) -> Result:
    if plan.core is not None and hasattr(os, "sched_setaffinity"):
        os.sched_setaffinity(0, {plan.core})
    try:
        import uvloop

        return uvloop.run(_run(plan))
    except ImportError:
        return asyncio.run(_run(plan))


def run_load(plans: list[Plan]) -> Result:
    """Запускает по одному процессу генератора на каждый план и складывает результаты."""
    total = Result()
    with ProcessPoolExecutor(max_workers=len(plans), mp_context=get_context("spawn")) as pool:
        for part in pool.map(_process, plans):
            total.merge(part)
    return total
