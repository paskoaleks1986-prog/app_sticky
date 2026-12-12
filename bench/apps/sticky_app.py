"""
Комнаты в памяти процесса: то, ради чего и нужен uvicorn-sticky.

Сообщение участника пересылается остальным участникам той же комнаты напрямую.
Работает правильно, только если вся комната живёт в одном воркере:
под uvicorn-sticky — всегда, под обычным Uvicorn — только при одном воркере.
"""

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

app = FastAPI()
rooms: dict[str, set[WebSocket]] = {}


@app.websocket("/wr/{room}")
async def ws(sock: WebSocket, room: str) -> None:
    await sock.accept()
    members = rooms.setdefault(room, set())
    members.add(sock)
    await sock.send_text("ready")
    try:
        while True:
            text = await sock.receive_text()
            for other in tuple(members):
                if other is not sock:
                    await other.send_text(text)
    except WebSocketDisconnect:
        pass
    finally:
        members.discard(sock)
        if not members:
            rooms.pop(room, None)
