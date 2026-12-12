"""Префикс ключа задаётся в конфиге."""

from uvicorn_sticky.balancing import pick_worker

LABELS = ["W0", "W1", "W2"]


def test_custom_prefix_from_config(start_runner):
    r = start_runner(workers=3, app="tests.apps.prefix_app:app", prefix="/rooms/")
    r.wait_for("на связи 3/3")
    for key in ("aaa", "bbb", "room-7"):
        seen = {r.get(f"/rooms/{key}")["worker"] for _ in range(6)}
        assert seen == {pick_worker(key, LABELS)}
