"""
Загрузка воркера: сколько процессора и памяти тратит его процесс.

Цифры берутся из Linux (/proc/<pid>/stat), приложение для этого ничего не делает.
Здесь только наблюдение: на выбор воркера для соединения загрузка не влияет.
"""

import os
from dataclasses import dataclass

TICKS_PER_SECOND = os.sysconf("SC_CLK_TCK")  # в этих «тиках» ядро считает процессорное время
PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")  # в «страницах» ядро считает память


def parse_stat(
    text: str, ticks_per_second: int = TICKS_PER_SECOND, page_size: int = PAGE_SIZE
) -> tuple[float, int]:
    """Из строки /proc/<pid>/stat: (секунд процессора потрачено с запуска, байт памяти занято)."""
    # Второе поле — имя процесса в скобках, в нём могут быть пробелы. Режем по последней скобке.
    fields = text.rsplit(")", 1)[1].split()
    user_ticks, system_ticks, memory_pages = int(fields[11]), int(fields[12]), int(fields[21])
    return (user_ticks + system_ticks) / ticks_per_second, memory_pages * page_size


def read_usage(pid: int) -> tuple[float, int] | None:
    """То же для живого процесса. None, если процесса уже нет."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return parse_stat(f.read())
    except (OSError, IndexError, ValueError):
        return None


@dataclass
class Meter:
    """
    Счётчик одного воркера. Получает замеры и отвечает на два вопроса:
    на сколько процентов воркер загружен и пора ли об этом предупреждать.
    """

    limit: float  # выше этого процента воркер считается перегруженным
    hold: float  # столько секунд подряд он должен быть перегружен, чтобы мы предупредили
    _cpu_seconds: float | None = None  # прошлый замер
    _at: float = 0.0
    _over_since: float | None = None  # с какого момента перегружен
    _warned: bool = False  # об этом перегрузе уже сообщили

    def feed(self, cpu_seconds: float, now: float) -> tuple[float | None, bool]:
        """Новый замер. Возвращает (процент загрузки или None, надо ли предупредить сейчас)."""
        previous, previous_at = self._cpu_seconds, self._at
        self._cpu_seconds, self._at = cpu_seconds, now
        if previous is None or cpu_seconds < previous or now <= previous_at:
            # первый замер или процесс перезапущен (счётчик пошёл с нуля): сравнивать не с чем
            self._over_since, self._warned = None, False
            return None, False

        percent = (cpu_seconds - previous) / (now - previous_at) * 100
        if percent < self.limit:
            self._over_since, self._warned = None, False
            return percent, False
        if self._over_since is None:
            self._over_since = now
        warn = not self._warned and now - self._over_since >= self.hold
        if warn:
            self._warned = True
        return percent, warn