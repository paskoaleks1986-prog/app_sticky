"""sticky_uuid(): новые ключи достаются менее занятому воркеру, в какой бы воркер ни пришёл запрос."""

import asyncio
import time

import websockets

from uvicorn_sticky.balancing import pick_worker

APP = "tests.apps.keys_app:app"
LABELS = ["W0", "W1"]


def test_new_keys_go_to_the_less_busy_worker(start_runner):
    r = start_runner(workers=2, app=APP)
    r.wait_for("на связи 2/2")

    async def scenario():
        held = []
        for _ in range(6):  # шесть клиентов в одной комнате: один воркер занят, второй пуст
            ws = await websockets.connect(f"ws://127.0.0.1:{r.port}/wr/busyroom")
            busy = await asyncio.wait_for(ws.recv(), 3)
            held.append(ws)
        await asyncio.sleep(2.5)  # воркеры сообщают о своей занятости раз в секунду

        answers = [await asyncio.to_thread(r.get, "/new") for _ in range(20)]
        for ws in held:
            await ws.close()
        return busy, answers

    busy, answers = asyncio.run(scenario())
    free = next(label for label in LABELS if label != busy)
    assert {a["asked"] for a in answers} == set(LABELS)  # запросы приходили в оба воркера...
    assert {pick_worker(a["key"], LABELS) for a in answers} == {free}  # ...а все ключи ведут в свободный


def test_keys_are_spread_when_workers_are_equally_free(start_runner):
    r = start_runner(workers=2, app=APP)
    r.wait_for("на связи 2/2")
    time.sleep(2.5)
    targets = {pick_worker(r.get("/new")["key"], LABELS) for _ in range(40)}
    assert targets == set(LABELS)
