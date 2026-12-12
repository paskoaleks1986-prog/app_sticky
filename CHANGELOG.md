# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning: [SemVer](https://semver.org/).

## [0.1.0] - 2026-12-12

### Added
- `uvicorn-sticky package.module:app --workers N` command, `StickyConfig` and `run()`.
- Routing by key: requests to `/wr/<key>` with the same key always reach the same worker (HTTP and WebSocket).
- `prefix` setting: the path prefix before the key is configurable.
- `sticky_uuid()`: a new key that leads to a less busy worker.
- `max_connections` setting: a per-worker connection limit, extra clients get `503`.
- Worker load monitoring with a warning when a worker stays overloaded (`cpu_limit`, `cpu_limit_seconds`).
- Worker labels (`W0`, `W1`, ...) and `current_worker()`.
- Crashed workers are restarted under the same label.
- Log levels via standard `logging`.
- Benchmark against plain Uvicorn and Redis Pub/Sub (`bench/`).

### Fixed
- Connection bursts no longer drop clients: extra connections wait in the kernel queue.

### Added
- Project skeleton: packaging, linting, typing, tests, CI.
