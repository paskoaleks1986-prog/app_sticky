"""Предел соединений на воркер: сверх него клиент получает 503, а не попадает в приложение."""

import asyncio
import urllib.error
import urllib.request

import pytest
import websockets
from websockets.exceptions import InvalidStatus

APP = "examples.fastapi_ex.main:app"


async def join(port: int, name: str):
    ws = await websockets.connect(f"ws://127.0.0.1:{port}/ws/room?name={name}", open_timeout=3)
    await asyncio.wait_for(ws.recv(), 3)  # приветствие: соединение дошло до приложения
    return ws


def test_connections_over_the_limit_get_503(start_runner):
    r = start_runner(workers=1, app=APP, max_connections=3)
    r.wait_for("на связи 1/1")

    async def scenario():
        held = [await join(r.port, f"p{i}") for i in range(3)]  # ровно предел: все проходят
        with pytest.raises(InvalidStatus) as refused:
            await join(r.port, "extra")
        assert refused.value.response.status_code == 503
        for ws in held:
            await ws.close()

    asyncio.run(scenario())


def test_plain_http_is_limited_too(start_runner):
    r = start_runner(workers=1, app=APP, max_connections=2)
    r.wait_for("на связи 1/1")

    async def scenario():
        held = [await join(r.port, f"p{i}") for i in range(2)]
        with pytest.raises(urllib.error.HTTPError) as refused:
            await asyncio.to_thread(urllib.request.urlopen, f"http://127.0.0.1:{r.port}/health", timeout=3)
        assert refused.value.code == 503
        for ws in held:
            await ws.close()

    asyncio.run(scenario())


def test_place_is_free_again_after_disconnect(start_runner):
    r = start_runner(workers=1, app=APP, max_connections=2)
    r.wait_for("на связи 1/1")

    async def scenario():
        first, second = await join(r.port, "a"), await join(r.port, "b")
        await first.close()
        await asyncio.sleep(0.3)
        third = await join(r.port, "c")  # место освободилось
        await second.close()
        await third.close()

    asyncio.run(scenario())


def test_refusals_are_reported_once(start_runner):
    r = start_runner(workers=1, app=APP, max_connections=1)
    r.wait_for("на связи 1/1")

    async def scenario():
        held = await join(r.port, "a")
        for i in range(5):
            with pytest.raises(InvalidStatus):
                await join(r.port, f"x{i}")
        await held.close()

    asyncio.run(scenario())
    lines = [line for line in r.lines if "достигнут предел" in line]
    assert len(lines) == 1
    assert lines[0].startswith("WARNING:") and "W0" in lines[0] and "1" in lines[0]


def test_without_a_limit_nobody_is_refused(start_runner):
    r = start_runner(workers=1, app=APP)
    r.wait_for("на связи 1/1")

    async def scenario():
        held = [await join(r.port, f"p{i}") for i in range(30)]
        for ws in held:
            await ws.close()

    asyncio.run(scenario())
    assert "достигнут предел" not in r.output