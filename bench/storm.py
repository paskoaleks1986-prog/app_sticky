"""
Шквал подключений: открыть N WebSocket-соединений одновременно и посчитать, сколько дошло.

Сервер (в другом терминале):
    python -c "from uvicorn_sticky import StickyConfig, run; \\
               run(StickyConfig(app='bench.apps.sticky_app:app', workers=4, port=8000))"

Шквал:
    ulimit -n 20000        # клиенту нужно по дескриптору на соединение
    python -m bench.storm 500 2000 4000
"""

import asyncio
import sys
import time
from collections import Counter

import websockets

URL = "ws://127.0.0.1:8000"
TIMEOUT = 15.0


async def one(i: int, failures: list[str]) -> bool:
    try:
        async with websockets.connect(f"{URL}/ws/storm{i}", open_timeout=TIMEOUT) as sock:
            await asyncio.wait_for(sock.recv(), TIMEOUT)  # приложение отвечает "ready"
    except Exception as e:
        failures.append(type(e).__name__)
        return False
    return True


async def storm(n: int) -> None:
    failures: list[str] = []
    started = time.perf_counter()
    results = await asyncio.gather(*(one(i, failures) for i in range(n)))
    took = time.perf_counter() - started
    good = sum(results)
    mark = "OK  " if good == n else "FAIL"
    why = "  " + ", ".join(f"{name}: {count}" for name, count in Counter(failures).most_common(3)) if failures else ""
    print(f"  {mark} {n:>5} одновременно -> успешно {good:>5}, отказов {n - good:>5}, за {took:.1f} с{why}")


def main() -> None:
    sizes = [int(x) for x in sys.argv[1:]] or [500, 2000, 4000]
    for n in sizes:
        asyncio.run(storm(n))


if __name__ == "__main__":
    main()
