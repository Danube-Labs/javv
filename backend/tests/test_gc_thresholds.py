"""The backend sets the thresholds of the garbage collector when it starts (issue 1371).

A past-time read holds the rows of a whole cluster, and each full collection walks all of them.
The third threshold makes full collections rarer; the first two stay as Python gives them. The
lifespan sets the old thresholds again when the app stops, so a test that runs it changes nothing
in its test process. No store needed."""

import gc
from collections.abc import Iterator

import pytest
import structlog

from backend.core import lifespan as lifespan_module
from backend.core.lifespan import lifespan
from backend.core.settings import get_settings
from backend.main import create_app


@pytest.fixture(autouse=True)
def _clean(monkeypatch) -> Iterator[None]:
    monkeypatch.setenv("JAVV_BOOTSTRAP_ON_STARTUP", "false")
    monkeypatch.setenv("JAVV_SCHEDULER_ENABLED", "false")
    get_settings.cache_clear()
    before = gc.get_threshold()
    yield
    gc.set_threshold(*before)
    get_settings.cache_clear()


async def test_the_start_sets_the_third_threshold_and_keeps_the_first_two() -> None:
    gc.set_threshold(700, 7, 10)  # not the default of Python, so a copy of a default cannot pass
    app = create_app()
    async with lifespan(app):
        assert gc.get_threshold() == (700, 7, 100)


async def test_the_setting_gives_the_third_threshold(monkeypatch) -> None:
    monkeypatch.setenv("JAVV_GC_FULL_COLLECTION_THRESHOLD", "37")
    young, middle, _ = gc.get_threshold()
    app = create_app()
    async with lifespan(app):
        assert gc.get_threshold() == (young, middle, 37)


async def test_the_start_logs_the_thresholds(monkeypatch) -> None:
    gc.set_threshold(2000, 10, 10)
    # a logger with its own capture: create_app configures structlog again, which would undo a
    # capture_logs() that started before it
    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(lifespan_module, "log", structlog.wrap_logger(None, processors=[capture]))
    app = create_app()
    async with lifespan(app):
        pass
    lines = [line for line in capture.entries if line["event"] == "gc thresholds"]
    assert lines == [{"event": "gc thresholds", "log_level": "info", "thresholds": [2000, 10, 100]}]


async def test_the_stop_sets_the_old_thresholds_again() -> None:
    gc.set_threshold(1500, 9, 12)
    app = create_app()
    async with lifespan(app):
        assert gc.get_threshold() == (1500, 9, 100)
    assert gc.get_threshold() == (1500, 9, 12)


async def test_a_start_that_fails_keeps_the_thresholds(monkeypatch) -> None:
    monkeypatch.setenv("JAVV_BOOTSTRAP_ON_STARTUP", "true")
    monkeypatch.setenv("JAVV_OPENSEARCH_URL", "http://127.0.0.1:9")  # nothing listens there
    monkeypatch.setenv("JAVV_REQUEST_TIMEOUT", "1")
    gc.set_threshold(1500, 9, 12)
    app = create_app()
    with pytest.raises(RuntimeError, match="unreachable at startup"):
        async with lifespan(app):
            pass
    assert gc.get_threshold() == (1500, 9, 12)
