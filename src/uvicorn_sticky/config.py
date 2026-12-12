"""Настройки запуска. Всё, кроме приложения и числа воркеров, задаётся здесь."""

import re
from dataclasses import dataclass

from .key import DEFAULT_PREFIX

LOG_LEVELS = ("critical", "error", "warning", "info", "debug", "trace")  # как у Uvicorn
PREFIX_RE = re.compile(r"^/([A-Za-z0-9._~-]+/)*$")  # "/", "/rooms/", "/api/v1/game/"
LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")  # допустимое имя воркера


@dataclass(frozen=True, slots=True)
class StickyConfig:
    app: str  # "пакет.модуль:переменная", как у Uvicorn
    workers: int = 1
    host: str = "127.0.0.1"
    port: int = 8000
    prefix: str = DEFAULT_PREFIX  # начало пути, после которого стоит ключ: /wr/<ключ>/...
    label: str = "W{index}"  # шаблон имени воркера: W0, W1, ...
    restart: bool = True  # поднимать ли воркер заново, если он упал
    log_level: str = "info"
    cpu_limit: float | None = 90.0  # процент загрузки, выше которого воркер считается перегруженным; None — не следить
    max_connections: int | None = None  # предел открытых соединений на ОДИН воркер; сверх него клиент получает 503
    cpu_limit_seconds: float = 10.0  # сколько секунд подряд он должен быть перегружен, чтобы в лог ушло предупреждение

    def __post_init__(self) -> None:
        object.__setattr__(self, "log_level", self.log_level.lower())  # frozen: обычное присваивание запрещено
        if self.log_level not in LOG_LEVELS:
            raise ValueError(f"log_level должен быть одним из {', '.join(LOG_LEVELS)}; получено {self.log_level!r}")
        module, sep, attr = self.app.partition(":")
        if not sep or not module or not attr or ":" in attr:
            raise ValueError(f'app должен быть вида "пакет.модуль:переменная", получено {self.app!r}')
        if self.workers < 1:
            raise ValueError(f"workers должен быть не меньше 1, получено {self.workers}")
        if not 1 <= self.port <= 65535:
            raise ValueError(f"port должен быть от 1 до 65535, получено {self.port}")
        if self.max_connections is not None and self.max_connections < 1:
            raise ValueError(f"max_connections должен быть не меньше 1 или None, получено {self.max_connections}")

        if self.cpu_limit is not None and self.cpu_limit <= 0:
            raise ValueError(f"cpu_limit должен быть больше 0 или None, получено {self.cpu_limit}")
        if self.cpu_limit_seconds <= 0:
            raise ValueError(f"cpu_limit_seconds должен быть больше 0, получено {self.cpu_limit_seconds}")

        if "{index}" not in self.label:
            raise ValueError(f'label должен содержать "{{index}}", получено {self.label!r}')
        if not LABEL_RE.match(self.label_for(self.workers - 1)):
            raise ValueError(
                f"label даёт недопустимое имя воркера {self.label_for(self.workers - 1)!r}: "
                f"разрешены буквы, цифры, _ и -, не длиннее 32 символов"
            )
        if not PREFIX_RE.match(self.prefix):
            raise ValueError(
                f'prefix должен быть путём, который начинается и заканчивается на "/", '
                f'например "/rooms/"; получено {self.prefix!r}'
            )

    def label_for(self, index: int) -> str:
        return self.label.format(index=index)
