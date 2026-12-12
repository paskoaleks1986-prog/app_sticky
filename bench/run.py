"""
Замер: uvicorn-sticky против обычного Uvicorn.

    docker compose -f bench/compose.yml up -d      # Redis для стенда с Pub/Sub
    python -m bench.run                            # из корня проекта

Стенды (одно и то же по смыслу приложение — комнаты на двоих):
    1. Uvicorn ×N без брокера        — показывает саму проблему: сообщения теряются
    2. Uvicorn ×N + Redis Pub/Sub    — обычное решение
    3. uvicorn-sticky ×N             — комната целиком в одном воркере, брокер не нужен
    4. Uvicorn ×1                    — точка отсчёта: одно ядро, маршрутизация не нужна
"""

import argparse
import asyncio
import json
import os
import platform
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import websockets
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from bench.load import Plan, Result, run_load

ROOT = Path(__file__).resolve().parent.parent
START_TIMEOUT = 30.0
STOP_TIMEOUT = 10.0
console = Console()


@dataclass(frozen=True)
class Stand:
    key: str
    title: str
    command: list[str]
    needs_redis: bool = False


def stands(workers: int, port: int) -> list[Stand]:
    py = sys.executable

    def uvicorn(app: str, n: int, p: int) -> list[str]:
        return [py, "-m", "uvicorn", app, "--workers", str(n), "--port", str(p), "--log-level", "warning"]

    sticky = (
        "from uvicorn_sticky import StickyConfig, run; "
        f"run(StickyConfig(app='bench.apps.sticky_app:app', workers={workers}, port={port + 2}, log_level='warning'))"
    )
    return [
        Stand("plain", f"Uvicorn ×{workers} без брокера", uvicorn("bench.apps.sticky_app:app", workers, port)),
        Stand(
            "redis",
            f"Uvicorn ×{workers} + Redis Pub/Sub",
            uvicorn("bench.apps.pubsub_app:app", workers, port + 1),
            True,
        ),
        Stand("sticky", f"uvicorn-sticky ×{workers}", [py, "-c", sticky]),
        Stand("single", "Uvicorn ×1", uvicorn("bench.apps.sticky_app:app", 1, port + 3)),
    ]


def port_of(stand: Stand, port: int) -> int:
    return port + ["plain", "redis", "sticky", "single"].index(stand.key)


# ---------- окружение ----------


def cpu_name() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def has(module: str) -> bool:
    try:
        __import__(module)
    except ImportError:
        return False
    return True


def redis_ok(url: str) -> bool:
    try:
        import redis

        client = redis.Redis.from_url(url, socket_connect_timeout=1)
        client.ping()
        client.close()
    except Exception:
        return False
    return True


def cpu_list(text: str) -> list[int]:
    return [int(x) for x in text.split(",") if x.strip()]


def split_cores(args: argparse.Namespace) -> tuple[set[int] | None, list[int | None]]:
    """
    Кому какие ядра. Явный выбор (--server-cores / --generator-cores) важнее автоматики:
    на процессорах с Hyper-Threading и ядрами разной скорости подряд идущие номера —
    не равноценные ядра.
    Автоматика: серверу — первые ядра, генераторам — последние, остальное — Redis и системе.
    """
    if args.server_cores or args.generator_cores:
        gens = cpu_list(args.generator_cores)
        if len(gens) != args.generators:
            raise SystemExit(f"--generator-cores: нужно ровно {args.generators} ядер (по числу --generators)")
        return set(cpu_list(args.server_cores)) or None, list(gens)
    cores = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else []
    if args.no_pin or len(cores) < args.workers + args.generators + 1:
        return None, [None] * args.generators
    return set(cores[: args.workers]), list(cores[-args.generators :])


# ---------- сервер ----------


async def _probe(url: str) -> bool:
    try:
        async with websockets.connect(f"{url}/wr/probe", open_timeout=1) as sock:
            await asyncio.wait_for(sock.recv(), 1)
    except Exception:
        return False
    return True


def start(stand: Stand, url: str, cores: set[int] | None, env: dict[str, str]) -> tuple[subprocess.Popen[bytes], Path]:
    log = Path(tempfile.mkstemp(prefix=f"bench-{stand.key}-", suffix=".log")[1])

    def pin() -> None:
        if cores:
            os.sched_setaffinity(0, cores)

    proc = subprocess.Popen(
        stand.command,
        cwd=ROOT,
        env=env,
        stdout=log.open("wb"),
        stderr=subprocess.STDOUT,
        start_new_session=True,
        preexec_fn=pin,
    )
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        if asyncio.run(_probe(url)):
            time.sleep(0.5)  # дать подняться остальным воркерам
            return proc, log
        time.sleep(0.2)
    stop(proc)
    raise RuntimeError(f"сервер не поднялся, лог: {log}\n{log.read_text(errors='replace')[-2000:]}")


def stop(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


# ---------- цифры ----------


def pct(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q / 100 * (len(ordered) - 1)))]


def summarize(runs: list[Result]) -> dict[str, float]:
    """Каждый повтор считается отдельно, в таблицу идёт медиана по повторам."""

    def med(pick) -> float:  # type: ignore[no-untyped-def]
        return statistics.median(pick(r) for r in runs)

    sent = sum(r.sent for r in runs)
    return {
        "delivered": 100 * sum(r.received for r in runs) / sent if sent else 0.0,
        "rooms_failed": sum(r.rooms_failed for r in runs),
        "p50": med(lambda r: pct(r.latency_ms, 50)),
        "p95": med(lambda r: pct(r.latency_ms, 95)),
        "p99": med(lambda r: pct(r.latency_ms, 99)),
        "p50_min": min(pct(r.latency_ms, 50) for r in runs),
        "p50_max": max(pct(r.latency_ms, 50) for r in runs),
        "lag_p50": med(lambda r: pct(r.lag_ms, 50)),
        "lag_p99": med(lambda r: pct(r.lag_ms, 99)),
        "connect_p50": med(lambda r: pct(r.connect_ms, 50)),
    }


def ms(value: float) -> str:
    return "—" if value != value else f"{value:.2f}"


def table(rows: list[tuple[Stand, dict[str, float]]], args: argparse.Namespace, rate: float) -> Table:
    rooms = args.rooms * args.generators
    total = f"{rooms * rate:,.0f}".replace(",", " ")
    t = Table(
        title=f"{rooms} комнат · {rate:g} сообщ./с в комнате · всего {total} сообщ./с",
        caption=(
            f"медиана из {args.repeats} повторов по {args.duration:g} с, прогрев {args.warmup:g} с · "
            "«генератор» — его опоздание по расписанию, в задержку не входит"
        ),
        box=box.ROUNDED,
        title_style="bold",
    )
    t.add_column("Стенд", style="bold", no_wrap=True)
    t.add_column("Доставлено", justify="right")
    t.add_column("p50, мс", justify="right")
    t.add_column("p95, мс", justify="right")
    t.add_column("p99, мс", justify="right")
    t.add_column("разброс p50", justify="right", style="dim", no_wrap=True)
    t.add_column("генератор, p50", justify="right", style="dim", no_wrap=True)
    for stand, s in rows:
        ok = s["delivered"] >= 99.95
        delivered = f"[{'green' if ok else 'red'}]{s['delivered']:.1f} %[/]"
        style = "cyan" if stand.key == "sticky" else None
        t.add_row(
            stand.title,
            delivered,
            ms(s["p50"]),
            ms(s["p95"]),
            ms(s["p99"]),
            f"{ms(s['p50_min'])}–{ms(s['p50_max'])}",
            ms(s["lag_p50"]),
            style=style,
        )
    return t


def verdict(by_key: dict[str, dict[str, float]]) -> None:
    """Одна строка сравнения с Redis — только если оба стенда доставили всё."""
    sticky, redis = by_key.get("sticky"), by_key.get("redis")
    if not sticky or not redis or min(sticky["delivered"], redis["delivered"]) < 99.95:
        return
    parts = [f"{name} ×{redis[name] / sticky[name]:.1f}" for name in ("p50", "p95", "p99") if sticky[name] > 0]
    console.print(f"  Redis Pub/Sub против uvicorn-sticky, задержка: {', '.join(parts)}")


# ---------- запуск ----------


def main() -> None:
    p = argparse.ArgumentParser(description="Замер uvicorn-sticky против обычного Uvicorn")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--rooms", type=int, default=100, help="комнат на один процесс генератора")
    p.add_argument("--generators", type=int, default=2, help="процессов генератора нагрузки")
    p.add_argument("--rate", default="10,50", help="сообщений в секунду в комнате; через запятую — несколько замеров")
    p.add_argument("--warmup", type=float, default=2.0)
    p.add_argument("--duration", type=float, default=10.0)
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--port", type=int, default=8101)
    p.add_argument("--only", default="", help="какие стенды запускать: plain,redis,sticky,single")
    p.add_argument("--redis", default=os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0"))
    p.add_argument("--server-cores", default="", help="ядра сервера, например 0,2,4,6")
    p.add_argument("--generator-cores", default="", help="ядра генератора, по одному на процесс: 8,10,12")
    p.add_argument("--no-pin", action="store_true", help="не привязывать процессы к ядрам")
    p.add_argument("--json", default="", help="куда сохранить результаты")
    args = p.parse_args()

    rates = [float(x) for x in args.rate.split(",")]
    chosen = [s for s in stands(args.workers, args.port) if not args.only or s.key in args.only.split(",")]
    server_cores, generator_cores = split_cores(args)
    have_redis = redis_ok(args.redis)
    env = {**os.environ, "REDIS_URL": args.redis, "PYTHONPATH": str(ROOT)}

    cores = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    if server_cores:
        gens = ",".join(str(c) for c in generator_cores)
        pinned = f"сервер — CPU {','.join(str(c) for c in sorted(server_cores))} · генератор — CPU {gens}"
    else:
        pinned = "[yellow]нет: генератор и серверы делят ядра[/]"
    console.print(
        Panel(
            f"[bold]{cpu_name()}[/] · ядер: {cores}\n"
            f"Python {platform.python_version()} · uvicorn {version('uvicorn')} · app-sticky {version('app-sticky')}\n"
            f"uvloop: {'да' if has('uvloop') else 'нет'} · httptools: {'да' if has('httptools') else 'нет'} · "
            f"Redis: {'[green]на связи[/]' if have_redis else '[yellow]не найден[/]'}\n"
            f"привязка к ядрам: {pinned}",
            title="uvicorn-sticky · замер",
            border_style="cyan",
        )
    )

    report: dict[str, dict[str, dict[str, float]]] = {}
    for rate in rates:
        rows: list[tuple[Stand, dict[str, float]]] = []
        for stand in chosen:
            if stand.needs_redis and not have_redis:
                console.print(f"[yellow]пропуск:[/] {stand.title} — Redis не отвечает ({args.redis})")
                continue
            url = f"ws://127.0.0.1:{port_of(stand, args.port)}"
            plans = [Plan(url, args.rooms, rate, args.warmup, args.duration, core) for core in generator_cores]
            runs: list[Result] = []
            with console.status(f"{stand.title}: запуск сервера") as status:
                proc, _log = start(stand, url, server_cores, env)
                try:
                    for i in range(args.repeats):
                        status.update(f"{stand.title}: повтор {i + 1}/{args.repeats}, {rate:g} сообщ./с в комнате")
                        runs.append(run_load(plans))
                finally:
                    stop(proc)
            s = summarize(runs)
            rows.append((stand, s))
            report.setdefault(f"{rate:g}", {})[stand.key] = s
            note = ""
            if s["rooms_failed"]:
                note += f" [red]не подключилось комнат: {s['rooms_failed']:.0f}[/]"
            if s["lag_p99"] > 10:
                note += f" [yellow]генератор отстаёт (p99 {s['lag_p99']:.1f} мс) — снизь нагрузку[/]"
            console.print(
                f"  [green]✓[/] {stand.title:<32} p50 {ms(s['p50']):>7} мс   доставлено {s['delivered']:.1f} %{note}"
            )
        console.print()
        console.print(table(rows, args, rate))
        verdict({stand.key: s for stand, s in rows})
        console.print()

    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2))
        console.print(f"результаты: {args.json}")


if __name__ == "__main__":
    main()
