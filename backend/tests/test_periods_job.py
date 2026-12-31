"""The job that builds the period rows (issue 1429, `jobs/periods_sync.py`).

The rule of `test_periods_sync.py` applies here too. The rows of an image are equal to a full build
from its history, or its state row says that they are not. After a run with no push at work, they
are equal.

A run looks at the clusters of its own test only: the cases share one store prefix.
"""

import asyncio
import random
from collections import Counter
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any

import httpx
import pytest
import structlog
from opensearchpy import AsyncOpenSearch, NotFoundError, TransportError

from backend.jobs import periods_sync, registry
from backend.jobs.lease import run_under_lease
from backend.jobs.periods_sync import CHECK_ID, run_periods_sync
from backend.models.envelope import IngestEnvelope
from backend.query.as_of_rows import present_raws
from backend.query.pit import latest_committed_runs
from backend.repositories import bulk
from backend.repositories.bulk import BulkError
from backend.services.ingest import build_docs
from backend.snapshots import period_build, period_sync
from backend.snapshots.period_build import build_image
from backend.snapshots.period_sync import state_id
from backend.snapshots.periods import ALL_TIMES, OPEN_END, PERIODS_SERIES, period_id
from os_env import OS_URL, requires_opensearch
from test_periods_sync import (  # noqa: F401 - the fixtures
    _AWAY,
    START,
    Image,
    Killed,
    _f,
    _plain,
    _scan,
    _stop,
    image,
    no_cache,
    prefix,
)

pytestmark = [requires_opensearch, pytest.mark.usefixtures("no_cache", "one_clock")]

Sync = Callable[..., Awaitable[dict[str, int]]]


@pytest.fixture
def one_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """The job compares the arrival time of a scan (our clock) with the time when OpenSearch made
    an index (its clock). The clock drift run moves only our clock, so there the tests read the
    time of the index in our clock. With the real clock, the job runs with no change."""
    nodes = httpx.get(f"{OS_URL}/_nodes/stats/os").json()["nodes"].values()
    store = datetime.fromtimestamp(next(iter(nodes))["timestamp"] / 1000, tz=UTC)
    ahead = datetime.now(UTC) - store
    if abs(ahead) < timedelta(minutes=1):
        return
    real = period_build.oldest_history_index

    async def in_our_clock(client: AsyncOpenSearch, history: str) -> datetime | None:
        made = await real(client, history)
        return made and made + ahead

    for module in (period_build, periods_sync):
        monkeypatch.setattr(module, "oldest_history_index", in_our_clock)


@pytest.fixture
def sync(image: Image, monkeypatch: pytest.MonkeyPatch) -> Sync:  # noqa: F811
    """One run of the job for the cluster of `image`. The wait for old pushes is off: the tests of
    that wait turn it on."""
    real = periods_sync._clusters

    async def own(client: AsyncOpenSearch, prefix: str) -> list[str]:  # noqa: F811
        return [c for c in await real(client, prefix) if c == image.cluster]

    monkeypatch.setattr(periods_sync, "_clusters", own)
    monkeypatch.setattr(periods_sync, "WRITERS_GONE_S", 0)

    async def run(**over: Any) -> dict[str, int]:
        return await run_periods_sync(image.client, prefix=image.prefix, **over)

    return run


@pytest.fixture
def logs(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(periods_sync, "log", structlog.wrap_logger(None, processors=[capture]))
    return capture.entries


def _nonzero(counts: dict[str, int]) -> dict[str, int]:
    return {k: n for k, n in counts.items() if n}


async def _push_with_no_sign(
    image: Image,  # noqa: F811
    env: IngestEnvelope,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A push of an older release, or one whose two steps failed."""

    async def nothing(*_: Any, **__: Any) -> bool:
        return False

    with monkeypatch.context() as patch:
        patch.setattr("backend.services.ingest.mark_scan", nothing)
        patch.setattr("backend.services.ingest.write_scan", nothing)
        await image.push(env)


def _on_request(
    client: AsyncOpenSearch, before: Callable[[str, str, Any], Awaitable[None]]
) -> Callable[[], None]:
    """Calls `before` ahead of each request to the store. Returns the undo."""
    real = client.transport.perform_request

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        await before(method, url, kwargs.get("body"))
        return await real(method, url, *args, **kwargs)

    client.transport.perform_request = request

    def undo() -> None:
        client.transport.perform_request = real

    return undo


# --- the images that a run builds -----------------------------------------------------------


async def test_after_an_upgrade_a_run_builds_each_image(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    images = [image, image.new(), image.new()]
    for n, one in enumerate(images):
        for order in range(1, 4):
            env = _scan(order, 6 * order, _f("1-a", cvss=float(order)), _f(f"{n}-b"))
            await _push_with_no_sign(one, env, monkeypatch)
            clean = _scan(order, 6 * order + 0.5, scanner="grype")
            await _push_with_no_sign(one, clean, monkeypatch)
    assert await image.rows() == []
    counts = _nonzero(await sync())
    assert counts == {"clusters": 1, "images": 3, "built": 3, "scans": 18, "written": 12}
    assert [await one.check() for one in images] == ["equal"] * 3
    # nothing is left to do, and the next push goes on from the rows
    assert _nonzero(await sync()) == {"clusters": 1}
    await image.push(_scan(4, 24, _f("1-a", cvss=9.0)))
    assert await image.check() == "equal"
    assert _nonzero(await sync()) == {"clusters": 1}


async def test_a_run_builds_the_images_that_wait(image: Image, sync: Sync) -> None:  # noqa: F811
    late, gap, no_mark, plain = image, image.new(), image.new(), image.new()
    for one in (late, gap, no_mark, plain):
        await one.push(_scan(1, 1, _f("1-a"), _f("2-a")))
    await sync()
    await late.push(_scan(3, 13, _f("1-a")))
    await late.push(_scan(2, 7, _f("2-a")))
    with _stop(gap.client, 1, error=_AWAY):
        await gap.push(_scan(2, 7, _f("2-a")))
    await gap.push(_scan(3, 13, _f("1-a")))
    with _stop(no_mark.client, 1, error=_AWAY):
        await no_mark.push(_scan(2, 7, _f("2-a")))
    await plain.push(_scan(2, 7, _f("2-a")))
    counts = await sync()
    assert (counts["images"], counts["built"]) == (3, 3)
    for one in (late, gap, no_mark, plain):
        assert await one.check() == "equal"


@pytest.mark.parametrize(("order", "hour"), [(2, 7), (4, 19)], ids=["late", "newest"])
async def test_a_run_finds_a_scan_that_left_no_sign(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
    order: int,
    hour: int,
) -> None:
    await image.push(_scan(1, 1, _f("1-a"), _f("2-a")))
    await image.push(_scan(3, 13, _f("1-a")))
    await sync()
    await _push_with_no_sign(image, _scan(order, hour, _f("2-a")), monkeypatch)
    state = await image.state()
    assert (state["in_work_from"], state["scans_in_work"]) == (None, {})  # it is hidden
    assert (await sync())["built"] == 1
    assert await image.check() == "equal"
    assert (await sync())["images"] == 0


async def test_a_record_that_became_visible_late_is_in_the_next_check(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await image.push(_scan(1, 1, _f("1-a")))
    env = image.env(_scan(2, 7, _f("2-a")))
    docs = build_docs(env)
    # the commit of a push can come long after its `ingested_at`
    docs["scan_event"]["ingested_at"] = (datetime.now(UTC) - timedelta(minutes=50)).isoformat()
    await sync()
    monkeypatch.setattr("backend.services.ingest.build_docs", lambda _: docs)
    await _push_with_no_sign(image, env, monkeypatch)
    assert (await sync())["built"] == 1
    assert await image.check() == "equal"


async def test_more_scans_than_the_state_row_names_give_a_build(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(period_sync, "KEPT_SCANS", 2)
    await image.push(_scan(1, 6, _f("1-a")))
    await sync()
    await image.push(_scan(2, 12, _f("1-a")))
    assert (await sync())["images"] == 0
    await image.push(_scan(3, 18, _f("1-a")))
    # the list has no place for the first scan now, so the job cannot see that the rows hold it
    assert (await sync())["built"] == 1
    assert await image.check() == "equal"
    assert (await sync())["images"] == 0


async def test_a_run_reads_in_pages(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for module in (periods_sync, period_build):
        monkeypatch.setattr(module, "_PAGE", 2)
    images = [image, *(image.new() for _ in range(4))]
    for one in images:
        for order in range(1, 4):
            env = _scan(order, 6 * order, *(_f(f"{n}-a", cvss=float(order)) for n in range(5)))
            await _push_with_no_sign(one, env, monkeypatch)
    assert (await sync())["built"] == 5
    assert [await one.check() for one in images] == ["equal"] * 5
    await _push_with_no_sign(images[3], _scan(4, 24, _f("1-a")), monkeypatch)
    assert (await sync())["built"] == 1
    await _drop_history(image, 2)  # each image has scans after it, so no image needs a build
    counts = await sync()
    assert counts["deleted"] and counts["images"] == 0


# --- a push that stopped, and a push at work ------------------------------------------------


async def test_a_new_mark_keeps_the_job_away_and_an_old_one_does_not(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await image.push(_scan(1, 1, _f("1-a")))
    await sync()
    with _stop(image.client, 8, after=True), pytest.raises(Killed):
        await image.push(_scan(2, 7, _f("2-a")))
    rows, state = await image.rows(), await image.state()
    assert state["scans_in_work"] and len(rows) > 1
    assert (await sync())["images"] == 0
    assert (await image.rows(), await image.state()) == (rows, state)
    monkeypatch.setattr(periods_sync, "MARK_OLD", timedelta(0))
    assert (await sync())["built"] == 1
    assert await image.check() == "equal"


async def test_an_image_with_an_old_and_a_new_mark_waits_for_the_new_one(
    image: Image,  # noqa: F811
    sync: Sync,
) -> None:
    await image.push(_scan(1, 1, _f("1-a")))
    for scanner in ("trivy", "grype"):
        with _stop(image.client, 4, after=True), pytest.raises(Killed):
            await image.push(_scan(2, 7, _f("2-a"), scanner=scanner))
    state = await image.state()
    old = next(k for k, m in state["scans_in_work"].items() if m["scanner"] == "trivy")
    state["scans_in_work"][old]["marked_at"] = START.isoformat()
    del state["_id"]
    await image.client.index(index=image.index, id=state_id(image.digest), body=state)
    counts = await sync()
    assert (counts["images"], counts["busy"], counts["built"]) == (1, 1, 0)
    state = await image.state()
    assert [m["scanner"] for m in state["scans_in_work"].values()] == ["grype"]
    assert state["in_work_from"] == ALL_TIMES


async def _ask(image: Image) -> None:  # noqa: F811
    now = datetime.now(UTC)
    await periods_sync._ask_for_build(image.client, image.cluster, image.digest, now, image.prefix)


async def _build_and_push_at(image: Image, n: int, env: IngestEnvelope) -> bool:  # noqa: F811
    """Builds the image. `env` arrives ahead of the request number `n` of the build. False when
    the build has fewer requests."""
    sent = count(1)
    pushed = False

    async def push(method: str, url: str, body: Any) -> None:
        nonlocal pushed
        if not pushed and next(sent) == n:
            pushed = True
            await image.push(env)

    undo = _on_request(image.client, push)
    built = await build_image(image.client, image.cluster, image.digest, prefix=image.prefix)
    undo()
    assert built is not None
    return pushed


@pytest.mark.parametrize(("order", "hour"), [(5, 31), (2, 7)], ids=["newest", "late"])
async def test_a_push_at_each_request_of_a_build(
    image: Image,  # noqa: F811
    order: int,
    hour: int,
) -> None:
    requests = 0
    for n in count(1):
        one = image.new()
        for old in (1, 4, 3):  # the last one is late, so the build has rows to write
            await one.push(_scan(old, 6 * old, _f("1-a", cvss=float(old)), _f(f"{old}-b")))
        pushed = await _build_and_push_at(one, n, _scan(order, hour, _f("1-a", cvss=8.0)))
        assert await one.check() == "equal", n
        if not pushed:
            break
        requests = n
    assert requests >= 10


async def test_a_push_at_each_request_of_a_build_with_no_scan_left(image: Image) -> None:  # noqa: F811
    # the last step deletes the state row, and must not delete the one of a new scan
    for n in count(1):
        one = image.new()
        await image.push(_scan(1, 6, _f("1-a")))  # so that the series exist
        await one.push(_scan(1, 6, _f("1-a")))
        await _ask(one)
        await _drop_history(image, 2)
        pushed = await _build_and_push_at(one, n, _scan(2, 12, _f("2-a")))
        if not pushed:
            assert (await one.rows(), await one.state()) == ([], {})
            assert n > 6
            break
        state = await one.state()
        assert state["applied_orders"]["trivy"]["scan_order"] == 2, n
        assert state["in_work_from"] is None, n
        now = {
            r["package_name"]: r["present"] for r in await one.rows() if r["valid_to"] == OPEN_END
        }
        # the old finding went away, or the build deleted its rows before the new scan arrived
        assert now["pkg-2-a"] and not now.get("pkg-1-a"), n


async def test_a_build_that_pushes_disturb_each_time_leaves_the_image(
    image: Image,  # noqa: F811
    sync: Sync,
) -> None:
    await image.push(_scan(1, 6, _f("1-a")))
    await _ask(image)
    orders = count(2)
    busy = False

    async def push(method: str, url: str, body: Any) -> None:
        nonlocal busy
        if method == "PUT" and "/_doc/state" in url and not busy:  # the last step of a build
            busy = True
            order = next(orders)
            await image.push(_scan(order, 6 * order, _f("1-a", cvss=float(order % 9))))
            busy = False

    undo = _on_request(image.client, push)
    built = await build_image(image.client, image.cluster, image.digest, prefix=image.prefix)
    undo()
    assert built is None and next(orders) == 2 + period_build._TRIES
    assert await image.check() == "build"
    assert (await sync())["built"] == 1
    assert await image.check() == "equal"


async def _with_a_stalled_push(
    image: Image,  # noqa: F811
    then: Callable[[], Awaitable[None]],
    env: IngestEnvelope,
) -> None:
    """The push of `env` stops just before it writes its first row, `then` runs, and the push goes
    on."""
    who = ContextVar("who", default="")
    stalled, go_on = asyncio.Event(), asyncio.Event()

    async def wait(method: str, url: str, body: Any) -> None:
        if who.get() == "slow" and url == "/_bulk" and PERIODS_SERIES in str(body):
            stalled.set()
            await go_on.wait()

    async def slow() -> None:
        who.set("slow")
        await image.push(env)

    undo = _on_request(image.client, wait)
    async with asyncio.timeout(30), asyncio.TaskGroup() as group:
        group.create_task(slow())
        await stalled.wait()
        await then()
        go_on.set()
    undo()


async def test_the_job_leaves_an_image_whose_push_stalls(image: Image, sync: Sync) -> None:  # noqa: F811
    # the push of a newer scan stops after its reads. Then a late scan asks for a build
    await image.push(_scan(1, 1, _f("1-a"), _f("2-a")))
    await sync()

    async def late_scan_and_job() -> None:
        await image.push(_scan(2, 7, _f("2-a", cvss=9.0)))
        counts = await sync()
        assert (counts["busy"], counts["built"]) == (1, 0)

    await _with_a_stalled_push(image, late_scan_and_job, _scan(3, 13, _f("1-a")))
    assert await image.check() == "build"
    assert (await sync())["built"] == 1
    assert await image.check() == "equal"


@pytest.mark.parametrize("wait", [True, False])
async def test_the_job_waits_until_no_old_push_can_write(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
    wait: bool,
) -> None:
    # two copies of one push share one mark. The fast one ends and takes the mark away. Then the job
    # has no sign of the slow one. Only the time limit of the slow one stops its rows
    assert periods_sync.ROWS_LIMIT_S == period_sync.ROWS_LIMIT_S
    monkeypatch.setattr(period_sync, "ROWS_LIMIT_S", 1.0 if wait else 20.0)
    monkeypatch.setattr(periods_sync, "WRITERS_GONE_S", 1.5 if wait else 0)
    await image.push(_scan(1, 1, _f("1-a"), _f("2-a")))
    await run_periods_sync(image.client, prefix=image.prefix)
    env = _scan(3, 13, _f("1-a"), _f("2-a", cvss=1.0))

    async def copy_late_scan_and_job() -> None:
        await image.push(env)
        await image.push(_scan(2, 7, _f("2-a", cvss=9.0)))
        assert (await sync())["built"] == 1
        assert await image.check() == "equal"

    await _with_a_stalled_push(image, copy_late_scan_and_job, env)
    if wait:
        assert await image.check() == "equal"
    else:  # the error that the wait prevents: wrong rows with no sign
        with pytest.raises(AssertionError):
            await image.check()


def test_the_wait_is_longer_than_the_limit_of_a_push() -> None:
    # with the time that a request needs that is on its way when the limit comes
    assert periods_sync.WRITERS_GONE_S >= period_sync.ROWS_LIMIT_S + 20
    limits = period_sync.MARK_LIMIT_S + period_sync.ROWS_LIMIT_S
    assert periods_sync.MARK_OLD.total_seconds() > 10 * limits


# --- the retention --------------------------------------------------------------------------


async def _drop_history(
    image: Image,  # noqa: F811
    before: int,
    *,
    records: bool = True,
    scanner: str | None = None,
) -> None:
    """The retention: the scans with a lower order go, or only their history rows."""
    query: dict[str, Any] = {"bool": {"filter": [{"range": {"scan_order": {"lt": before}}}]}}
    if scanner:
        query["bool"]["filter"].append({"term": {"scanner": scanner}})
    series = ["javv-finding-occurrences"] + ["javv-scan-events"] * records
    for name in series:
        index = f"{image.prefix}{name}-{image.cluster}"
        await image.client.indices.refresh(index=index)
        await image.client.delete_by_query(
            index=index, body={"query": query}, params={"refresh": "true"}
        )


_FIVE = [
    _scan(1, 6, _f("1-a"), _f("1-b"), _f("2-a")),
    _scan(2, 12, _f("1-a"), _f("2-a", cvss=9.0)),
    _scan(3, 18, _f("1-a", cvss=2.0)),
    _scan(4, 24, _f("1-a", cvss=2.0), _f("2-a")),
    _scan(5, 30, _f("1-b"), _f("2-a")),
]


async def test_the_old_rows_go_after_the_retention(image: Image, sync: Sync) -> None:  # noqa: F811
    for env in _FIVE:
        await image.push(env)
    await sync()
    before = await image.rows()
    await _drop_history(image, 3)
    counts = await sync()
    end = START + timedelta(hours=18)
    want = [r for r in before if datetime.fromisoformat(r["valid_to"]) > end]
    assert _plain(await image.rows()) == _plain(want)
    assert _nonzero(counts) == {"clusters": 1, "deleted": len(before) - len(want)}
    assert len(before) > len(want)
    assert _nonzero(await sync()) == {"clusters": 1}


async def test_a_build_after_the_retention_keeps_the_first_times(
    image: Image,  # noqa: F811
    sync: Sync,
) -> None:
    for env in _FIVE:
        await image.push(env)
    await sync()
    await _drop_history(image, 3)
    await sync()
    want = await image.rows()
    assert {r["first_seen_at"][11:13] for r in want} == {"06"}
    for _ in range(2):  # a second build does not find what the first one deleted
        await _ask(image)
        assert (await sync())["built"] == 1
        assert _plain(await image.rows()) == _plain(want)


async def test_a_stop_in_a_build_after_the_retention_loses_no_first_time(image: Image) -> None:  # noqa: F811
    # the retention dropped the first scan and its row, so only the row of the scan 3 knows the
    # first time. The late scan 2 moves that row: the build writes the new one before the delete
    first, late, last = (
        _scan(1, 6, _f("1-a")),
        _scan(2, 12, _f("1-a", cvss=9.9)),
        _scan(3, 18, _f("1-a", cvss=9.9)),
    )
    for n in count(1):
        one = image.new()
        await one.push(first)
        await one.push(last)
        await _drop_history(one, 2)
        (old,) = [r for r in await one.rows() if r["valid_to"] != OPEN_END]
        await one.client.delete(index=one.index, id=old["_id"])  # as R3 does
        await one.push(late)
        with _stop(one.client, n, after=True) as sent:
            work = build_image(one.client, one.cluster, one.digest, prefix=one.prefix)
            await asyncio.gather(work, return_exceptions=True)
        assert await build_image(one.client, one.cluster, one.digest, prefix=one.prefix)
        (row,) = await one.rows()
        assert (row["valid_from"][11:13], row["first_seen_at"][11:13]) == ("12", "06"), n
        if len(sent) < n:
            assert n > 5
            break


async def test_a_build_asks_for_itself_before_it_changes_a_row(image: Image) -> None:  # noqa: F811
    await image.push(_scan(1, 6, _f("1-a")))
    row = (await image.rows())[0]
    await image.client.update(index=image.index, id=row["_id"], body={"doc": {"cvss": 0.1}})
    real = bulk.bulk_write
    states: list[Any] = []

    async def write(*args: Any) -> int:
        states.append((await image.state())["in_work_from"])
        return await real(*args)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(bulk, "bulk_write", write)
        assert await build_image(image.client, image.cluster, image.digest, prefix=image.prefix)
    assert states == [ALL_TIMES]
    assert await image.check() == "equal"


async def test_a_scan_record_with_no_history_rows_is_not_a_clean_scan(
    image: Image,  # noqa: F811
    sync: Sync,
) -> None:
    # the history rows roll earlier than the scan records, so the retention drops them earlier
    for env in _FIVE:
        await image.push(env)
    await sync()
    before = await image.rows()
    await _drop_history(image, 3, records=False)
    await _ask(image)
    assert (await sync())["built"] == 1
    assert _plain(await image.rows()) == _plain(before)
    await image.push(_scan(6, 36, _f("1-a")))  # it follows the scan 5
    assert (await image.state())["in_work_from"] is None


async def test_an_image_with_no_scan_left_loses_its_rows(image: Image, sync: Sync) -> None:  # noqa: F811
    kept = image.new()
    for env in _FIVE[:2]:
        await image.push(env)
    for env in _FIVE:
        await kept.push(env)
    await sync()
    await _drop_history(image, 3)
    assert (await sync())["built"] == 1
    assert (await image.rows(), await image.state()) == ([], {})
    assert await kept.rows()
    await image.push(_scan(6, 36, _f("1-a")))  # the image comes back
    assert await image.check() == "equal"


async def test_a_cluster_with_no_scan_left_loses_its_rows(image: Image, sync: Sync) -> None:  # noqa: F811
    # a cluster that sends no scans any more, after the retention
    for env in _FIVE[:2]:
        await image.push(env)
    await sync()
    await _drop_history(image, 3)
    assert (await sync())["built"] == 1
    assert (await image.rows(), await image.state()) == ([], {})
    assert _nonzero(await sync()) == {"clusters": 1}


async def test_a_scanner_with_no_scan_left_loses_its_rows(image: Image, sync: Sync) -> None:  # noqa: F811
    await image.push(_scan(1, 1, _f("1-a"), scanner="grype"))
    for env in _FIVE:
        await image.push(env)
    await sync()
    await _drop_history(image, 2)
    assert (await sync())["built"] == 1
    assert {r["scanner"] for r in await image.rows()} == {"trivy"}
    assert set((await image.state())["applied_orders"]) == {"trivy"}


async def test_an_image_whose_rows_of_each_scan_are_gone(image: Image, sync: Sync) -> None:  # noqa: F811
    for env in _FIVE[:2]:
        await image.push(env)
    before = await image.rows()
    await _drop_history(image, 3, records=False)
    assert (await sync())["built"] == 1
    assert await image.rows() == before  # the history cannot give better rows
    assert (await sync())["images"] == 0  # it does not come back in each run


async def test_the_history_rows_of_pushes_with_no_scan_record_do_not_count(
    image: Image,  # noqa: F811
    sync: Sync,
) -> None:
    await image.push(_scan(1, 1, _f("1-a")))
    for order in range(2, 7):  # each one stops between its history rows and its record
        with _stop(image.client, 1), pytest.raises(Killed):
            await image.push(_scan(order, 6 * order, _f("1-a"), _f("2-a"), _f("3-a")))
    # as after an upgrade: a known row must not hide that the build leaves the scan out
    await image.client.indices.delete(index=f"{image.index}-000001")
    assert (await sync())["built"] == 1
    assert await image.check() == "equal"
    assert len(await image.rows()) == 1


async def test_a_scan_with_a_part_of_its_rows_is_not_a_smaller_scan(
    image: Image,  # noqa: F811
    sync: Sync,
) -> None:
    for env in _FIVE:
        await image.push(env)
    before = await image.rows()
    await image.client.delete_by_query(
        index=f"{image.prefix}javv-finding-occurrences-{image.cluster}",
        body={
            "query": {
                "bool": {
                    "filter": [{"term": {"scan_order": 2}}, {"term": {"vuln_id": "CVE-2026-0001"}}]
                }
            }
        },
        params={"refresh": "true"},
    )
    assert (await sync())["built"] == 1
    assert _plain(await image.rows()) == _plain(before)


def test_an_old_scan_record_counts_the_entries_of_its_report() -> None:
    # before `report_entries`, the number can be larger than the number of rows
    old = {"commit_key": "k", "total": 9}
    assert period_build.is_held(old, {"k": 7}) and not period_build.is_held(old, {})
    new = old | {"report_entries": 12}
    assert period_build.is_held(new, {"k": 9}) and not period_build.is_held(new, {"k": 7})
    assert period_build.is_held(old | {"total": 0}, {})


async def test_two_scanners_that_lose_their_history_at_other_times(
    image: Image,  # noqa: F811
    sync: Sync,
) -> None:
    await image.push(_scan(1, 13, _f("2-a"), scanner="grype"))
    await image.push(_scan(1, 12, _f("1-a")))
    await image.push(_scan(2, 18, _f("1-a")))
    await image.push(_scan(2, 19, _f("2-a"), scanner="grype"))
    await sync()
    before = await image.rows()
    await _drop_history(image, 2, scanner="grype")
    await _ask(image)
    assert (await sync())["built"] == 1
    assert _plain(await image.rows()) == _plain(before)


@pytest.mark.parametrize("what", ["push", "drop"])
async def test_the_history_changes_during_a_build_after_the_retention(
    image: Image,  # noqa: F811
    what: str,
) -> None:
    # at each request, a push arrives, or the retention drops more history rows. The first seen
    # times are in the known rows only, so a build with a bad view must not delete them
    for n in count(1):
        one = image.new()
        for env in _FIVE:
            await one.push(env)
        await _drop_history(one, 3)
        await one.client.delete_by_query(  # as R3 does
            index=one.index,
            body={"query": {"range": {"valid_to": {"lte": _FIVE[2].last_seen_at.isoformat()}}}},
            params={"refresh": "true"},
        )
        want = _plain(await one.rows())
        await _ask(one)
        sent, done = count(1), False

        async def change(method: str, url: str, body: Any) -> None:
            nonlocal done
            if not done and next(sent) == n:  # noqa: B023 - it runs in this round only
                done = True
                if what == "push":
                    await one.push(_scan(6, 36, _f("1-b"), _f("2-a")))  # noqa: B023
                else:
                    await _drop_history(one, 5, records=False)  # noqa: B023

        undo = _on_request(one.client, change)
        assert await build_image(one.client, one.cluster, one.digest, prefix=one.prefix)
        undo()
        assert _plain(await one.rows()) == want, n
        if not done:
            assert n > 10
            break


# --- a run that does not end well -----------------------------------------------------------


async def test_an_image_that_fails_does_not_stop_the_others(
    image: Image,  # noqa: F811
    sync: Sync,
    logs: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    images = [image, image.new(), image.new()]
    for one in images:
        await one.push(_scan(1, 1, _f("1-a")))

    async def build(client: Any, cluster_id: str, digest: str, *, prefix: str) -> Any:  # noqa: F811
        if digest == images[1].digest:
            raise _AWAY
        return await build_image(client, cluster_id, digest, prefix=prefix)

    monkeypatch.setattr(periods_sync, "build_image", build)
    counts = await sync()
    assert (counts["built"], counts["failed"]) == (2, 1)
    (warned,) = [e for e in logs if e["log_level"] == "warning"]
    want = {
        "event": "period rows not built",
        "cluster_id": image.cluster,
        "image_digest": images[1].digest,
        "error": "ConnectionError: store away",
    }
    assert want.items() <= warned.items()


async def test_a_run_with_a_failure_is_recorded_as_failed(
    image: Image,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run(_: AsyncOpenSearch) -> dict[str, int]:
        return {"images": 3, "built": 2, "left": 1, "deleted": 0, "scans": 9, "failed": failed}

    monkeypatch.setattr(registry, "run_periods_sync", run)
    failed = 1
    with pytest.raises(RuntimeError, match="1 images or clusters failed"):
        await registry.run_job(image.client, "periods_sync", prefix=image.prefix)
    record = await image.client.get(index=f"{image.prefix}system-jobs", id="periods_sync")
    assert record["_source"]["status"] == "failed"
    failed = 0
    result = await registry.run_job(image.client, "periods_sync", prefix=image.prefix)
    assert result == {"images": 3, "built": 2, "left": 1, "deleted": 0}


async def test_each_search_of_a_run_refuses_a_part_of_the_answer(
    image: Image,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    sync: Sync,
) -> None:
    # with a shard that does not answer, OpenSearch gives 200 and the other shards. Then an old
    # index looks like one that the retention dropped, and the run deletes its rows
    for env in _FIVE:
        await image.push(env)
    await _push_with_no_sign(image.new(), _FIVE[0], monkeypatch)
    real, seen = image.client.transport.perform_request, Counter[str]()

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        if url.endswith("/_search"):
            params = kwargs.get("params") or {}
            seen[url.split("-c-sync")[0].removeprefix(f"/{image.prefix}")] += 1
            assert params.get("allow_partial_search_results") in ("false", b"false"), url
        return await real(method, url, *args, **kwargs)

    image.client.transport.perform_request = request
    counts = await sync()
    await _drop_history(image, 3)
    again = await sync()
    image.client.transport.perform_request = real
    assert (counts["built"], counts["failed"], again["failed"]) == (2, 0, 0)
    assert set(seen) == {"javv-scan-events", "javv-finding-occurrences", PERIODS_SERIES}


async def test_a_shard_that_does_not_answer_deletes_nothing(image: Image, sync: Sync) -> None:  # noqa: F811
    for env in _FIVE:
        await image.push(env)
    await sync()
    before = await image.rows(), await image.state()
    real = image.client.transport.perform_request

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        if url.endswith("/_search") and "javv-scan-events" in url:
            raise TransportError(503, "search_phase_execution_exception", "missing shards")
        return await real(method, url, *args, **kwargs)

    image.client.transport.perform_request = request
    counts = await sync()
    image.client.transport.perform_request = real
    assert _nonzero(counts) == {"failed": 1}
    assert (await image.rows(), await image.state()) == before


async def test_a_cluster_with_clean_scans_only(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _push_with_no_sign(image, _scan(1, 1), monkeypatch)  # it makes no history index
    assert (await sync())["built"] == 1
    assert await image.check() == "equal"


async def test_a_cluster_that_fails_does_not_stop_the_run(
    image: Image,  # noqa: F811
    sync: Sync,
    logs: list[Any],
) -> None:
    await image.push(_scan(1, 1, _f("1-a")))
    with _stop(image.client, 2, error=_AWAY):
        counts = await sync()
    assert _nonzero(counts) == {"failed": 1}
    assert [e["cluster_id"] for e in logs if e["log_level"] == "error"] == [image.cluster]
    # no check row, so the next run looks at each image
    assert (await sync())["built"] == 1


async def test_a_run_stops_at_its_time_limit_and_the_next_one_goes_on(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    images = [image, *(image.new() for _ in range(3))]
    for one in images:
        await _push_with_no_sign(one, _scan(1, 1, _f("1-a")), monkeypatch)
    counts = await sync(limit_s=-1)
    assert (counts["images"], counts["left"], counts["built"]) == (4, 4, 0)
    # a reader does not use the rows of the images that wait
    assert [await one.check() for one in images] == ["build"] * 4
    assert (await sync())["built"] == 4


async def test_a_cluster_delete_during_a_run_is_not_an_error(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await image.push(_scan(1, 1, _f("1-a")))

    async def build(client: Any, cluster_id: str, digest: str, *, prefix: str) -> Any:  # noqa: F811
        series = ("javv-scan-events", "javv-finding-occurrences", PERIODS_SERIES)
        for name in series:
            await client.indices.delete(index=f"{prefix}{name}-{cluster_id}-000001")
        return await build_image(client, cluster_id, digest, prefix=prefix)

    monkeypatch.setattr(periods_sync, "build_image", build)
    counts = await sync()
    assert (counts["built"], counts["failed"]) == (0, 0)
    assert not await image.client.indices.exists(index=image.index)


async def test_a_cluster_delete_before_the_check_makes_no_index(image: Image, sync: Sync) -> None:  # noqa: F811
    await image.push(_scan(1, 1, _f("1-a")))
    done = False

    async def delete(method: str, url: str, body: Any) -> None:
        nonlocal done
        # the first request finds the clusters. The delete comes right after it
        if not done and not (method == "GET" and "_alias" in url):
            done = True
            for name in ("javv-scan-events", "javv-finding-occurrences", PERIODS_SERIES):
                index = f"{image.prefix}{name}-{image.cluster}-000001"
                await image.client.indices.delete(index=index)

    undo = _on_request(image.client, delete)
    counts = await sync()
    undo()
    assert done and _nonzero(counts) == {}
    assert not await image.client.indices.exists(index=f"{image.index}-000001")


async def test_a_write_after_a_cluster_delete_makes_no_index(image: Image) -> None:  # noqa: F811
    await image.push(_scan(1, 1, _f("1-a")))
    (row,) = await image.rows()
    del row["_id"]
    await image.client.indices.delete(index=f"{image.index}-000001")
    for old, new in (([], [row]), ([row], [])):  # a write, and a delete
        with pytest.raises(BulkError):
            await period_build._replace(image.client, image.index, old, new)
        assert not await image.client.indices.exists(index=image.index)


async def test_a_state_row_with_no_list_of_scans_gets_a_build(image: Image, sync: Sync) -> None:  # noqa: F811
    await image.push(_scan(1, 1, _f("1-a")))
    await sync()
    state = await image.state()
    del state["_id"], state["applied_orders"]["trivy"]["scans"]
    await image.client.index(index=image.index, id=state_id(image.digest), body=state)
    counts = await sync()
    assert (counts["built"], counts["failed"]) == (1, 0)
    assert await image.check() == "equal"


async def test_a_stop_at_each_request_of_a_run(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    results = Counter[str]()
    for n in count(1):
        for env in _FIVE[:3]:
            await _push_with_no_sign(image, env, monkeypatch)
        with _stop(image.client, n, after=True) as sent:
            (stopped,) = await asyncio.gather(sync(), return_exceptions=True)
        if len(sent) < n:
            break
        # a request that gets a 404 gives that answer, and the run goes on
        assert isinstance(stopped, Killed | dict)
        # with no state row, the image has no rows either: as before the run
        results[await image.check() if await image.state() else "no rows"] += 1
        assert (await sync())["failed"] == 0
        assert await image.check() == "equal"
        await image.client.indices.delete(index=f"{image.index}-000001")  # an upgrade again
    assert results["build"] > 5 and set(results) == {"no rows", "build", "equal"}


# --- the run itself -------------------------------------------------------------------------


async def test_a_run_writes_one_line_and_the_check_row(
    image: Image,  # noqa: F811
    sync: Sync,
    logs: list[Any],
) -> None:
    await image.push(_scan(1, 1, _f("1-a")))
    began = datetime.now(UTC)
    looked: list[datetime] = []

    async def look(method: str, url: str, body: Any) -> None:
        if "javv-scan-events" in url and "_refresh" in url:
            looked.append(datetime.now(UTC))

    undo = _on_request(image.client, look)
    counts = await sync()
    undo()
    (line,) = [e for e in logs if e["log_level"] == "info"]
    assert line["event"] == "period rows: run ended"
    assert counts.items() <= line.items()
    steps = [line[k] for k in ("check_ms", "wait_ms", "build_ms")]
    assert all(ms >= 0 for ms in steps) and abs(sum(steps) - line["total_ms"]) <= 2
    # a search, not a `get`: the next read at a past time must see the row
    found = await image.client.search(
        index=image.index, body={"query": {"term": {"kind": "check"}}}
    )
    (check,) = [h["_source"] for h in found["hits"]["hits"]]
    assert (check["kind"], check["cluster_id"]) == ("check", image.cluster)
    # a scan that arrives while the job reads the records is in the next check
    assert began <= datetime.fromisoformat(check["checked_to"]) <= looked[0]
    assert check["oldest_scan"] == (START + timedelta(hours=1)).isoformat()


# --- from which time on the rows and the history give one answer -------------------------------


async def _history_from(image: Image) -> str | None:  # noqa: F811
    return (await image.client.get(index=image.index, id=CHECK_ID))["_source"]["history_from"]


async def _found_at(image: Image, t: datetime) -> tuple[set[str], set[str]]:  # noqa: F811
    """The findings of the cluster at T: from the period rows, and from the reader of today."""
    iso = t.isoformat()
    at = [{"range": {"valid_from": {"lte": iso}}}, {"range": {"valid_to": {"gt": iso}}}]
    resp = await image.client.search(
        index=image.index,
        body={
            "size": 100,
            "query": {"bool": {"filter": [{"term": {"present": True}}, *at]}},
        },
    )
    rows = {h["_source"]["finding_key"] for h in resp["hits"]["hits"]}
    runs = await latest_committed_runs(image.client, image.cluster, t, prefix=image.prefix)
    raws = await present_raws(image.client, image.cluster, runs, prefix=image.prefix)
    return rows, {r["occurrence"]["finding_key"] for r in raws}


def _hour(h: float) -> datetime:
    return START + timedelta(hours=h)


_SERIES = ("javv-finding-occurrences", "javv-scan-events")


async def _new_indices(image: Image) -> None:  # noqa: F811
    for series in _SERIES:
        await image.client.indices.rollover(alias=f"{image.prefix}{series}-{image.cluster}")


async def _drop_indices(image: Image, *, records: bool) -> None:  # noqa: F811
    """The retention, as the lifecycle job does it: the oldest index of a series goes."""
    for series in _SERIES if records else _SERIES[:1]:
        name = f"{image.prefix}{series}-{image.cluster}-000001"
        await image.client.indices.delete(index=name)


@pytest.mark.parametrize(
    ("dropped", "records", "want"),
    [
        (None, True, None),  # the retention dropped nothing
        (2, True, 19),  # the scan 3 of the second image is its first one that is left
        (2, False, 19),
        (5, False, None),  # each scan lost its rows, so the images lose their rows here too
    ],
)
async def test_the_time_from_which_the_history_is_complete(
    image: Image,  # noqa: F811
    sync: Sync,
    dropped: int | None,
    records: bool,
    want: Any,
) -> None:
    second, young = image.new(), image.new()
    for n, env in enumerate(_FIVE, 1):
        await image.push(env)
        later = env.last_seen_at + timedelta(hours=1)
        await second.push(env.model_copy(update={"last_seen_at": later}))
        if n == dropped:
            await _new_indices(image)
    # an image that lost nothing, so its first scan does not count. Its scan is the oldest one:
    # a time cannot tell the job that the retention dropped scans
    await young.push(_scan(7, 0.5, _f("1-a")))
    await sync()
    assert await _history_from(image) is None
    if dropped:
        await _drop_indices(image, records=records)
    await sync()

    got = await _history_from(image)
    if not isinstance(want, int):
        assert got is None
        assert bool(await image.rows()) == bool(await second.rows()) == (dropped is None)
        want = 0
        got = _hour(0).isoformat()
    assert got is not None and datetime.fromisoformat(got) == _hour(want)
    for hour in range(want, 45):
        rows, today = await _found_at(image, _hour(hour))
        assert rows == today, hour
    if not want:
        return
    # one millisecond before it, the rows know more. So the time is not too late
    rows, today = await _found_at(image, _hour(want) - timedelta(milliseconds=1))
    assert rows > today


async def test_an_image_with_no_scan_left_goes_although_the_oldest_time_stays(
    image: Image,  # noqa: F811
    sync: Sync,
) -> None:
    kept = image.new()
    await image.push(_scan(1, 6, _f("1-a")))
    await _new_indices(image)
    await kept.push(_scan(1, 1, _f("2-a")))  # it arrives later, with an older time
    await sync()
    await _drop_indices(image, records=True)
    await sync()
    assert (await image.rows(), await image.state()) == ([], {})
    rows, today = await _found_at(image, _hour(12))
    assert rows == today and len(rows) == 1


async def test_a_lost_scan_between_two_scans_that_are_left(image: Image, sync: Sync) -> None:  # noqa: F811
    await image.push(_scan(1, 4, _f("1-a")))
    await image.push(_scan(3, 10, _f("2-a")))
    await _new_indices(image)
    await image.push(_scan(2, 9, _f("3-a")))  # a late one: it goes into the new index
    await image.push(_scan(4, 16, _f("4-a")))
    await sync()
    await _drop_indices(image, records=True)
    await sync()
    # the scan 2 is there at 9:00. But at 12:00 the rows show the scan 3, which the history lost
    got = await _history_from(image)
    assert got is not None and datetime.fromisoformat(got) == _hour(16)
    for hour in (16, 20):
        rows, today = await _found_at(image, _hour(hour))
        assert rows == today, hour
    rows, today = await _found_at(image, _hour(12))
    assert rows != today


async def test_an_image_that_comes_back_after_its_history_went(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # the job looks again at the scans of the last hour. Scans that the retention drops are older
    monkeypatch.setattr(periods_sync, "OVERLAP", timedelta(0))
    for env in _FIVE:
        await image.push(env)
    await image.push(_scan(1, 6, _f("1-a"), scanner="grype"))
    await _new_indices(image)
    await image.push(_scan(2, 31, _f("1-a"), scanner="grype"))
    await sync()
    await _drop_indices(image, records=False)
    assert (await sync())["built"] == 1
    # only the scanner that lost each of its scans, and the job does not build it again
    assert {r["scanner"] for r in await image.rows()} == {"grype"}
    assert set((await image.state())["applied_orders"]) == {"grype"}
    await _new_indices(image)  # the job looks at the history again
    assert (await sync())["images"] == 0
    await image.push(_scan(6, 36, _f("1-a")))
    assert (await sync())["built"] == 1
    for hour in (20, 31, 35, 36, 40):
        rows, today = await _found_at(image, _hour(hour))
        if _hour(hour) >= datetime.fromisoformat(await _history_from(image) or ""):
            assert rows == today, hour
    assert {r["scanner"] for r in await image.rows()} == {"grype", "trivy"}


async def test_a_clean_scan_after_the_lost_ones_keeps_the_rows(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(periods_sync, "OVERLAP", timedelta(0))
    for env in _FIVE:
        await image.push(env)
    await _new_indices(image)
    await image.push(_scan(6, 36))
    await sync()
    await _drop_indices(image, records=False)
    assert (await sync())["images"] == 0
    assert await _history_from(image) == _hour(36).isoformat()
    # the next scan follows the clean one, so the image does not wait for a build
    await image.push(_scan(7, 42, _f("1-a")))
    assert (await image.state())["in_work_from"] is None
    for hour in (36, 41, 42, 45):
        rows, today = await _found_at(image, _hour(hour))
        assert rows == today, hour


async def test_a_scanner_with_clean_scans_only_stays_in_the_state_row(
    image: Image,  # noqa: F811
    sync: Sync,
) -> None:
    await image.push(_scan(1, 6))
    await image.push(_scan(1, 6, _f("1-a"), scanner="grype"))
    await _new_indices(image)
    await image.push(_scan(2, 31, _f("1-a"), scanner="grype"))
    await sync()
    await _drop_indices(image, records=False)
    await _ask(image)
    assert (await sync())["built"] == 1
    # so the next scan of this scanner follows, and does not wait for a build
    assert set((await image.state())["applied_orders"]) == {"grype", "trivy"}


async def test_a_history_index_that_is_closed_deletes_no_row(image: Image, sync: Sync) -> None:  # noqa: F811
    for env in _FIVE:
        await image.push(env)
    await _new_indices(image)
    await image.new().push(_scan(6, 36, _f("9-a")))
    await sync()
    before = await image.rows()
    old = f"{image.prefix}{_SERIES[0]}-{image.cluster}-000001"
    await image.client.indices.close(index=old)
    await _new_indices(image)  # so the names of the indices change, and the job looks again
    await _ask(image)
    await sync()
    assert await image.rows() == before
    await image.client.indices.open(index=old, params={"wait_for_active_shards": "1"})


async def test_a_new_scan_makes_the_history_complete_again(image: Image, sync: Sync) -> None:  # noqa: F811
    for env in _FIVE:
        await image.push(env)
    await sync()
    # the rows are gone, and their index is there: the job cannot tell why, so it deletes nothing
    await _drop_history(image, 6, records=False)
    await _new_indices(image)
    await sync()
    assert await _history_from(image) == OPEN_END
    assert await image.rows()
    await image.push(_scan(6, 36, _f("1-a")))
    await sync()
    got = await _history_from(image)
    assert got is not None and datetime.fromisoformat(got) == _hour(36)


@pytest.mark.parametrize("seed", range(6))
async def test_from_the_edge_on_the_rows_and_the_history_are_equal(
    image: Image,  # noqa: F811
    sync: Sync,
    seed: int,
) -> None:
    """Late scans, clocks that are ahead, clean scans and images that stop, over a retention."""
    rng = random.Random(seed)
    images, orders = [image, image.new(), image.new()], Counter[str]()
    ends = [rng.randrange(6, 30) for _ in images]
    hours: list[float] = []
    for n in range(30):
        if n in (10, 20):
            await _new_indices(image)
        which = rng.choice([i for i, end in enumerate(ends) if n < end] or [0])
        scanner = rng.choice(["trivy", "grype"])
        orders[scanner] += 1
        hours.append(max(0.5, n + rng.choice([0, 0, 0, 0.4, -3.3, 4.7])))
        found = [_f(f"{k}-a") for k in range(4) if rng.random() < 0.6]
        await images[which].push(_scan(orders[scanner], hours[-1], *found, scanner=scanner))
    await sync()
    await _drop_indices(image, records=seed % 2 == 0)
    await sync()
    edge = datetime.fromisoformat(await _history_from(image) or _hour(0).isoformat())
    compared = 0
    for hour in sorted({*hours, *(h + 0.01 for h in hours)}):
        if _hour(hour) >= edge:
            rows, today = await _found_at(image, _hour(hour))
            assert rows == today, hour
            compared += 1
    assert compared or edge == datetime.fromisoformat(OPEN_END)


async def test_the_edge_stays_while_the_history_does_not_change(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for n, env in enumerate(_FIVE):
        if n == 2:
            await _new_indices(image)
        await image.push(env)
    await sync()
    await _drop_indices(image, records=True)
    await sync()
    edge = await _history_from(image)

    async def refuse(*_: Any) -> None:
        raise AssertionError("the history did not change, so the job must not read all of it")

    monkeypatch.setattr(periods_sync, "_history_from", refuse)
    assert (await sync())["failed"] == 0
    assert edge is not None and await _history_from(image) == edge


async def test_the_clusters_of_a_run_are_the_ones_with_scans(image: Image) -> None:  # noqa: F811
    await image.push(_scan(1, 1, _f("1-a")))
    found = await periods_sync._clusters(image.client, image.prefix)
    assert image.cluster in found and all(c.startswith("c-sync-") for c in found)
    assert await periods_sync._clusters(image.client, "t-no-such-prefix-") == []
    # an alias that somebody added to an index is not a cluster
    alias = f"{image.prefix}javv-scan-events-mine"
    index = f"{image.prefix}javv-scan-events-{image.cluster}-000001"
    await image.client.indices.put_alias(index=index, name=alias)
    assert await periods_sync._clusters(image.client, image.prefix) == found
    await image.client.indices.delete_alias(index=index, name=alias)


async def test_a_rebuild_builds_each_image_of_one_cluster(image: Image, sync: Sync) -> None:  # noqa: F811
    for one in (image, image.new()):
        await one.push(_scan(1, 1, _f("1-a")))
    await sync()
    wrong = (await image.rows())[0]
    await image.client.update(index=image.index, id=wrong["_id"], body={"doc": {"cvss": 0.1}})
    counts = await sync(rebuild=image.cluster)
    assert (counts["built"], counts["written"]) == (2, 1)
    assert await image.check() == "equal"
    assert _nonzero(await sync(rebuild="c-nobody")) == {}


_DONE = {"images": 2, "built": 2, "left": 0, "deleted": 0, "failed": 0}


async def test_a_rebuild_with_a_failure_is_recorded_as_failed(
    image: Image,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run(*_: Any, **__: Any) -> dict[str, int]:
        return _DONE | {"failed": 1}

    async def clusters(*_: Any) -> list[str]:
        return ["c-1"]

    async def under_lease(client: AsyncOpenSearch, kind: str, runner: Any, *, journal: bool) -> Any:
        return await run_under_lease(
            image.client, kind, runner, journal=journal, prefix=image.prefix
        )

    monkeypatch.setattr("backend.jobs.lease.run_under_lease", under_lease)
    monkeypatch.setattr(periods_sync, "run_periods_sync", run)
    monkeypatch.setattr(periods_sync, "_clusters", clusters)
    with pytest.raises(RuntimeError, match="1 images or clusters failed"):
        await periods_sync._main(["--rebuild", "c-1"])
    record = await image.client.get(index=f"{image.prefix}system-jobs", id="periods_sync")
    assert record["_source"]["status"] == "failed"


@pytest.mark.parametrize(
    ("argv", "result", "code"),
    [
        ([], _DONE, 0),
        (["--rebuild", "c-1"], _DONE, 0),
        (["--rebuild", "c-1"], None, 1),  # another run holds the lease
        (["--rebuild", "c-nobody"], _DONE, 1),
    ],
)
async def test_the_command(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], result: Any, code: int
) -> None:
    ran: list[Any] = []

    async def scheduled(_: AsyncOpenSearch, kind: str) -> Any:
        ran.append(kind)
        return result

    async def under_lease(client: AsyncOpenSearch, kind: str, runner: Any, *, journal: bool) -> Any:
        ran.append((kind, journal))
        return result and await runner(client)

    async def run(_: AsyncOpenSearch, *, rebuild: str, limit_s: float) -> Any:
        ran.append((rebuild, limit_s))
        return result

    async def clusters(*_: Any) -> list[str]:
        return ["c-1"]

    monkeypatch.setattr(periods_sync, "_clusters", clusters)
    monkeypatch.setattr("backend.jobs.registry.run_job", scheduled)
    monkeypatch.setattr("backend.jobs.lease.run_under_lease", under_lease)
    monkeypatch.setattr(periods_sync, "run_periods_sync", run)
    assert await periods_sync._main(argv) == code
    if not argv:
        assert ran == ["periods_sync"]
    elif argv[1] == "c-nobody":
        assert ran == []  # no lease, so the record of the last run stays
    else:
        assert ran[0] == ("periods_sync", False)
        assert ran[1:] == ([("c-1", float("inf"))] if result else [])


# --- all of it, mixed -----------------------------------------------------------------------


async def random_mix_with_job(image: Image, sync: Sync, seed: int) -> Counter[str]:  # noqa: F811
    """Pushes with stops, errors, repeats and late arrivals, and runs of the job at the same time.
    Returns the number of each result of the check."""
    rng, results = random.Random(seed), Counter[str]()
    todo = [
        _scan(
            n,
            hour,
            *(
                _f(f"{i % 3}-{i}", cvss=float(rng.randrange(1, 4)))
                for i in range(5)
                if rng.random() < 0.7
            ),
            scanner=scanner,
        )
        for n in range(1, 7)
        for scanner, hour in rng.sample([("trivy", 6.0 * n), ("grype", 6 * n + 0.5)], 2)
    ]
    while todo:
        batch = [todo.pop(0) for _ in range(min(len(todo), rng.choice((1, 1, 2, 3))))]
        batch += [env for env in batch if rng.random() < 0.15]
        error = rng.choice((None, None, Killed, _AWAY))
        at = rng.randrange(1, 14 * len(batch)) if error else 0
        works: list[Awaitable[Any]] = [image.push(env) for env in batch]
        if rng.random() < 0.6:
            works.insert(rng.randrange(len(works) + 1), sync())
        with _stop(image.client, at, after=rng.random() < 0.5, error=error):
            done = await asyncio.gather(*works, return_exceptions=True)
        assert all(isinstance(r, int | dict | Killed) for r in done), done
        results[await image.check() if await image.state() else "no rows"] += 1
        todo[:0] = [env for env in batch if rng.random() < 0.1]
    return results


async def test_a_random_mix_with_the_job_never_hides_wrong_rows(
    image: Image,  # noqa: F811
    sync: Sync,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    total = Counter[str]()
    for seed in range(3):
        one = image.new()
        total += await random_mix_with_job(one, sync, seed)
        with monkeypatch.context() as patch:
            patch.setattr(periods_sync, "MARK_OLD", timedelta(0))
            assert (await sync())["busy"] == 0
        assert await one.check() == "equal", seed
    assert total["equal"] and total["build"], total


async def test_no_row_of_a_build_has_another_id(image: Image, sync: Sync) -> None:  # noqa: F811
    for env in _FIVE:
        await image.push(env)
    await sync()
    with pytest.raises(NotFoundError):
        await image.client.get(index=image.index, id="state:other")
    assert all(r["_id"] == period_id(r) for r in await image.rows())
