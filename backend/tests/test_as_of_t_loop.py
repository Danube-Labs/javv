"""Issue 1371: the CPU work of a read at a past time runs in a worker thread. On a large cluster
each of these steps takes seconds. On the event loop, the backend then answers no request, also
not `/healthz`. The test patches each function with a delay and records its thread. A function
that runs on the thread of the event loop fails the test, and so does a function that no read
calls. During each delay, a task on the event loop must run. The steps run in a pool of their
own, with at most `JAVV_PAST_TIME_CPU_THREADS` threads."""

import asyncio
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from opensearchpy import AsyncOpenSearch

import backend.query.as_of_rows as as_of_rows
import backend.query.as_of_t as as_of_t
import backend.query.cpu as cpu
import backend.query.human_at as human_at
from backend.core.settings import get_settings
from backend.query.as_of_t import AsOfTQuery
from backend.query.search import SearchFilters
from os_env import requires_opensearch
from test_as_of_t_reader import CLUSTER, DIGEST, _seed

_DELAY_S = 0.2
_TICK_S = 0.01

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


@dataclass
class _Call:
    name: str
    thread: int
    thread_name: str
    start: float | None = None  # only the first call of each function waits
    end: float | None = None


def _record(owner: Any, name: str, calls: list[_Call]) -> Any:
    """`name` with its thread recorded on each call, and a delay on its first call only, so the
    eight reads stay short."""
    real: Callable[..., Any] = getattr(owner, name)

    def wrapper(*a: Any, **kw: Any) -> Any:
        call = _Call(name, threading.get_ident(), threading.current_thread().name)
        if not any(c.name == name for c in calls):
            call.start = time.perf_counter()
            time.sleep(_DELAY_S)
            call.end = time.perf_counter()
        calls.append(call)
        return real(*a, **kw)

    return wrapper  # on the class, a method gets the reader as its first argument


async def _ticks(stop: asyncio.Event, out: list[float]) -> None:
    while not stop.is_set():
        out.append(time.perf_counter())
        await asyncio.sleep(_TICK_S)


@requires_opensearch
async def test_each_cpu_step_of_a_past_read_runs_in_a_worker_thread(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, prefix = real_os
    seeded = await _seed(client, prefix)
    calls: list[_Call] = []
    for owner, name in _FUNCTIONS:
        monkeypatch.setattr(owner, name, _record(owner, name, calls))
    reader = AsOfTQuery()
    base: dict[str, Any] = {"cluster_id": CLUSTER, "t": seeded["t2"], "prefix": prefix}
    present = SearchFilters(present=True)
    loop_thread = threading.get_ident()
    stop, ticks = asyncio.Event(), []
    ticker = asyncio.create_task(_ticks(stop, ticks))
    try:
        for f in (present, SearchFilters(present=False)):  # the present rows, then the rebuild
            page = await reader.findings_page(
                client, filters=f, sort="severity_rank", order="desc", size=2, cursor=None, **base
            )
            assert page["data"], f
        await reader.findings_facets(client, filters=present, fields=["severity"], **base)
        await reader.findings_groups(
            client, filters=present, by="cve_id", size=5, cursor=None, **base
        )
        await reader.findings_top_images(client, filters=present, digests=[DIGEST], **base)
        await reader.trends_findings(client, days=30, **base)
        await reader.trends_new_findings(client, days=30, filters=present, **base)
        await reader.findings_snapshot(
            client, filters=present, sort="severity_rank", order="desc", **base
        )
    finally:
        stop.set()
        await ticker

    called = {c.name for c in calls}
    assert [n for _, n in _FUNCTIONS if n not in called] == []
    on_loop = sorted({c.name for c in calls if c.thread == loop_thread})
    assert on_loop == []
    # the pool of the steps, not the default pool of asyncio (`query/cpu.py`)
    elsewhere = sorted({c.name for c in calls if not c.thread_name.startswith(cpu.THREAD_NAME)})
    assert elsewhere == []
    # the loop ran other work during each delay: a function on the loop would stop the ticks
    for call in calls:
        if call.start is None or call.end is None:
            continue
        assert any(call.start < tick < call.end for tick in ticks), call.name


@pytest.fixture
def threads(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Starts the pool of the steps again with a size from the environment, for one test."""

    def _start(size: int) -> None:
        monkeypatch.setenv("JAVV_PAST_TIME_CPU_THREADS", str(size))
        get_settings.cache_clear()
        monkeypatch.setattr(cpu, "_pool_state", None)

    yield _start
    get_settings.cache_clear()


@pytest.mark.parametrize("size", [1, 2])
async def test_the_steps_run_on_at_most_the_set_number_of_threads(threads: Any, size: int) -> None:
    """Issue 1371: under the interpreter lock, a thread more gives no speed, only a longer wait
    of the event loop. Six steps at one time run on at most `size` threads, and the others wait."""
    threads(size)
    lock = threading.Lock()
    running, most, names = [0], [0], set()

    def _step() -> None:
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
            names.add(threading.current_thread().name)
        time.sleep(0.05)
        with lock:
            running[0] -= 1

    await asyncio.gather(*(cpu.run_cpu(_step) for _ in range(6)))
    assert most[0] == size
    assert len(names) == size
    assert all(n.startswith(cpu.THREAD_NAME) for n in names)


async def test_a_step_keeps_the_context_and_the_error_of_its_caller(threads: Any) -> None:
    """A step sees the context variables of its read, as `asyncio.to_thread` gives them, and its
    error comes out at the `await` (a `ValueError` stays a 422)."""
    import contextvars

    threads(1)
    var: contextvars.ContextVar[str] = contextvars.ContextVar("var", default="none")
    var.set("read")
    assert await cpu.run_cpu(var.get) == "read"

    def _bad() -> None:
        raise ValueError("invalid cursor")

    with pytest.raises(ValueError, match="invalid cursor"):
        await cpu.run_cpu(_bad)
