"""The store of the kept copies of the past-time reads (`query/as_of_keep.py`, issue 1404), with no
store of data. The leak tests hold a weak reference to the rows of a copy: after each way that a
copy leaves the store, `gc.collect()` must free the rows."""

import asyncio
import gc
import weakref
from collections.abc import Iterator
from typing import Any

import pytest

from backend.core.settings import get_settings
from backend.query import as_of_keep
from backend.query.as_of_keep import KeptRows


class _Rows(list[dict[str, Any]]):
    """A list that a weak reference can follow (a plain list cannot)."""


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _rows(n: int = 3) -> _Rows:
    return _Rows({"finding_key": f"k{i}"} for i in range(n))


def _store(clock: _Clock, *, copies: int = 2, seconds: float = 120, max_rows: int = 10) -> KeptRows:
    return KeptRows(copies=copies, seconds=seconds, max_rows=max_rows, clock=clock)


def _put(store: KeptRows, key: str, cluster: str, rows: _Rows) -> bool:
    return store.put(key, cluster, rows, pairs=1, since=store.drops(cluster))


def _gone(ref: "weakref.ref[_Rows]") -> bool:
    gc.collect()
    return ref() is None


def test_a_copy_answers_until_its_time_ends() -> None:
    clock = _Clock()
    store = _store(clock)
    rows = _rows()
    assert _put(store, "k", "c1", rows)
    clock.now += 119.9
    got = store.get("k")
    assert got is not None and got.rows is rows and got.pairs == 1 and got.cluster_id == "c1"
    clock.now += 0.1
    assert store.get("k") is None
    assert len(store) == 0


def test_the_copy_used_least_recently_goes_first() -> None:
    clock = _Clock()
    store = _store(clock, copies=2)
    a, b, c = _rows(), _rows(), _rows()
    _put(store, "a", "c1", a)
    _put(store, "b", "c1", b)
    assert store.get("a") is not None  # now b is the least recently used
    _put(store, "c", "c1", c)
    assert store.get("b") is None
    assert store.get("a") is not None and store.get("c") is not None
    assert len(store) == 2


def test_a_read_above_the_limit_of_rows_is_not_kept() -> None:
    store = _store(_Clock(), max_rows=3)
    assert _put(store, "k", "c1", _rows(3))
    assert not _put(store, "big", "c1", _rows(4))
    assert store.get("big") is None and store.get("k") is not None


def test_no_copy_with_0_copies() -> None:
    store = _store(_Clock(), copies=0)
    assert not _put(store, "k", "c1", _rows())
    assert store.get("k") is None and len(store) == 0


def test_a_put_with_the_same_key_replaces_the_copy() -> None:
    store = _store(_Clock())
    old, new = _rows(), _rows()
    _put(store, "k", "c1", old)
    _put(store, "k", "c1", new)
    got = store.get("k")
    assert got is not None and got.rows is new and len(store) == 1


def test_a_drop_takes_the_copies_of_its_cluster_only() -> None:
    store = _store(_Clock(), copies=3)
    _put(store, "a", "c1", _rows())
    _put(store, "b", "c2", _rows())
    _put(store, "c", "c1", _rows())
    store.drop("c1")
    assert store.get("a") is None and store.get("c") is None
    assert store.get("b") is not None


def test_a_drop_of_all_takes_every_copy() -> None:
    store = _store(_Clock(), copies=3)
    _put(store, "a", "c1", _rows())
    _put(store, "b", "c2", _rows())
    store.drop()
    assert len(store) == 0


def test_a_read_that_ran_during_a_drop_keeps_nothing() -> None:
    """The read took its count of drops at its start. A drop of its cluster, or of all copies,
    during the read makes its rows old, so the store does not keep them. A drop of another
    cluster does not."""
    store = _store(_Clock(), copies=3)
    since = store.drops("c1")
    store.drop("c1")
    assert not store.put("k", "c1", _rows(), pairs=1, since=since)

    since = store.drops("c1")
    store.drop()
    assert not store.put("k", "c1", _rows(), pairs=1, since=since)

    since = store.drops("c1")
    store.drop("c2")
    assert store.put("k", "c1", _rows(), pairs=1, since=since)


# --- the timer and the leaks ---------------------------------------------------


async def test_the_timer_drops_a_copy_that_no_read_asks_for() -> None:
    loop = asyncio.get_running_loop()
    store = KeptRows(copies=1, seconds=0.05, max_rows=10, call_later=loop.call_later)
    rows = _rows()
    ref = weakref.ref(rows)
    assert store.put("k", "c1", rows, pairs=1, since=store.drops("c1"))
    del rows
    await asyncio.sleep(0.15)
    assert len(store) == 0
    assert _gone(ref)


@pytest.mark.parametrize("way", ["time", "drop", "drop_all", "pushed_out", "replaced"])
async def test_the_rows_of_a_copy_are_free_after_it_leaves(way: str) -> None:
    """Each way out of the store frees the rows, the timer of the copy included: a timer that
    still held the rows would keep them for the time to live, after a drop."""
    loop = asyncio.get_running_loop()
    clock = _Clock()
    store = KeptRows(copies=1, seconds=120, max_rows=10, clock=clock, call_later=loop.call_later)
    rows = _rows()
    ref = weakref.ref(rows)
    _put(store, "k", "c1", rows)
    del rows
    assert not _gone(ref)  # the store holds them
    if way == "time":
        clock.now += 120
        assert store.get("k") is None
    elif way == "drop":
        store.drop("c1")
    elif way == "drop_all":
        store.drop()
    elif way == "pushed_out":
        _put(store, "other", "c1", _rows())
    else:
        _put(store, "k", "c1", _rows())
    assert _gone(ref)


async def test_many_reads_keep_one_copy_and_free_the_rest() -> None:
    """20 reads at 20 times with 1 copy: one copy stays, and the rows of the other 19 are free."""
    loop = asyncio.get_running_loop()
    store = KeptRows(copies=1, seconds=120, max_rows=10, call_later=loop.call_later)
    refs = []
    for i in range(20):
        rows = _rows()
        refs.append(weakref.ref(rows))
        _put(store, f"t{i}", "c1", rows)
        del rows
    gc.collect()
    assert len(store) == 1
    assert [r() is None for r in refs] == [True] * 19 + [False]
    # the cancelled timers of the 19 do not pile up on the loop either
    live = [h for h in loop._scheduled if not h.cancelled()]  # type: ignore[attr-defined]
    assert len(live) == 1


# --- the store of the running event loop ---------------------------------------


@pytest.fixture
def keep_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("JAVV_PAST_TIME_KEEP_COPIES", "2")
    monkeypatch.setenv("JAVV_PAST_TIME_KEEP_SECONDS", "30")
    monkeypatch.setenv("JAVV_PAST_TIME_KEEP_MAX_ROWS", "5")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_the_store_of_the_loop_takes_the_settings(keep_settings: None) -> None:
    store = as_of_keep.kept()
    assert (store.copies, store.seconds, store.max_rows) == (2, 30, 5)
    assert as_of_keep.kept() is store


def test_the_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JAVV_PAST_TIME_KEEP_COPIES", raising=False)  # conftest turns them off
    get_settings.cache_clear()
    s = get_settings()
    assert (s.past_time_keep_copies, s.past_time_keep_seconds, s.past_time_keep_max_rows) == (
        1,
        120,
        300_000,
    )
    get_settings.cache_clear()


async def test_drop_kept_drops_in_the_store_of_the_loop() -> None:
    store = as_of_keep.kept()
    store.copies, store.max_rows = 2, 10
    store.put("a", "c1", _rows(), pairs=1, since=store.drops("c1"))
    store.put("b", "c2", _rows(), pairs=1, since=store.drops("c2"))
    as_of_keep.drop_kept("c1")
    assert store.get("a") is None and store.get("b") is not None
    as_of_keep.drop_kept()
    assert len(store) == 0


async def test_a_new_loop_gets_a_new_store_and_the_old_copies_go() -> None:
    """A test run has one loop for each test: the store of an earlier loop leaves with its
    copies when the store of a new loop starts."""
    old = as_of_keep.kept()
    old.copies, old.max_rows = 1, 10
    rows = _rows()
    ref = weakref.ref(rows)
    assert old.put("k", "c1", rows, pairs=1, since=old.drops("c1"))
    del rows
    as_of_keep._state = (object(), old)  # type: ignore[assignment]  # as if from an earlier loop
    new = as_of_keep.kept()
    assert new is not old and len(old) == 0
    assert _gone(ref)
