"""Приложение для тестов: выдаёт ключи через sticky_uuid() и держит WebSocket-соединения."""

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from uvicorn_sticky import current_worker, sticky_uuid

app = FastAPI()


@app.get("/new")
async def new_key() -> dict:
    return {"key": sticky_uuid(), "asked": current_worker().label}


@app.websocket("/wr/{room}")
async def hold(sock: WebSocket, room: str) -> None:
    await sock.accept()
    await sock.send_text(current_worker().label)
    try:
        while True:
            await sock.receive_text()
    except WebSocketDisconnect:
        pass
