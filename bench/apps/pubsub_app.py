"""
Те же комнаты, но через Redis Pub/Sub: обычный способ жить с несколькими воркерами Uvicorn.

Участники одной комнаты могут оказаться в разных воркерах, поэтому каждое сообщение
публикуется в Redis, а воркер, у которого есть участники комнаты, раздаёт его своим.
"""

import asyncio
import contextlib
import os
import uuid
from collections.abc import AsyncIterator

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from redis.asyncio.client import PubSub

REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
PREFIX = "room:"

redis: Redis
pubsub: PubSub
rooms: dict[str, dict[str, WebSocket]] = {}  # комната -> {id соединения: сокет} (только свои, локальные)


async def listen() -> None:
    """Один слушатель на воркер: получает сообщения комнат из Redis и раздаёт локальным участникам."""
    async for message in pubsub.listen():
        if message["type"] != "message":
            continue
        room = message["channel"].decode()[len(PREFIX) :]
        sender, _, text = message["data"].decode().partition("|")
        for cid, sock in tuple(rooms.get(room, {}).items()):
            if cid != sender:
                with contextlib.suppress(Exception):  # участник мог уйти в эту же секунду
                    await sock.send_text(text)


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    global redis, pubsub
    redis = Redis.from_url(REDIS_URL)
    pubsub = redis.pubsub()
    await pubsub.subscribe("bench:keepalive")  # чтобы слушатель работал и без комнат
    task = asyncio.create_task(listen())
    yield
    task.cancel()
    await pubsub.aclose()
    await redis.aclose()


app = FastAPI(lifespan=lifespan)


@app.websocket("/ws/{room}")
async def ws(sock: WebSocket, room: str) -> None:
    await sock.accept()
    cid = uuid.uuid4().hex
    members = rooms.setdefault(room, {})
    if not members:
        await pubsub.subscribe(PREFIX + room)  # первый локальный участник комнаты
    members[cid] = sock
    await sock.send_text("ready")
    try:
        while True:
            text = await sock.receive_text()
            await redis.publish(PREFIX + room, f"{cid}|{text}")
    except WebSocketDisconnect:
        pass
    finally:
        members.pop(cid, None)
        if not members:
            rooms.pop(room, None)
            await pubsub.unsubscribe(PREFIX + room)
