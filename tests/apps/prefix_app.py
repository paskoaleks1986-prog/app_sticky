"""Приложение для тестов: ключ стоит под своим префиксом /rooms/."""

from fastapi import FastAPI

from uvicorn_sticky import current_worker

app = FastAPI()


@app.get("/rooms/{room}")
async def room(room: str) -> dict:
    return {"worker": current_worker().label}
