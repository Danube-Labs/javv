"""The kept copies of the past-time reads in the reader (issue 1404), on the test store. The test
session turns the copies off (`conftest.py`); the `copies` fixture turns them on for one test."""

import asyncio
import copy as copy_module
import gc
import weakref
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from opensearchpy import AsyncOpenSearch

from backend.core.metrics import PAST_TIME_COPIES_NOT_KEPT
from backend.core.settings import get_settings
from backend.query import as_of_keep
from backend.query.as_of_t import AsOfTQuery
from backend.query.search import SearchFilters
from backend.sla.policy import SlaPolicy, read_sla_policy, write_sla_policy
from os_env import requires_opensearch
from test_as_of_t_parity import (
    CLUSTER,
    DIGEST,
    SEEDS,
    RebuildReader,
    _all_cases,
    _event_times,
    _ingest,
    _mark,
    _refresh,
    _report,
    _scan,
    _seed_two_scanners,
    all_rows,
    compare,
)
from test_as_of_t_reader import _capture

pytestmark = [requires_opensearch, pytest.mark.usefixtures("history_reads")]


class _Rows(list[dict[str, Any]]):
    """A list that a weak reference can follow (a plain list cannot)."""


class _Counting(AsOfTQuery):
    """Counts the reads of present rows that ran, and gives rows that a weak reference can
    follow."""

    def __init__(self) -> None:
        self.reads = 0

    async def _read_present(self, *args: Any, **kw: Any) -> list[dict[str, Any]]:
        self.reads += 1
        return _Rows(await super()._read_present(*args, **kw))


@pytest.fixture
def copies(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    """Turns the copies on, with the defaults of the backend unless the test gives others."""

    def _set(n: int = 1, *, max_rows: int = 300_000, seconds: int = 120) -> None:
        monkeypatch.setenv("JAVV_PAST_TIME_KEEP_COPIES", str(n))
        monkeypatch.setenv("JAVV_PAST_TIME_KEEP_MAX_ROWS", str(max_rows))
        monkeypatch.setenv("JAVV_PAST_TIME_KEEP_SECONDS", str(seconds))
        get_settings.cache_clear()
        as_of_keep._state = None  # the store of this loop takes the new settings

    yield _set
    get_settings.cache_clear()
    as_of_keep._state = None


async def _seeded(client: AsyncOpenSearch, prefix: str) -> datetime:
    """The seed of two scanners, and a time after its last scan."""
    await _seed_two_scanners(client, prefix)
    await _refresh(client, prefix)
    events, _ = await _event_times(client, prefix)
    return max(events) + timedelta(seconds=1)


async def _page(
    reader: AsOfTQuery,
    client: AsyncOpenSearch,
    prefix: str,
    t: datetime,
    filters: SearchFilters | None = None,
    *,
    locations: bool = False,
) -> dict[str, Any]:
    return await reader.findings_page(
        client,
        cluster_id=CLUSTER,
        t=t,
        filters=filters or SearchFilters(),
        sort="severity_rank",
        order="desc",
        size=500,
        cursor=None,
        prefix=prefix,
        locations=locations,
    )


def _ends(capture: Any) -> list[dict[str, Any]]:
    return [e for e in capture.entries if e["event"] == "past-time read"]


def _not_kept(capture: Any) -> list[dict[str, Any]]:
    return [e for e in capture.entries if e["event"] == "past-time copy not kept"]


async def test_a_second_read_takes_the_copy_and_reads_nothing(
    real_os: tuple[AsyncOpenSearch, str],
    copies: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies()
    reader = _Counting()
    capture = _capture(monkeypatch)

    first = await _page(reader, client, prefix, t)
    searches = 0
    real_search = client.search

    async def _counted(*a: Any, **kw: Any) -> Any:
        nonlocal searches
        searches += 1
        return await real_search(*a, **kw)

    monkeypatch.setattr(client, "search", _counted)
    second = await _page(reader, client, prefix, t)

    assert reader.reads == 1
    assert searches == 0  # no search at all: the copy answers, and the page has no paths
    assert second == first and first["total"]["value"] == 74
    one, two = _ends(capture)
    assert one["kept"] is False and "kept_age_s" not in one
    assert two["kept"] is True and two["kept_age_s"] >= 0 and two["shared"] is False
    assert (two["rows"], two["pairs"]) == (one["rows"], one["pairs"]) == (74, 3)


async def test_a_read_with_too_many_rows_says_that_it_keeps_no_copy(
    real_os: tuple[AsyncOpenSearch, str],
    copies: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies(max_rows=73)
    reader = _Counting()
    capture = _capture(monkeypatch)
    counter = PAST_TIME_COPIES_NOT_KEPT.labels(reason="too_many_rows")
    before = counter._value.get()
    await _page(reader, client, prefix, t)
    assert counter._value.get() == before + 1
    assert _not_kept(capture) == [
        {
            "event": "past-time copy not kept",
            "log_level": "warning",
            "read": _ends(capture)[0]["read"],
            "cluster_id": CLUSTER,
            "as_of": t.isoformat(),
            "reason": "too_many_rows",
            "rows": 74,
            "max_rows": 73,
        }
    ]
    assert reader.reads == 1 and len(as_of_keep.kept()) == 0


async def test_a_read_that_a_drop_overtakes_says_that_it_keeps_no_copy(
    real_os: tuple[AsyncOpenSearch, str],
    copies: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies()
    capture = _capture(monkeypatch)

    class _Dropped(_Counting):
        async def _read_present(self, *a: Any, **kw: Any) -> Any:
            rows = await super()._read_present(*a, **kw)
            as_of_keep.drop_kept(CLUSTER)  # a scan of the cluster commits during the read
            return rows

    await _page(_Dropped(), client, prefix, t)
    (line,) = _not_kept(capture)
    assert (line["log_level"], line["reason"]) == ("info", "changed_during_read")


async def test_a_read_that_is_kept_or_that_keeps_nothing_by_its_setting_logs_no_such_line(
    real_os: tuple[AsyncOpenSearch, str],
    copies: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, prefix = real_os
    t = await _seeded(client, prefix)
    capture = _capture(monkeypatch)
    for n in (1, 0):
        copies(n)
        await _page(_Counting(), client, prefix, t)
    assert len(_ends(capture)) == 2 and _not_kept(capture) == []


async def test_0_copies_keep_nothing(
    real_os: tuple[AsyncOpenSearch, str], copies: Callable[..., None]
) -> None:
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies(0)
    reader = _Counting()
    await _page(reader, client, prefix, t)
    await _page(reader, client, prefix, t)
    assert reader.reads == 2
    assert len(as_of_keep.kept()) == 0


async def test_a_read_above_the_limit_of_rows_is_not_kept(
    real_os: tuple[AsyncOpenSearch, str], copies: Callable[..., None]
) -> None:
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies(max_rows=73)  # the read has 74 rows
    reader = _Counting()
    await _page(reader, client, prefix, t)
    await _page(reader, client, prefix, t)
    assert reader.reads == 2


async def test_a_read_of_one_image_keeps_no_copy(
    real_os: tuple[AsyncOpenSearch, str], copies: Callable[..., None]
) -> None:
    """A read with a Digest filter is small and keeps no copy, so the page of a finding does not
    push out the copy of the cluster that the Findings screen uses (operator, review round 1)."""
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies()
    reader = _Counting()
    cluster = await _page(reader, client, prefix, t)
    image = await _page(reader, client, prefix, t, SearchFilters(image_digest=DIGEST))
    assert reader.reads == 2 and len(as_of_keep.kept()) == 1
    assert await _page(reader, client, prefix, t) == cluster
    assert reader.reads == 2  # the copy of the cluster is still there
    assert await _page(reader, client, prefix, t, SearchFilters(image_digest=DIGEST)) == image
    assert reader.reads == 3
    assert image["total"]["value"] == 45 and cluster["total"]["value"] == 74


async def test_a_full_rebuild_is_not_kept(
    real_os: tuple[AsyncOpenSearch, str], copies: Callable[..., None]
) -> None:
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies()
    await _page(AsOfTQuery(), client, prefix, t, SearchFilters(present=False))
    assert len(as_of_keep.kept()) == 0


async def test_a_read_that_fails_keeps_nothing(
    real_os: tuple[AsyncOpenSearch, str], copies: Callable[..., None]
) -> None:
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies()

    class _Fails(AsOfTQuery):
        async def _finish(self, *args: Any, **kw: Any) -> list[dict[str, Any]]:
            raise RuntimeError("planted")

    with pytest.raises(RuntimeError, match="planted"):
        await _page(_Fails(), client, prefix, t)
    assert len(as_of_keep.kept()) == 0


async def test_a_commit_drops_the_copies_of_its_cluster(
    real_os: tuple[AsyncOpenSearch, str], copies: Callable[..., None]
) -> None:
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies()
    reader = _Counting()
    await _page(reader, client, prefix, t)
    assert len(as_of_keep.kept()) == 1
    await _ingest(client, prefix, _scan(None, 3, image_digest="sha256:" + "e" * 64))
    assert len(as_of_keep.kept()) == 0
    await _page(reader, client, prefix, t)
    assert reader.reads == 2


async def test_a_change_of_the_sla_policy_drops_every_copy(
    real_os: tuple[AsyncOpenSearch, str], copies: Callable[..., None]
) -> None:
    """A copy holds the verdicts of the policy that its read used, so a new policy drops it and
    the next read gives the verdicts of the new policy."""
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies()
    reader = _Counting()
    before = await _page(reader, client, prefix, t)
    policy = await read_sla_policy(client, prefix=prefix)
    changed = policy.model_copy(update={"critical_days": policy.critical_days + 1})
    await write_sla_policy(client, changed, updated_by="t", prefix=prefix)
    assert len(as_of_keep.kept()) == 0
    after = await _page(reader, client, prefix, t)
    assert reader.reads == 2
    due = {
        r["finding_key"]: r["due_at"]
        for r in before["data"]
        if r["severity_canonical"] == "critical" and not r.get("kev")
    }
    moved = [r for r in after["data"] if r["due_at"] != due.get(r["finding_key"], r["due_at"])]
    assert due and len(moved) == len(due)
    await write_sla_policy(client, SlaPolicy(), updated_by="t", prefix=prefix)


async def test_the_reads_do_not_change_the_kept_rows(
    real_os: tuple[AsyncOpenSearch, str],
    copies: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every read of a screen and an export take the same rows. A read that changed a row would
    change the answer of each later read until the copy goes."""
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies()
    reader = AsOfTQuery()
    # the rows as the store takes them, before the filter step of the first read runs
    taken: list[list[dict[str, Any]]] = []
    real_put = as_of_keep.KeptRows.put

    def _put(self: as_of_keep.KeptRows, key: Any, cluster_id: str, rows: Any, **kw: Any) -> bool:
        taken.append(copy_module.deepcopy(rows))
        return real_put(self, key, cluster_id, rows, **kw)

    monkeypatch.setattr(as_of_keep.KeptRows, "put", _put)
    await _page(reader, client, prefix, t)
    store = as_of_keep.kept()
    (key,) = list(store._kept)
    kept_rows = store._kept[key].rows
    (before,) = taken

    await _page(reader, client, prefix, t, locations=True)
    await _page(reader, client, prefix, t, SearchFilters(severity=["critical"]))
    f, c = SearchFilters(), CLUSTER
    await reader.findings_facets(client, cluster_id=c, t=t, filters=f, fields=None, prefix=prefix)
    await reader.findings_groups(
        client, cluster_id=c, t=t, filters=f, by="image_digest", size=50, cursor=None, prefix=prefix
    )
    await reader.findings_top_images(
        client, cluster_id=c, t=t, filters=f, digests=[DIGEST], prefix=prefix
    )
    await reader.trends_new_findings(client, cluster_id=c, t=t, days=30, filters=f, prefix=prefix)
    await all_rows(
        reader.findings_snapshot(
            client,
            cluster_id=c,
            t=t,
            filters=f,
            sort="severity_rank",
            order="desc",
            locations=True,
            prefix=prefix,
        )
    )

    assert store._kept[key].rows is kept_rows
    assert kept_rows == before


async def test_the_rows_of_20_reads_at_20_times_leave_with_1_copy(
    real_os: tuple[AsyncOpenSearch, str], copies: Callable[..., None]
) -> None:
    """A memory leak test: 20 reads at 20 times with 1 copy. One copy stays, and nothing else
    holds the rows of the other 19 reads."""
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies()
    reader = _Counting()
    refs: list[weakref.ref[_Rows]] = []
    real_read = reader._read_present

    async def _tracked(*args: Any, **kw: Any) -> list[dict[str, Any]]:
        rows = await real_read(*args, **kw)
        assert isinstance(rows, _Rows)
        refs.append(weakref.ref(rows))
        return rows

    reader._read_present = _tracked  # type: ignore[method-assign]
    for i in range(20):
        await _page(reader, client, prefix, t + timedelta(seconds=i))
    gc.collect()

    assert reader.reads == 20 and len(refs) == 20
    assert len(as_of_keep.kept()) == 1
    assert [r() is None for r in refs] == [True] * 19 + [False]


@pytest.mark.parametrize("seed", list(SEEDS))
async def test_a_kept_copy_answers_each_case_as_the_rebuild(
    real_os: tuple[AsyncOpenSearch, str],
    copies: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    seed: str,
) -> None:
    """The parity of issue 1318 with the copies on: the reads of each case at one time follow
    each other, so the later reads take the copy of the first. The answers equal the rebuild,
    and the copies answered reads."""
    client, prefix = real_os
    await SEEDS[seed](client, prefix)
    await _refresh(client, prefix)
    reference = RebuildReader()
    cases, _ = await _all_cases(client, prefix, reference)
    copies()
    hits = 0
    real_get = as_of_keep.KeptRows.get

    def _get(self: as_of_keep.KeptRows, key: Any) -> Any:
        nonlocal hits
        got = real_get(self, key)
        hits += got is not None
        return got

    monkeypatch.setattr(as_of_keep.KeptRows, "get", _get)
    diffs = await compare(reference, AsOfTQuery(), client, prefix, cases)

    assert not diffs, f"{len(diffs)} of {len(cases)} cases differ:\n{_report(diffs)}"
    assert hits > 0


async def test_a_drop_during_a_read_keeps_nothing(
    real_os: tuple[AsyncOpenSearch, str], copies: Callable[..., None]
) -> None:
    """A commit while a read runs can change its rows: the read takes the count of drops when it
    starts, so it keeps nothing, and the next read reads again."""
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies()
    entered, release = asyncio.Event(), asyncio.Event()

    class _Held(_Counting):
        async def _read_present(self, *args: Any, **kw: Any) -> list[dict[str, Any]]:
            entered.set()
            await release.wait()
            return await super()._read_present(*args, **kw)

    reader = _Held()
    read = asyncio.create_task(_page(reader, client, prefix, t))
    await entered.wait()
    as_of_keep.drop_kept(CLUSTER)
    release.set()
    await read
    assert len(as_of_keep.kept()) == 0
    await _page(reader, client, prefix, t)
    assert reader.reads == 2 and len(as_of_keep.kept()) == 1


async def test_a_read_just_after_a_commit_sees_the_commit(
    real_os: tuple[AsyncOpenSearch, str], copies: Callable[..., None]
) -> None:
    """The ingest makes the commit and its rows searchable before it drops the copies, so a read
    that starts at once after the ingest, with no refresh of its own, keeps the new rows."""
    client, prefix = real_os
    await _seeded(client, prefix)
    copies()
    await _ingest(client, prefix, _scan(None, 3, image_digest="sha256:" + "e" * 64))
    t = await _mark()
    reader = _Counting()
    first = await _page(reader, client, prefix, t)
    assert first["total"]["value"] == 103  # 74, and the 29 rows of the new image
    assert await _page(reader, client, prefix, t) == first and reader.reads == 1


async def test_equal_times_with_other_offsets_keep_apart(
    real_os: tuple[AsyncOpenSearch, str], copies: Callable[..., None]
) -> None:
    """Two equal times with other offsets do not share a copy: a decision compares its times as
    text, so the two reads can give other answers."""
    client, prefix = real_os
    t = await _seeded(client, prefix)
    copies(2)
    reader = _Counting()
    await _page(reader, client, prefix, t)
    await _page(reader, client, prefix, t.astimezone(timezone(timedelta(hours=2))))
    assert reader.reads == 2


async def test_a_commit_write_that_fails_drops_the_copies(
    real_os: tuple[AsyncOpenSearch, str],
    copies: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A write of the commit record that fails can still have landed, so the copies go too."""
    from backend.services import ingest

    client, prefix = real_os
    await _seeded(client, prefix)
    copies()
    dropped: list[str | None] = []
    monkeypatch.setattr(ingest, "drop_kept", dropped.append)
    real_bulk = ingest.bulk_write

    async def _bulk(c: AsyncOpenSearch, actions: list[dict[str, Any]], **kw: Any) -> Any:
        if "javv-scan-events" in actions[0]["index"]["_index"]:
            raise RuntimeError("planted")
        return await real_bulk(c, actions, **kw)

    monkeypatch.setattr(ingest, "bulk_write", _bulk)
    env = _scan(None, 3, image_digest="sha256:" + "e" * 64)
    with pytest.raises(RuntimeError, match="planted"):
        await ingest.ingest_envelope(client, env, prefix=prefix)
    assert dropped == [CLUSTER]
