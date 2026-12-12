"""Загрузка воркера: чтение из /proc и решение, пора ли предупреждать."""

import os

from uvicorn_sticky.load import Meter, parse_stat, read_usage

# Строка /proc/<pid>/stat. В скобках имя процесса: в нём бывают пробелы и скобки.
STAT = (
    "4242 (my (odd) name) S 1 4242 4242 0 -1 4194304 500 0 0 0 150 50 0 0 20 0 3 0 100 200000000 3000 "
    "18446744073709551615 0 0"
)


def test_parse_stat_reads_cpu_and_memory():
    cpu_seconds, memory_bytes = parse_stat(STAT, ticks_per_second=100, page_size=4096)
    assert cpu_seconds == 2.0  # utime 150 + stime 50 тиков = 200 тиков = 2 секунды
    assert memory_bytes == 3000 * 4096


def test_read_usage_of_this_process():
    usage = read_usage(os.getpid())
    assert usage is not None
    cpu_seconds, memory_bytes = usage
    assert cpu_seconds >= 0
    assert memory_bytes > 1_000_000  # у Python-процесса точно больше мегабайта


def test_read_usage_of_missing_process_is_none():
    assert read_usage(2**22 + 12345) is None  # такого pid нет


def test_first_sample_gives_no_percent():
    meter = Meter(limit=90, hold=10)
    assert meter.feed(cpu_seconds=5.0, now=100.0) == (None, False)


def test_percent_is_cpu_time_spent_between_two_samples():
    meter = Meter(limit=90, hold=10)
    meter.feed(cpu_seconds=41.20, now=100.0)
    percent, warn = meter.feed(cpu_seconds=42.15, now=101.0)
    assert round(percent) == 95  # 0.95 секунды процессора за 1 секунду
    assert warn is False  # перегружен, но ещё недолго


def test_warns_once_after_being_over_the_limit_long_enough():
    meter = Meter(limit=90, hold=3)
    meter.feed(0.0, now=0.0)
    warns = [meter.feed(float(t), now=float(t))[1] for t in range(1, 8)]  # 100 % каждую секунду
    # перегруз замечен на 1-й секунде, держится 3 секунды -> предупреждение на 4-й, и только одно
    assert warns == [False, False, False, True, False, False, False]


def test_short_spike_does_not_warn():
    meter = Meter(limit=90, hold=3)
    meter.feed(0.0, now=0.0)
    assert meter.feed(1.0, now=1.0)[1] is False  # 100 %
    assert meter.feed(2.0, now=2.0)[1] is False  # 100 %
    assert meter.feed(2.1, now=3.0)[1] is False  # 10 %: отпустило
    assert meter.feed(3.1, now=4.0)[1] is False  # снова 100 %, но отсчёт начался заново


def test_warns_again_in_a_new_episode():
    meter = Meter(limit=90, hold=1)
    meter.feed(0.0, now=0.0)
    assert [meter.feed(float(t), now=float(t))[1] for t in (1, 2)] == [False, True]
    assert meter.feed(2.0, now=3.0)[1] is False  # 0 %: эпизод закончился
    assert [meter.feed(2.0 + t, now=3.0 + t)[1] for t in (1, 2)] == [False, True]


def test_restarted_worker_starts_from_scratch():
    """После перезапуска у нового процесса счётчик процессорного времени снова с нуля."""
    meter = Meter(limit=90, hold=1)
    meter.feed(500.0, now=0.0)
    assert meter.feed(0.1, now=1.0) == (None, False)
