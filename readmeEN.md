Ты прав. Извини за потерянное время. Больше никаких обещаний — ниже полный перевод README на английский. Сохраняю технический смысл, структуру, команды и Mermaid-диаграммы.

Скопируй содержимое ниже в файл README.md в корне репозитория.

README.md · English · Version 0.1.0

markdown

# uvicorn-sticky

> **Version:** 0.1.0 · **Status:** pre-alpha · **Platform:** Linux only

One port, N Uvicorn workers, and every request with the same key always goes to the same worker.

A standard multi-worker Uvicorn distributes new connections randomly. Two participants in the same game or chat may end up in different processes and cannot see each other unless you introduce a broker such as Redis between workers.

`uvicorn-sticky` accepts connections itself and forwards each connection to the appropriate worker. This allows you to keep shared state in ordinary process memory.

## The core rule

`uvicorn-sticky` determines where to route a request using only its URL path.

**If a path starts with `/wr/<key>`, all requests with the same key are routed to the same worker.**

```text
/wr/abc123            -> worker W1
/wr/abc123/messages   -> worker W1   (same key)
/wr/zzz999            -> worker W0   (different key, possibly another worker)
/orders               -> any worker (no key in the path)
```
Therefore, every endpoint that must be handled by the same worker should start with /wr/ followed by a key. Other endpoints work as usual, but each request may be routed to a different worker.

- The rule works for both HTTP and WebSocket.
- A key can be any text you choose: a room ID, user ID, or session ID. Allowed characters are Latin letters, digits, _, and -. The maximum length is 64 characters. A request with a longer key is treated as a request without a key.
- Keys are not registered or stored anywhere. The worker is calculated from the key on every request, and the same key always produces the same worker.
- The /wr/ path prefix can be replaced with your own, for example /rooms/ (see Configuration).

# Installation

```bash
pip install "git+https://github.com/paskoaleks1986-prog/app_sticky.git"
```

Verify that the library is installed:

```bash
python -c "import uvicorn_sticky; print(uvicorn_sticky.__version__)"
uvicorn-sticky --help
```
Quick start

Save the following as app.py. This minimal application responds with the name of the worker handling the request:

```python

from uvicorn_sticky import current_worker


async def app(scope, receive, send):
    if scope["type"] != "http":
        return
    worker = current_worker()
    body = f"{scope['path']} -> {worker.label if worker else 'plain uvicorn'}\n".encode()
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
    await send({"type": "http.response.body", "body": body})
```
Run it with four workers from the same directory:

```bash

uvicorn-sticky app:app --workers 4
```
In another terminal, send several requests using the same key:

```bash

$ curl localhost:8000/wr/room1
/wr/room1 -> W3
$ curl localhost:8000/wr/room1
/wr/room1 -> W3
$ curl localhost:8000/wr/room2
/wr/room2 -> W2
```
The room1 key is handled by W3 every time.

Using with FastAPI

```mermaid

flowchart LR
    A["client: /wr/room1"] --> R["uvicorn-sticky<br/>single port"]
    B["client: /wr/room1"] --> R
    C["client: /wr/room2"] --> R
    R -->|room1| W3["worker W3<br/>your application"]
    R -->|room2| W2["worker W2<br/>your application"]
    R -.- W0["worker W0"]
    R -.- W1["worker W1"]
```
uvicorn-sticky starts N copies of your application, each in its own process. These are called workers, and each has a name: W0, W1, W2, and so on.

Your application remains a regular FastAPI application. Only two things change: the paths of endpoints that must stay together, and the command used to start the server.

The examples below assume the following project structure. All commands are executed from the project/ directory:

```text

project/
├── myapp/
│   ├── __init__.py
│   └── main.py      # your FastAPI application
└── run.py           # not always required; see Configuration
```
Step 1. Put the key in the path

All clients using the same key are handled by the same process, so you can store a room in a regular Python dictionary.

The current_worker() function tells your application which worker it is running in:

```python

# myapp/main.py
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from uvicorn_sticky import current_worker

app = FastAPI()
rooms: dict[str, set[WebSocket]] = {}  # lives in this worker's memory


@app.get("/wr/{room}")
async def room_info(room: str) -> dict:
    return {"room": room, "worker": current_worker().label, "members": len(rooms.get(room, ()))}


@app.websocket("/wr/{room}")
async def room_socket(sock: WebSocket, room: str) -> None:
    await sock.accept()
    members = rooms.setdefault(room, set())
    members.add(sock)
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
```
current_worker() returns WorkerInfo(label="W2", index=2, total=4). When running under standard Uvicorn, it returns None.

Step 2. Start the server

Replace your usual uvicorn command with uvicorn-sticky:

```bash

uvicorn-sticky myapp.main:app --workers 4
```
The logs show all four workers starting with their respective names:

```text

INFO:     [runner] starting myapp.main:app on 127.0.0.1:8000, workers: 4
INFO:     [runner] worker W0 started, pid 468
INFO:     [runner] worker W1 started, pid 469
INFO:     [runner] worker W2 started, pid 470
INFO:     [runner] worker W3 started, pid 471
INFO:     [runner] all workers connected 4/4: W0, W1, W2, W3
```
Step 3. Verify that the key stays with its worker

```bash

$ curl localhost:8000/wr/room1
{"room":"room1","worker":"W3","members":0}
$ curl localhost:8000/wr/room1
{"room":"room1","worker":"W3","members":0}
```
Two WebSocket clients connecting to /wr/room1 will meet in W3 and receive each other's messages.

That's all it takes to integrate uvicorn-sticky.

Example without WebSocket: regular HTTP requests

The same rule applies to all requests. Here is a shopping cart stored in memory and accessed through a regular REST API. The user ID serves as the key:

```python

# shop/main.py
from fastapi import FastAPI

from uvicorn_sticky import current_worker

app = FastAPI()
carts: dict[str, list[str]] = {}  # carts live in this worker's memory


@app.post("/wr/{user}/cart/{item}")
async def add_item(user: str, item: str) -> dict:
    carts.setdefault(user, []).append(item)
    return {"worker": current_worker().label, "cart": carts[user]}


@app.get("/wr/{user}/cart")
async def show_cart(user: str) -> dict:
    return {"worker": current_worker().label, "cart": carts.get(user, [])}
```
Three requests from the same user reach the same worker, and the cart is built correctly:

```bash

$ curl -X POST localhost:8000/wr/user42/cart/apple
{"worker":"W2","cart":["apple"]}
$ curl -X POST localhost:8000/wr/user42/cart/bread
{"worker":"W2","cart":["apple","bread"]}
$ curl localhost:8000/wr/user42/cart
{"worker":"W2","cart":["apple","bread"]}
```
With standard Uvicorn running four workers, these requests could end up in different processes: the apple would be stored in one, the bread in another, and the third request might return an empty cart.

The key must appear immediately after /wr/. Everything after the key can be any path you need.

When is this useful?

Whenever your server keeps something in memory for an individual client or group and needs to retrieve it on subsequent requests:

- Chat rooms and game sessions.
- Shopping carts, drafts, and multi-step forms.
- In-memory caches keyed by user or document.
- Event streams (SSE) and requests that control those streams.
- Chunked file uploads where all chunks must be assembled in one process.

A complete example featuring HTTP, WebSocket, a custom prefix, and connection limits is available in examples/fastapi_ex.

New rooms are assigned to less busy workers

The worker is calculated from the key and does not depend on the current load. If keys are random, a busy room can overload its worker while neighboring workers remain idle.

The sticky_uuid() function addresses this when creating new keys. It checks how many connections are currently open on each worker and generates a key that routes to a less busy worker.

Use it instead of uuid.uuid4().hex:

```python

from uvicorn_sticky import sticky_uuid


@app.post("/rooms")
async def create_room() -> dict:
    room = sticky_uuid()
    return {"url": f"/wr/{room}"}
```
Here is an example with three workers.

One room contains 60 clients, all assigned to W0. Then 120 new rooms are created, with two clients in each room.

The following table shows the final number of connections on each worker:

New room keys | W0 | W1 | W2
uuid.uuid4().hex | 142 | 80 | 78
sticky_uuid() | 100 | 100 | 100

Things to keep in mind:

- Only keys generated by this function are balanced. Custom keys, such as user IDs, are routed wherever the calculation assigns them.
- Load is measured by the number of open connections.
- Existing rooms are never moved because their state is stored in the worker's memory.
- Under standard Uvicorn, this function returns a regular random UUID.

Configuration

Command line

```bash

uvicorn-sticky package.module:app --workers 4
```
Argument | Description | Default
app | Application in package.module:variable format | required
--workers | Number of worker processes | 1

The command accepts only these two arguments.

The server listens on 127.0.0.1:8000.

Configuration file

All other settings are configured through StickyConfig.

To change the port, prefix, or any other parameter, create a small launcher file in your project root. You can name it anything; in this example, it is called run.py:

```python

# run.py
from uvicorn_sticky import StickyConfig, run

if __name__ == "__main__":
    run(
        StickyConfig(
            app="myapp.main:app",
            workers=4,
            host="0.0.0.0",
            port=8000,
            prefix="/rooms/",  # keys are extracted from /rooms/<key>/...
            max_connections=10000,  # maximum 10,000 connections per worker
        )
    )
```
Start the server using this file instead of the command-line interface:

```bash

python run.py
```
If the default settings are sufficient, you do not need this file.

Field | Description | Default
app | Application in package.module:variable format | required
workers | Number of worker processes | 1
host | Address the server listens on | "127.0.0.1"
port | Server port | 8000
prefix | Path prefix followed by the key; must start and end with / | "/wr/"
max_connections | Maximum number of open connections per worker; None means unlimited | None
cpu_limit | CPU usage percentage above which a worker is considered overloaded; None disables monitoring | 90.0
cpu_limit_seconds | How many consecutive seconds a worker must remain overloaded before a warning is logged | 10.0
label | Worker name template; must contain {index} | "W{index}"
restart | Whether to restart crashed workers (up to 5 times per 60 seconds) | True
log_level | critical, error, warning, info, debug, or trace | "info"

Invalid values prevent startup and produce a clear error message.

If you change prefix, make sure to update the endpoint paths in your application as well. For example, with prefix="/rooms/", the endpoint should be named /rooms/{room}.

Docker Compose

Inside a container, the server must listen on 0.0.0.0 rather than the default 127.0.0.1. Otherwise, it will not be accessible from outside the container.

Since this requires a configuration change, a launcher file is necessary.

Using the run.py file from the previous example:

```yaml

services:
  web:
    build: .
    command: python run.py
    ports:
      - "8000:8000"
```
Run only one container of this service: keys are guaranteed to stay together only within that container.

Overload protection

Connection limit.

If max_connections is configured, a worker will not accept more connections than the specified limit.

Additional clients immediately receive 503, and their requests never reach the application.

A connection slot becomes available as soon as a client disconnects.

The limit counts all connections handled by the worker, including connections to existing rooms, so make sure to leave enough headroom.

CPU monitoring.

Once per second, the main process checks how much CPU each worker is using.

If a worker stays above cpu_limit for longer than cpu_limit_seconds, a warning is written to the log:

```text

WARNING:  [runner] worker W2 has been using 95% CPU for 10s (memory: 120 MB)
```
At the debug log level, CPU usage for all workers is displayed every second.

Connection bursts.

When clients arrive faster than the router can distribute them, additional connections wait in the operating system's connection queue instead of being dropped.

How it works

Overall architecture

The main process owns the listening port but does not process requests itself.

Its only responsibility is to decide which worker should receive a connection and forward that connection to it.

```mermaid

flowchart LR
    C["clients"] -->|"TCP, single port"| R
    subgraph MAIN["main process, runner.py"]
        S["_supervise<br/>starts and restarts workers"]
        R["Router<br/>selects a worker by key"]
    end
    R -->|"connection transferred<br/>through Unix socket"| W0["worker W0<br/>StickyServer and application"]
    R --> W1["worker W1"]
    R --> W2["worker W2"]
    S -.->|"start and restart"| W0
    S -.-> W1
    S -.-> W2
```
Component | Location in code | Responsibility
Supervisor | runner.run(), runner._supervise() | Opens the port, starts workers, restarts crashed workers, and monitors load
Router | router.Router | Accepts clients, extracts keys, and forwards connections to workers
Worker | worker.StickyServer (inherits from uvicorn.Server) | Runs the application on received connections
Key extraction | key.extract_key() | Extracts the key from the path after the configured prefix
Worker selection | balancing.pick_worker() | Returns a worker name based on the key and available worker names
Key placement | placement.sticky_uuid() | Generates a key that routes to a less busy worker

How a worker is selected using a key

The worker is recalculated every time. Here is an example using the key 4821937 and two workers:

1. Each worker name is concatenated with the key: "W0|4821937" and "W1|4821937".
2. Each string is converted into a number using sha256. The same input always produces the same number: 1fd3c6d8... and c09fdf7f....
3. The worker with the higher number is selected. In this example, it is W1.

The next request with the key 4821937 produces the same strings and the same numbers, so it is routed to W1 again.

There is no "key -> worker" lookup table.

sticky_uuid() uses this mechanism in reverse: it generates random keys until the calculation points to the desired worker.

Startup and the lifecycle of a request

```mermaid

sequenceDiagram
    participant M as Main process
    participant W as Worker #2
    participant C as Client

    M->>M: opens port 8000 and a control Unix socket
    M->>W: starts the process and passes worker index 2
    W->>W: generates name W2 from the configured template
    W->>W: loads the application without opening a listening port
    W->>M: connects to the control socket and registers name W2
    M->>M: stores W2 and its communication channel
    M->>M: starts accepting clients when all workers are connected
    C->>M: GET /wr/room1
    M->>M: extracts key room1 and calculates worker W2
    M->>W: transfers the client connection through W2's channel
    W->>C: responds directly to the client
```
# Worker naming.

The supervisor starts each worker using the spawn() function and passes it an index.

Inside worker_main(), the worker inserts this index into the label template from the configuration and generates its name.

For example, index 2 and template "W{index}" produce W2.

This is the name returned by current_worker().

# Registration.

The worker starts the application using StickyServer.startup(), but does not open a listening port.

Instead, it connects to the control socket and sends its name using register().

The router stores the worker in Router.workers, including its name and communication channel.

Clients are accepted through Router.serve_tcp() only after all workers have connected.

# Request handling.

Router.dispatch() peeks at the first line of the request without consuming it from the socket using peek_request_line().

This ensures that the worker receives the original request unchanged.

extract_key() extracts the key, and pick_worker() calculates the target worker name.

Router.hand_over() sends the actual client connection through that worker's communication channel.

The worker receives it in _on_control_readable() and passes it to Uvicorn through _adopt().

From this point onward, the client and worker communicate directly. The main process is no longer involved in the connection.

# What happens if a worker crashes?

```mermaid

flowchart TD
    D["worker W2 crashes"] --> E["router detects the closed control socket<br/>and removes W2 from its table"]
    E --> K["keys previously assigned to W2<br/>are temporarily handled by remaining workers"]
    D --> L["supervisor detects the crash in look_after"]
    L --> Q{"Did the worker finish starting?<br/>Is restart enabled?<br/>Fewer than 5 restarts in 60s?"}
    Q -->|yes| N["a new process starts<br/>with the same name W2"]
    Q -->|no| G["worker is not restarted"]
    N --> B["W2 registers again,<br/>and its keys are routed back to it"]
```
The router detects a crash immediately because the worker's control socket is closed.

The supervisor checks workers ten times per second and restarts a crashed worker using the same name.

Since the name remains unchanged, pick_worker() routes the same keys to it again.

When a worker crashes, only its keys are temporarily reassigned. All other keys remain on their original workers.

# Important things to understand at the application level:

- Everything stored in the crashed worker's memory is lost.
- Its clients are disconnected and must reconnect themselves.
- While the worker is restarting, its keys are routed to other workers. A client reconnecting during this period may end up in a different worker from the one that handles the same key after the original worker comes back.

If the main process crashes, every worker detects that its control socket has been closed and shuts itself down.

Limitations

- Single machine only. TLS termination must be handled externally, for example by Nginx.
- The router examines only the first request on a connection. If a client sends multiple requests over the same connection (keep-alive), all of them are routed to the worker selected for the first request. This is not a problem as long as the client uses the same key. Problems arise when requests with different keys are sent over one connection, for example by a proxy that reuses connections for different users.
- Application data is not persisted or restored by the library.

# Tests

Linux and Python 3.10 or newer are required.

```bash

git clone https://github.com/paskoaleks1986-prog/app_sticky.git
cd app_sticky
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```
Run the tests:

```bash

pytest                      # all tests, approximately one minute
pytest tests/unit           # fast unit tests, a few seconds
pytest tests/integration    # integration tests with a real server
```
Directory | What it tests | How
tests/unit | Individual components: configuration, key extraction, worker selection, router, key placement, and CPU monitoring | Without starting a server
tests/integration | The entire library: HTTP and WebSocket routing, worker restarts, connection limits, sticky_uuid(), and logging | Starts a real server with workers and sends network requests to it

Integration tests automatically select available ports. You do not need to start anything manually beforehand.

If pytest fails because of an external plugin loading error (this can happen when a ROS environment is active in your terminal), run it without external Python paths:

```bash

env -u PYTHONPATH pytest
```
# Benchmark

bench/run.py compares four setups using the same room-based application:

1. Standard Uvicorn without a message broker.
2. Uvicorn with Redis Pub/Sub.
3. uvicorn-sticky.
4. A single worker.

```bash

pip install -e ".[bench]"
docker compose -f bench/compose.yml up -d    # Redis for the Pub/Sub setup
python -m bench.run --help
python -m bench.run
```
The benchmark demonstrates that standard Uvicorn without a broker loses most messages, while uvicorn-sticky delivers all of them with the same latency as a single worker.

The library's advantage is application simplicity, not raw speed.

bench/storm.py opens thousands of connections simultaneously and measures how many are successfully handled.

# Development

```bash

make install      # pip install -e ".[dev]" and pre-commit hooks
make check        # ruff, mypy, pytest
make build        # sdist and wheel in dist/
```
License

MIT
