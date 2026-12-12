"""
Пример: комнаты на FastAPI под uvicorn-sticky.

Показывает три возможности библиотеки:
  1. свой префикс ключа      — адреса начинаются с /example_wr/, а не с /wr/ по умолчанию;
  2. предел соединений       — не больше MAX на один воркер, лишние получают 503;
  3. sticky_uuid()           — новая комната достаётся менее занятому воркеру.

Префикс и предел заданы в run.py, поэтому запускать нужно им (из корня проекта):

    python examples/fastapi_ex/run.py

Всё состояние лежит в обычных переменных в памяти процесса. Запросы с одним ключом
приходят в один воркер, поэтому счётчики растут подряд, а участники комнаты видят друг друга.
"""

import os
from collections import Counter
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect

from uvicorn_sticky import current_worker, sticky_uuid

# this const only for example u can set with .env check run.py there you can setup it to
PREFIX = "/example_wr"  # тот же префикс стоит в run.py: StickyConfig(prefix="/example_wr/")

info = current_worker()  # None, если запущено обычным Uvicorn
LABEL = info.label if info else f"pid{os.getpid()}"

# Обычные переменные в памяти ЭТОГО воркера. Другие воркеры их не видят.
hits = 0
hits_for_key: Counter[str] = Counter()
rooms: dict[str, dict[str, WebSocket]] = {}  # комната -> {имя: соединение}


@asynccontextmanager
async def lifespan(app: FastAPI):
    print(f"[{LABEL}] приложение запущено", flush=True)  # выполняется в каждом воркере
    yield
    print(f"[{LABEL}] приложение остановлено, обработало {hits}", flush=True)


app = FastAPI(lifespan=lifespan)


def who() -> dict:
    return {
        "worker": LABEL,
        "index": info.index if info else None,
        "total": info.total if info else None,
        "pid": os.getpid(),
    }


# ---------- запросы без ключа: попадают в любой воркер ----------


@app.get("/health")
async def health():
    return who()


@app.post("/rooms")
async def create_room():
    """
    Создать комнату. Запрос без ключа, его обработает любой воркер.
    sticky_uuid() выдаёт ключ, который приведёт в менее занятый воркер, —
    поэтому "created_by" здесь и "worker" в ответах комнаты могут различаться.
    """
    room = sticky_uuid()
    return {"room": room, "url": f"{PREFIX}/{room}", "created_by": LABEL}


# ---------- запросы с ключом: один ключ — один воркер ----------


@app.get(PREFIX + "/{key}")
async def by_key(key: str):
    global hits
    hits += 1
    hits_for_key[key] += 1
    members = len(rooms.get(key, {}))
    return {**who(), "key": key, "hits_for_key": hits_for_key[key], "members": members}


@app.post(PREFIX + "/{key}")
async def upload(key: str, request: Request):
    body = await request.body()
    return {**who(), "key": key, "received": len(body)}


# Подключение: ws://127.0.0.1:8000/example_wr/<комната>?name=<имя участника>
@app.websocket(PREFIX + "/{room}")
async def room_ws(ws: WebSocket, room: str, name: str):
    await ws.accept()
    members = rooms.setdefault(room, {})
    members[name] = ws
    await ws.send_json({"type": "hello", "worker": LABEL, "members": len(members)})
    try:
        while True:
            text = await ws.receive_text()
            for peer_name, peer in members.items():
                if peer_name != name:
                    await peer.send_json({"type": "msg", "from": name, "text": text, "worker": LABEL})
    except WebSocketDisconnect:
        pass
    finally:
        if members.get(name) is ws:  # удаляем только своё соединение
            del members[name]
            if not members:
                rooms.pop(room, None)
