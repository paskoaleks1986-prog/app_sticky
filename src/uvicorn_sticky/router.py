"""
Роутер: принимает соединения клиентов и передаёт каждое нужному воркеру через
Unix-сокет (SCM_RIGHTS). Все соединения с одним ключом идут в один воркер.

Работает внутри главного процесса (раннера). Рассчитан на работу за reverse proxy,
который снимает TLS.
"""

import asyncio
import contextlib
import os
import socket
import struct
import time
from collections.abc import Callable, Coroutine
from typing import Any

from .balancing import pick_worker
from .config import LABEL_RE
from .key import DEFAULT_PREFIX, extract_key, is_request_line, key_pattern
from .logs import get_logger

MAX_PEEK = 2048  # больше первой строки запроса читать незачем
PEEK_TIMEOUT = 5.0  # защита от slowloris
REGISTER_TIMEOUT = 3.0
logger = get_logger("router")

MAX_PENDING = 500  # соединений «в работе»: приняты, но ещё не переданы воркеру
HANDOVER_TIMEOUT = 2.0  # сколько ждём воркер, который не успевает забирать соединения
HANDOVER_RETRY = 0.005
WARN_EVERY = 1.0  # одно и то же предупреждение — не чаще раза в секунду


def peer_uid(sock: socket.socket) -> int | None:
    """UID процесса на другом конце Unix-сокета (Linux)."""
    if not hasattr(socket, "SO_PEERCRED"):
        return None
    _pid, uid, _gid = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    return int(uid)


def reply(conn: socket.socket, status: str) -> None:
    # Клиент мог уже уйти: тогда отвечать некому, и ошибку отправки пропускаем.
    with contextlib.suppress(OSError):
        conn.send(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())


class Router:
    def __init__(
        self,
        control_path: str,
        on_change: Callable[[list[str]], None] | None = None,
        peek_timeout: float = PEEK_TIMEOUT,
        max_pending: int = MAX_PENDING,
        handover_timeout: float = HANDOVER_TIMEOUT,
        prefix: str = DEFAULT_PREFIX,
    ) -> None:
        self.control_path = control_path
        self.on_change = on_change  # вызывается при появлении и пропаже воркера
        self.peek_timeout = peek_timeout
        self.workers: dict[str, socket.socket] = {}  # label -> control socket
        self.handover_timeout = handover_timeout
        self._key_pattern = key_pattern(prefix)  # где в пути искать ключ
        self._slots = asyncio.Semaphore(max_pending)  # места для соединений «в работе»
        self._warned: dict[str, float] = {}
        self.ready = asyncio.Event()  # служебный сокет открыт, воркеры могут подключаться
        self._round_robin = 0
        self._tasks: set[asyncio.Task[None]] = set()

    def labels(self) -> list[str]:
        return sorted(self.workers)

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change(self.labels())

    def _warn(self, text: str) -> None:
        """Предупреждение о перегрузе. Под нагрузкой оно повторялось бы тысячи раз, поэтому — раз в секунду."""
        now = time.monotonic()
        if now - self._warned.get(text, -WARN_EVERY) >= WARN_EVERY:
            self._warned[text] = now
            logger.warning(text)

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)  # иначе сборщик мусора может удалить задачу
        task.add_done_callback(self._tasks.discard)

    # ---------- регистрация воркеров ----------

    async def serve_control(self) -> None:
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old = os.umask(0o177)  # сокет создаётся с правами 0600
        try:
            srv.bind(self.control_path)
        finally:
            os.umask(old)
        srv.listen()
        srv.setblocking(False)
        self.ready.set()
        loop = asyncio.get_running_loop()
        try:
            while True:
                try:
                    ctl, _ = await loop.sock_accept(srv)
                except OSError as e:
                    logger.warning("не удалось принять воркер на служебном канале: %s", e)
                    await asyncio.sleep(0.1)
                    continue
                self._spawn(self.register(ctl))
        finally:
            srv.close()

    async def register(self, ctl: socket.socket) -> None:
        loop = asyncio.get_running_loop()
        label = None
        shutting_down = False
        try:
            uid = peer_uid(ctl)
            if uid is not None and uid != os.getuid():
                logger.warning("воркер отклонён: чужой пользователь (uid %s)", uid)
                return
            raw = await asyncio.wait_for(loop.sock_recv(ctl, 64), REGISTER_TIMEOUT)
            name = raw.decode("ascii", "replace").strip()
            if not LABEL_RE.match(name):
                logger.warning("воркер отклонён: недопустимый лейбл")
                return
            if name in self.workers:
                logger.warning("воркер отклонён: лейбл %s уже занят", name)
                return
            label = name
            self.workers[label] = ctl
            logger.debug("воркер %s зарегистрирован", label)
            self._changed()
            # Воркер больше ничего не шлёт. Чтение вернётся, только когда он умрёт.
            await loop.sock_recv(ctl, 1)
        except asyncio.CancelledError:
            shutting_down = True  # роутер останавливается: это не смерть воркера
            raise
        except (asyncio.TimeoutError, OSError) as e:
            logger.warning("ошибка служебного канала воркера: %r", e)
        finally:
            if label is not None and self.workers.get(label) is ctl:
                del self.workers[label]
                if not shutting_down:
                    logger.debug("воркер %s пропал", label)
                    self._changed()
            ctl.close()

    # ---------- выбор воркера ----------

    def choose(self, key: str | None) -> str:
        """Запрос с ключом идёт по хешу, без ключа — по кругу."""
        labels = self.labels()
        if key is not None:
            return pick_worker(key, labels)
        self._round_robin += 1
        return labels[self._round_robin % len(labels)]

    # ---------- приём клиентов ----------

    async def serve_tcp(self, listener: socket.socket) -> None:
        """Принимать клиентов на уже открытом слушающем сокете."""
        listener.setblocking(False)
        loop = asyncio.get_running_loop()
        while True:
            # Нет свободного места — не принимаем: новые соединения ждут в очереди ядра,
            # и клиент видит небольшую задержку, а не обрыв.
            if self._slots.locked():
                self._warn("достигнут лимит соединений в работе, новые ждут в очереди")
            await self._slots.acquire()
            try:
                conn, _ = await loop.sock_accept(listener)
            except OSError as e:  # например, кончились дескрипторы (EMFILE)
                self._slots.release()
                logger.warning("не удалось принять соединение: %s", e)
                await asyncio.sleep(0.1)
                continue
            self._spawn(self.dispatch(conn))

    async def dispatch(self, conn: socket.socket) -> None:
        handed_over = False
        try:
            try:
                head = await asyncio.wait_for(peek_request_line(conn), self.peek_timeout)
            except asyncio.TimeoutError:
                return  # медленный клиент: молча закрываем
            if not is_request_line(head):
                reply(conn, "400 Bad Request")
                return
            if not self.workers:
                reply(conn, "503 Service Unavailable")
                return
            key = extract_key(head, self._key_pattern)
            label = self.choose(key)
            logger.debug("ключ %s -> %s", key if key is not None else "(нет)", label)
            try:
                await self.hand_over(label, conn)
                handed_over = True
            except BlockingIOError:  # воркер так и не освободился
                self._warn(f"воркер {label} не успевает принимать соединения, клиенты получают 503")
                reply(conn, "503 Service Unavailable")
            except OSError as e:  # воркер умер между выбором и отправкой
                logger.warning("не удалось передать соединение воркеру %s: %s", label, e)
                reply(conn, "503 Service Unavailable")
        except OSError as e:
            logger.warning("ошибка при обработке соединения: %s", e)
        finally:
            self._slots.release()
            if not handed_over:
                discard_unread(conn)
            conn.close()  # после передачи закрываем только СВОЮ копию; у воркера своя

    async def hand_over(self, label: str, conn: socket.socket) -> None:
        """
        Передать соединение воркеру. Если воркер занят и буфер служебного канала полон,
        это вопрос миллисекунд: пробуем снова, пока не выйдет время.
        """
        deadline = time.monotonic() + self.handover_timeout
        while True:
            try:
                socket.send_fds(self.workers[label], [b"x"], [conn.fileno()])
                return
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
            except KeyError:  # воркер умер, пока мы ждали
                raise OSError("воркер пропал") from None
            await asyncio.sleep(HANDOVER_RETRY)


def discard_unread(conn: socket.socket) -> None:
    """
    Выбросить непрочитанные данные перед закрытием соединения, которое мы не передали воркеру.
    Если закрыть сокет с непрочитанными данными, ядро шлёт клиенту сброс (RST),
    и он может не успеть получить наш ответ 400 или 503.
    """
    try:
        while conn.recv(65536):
            pass
    except OSError:
        pass  # читать больше нечего (или клиент уже ушёл)


async def peek_request_line(conn: socket.socket) -> bytes:
    """Подсмотреть первую строку запроса, не забирая данные из сокета."""
    loop = asyncio.get_running_loop()
    while True:
        await wait_readable(loop, conn)
        data = conn.recv(MAX_PEEK, socket.MSG_PEEK)
        if not data or b"\r\n" in data or len(data) >= MAX_PEEK:
            return data
        # Данные остаются в сокете, и он всё время "готов к чтению".
        # Без паузы недосланная строка крутила бы цикл на 100 % CPU.
        await asyncio.sleep(0.02)


async def wait_readable(loop: asyncio.AbstractEventLoop, sock: socket.socket) -> None:

    fut: asyncio.Future[None] = loop.create_future()

    def wake() -> None:
        if not fut.done():
            fut.set_result(None)

    loop.add_reader(sock.fileno(), wake)
    try:
        await fut
    finally:
        loop.remove_reader(sock.fileno())
