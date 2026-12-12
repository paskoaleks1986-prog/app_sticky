"""Запуск примера с настройками. Из корня проекта:  python examples/fastapi_ex/run.py"""

from uvicorn_sticky import StickyConfig, run

if __name__ == "__main__":
    run(
        StickyConfig(
            app="examples.fastapi_ex.main:app",
            workers=4,
            port=8000,
            prefix="/example_wr/",  # ключ ищется в адресах /example_wr/<ключ>/...
            max_connections=1000,  # не больше 1000 открытых соединений на ОДИН воркер, лишние получают 503
        )
    )
