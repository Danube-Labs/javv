"""Issue 1371: the CPU work of a read at a past time gives the event loop turns. On a large cluster
each of these steps takes seconds. With no turn, the backend then answers no request, also not
`/healthz`. Each step is a generator that pauses every `PAUSE_EVERY` items, and `run_cpu` gives
the loop a turn at a pause after `JAVV_PAST_TIME_YIELD_MS` of work (`query/cpu.py`).

The first test makes the work of each step between its pauses long. During at least one call of
each step, a task on the event loop must run. A step that does not pause stops the ticks, and so
fails the test, and so does a step that no read calls."""

import asyncio
import inspect
import time
from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any

import pytest
from opensearchpy import AsyncOpenSearch

import backend.query.as_of_rows as as_of_rows
import backend.query.as_of_t as as_of_t
import backend.query.cpu as cpu
import backend.query.human_at as human_at
from backend.core.settings import get_settings
from backend.query.as_of_t import AsOfTQuery, _encode
from backend.query.search import SearchFilters
from os_env import requires_opensearch
from test_as_of_t_parity import all_rows
from test_as_of_t_reader import CLUSTER, DIGEST, _seed

_WORK_S = 0.03  # above the default turn of 20 ms: each pause gives a turn
_TICK_S = 0.005

# each CPU step of a read at a past time, by the object that holds it
_FUNCTIONS: tuple[tuple[Any, str], ...] = (
    (as_of_rows, "rows_of_hits"),
    (as_of_rows, "merge_first_seen"),
    (as_of_t, "set_first_seen"),  # the reader imports it by its name
    (human_at, "states_of"),
    (as_of_t, "_build_rows"),
    (as_of_t, "_kev_map"),
    (as_of_t, "_judge_rows"),
    (AsOfTQuery, "_sort_rows"),
    (AsOfTQuery, "_page_of"),
    (AsOfTQuery, "_count_facets"),
    (AsOfTQuery, "_count_groups"),
    (AsOfTQuery, "_rank_images"),
    (AsOfTQuery, "_count_trend"),
    (AsOfTQuery, "_count_new"),
)

pytestmark = pytest.mark.usefixtures("history_reads")


@dataclass
class _Call:
    name: str
    start: float
    end: float | None = None


def _busy(seconds: float) -> None:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass


def _record(owner: Any, name: str, calls: list[_Call]) -> Any:
    """`name` with each call recorded. Each part of the work between two pauses of the step
    takes `_WORK_S` more."""
    real: Callable[..., Any] = getattr(owner, name)

    def wrapper(*a: Any, **kw: Any) -> Generator[None, None, Any]:
        inner = real(*a, **kw)
        call = _Call(name, time.perf_counter())
        calls.append(call)
        while True:
            _busy(_WORK_S)
            try:
                next(inner)
            except StopIteration as done:
                call.end = time.perf_counter()
                return done.value
            yield

    return wrapper  # on the class, a method gets the reader as its first argument


def _start_ticks(stop: asyncio.Event, out: list[float]) -> None:
    """A timer that records each of its runs. A turn of the loop runs each callback that is ready
    at that time, once: a timer callback is one such callback, and a task that waits for a timer
    needs two."""
    loop = asyncio.get_running_loop()

    def _tick() -> None:
        if not stop.is_set():
            out.append(time.perf_counter())
            loop.call_later(_TICK_S, _tick)

    loop.call_soon(_tick)


@requires_opensearch
async def test_each_cpu_step_of_a_past_read_gives_the_event_loop_turns(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, prefix = real_os
    seeded = await _seed(client, prefix)
    for owner, name in _FUNCTIONS:
        assert inspect.isgeneratorfunction(getattr(owner, name)), name
    calls: list[_Call] = []
    for owner, name in _FUNCTIONS:
        monkeypatch.setattr(owner, name, _record(owner, name, calls))
    reader = AsOfTQuery()
    base: dict[str, Any] = {"cluster_id": CLUSTER, "t": seeded["t2"], "prefix": prefix}
    present = SearchFilters(present=True)
    stop, ticks = asyncio.Event(), []
    _start_ticks(stop, ticks)
    try:
        first: dict[str, Any] = {}
        for f in (present, SearchFilters(present=False)):  # the present rows, then the rebuild
            page = await reader.findings_page(
                client, filters=f, sort="severity_rank", order="desc", size=2, cursor=None, **base
            )
            assert page["data"], f
            first.setdefault("present", page)
        # the next page: only a page after a cursor searches the rows for the row of the cursor
        assert first["present"]["next_cursor"] is not None
        await reader.findings_page(
            client,
            filters=present,
            sort="severity_rank",
            order="desc",
            size=2,
            cursor=first["present"]["next_cursor"],
            **base,
        )
        await reader.findings_facets(client, filters=present, fields=["severity"], **base)
        await reader.findings_groups(
            client, filters=present, by="cve_id", size=5, cursor=None, **base
        )
        await reader.findings_top_images(client, filters=present, digests=[DIGEST], **base)
        await reader.trends_findings(client, days=30, **base)
        await reader.trends_new_findings(client, days=30, filters=present, **base)
        await all_rows(
            reader.findings_snapshot(
                client, filters=present, sort="severity_rank", order="desc", **base
            )
        )
    finally:
        stop.set()

    called = {c.name for c in calls}
    assert [n for _, n in _FUNCTIONS if n not in called] == []
    # the loop ran other work during at least one call of each step: a step with no pause stops
    # the ticks. A call can have no pause: a page with no cursor does not search for its row.
    turned = {
        c.name for c in calls if c.end is not None and any(c.start < tick < c.end for tick in ticks)
    }
    assert [n for _, n in _FUNCTIONS if n not in turned] == []


@pytest.fixture
def turn_ms(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Sets `JAVV_PAST_TIME_YIELD_MS` for one test."""

    def _set(ms: int) -> None:
        monkeypatch.setenv("JAVV_PAST_TIME_YIELD_MS", str(ms))
        get_settings.cache_clear()

    yield _set
    get_settings.cache_clear()


@pytest.mark.parametrize(("ms", "turned"), [(1, True), (1000, False)])
async def test_a_step_gives_a_turn_after_the_set_work(turn_ms: Any, ms: int, turned: bool) -> None:
    """Ten blocks of 5 ms of work. Each block makes a timer due, as a request that comes in during
    the work. After 1 ms of work, each pause gives a turn: the timer of a block runs before the next
    block starts. After 1,000 ms, no pause gives one, and no timer runs before the step ends."""
    turn_ms(ms)
    loop = asyncio.get_running_loop()
    ran: list[int] = []  # the timers that ran
    seen: list[int] = []  # the timers that had run when each block started

    def _step() -> cpu.Step[str]:
        for i in range(10):
            seen.append(len(ran))
            _busy(0.005)
            loop.call_at(loop.time(), ran.append, i)
            yield
        return "done"

    assert await cpu.run_cpu(_step()) == "done"
    assert seen == (list(range(10)) if turned else [0] * 10)


async def test_a_step_gives_its_error_to_its_caller() -> None:
    """The error of a step comes out at the `await` (a `ValueError` stays a 422)."""

    def _bad() -> cpu.Step[None]:
        yield
        raise ValueError("invalid cursor")

    with pytest.raises(ValueError, match="invalid cursor"):
        await cpu.run_cpu(_bad())


def _steps_of[T](step: cpu.Step[T]) -> tuple[int, T]:
    """The pauses of `step` and its value."""
    pauses = 0
    while True:
        try:
            next(step)
        except StopIteration as done:
            return pauses, done.value
        pauses += 1


def test_the_filter_step_gives_the_rows_of_the_filters_in_their_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`_filtered` filters in blocks of `PAUSE_EVERY` rows, through `self._apply_filters`. The
    rows of each block and their order stay those of one pass over all rows."""
    rows = [
        {"finding_key": f"f{i:05d}", "keep": i % 3 != 0} for i in range(2 * cpu.PAUSE_EVERY + 5)
    ]
    monkeypatch.setattr(
        AsOfTQuery, "_apply_filters", staticmethod(lambda rs, f: [r for r in rs if r["keep"]])
    )
    pauses, out = _steps_of(AsOfTQuery()._filtered(rows, SearchFilters(present=True)))
    assert out == [r for r in rows if r["keep"]]
    assert pauses == 3


def test_a_page_after_a_cursor_past_the_first_pause_starts_after_its_row() -> None:
    """The search of the row of the cursor pauses, and it still finds a row past the first
    `PAUSE_EVERY` rows."""
    rows = [{"finding_key": f"f{i:05d}"} for i in range(3 * cpu.PAUSE_EVERY)]
    after = rows[2 * cpu.PAUSE_EVERY + 7]["finding_key"]
    cursor = _encode({"k": after, "s": "severity_rank", "o": "desc"})
    pauses, (page, next_cursor) = _steps_of(
        AsOfTQuery()._page_of(rows, cursor, "severity_rank", "desc", 3, True)
    )
    assert [r["finding_key"] for r in page] == [
        r["finding_key"] for r in rows[2 * cpu.PAUSE_EVERY + 8 : 2 * cpu.PAUSE_EVERY + 11]
    ]
    assert next_cursor is not None
    assert pauses == 3
