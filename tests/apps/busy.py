"""Приложение для тестов: сразу после старта грузит процессор на 100 %."""

import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI


def spin() -> None:
    while True:
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    threading.Thread(target=spin, daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan)
