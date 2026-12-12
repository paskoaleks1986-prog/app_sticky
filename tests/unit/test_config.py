"""StickyConfig: значения по умолчанию и проверка входных данных."""

import pytest

from uvicorn_sticky import StickyConfig


def test_defaults():
    c = StickyConfig(app="pkg.mod:app")
    assert (c.workers, c.host, c.port, c.label) == (1, "127.0.0.1", 8000, "W{index}")
    assert c.restart is True


def test_label_for_uses_template():
    c = StickyConfig(app="pkg.mod:app", label="node-{index}")
    assert [c.label_for(i) for i in range(3)] == ["node-0", "node-1", "node-2"]


def test_config_is_immutable():
    c = StickyConfig(app="pkg.mod:app")
    with pytest.raises(AttributeError):
        c.port = 9000


@pytest.mark.parametrize("app", ["", "nope", "pkg.mod:", ":app", "a:b:c", "examples:fastapi_ex:main:app"])
def test_bad_app_rejected(app):
    with pytest.raises(ValueError, match="app должен быть вида"):
        StickyConfig(app=app)


@pytest.mark.parametrize("workers", [0, -1])
def test_bad_workers_rejected(workers):
    with pytest.raises(ValueError, match="workers"):
        StickyConfig(app="pkg.mod:app", workers=workers)


@pytest.mark.parametrize("port", [0, -5, 65536])
def test_bad_port_rejected(port):
    with pytest.raises(ValueError, match="port"):
        StickyConfig(app="pkg.mod:app", port=port)


def test_label_without_index_rejected():
    with pytest.raises(ValueError, match="label"):
        StickyConfig(app="pkg.mod:app", label="worker")


@pytest.mark.parametrize("label", ["node {index}", "w/{index}", "x" * 40 + "{index}"])
def test_label_must_produce_valid_worker_name(label):
    with pytest.raises(ValueError, match="label"):
        StickyConfig(app="pkg.mod:app", label=label)


@pytest.mark.parametrize("level", ["critical", "error", "warning", "info", "debug", "trace", "INFO"])
def test_known_log_levels_accepted(level):
    assert StickyConfig(app="pkg.mod:app", log_level=level).log_level == level.lower()


@pytest.mark.parametrize("level", ["loud", "", "warn"])
def test_unknown_log_level_rejected(level):
    with pytest.raises(ValueError, match="log_level"):
        StickyConfig(app="pkg.mod:app", log_level=level)


def test_cpu_limit_defaults():
    config = StickyConfig(app="a.b:app")
    assert config.cpu_limit == 90.0
    assert config.cpu_limit_seconds == 10.0


def test_cpu_limit_can_be_switched_off():
    assert StickyConfig(app="a.b:app", cpu_limit=None).cpu_limit is None


@pytest.mark.parametrize("field, value", [("cpu_limit", 0), ("cpu_limit", -5), ("cpu_limit_seconds", 0)])
def test_cpu_limit_must_be_positive(field, value):
    with pytest.raises(ValueError, match=field):
        StickyConfig(app="a.b:app", **{field: value})


def test_max_connections_is_off_by_default():
    assert StickyConfig(app="a.b:app").max_connections is None


@pytest.mark.parametrize("value", [0, -1])
def test_max_connections_must_be_positive(value):
    with pytest.raises(ValueError, match="max_connections"):
        StickyConfig(app="a.b:app", max_connections=value)


def test_prefix_default():
    assert StickyConfig(app="a.b:app").prefix == "/wr/"


@pytest.mark.parametrize("prefix", ["/rooms/", "/api/v1/game/", "/", "/a.b-c_d/"])
def test_prefix_accepts_paths(prefix):
    assert StickyConfig(app="a.b:app", prefix=prefix).prefix == prefix


@pytest.mark.parametrize("prefix", ["rooms/", "/rooms", "", "/my rooms/", "/rooms//", "/комнаты/"])
def test_prefix_must_be_a_path_with_slashes_on_both_ends(prefix):
    with pytest.raises(ValueError, match="prefix"):
        StickyConfig(app="a.b:app", prefix=prefix)
