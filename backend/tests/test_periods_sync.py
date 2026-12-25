"""The ingest writes the period rows of a scan (issue 1429, `snapshots/period_sync.py`).

One rule holds after each case. The rows of the image are equal to a full build from its history,
or the state row says that they are not (a scan in work, or a build that a job must do). Rows that
differ with no such sign are the error that these tests look for (`Image.check`).

The cases share one bootstrap. Each case has a cluster of its own, and a case with many steps takes
a new image for each step.
"""

import asyncio
import random
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any
from uuid import uuid4

import pytest
import structlog
from opensearchpy import AsyncOpenSearch, NotFoundError, TransportError

from backend.core.bootstrap import bootstrap
from backend.core.metrics import PERIOD_WRITE_FAILURES
from backend.core.settings import get_settings
from backend.jobs import periods_sync
from backend.models.envelope import IngestEnvelope
from backend.services.ingest import build_docs, ingest_envelope
from backend.snapshots import period_sync
from backend.snapshots.period_build import build_image
from backend.snapshots.period_sync import (
    build_reason,
    mark_scan,
    state_id,
    write_scan,
)
from backend.snapshots.periods import ALL_TIMES, OPEN_END, PERIODS_SERIES, build_periods, period_id
from os_env import OS_URL, drop_prefix, requires_opensearch
from test_as_of_t_parity import GOLDEN, _counts, _grype

pytestmark = requires_opensearch

START = datetime.fromisoformat("2026-11-01T00:00:00+00:00")
_TIMES = ("valid_from", "valid_to", "first_seen_at", "sla_clock_at")


_names = count(1)


def _until(rows: list[dict[str, Any]], end: str) -> list[dict[str, Any]]:
    """What a reader sees at the times before `end`. These are the rows that start before it. A
    row shows its end time only when that is before `end` too."""
    at = datetime.fromisoformat(end)
    seen = [r for r in _plain(rows).values() if r["valid_from"] < at]
    return sorted(
        (r | {"valid_to": min(r["valid_to"], at)} for r in seen),
        key=lambda r: (r["finding_key"], r["valid_from"]),
    )


def _f(name: str, **over: Any) -> dict[str, Any]:
    """An entry of a scanner report. The part before the dash is the CVE: `1-a` and `1-b` are two
    packages with one CVE."""
    entry = GOLDEN["findings"][0] | {
        "vuln_id": f"CVE-2026-{name.split('-')[0]:0>4}",
        "package_name": f"pkg-{name}",
    }
    return entry | over


def _scan(order: int, hour: float, *findings: dict[str, Any], **over: Any) -> IngestEnvelope:
    grype = over.pop("scanner", "trivy") == "grype"
    env = IngestEnvelope.model_validate(
        dict(GOLDEN)
        | {
            "findings": list(findings),
            "counts": _counts(list(findings)),
            "scan_order": order,
            "scan_run_id": f"{'grype' if grype else 'trivy'}run{order:05d}",
            "last_seen_at": (START + timedelta(hours=hour)).isoformat(),
        }
        | over
    )
    return _grype(env) if grype else env


async def _docs(client: AsyncOpenSearch, index: str, digest: str) -> list[dict[str, Any]]:
    try:
        await client.indices.refresh(index=index)
        resp = await client.search(
            index=index, body={"size": 10_000, "query": {"term": {"image_digest": digest}}}
        )
    except NotFoundError:
        return []
    return [h["_source"] | {"_id": h["_id"]} for h in resp["hits"]["hits"]]


def _plain(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The rows by id, with their times as times: two texts can name one time."""
    return {
        period_id(r): {
            k: datetime.fromisoformat(v) if k in _TIMES else v for k, v in r.items() if k != "_id"
        }
        for r in rows
    }


class Image:
    """The period rows of one image in the store, and what a full build of its history gives."""

    def __init__(self, client: AsyncOpenSearch, prefix: str) -> None:
        self.client, self.prefix = client, prefix
        self.cluster, self.digest = f"c-sync-{next(_names):04d}", f"sha256:{next(_names):064x}"
        self.index = f"{prefix}{PERIODS_SERIES}-{self.cluster}"

    def new(self) -> "Image":
        """An image with no scan in the same cluster."""
        image = Image(self.client, self.prefix)
        image.cluster, image.index = self.cluster, self.index
        return image

    def env(self, env: IngestEnvelope) -> IngestEnvelope:
        return env.model_copy(update={"cluster_id": self.cluster, "image_digest": self.digest})

    async def push(self, env: IngestEnvelope) -> int:
        return await ingest_envelope(self.client, self.env(env), prefix=self.prefix)

    async def rows(self) -> list[dict[str, Any]]:
        docs = await _docs(self.client, self.index, self.digest)
        rows = [d for d in docs if d["kind"] == "period"]
        assert all(r["_id"] == period_id(r) for r in rows)
        return rows

    async def state(self) -> dict[str, Any]:
        docs = await _docs(self.client, self.index, self.digest)
        return next((d for d in docs if d["kind"] == "state"), {})

    async def built(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        series = f"{self.prefix}javv-scan-events-{self.cluster}"
        runs = await _docs(self.client, series, self.digest)
        series = f"{self.prefix}javv-finding-occurrences-{self.cluster}"
        found = await _docs(self.client, series, self.digest)
        newest = {
            r["scanner"]: {
                "scan_order": r["scan_order"],
                "commit_key": r["commit_key"],
                "at": r["@timestamp"],
                "scans": {o["commit_key"] for o in runs if o["scanner"] == r["scanner"]},
            }
            for r in sorted(runs, key=lambda r: r["scan_order"])
        }
        history = {
            r["commit_key"]: [f for f in found if f["commit_key"] == r["commit_key"]] for r in runs
        }
        return build_periods(runs, history), newest

    async def check(self) -> str:
        """`equal`, or the sign in the state row that the rows are not complete."""
        state = await self.state()
        if state.get("in_work_from") == ALL_TIMES:
            return "build"
        built, newest = await self.built()
        if state.get("scans_in_work"):
            start = min(m["at"] for m in state["scans_in_work"].values())
            assert state["in_work_from"] == start
            assert _until(await self.rows(), start) == _until(built, start)
            return "in work"
        applied = state.get("applied_orders", {})
        assert {k: a | {"scans": set(a["scans"])} for k, a in applied.items()} == newest
        assert _plain(await self.rows()) == _plain(built)
        assert state.get("in_work_from") is None
        return "equal"

    async def build(self) -> None:
        """What the job does for one image, with nobody else at work on it."""
        later = datetime.now(UTC) + 2 * periods_sync.MARK_OLD  # no push runs any more
        await periods_sync._ask_for_build(
            self.client, self.cluster, self.digest, later, self.prefix
        )
        assert await build_image(self.client, self.cluster, self.digest, prefix=self.prefix)
        assert await self.check() == "equal"


@pytest.fixture(scope="module")
def prefix() -> Iterator[str]:
    """One bootstrap for the file: a bootstrap for each case took longer than the cases."""
    name = f"t-{uuid4().hex[:8]}-"

    async def run(step: Any) -> None:
        client = AsyncOpenSearch(hosts=[OS_URL])
        await step(client, prefix=name)
        await client.close()

    asyncio.run(run(bootstrap))
    yield name
    asyncio.run(run(lambda client, prefix: drop_prefix(client, prefix)))


@pytest.fixture
async def image(prefix: str) -> AsyncIterator[Image]:
    client = AsyncOpenSearch(hosts=[OS_URL])
    yield Image(client, prefix)
    await client.close()


@pytest.fixture
def logs(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The log lines of `period_sync`. After a test made the app, `capture_logs` sees none."""
    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(period_sync, "log", structlog.wrap_logger(None, processors=[capture]))
    return capture.entries


class Killed(BaseException):
    """The process ends here. No handler for errors takes it."""


@contextmanager
def _stop(
    client: AsyncOpenSearch, at: int, *, after: bool = False, error: Any = Killed
) -> Iterator[list[str]]:
    """The request number `at` to the period index raises `error`, before or after the store did
    it. Yields the list of the requests."""
    real = client.transport.perform_request
    sent: list[str] = []

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        if PERIODS_SERIES not in url and PERIODS_SERIES not in str(kwargs.get("body"))[:300]:
            return await real(method, url, *args, **kwargs)
        sent.append(f"{method} {url}")
        if len(sent) != at:
            return await real(method, url, *args, **kwargs)
        if after:
            await real(method, url, *args, **kwargs)
        raise error

    client.transport.perform_request = request
    try:
        yield sent
    finally:
        client.transport.perform_request = real


def _failures() -> float:
    return PERIOD_WRITE_FAILURES._value.get()


# --- the scans that the ingest compares -----------------------------------------------------


async def test_each_plain_scan_leaves_the_rows_of_a_full_build(image: Image) -> None:
    scans = [
        _scan(1, 1, _f("1-a"), _f("2-a"), _f("3-a")),  # new findings
        _scan(1, 1.5, _f("1-a"), _f("4-a"), scanner="grype"),
        _scan(2, 7, _f("1-a"), _f("2-a", severity="CRITICAL"), _f("3-a")),  # a changed one
        _scan(2, 7.5, _f("1-a"), _f("4-a"), scanner="grype"),  # no change
        _scan(3, 13, _f("2-a", severity="CRITICAL"), _f("1-b")),  # two gone, and one CVE again
        _scan(3, 13.5, scanner="grype"),  # a clean scan
        _scan(4, 19, _f("1-a"), _f("2-a"), _f("3-a")),  # two came back
    ]
    for env in scans:
        await image.push(env)
        assert await image.check() == "equal", env.scan_run_id
    applied = (await image.state())["applied_orders"]
    assert {k: v["scan_order"] for k, v in applied.items()} == {"trivy": 4, "grype": 3}
    assert sum(r["valid_to"] == OPEN_END for r in await image.rows()) == 6


async def test_each_image_has_its_own_rows_and_state(image: Image) -> None:
    other = image.new()
    await image.push(_scan(1, 1, _f("1-a")))
    await other.push(_scan(1, 1, _f("1-a"), _f("2-a")))
    await image.push(_scan(2, 7))  # clean: the finding of the other image stays
    assert (await image.check(), await other.check()) == ("equal", "equal")
    assert [r["present"] for r in await other.rows()] == [True, True]


async def test_the_same_scan_again_changes_nothing(image: Image) -> None:
    await image.push(_scan(1, 1, _f("1-a"), _f("2-a")))
    again = _scan(2, 7, _f("1-a", cvss=9.9))
    await image.push(again)
    before = await image.rows(), await image.state()
    with _stop(image.client, 0) as sent:
        await image.push(again)
    assert (await image.rows(), await image.state()) == before
    assert {s.split()[0] for s in sent} == {"HEAD", "GET"}  # it only reads


async def test_a_scan_across_a_rollover_of_the_history(image: Image) -> None:
    await image.push(_scan(1, 1, _f("1-a")))
    series = f"{image.prefix}javv-scan-events-{image.cluster}"
    await image.client.indices.rollover(alias=series)
    await image.push(_scan(1, 1, _f("1-a")))  # a retry: two records of one scan
    await image.push(_scan(2, 7, _f("2-a")))
    await image.client.indices.rollover(alias=series)
    await image.push(_scan(3, 13, _f("2-a"), _f("3-a")))  # the scan before it is in the older index
    assert await image.check() == "equal"


async def test_an_earlier_scan_of_the_other_scanner_moves_the_clocks(image: Image) -> None:
    await image.push(_scan(1, 5, _f("1-a"), scanner="grype"))
    await image.push(_scan(2, 6, _f("1-a", cvss=9.9), scanner="grype"))
    await image.push(_scan(1, 3, _f("1-a"), _f("2-a")))
    assert await image.check() == "equal"
    # the row that ended too
    assert [r["sla_clock_at"][11:13] for r in await image.rows()] == ["03"] * 4


# --- the scans that wait for a build --------------------------------------------------------


def _state(**over: Any) -> dict[str, Any]:
    mark = {"scanner": "trivy", "scan_order": 5, "at": "2026-11-01T05:00:00+00:00"}
    return {
        "applied_orders": {"trivy": {"scan_order": 4, "commit_key": "run-4"}},
        "scans_in_work": {"mine": mark},
        "in_work_from": mark["at"],
    } | over


def _before(order: int, hour: int) -> dict[str, Any]:
    at = f"2026-11-01T{hour:02d}:00:00+00:00"
    return {"scan_order": order, "commit_key": f"run-{order}", "@timestamp": at}


def _applied(**orders: int) -> dict[str, Any]:
    of = {k: {"scan_order": n, "commit_key": f"run-{n}"} for k, n in orders.items()}
    return _state(applied_orders=of)


@pytest.mark.parametrize(
    ("state", "other", "want"),
    [
        (_state(), _before(4, 4), None),
        (_state(applied_orders={}), None, None),  # the first scan of an image
        (_applied(grype=9), None, None),  # the other scanner has its own order
        (_state(in_work_from=ALL_TIMES), _before(4, 4), "build_wanted"),
        (_state(scans_in_work={}), _before(4, 4), "no_mark"),
        (_state(applied_orders={}), _before(4, 4), "scan_missing"),  # a history and no rows
        (_applied(trivy=3), _before(4, 4), "scan_missing"),
        (_state(), None, "scan_missing"),  # the retention dropped the scan of the rows
        (_state(), _before(6, 6), "late_scan"),
        (_state(), _before(5, 4), "late_scan"),  # two runs with one order: none is the newer one
        (_applied(trivy=5), _before(4, 4), "scan_missing"),
        (_state(), _before(4, 5), "clock"),  # the same time as the scan before it
        (_state(), _before(4, 6), "clock"),
    ],
)
def test_the_reason_for_a_build(state: Any, other: Any, want: str | None) -> None:
    run = {
        "commit_key": "mine",
        "scanner": "trivy",
        "scan_order": 5,
        "@timestamp": "2026-11-01T05:00:00+00:00",
    }
    assert build_reason(state, run, other) == want


@pytest.mark.parametrize(("scanner", "want"), [("trivy", "scan_in_work"), ("grype", None)])
def test_only_a_scan_of_the_same_scanner_is_in_the_way(scanner: str, want: str | None) -> None:
    state = _state()
    state["scans_in_work"]["other"] = {"scanner": scanner, "scan_order": 4, "at": START.isoformat()}
    run = {"commit_key": "mine", "scanner": "trivy", "scan_order": 5}
    run |= {"@timestamp": "2026-11-01T05:00:00+00:00"}
    assert build_reason(state, run, _before(4, 4)) == want


async def test_a_late_scan_asks_for_a_build(image: Image, logs: list[Any]) -> None:
    for env in (_scan(1, 1, _f("1-a")), _scan(3, 13, _f("1-a"), _f("2-a"))):
        await image.push(env)
    rows = await image.rows()
    await image.push(_scan(2, 7, _f("2-a")))
    await image.push(_scan(4, 19, _f("1-a")))
    assert await image.rows() == rows  # no row changes until the build
    state = await image.state()
    assert (state["in_work_from"], state["scans_in_work"]) == (ALL_TIMES, {})
    asked = [e for e in logs if e["event"] == "image waits for a build of its period rows"]
    assert [(e["reason"], e["scan_order"]) for e in asked] == [("late_scan", 2)]  # one time only
    await image.build()
    await image.push(_scan(5, 25, _f("2-a")))
    assert await image.check() == "equal"


async def test_a_scan_that_waits_changes_the_state_row(image: Image) -> None:
    # a job that builds the image at this moment writes the state row only when nobody changed it
    await image.push(_scan(1, 13, _f("1-a")))
    await image.push(_scan(2, 7, _f("1-a")))
    before = await image.client.get(index=image.index, id=state_id(image.digest))
    await image.push(_scan(3, 19, _f("1-a")))
    after = await image.client.get(index=image.index, id=state_id(image.digest))
    assert before["_source"] == after["_source"]
    assert before["_seq_no"] < after["_seq_no"]


async def test_an_image_with_a_history_and_no_rows_asks_for_a_build(image: Image) -> None:
    # each image of a cluster at its first scan after the upgrade
    await image.push(_scan(1, 1, _f("1-a")))
    await image.client.indices.delete(index=f"{image.index}-000001")
    await image.push(_scan(2, 7, _f("1-a")))
    assert await image.check() == "build"
    assert await image.rows() == []


# --- writers at one time --------------------------------------------------------------------


async def test_two_scanners_at_one_time_leave_the_rows_of_a_full_build(image: Image) -> None:
    for n in range(1, 6):
        trivy = _scan(n, 6 * n, _f("1-a", cvss=float(n)), _f(f"{n}-t"))
        grype = _scan(n, 6 * n + 0.5, _f("1-a"), _f(f"{n}-t", cvss=float(n)), scanner="grype")
        await asyncio.gather(image.push(trivy), image.push(grype))
        assert await image.check() == "equal", n


async def test_one_scan_two_times_at_one_time(image: Image) -> None:
    await image.push(_scan(1, 1, _f("1-a"), _f("2-a")))
    for n in range(2, 7):
        env = _scan(n, 6 * n, _f("1-a", cvss=float(n)))
        await asyncio.gather(image.push(env), image.push(env))
        assert await image.check() == "equal", n


async def test_a_slow_repeat_does_not_open_a_row_again(image: Image) -> None:
    await image.push(_scan(1, 1, _f("1-a")))
    slow, real = _scan(2, 7, _f("1-a", cvss=9.9)), image.client.transport.perform_request

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        if url == "/_bulk" and '"create"' in str(kwargs["body"]):
            # the same scan and a newer one end before this write goes out
            image.client.transport.perform_request = real
            await image.push(slow)
            await image.push(_scan(3, 13))
            rows.extend(await image.rows())
        return await real(method, url, *args, **kwargs)

    rows: list[dict[str, Any]] = []
    before = _failures()
    image.client.transport.perform_request = request
    await image.push(slow)
    assert len(rows) == 3
    assert await image.rows() == rows
    assert _failures() == before  # a row that is there already is not an error


async def test_a_slow_repeat_never_compares_with_the_rows_of_a_newer_scan(image: Image) -> None:
    # the repeat reads the state row, and waits. The same scan ends, and a newer one is in the
    # middle of its rows. Then the repeat goes on, before the newer scan ends
    first = [_f("1-a"), _f("2-a")]
    await image.push(_scan(1, 1, *first))
    who, real = ContextVar("who", default=""), image.client.transport.perform_request
    stalled, go_on, rows_written, end = (asyncio.Event() for _ in range(4))
    states = count(1)

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        if PERIODS_SERIES in url:
            if who.get() == "slow" and "_refresh" in url and not stalled.is_set():
                stalled.set()
                await go_on.wait()
            if who.get() == "newer" and method == "PUT" and next(states) == 2:
                rows_written.set()  # the first write was its mark, and this one ends it
                await end.wait()
        return await real(method, url, *args, **kwargs)

    async def push(name: str, env: IngestEnvelope) -> None:
        who.set(name)
        await image.push(env)

    image.client.transport.perform_request = request
    async with asyncio.timeout(30), asyncio.TaskGroup() as group:
        slow = group.create_task(push("slow", _scan(2, 7, *first)))
        await stalled.wait()
        await image.push(_scan(2, 7, *first))
        group.create_task(push("newer", _scan(3, 13, _f("1-a", cvss=9.9))))
        await rows_written.wait()
        go_on.set()
        await slow
        end.set()
    image.client.transport.perform_request = real
    assert await image.check() == "equal"


async def test_two_runs_with_one_scan_order_ask_for_a_build(image: Image) -> None:
    # the ingest contract forbids it, but a sender of its own can do it
    await image.push(_scan(1, 1, _f("1-a")))
    await image.push(_scan(1, 7, _f("2-a"), scan_run_id="another-run"))
    assert await image.check() == "build"


async def test_the_state_row_names_the_last_scans(
    image: Image, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(period_sync, "KEPT_SCANS", 3)
    await image.push(_scan(1, 1, _f("1-a"), scanner="grype"))
    for n in range(1, 6):
        await image.push(_scan(n, 6 * n, _f("1-a")))
    applied = (await image.state())["applied_orders"]
    runs = {n: build_docs(image.env(_scan(n, 6 * n)))["commit_key"] for n in range(1, 6)}
    assert applied["trivy"]["scans"] == [runs[3], runs[4], runs[5]]
    assert applied["trivy"]["commit_key"] == runs[5]
    assert len(applied["grype"]["scans"]) == 1


async def test_a_search_after_a_push_sees_its_rows(image: Image) -> None:
    await image.push(_scan(1, 1, _f("1-a")))
    resp = await image.client.search(  # `Image.rows` refreshes the index first
        index=image.index, body={"query": {"term": {"image_digest": image.digest}}}
    )
    docs = [h["_source"] for h in resp["hits"]["hits"]]
    assert sorted(d["kind"] for d in docs) == ["period", "state"]
    assert [d["in_work_from"] for d in docs if d["kind"] == "state"] == [None]


async def test_with_no_kept_copies_a_scan_finds_the_scan_before_it(
    image: Image, monkeypatch: pytest.MonkeyPatch
) -> None:
    # with the copies, the ingest refreshes the scan records after each commit
    monkeypatch.setattr(get_settings(), "past_time_keep_copies", 0)
    for n in range(1, 4):
        await image.push(_scan(n, 6 * n, _f("1-a", cvss=float(n))))
    assert await image.check() == "equal"


async def test_two_scans_of_one_scanner_at_one_time(image: Image) -> None:
    await image.push(_scan(1, 1, _f("1-a"), _f("2-a")))
    for n in range(2, 12, 2):
        await asyncio.gather(
            image.push(_scan(n, 6 * n, _f("1-a", cvss=float(n % 10)))),
            image.push(_scan(n + 1, 6 * n + 6, _f("2-a"), _f("3-a"))),
        )
        if await image.check() == "build":
            await image.build()


# --- a write that stops ---------------------------------------------------------------------

_FIRST = (
    _scan(1, 5, _f("1-a"), _f("2-a"), scanner="grype"),
    _scan(2, 6, _f("1-a", cvss=9.9), _f("2-a"), scanner="grype"),
)
# new rows, and a clock that moves in an ended and in an open row
_MOVES = _scan(1, 3, _f("1-a"), _f("3-a"))
# a new row, a changed one and a gone one
_PLAIN = _scan(3, 12, _f("1-a", cvss=1.0), _f("3-a"), scanner="grype")


@pytest.fixture
def no_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """The push ends after the period rows, as for a late scan. The steps after it write the
    `findings` cache, and they take most of the time of a push."""

    async def stale(*_: Any, **__: Any) -> bool:
        return False

    monkeypatch.setattr("backend.services.ingest.advance_watermark", stale)


@pytest.mark.usefixtures("no_cache")
@pytest.mark.parametrize(("env", "requests"), [(_MOVES, 17), (_PLAIN, 10)], ids=["clock", "plain"])
async def test_the_same_scan_completes_a_write_that_stopped(
    image: Image, env: IngestEnvelope, requests: int
) -> None:
    results = Counter[str]()
    for n in range(1, requests + 1):
        image = image.new()
        for push in _FIRST:
            await image.push(push)
        with _stop(image.client, n, after=True), pytest.raises(Killed):
            await image.push(env)
        results[await image.check()] += 1  # a sign, or the rows are right
        with _stop(image.client, 0) as sent:
            await image.push(env)
        assert await image.check() == "equal", f"stopped after request {n}"
        if n <= 2:
            assert len(sent) == requests, sent  # so each request has its case
    assert set(results) == {"in work", "equal"}


@pytest.mark.usefixtures("no_cache")
async def test_a_repeated_mark_still_tells_that_the_scan_moves_the_clocks(image: Image) -> None:
    # the first push changed some clocks and stopped. While the scan comes again, a reader must not
    # take it for a scan that it can leave out
    for push in _FIRST:
        await image.push(push)
    with _stop(image.client, 12, after=True), pytest.raises(Killed):
        await image.push(_MOVES)
    (mark,) = (await image.state())["scans_in_work"].values()
    assert mark["moves_clocks"] is True
    with _stop(image.client, 3, after=True) as sent, pytest.raises(Killed):
        await image.push(_MOVES)
    assert "_doc/state" in sent[-1]  # the mark is there again, and nothing after it
    (again,) = (await image.state())["scans_in_work"].values()
    assert again["moves_clocks"] is True and again["marked_at"] > mark["marked_at"]


@pytest.mark.parametrize("first", ["trivy", "grype"])
async def test_the_rows_can_be_wrong_from_the_earliest_scan_in_work(
    image: Image, first: str
) -> None:
    await image.new().push(_scan(1, 1))  # makes the index
    scans = [_scan(1, 1, _f("1-a")), _scan(1, 1.5, _f("1-a"), scanner="grype")]
    for env in scans if first == "trivy" else reversed(scans):
        with _stop(image.client, 3, after=True), pytest.raises(Killed):
            await image.push(env)
    state = await image.state()
    assert len(state["scans_in_work"]) == 2
    assert state["in_work_from"] == "2026-11-01T01:00:00+00:00"


@pytest.mark.usefixtures("no_cache")
async def test_a_newer_scan_after_a_write_that_stopped(image: Image) -> None:
    # the scan that stopped does not come again
    results: list[str] = []
    for n in range(1, 11):
        image = image.new()
        for push in _FIRST:
            await image.push(push)
        with _stop(image.client, n, after=True), pytest.raises(Killed):
            await image.push(_PLAIN)
        await image.push(_scan(4, 18, _f("2-a"), scanner="grype"))
        results.append(await image.check())
    # no mark after the first two requests, and nothing left to do after the last one
    assert results == ["equal"] * 2 + ["build"] * 7 + ["equal"]


# --- an error of the store ------------------------------------------------------------------


_AWAY = ConnectionError("store away")


async def test_an_error_never_stops_the_push(
    image: Image, logs: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(period_sync, "_distrusted", {})
    await image.push(_scan(1, 1, _f("1-a")))
    for n in range(1, 11):
        order, before, started = n + 1, _failures(), datetime.now(UTC)
        env = _scan(order, 6 * order, _f("1-a", cvss=float(n)))
        logs.clear()
        with _stop(image.client, n, error=_AWAY):
            assert await image.push(env) == 1
        (warned,) = [e for e in logs if e["event"] == "period rows not written"]
        assert _failures() - before == 1
        # no check of the job from before the failure counts any more. With no mark, the scan is
        # hidden from its commit record on, so a check must begin after the end of the push
        wait = period_sync.MARK_OLD if n <= 3 else timedelta(0)
        now = datetime.now(UTC)
        assert started + wait < period_sync.trusted_from(image.cluster) <= now + wait
        monkeypatch.setattr(period_sync, "_distrusted", {})
        want = {
            "log_level": "warning",
            "step": "mark" if n <= 3 else "rows",
            "error": "ConnectionError: store away",
            "cluster_id": image.cluster,
            "scanner": "trivy",
            "image_digest": image.digest,
            "scan_order": order,
        }
        assert want.items() <= warned.items()
        assert await image.check() == ("build" if n <= 3 else "in work")
        await image.build()


def test_a_later_reason_does_not_make_the_wait_shorter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(period_sync, "_distrusted", {})
    assert period_sync.trusted_from("c-1") == period_sync._started
    period_sync.distrust("c-1", timedelta(minutes=5))
    long = period_sync.trusted_from("c-1")
    period_sync.distrust("c-1")
    assert period_sync.trusted_from("c-1") == long > datetime.now(UTC)
    assert period_sync.trusted_from("c-2") == period_sync._started


@pytest.mark.parametrize("at", [2, 4, 7])
async def test_an_index_that_starts_does_not_stop_a_scan(image: Image, at: int) -> None:
    # the other scanner made the index of a new cluster some milliseconds before
    await image.push(_scan(1, 1, _f("1-a")))
    starts = TransportError(503, "no_shard_available_action_exception", "RECOVERING")
    before = _failures()
    with _stop(image.client, at, error=starts) as sent:
        await image.push(_scan(2, 7, _f("2-a")))
    assert "/_doc/state" in sent[at - 1]
    assert _failures() == before
    assert await image.check() == "equal"


async def test_a_store_that_does_not_answer_does_not_hold_the_push(
    image: Image, logs: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # the scanner waits 30 s for its answer, as long as one request to the store can take
    assert period_sync.MARK_LIMIT_S + period_sync.ROWS_LIMIT_S <= 15
    await image.push(_scan(1, 1, _f("1-a")))
    monkeypatch.setattr(period_sync, "MARK_LIMIT_S", 0.05)
    monkeypatch.setattr(period_sync, "ROWS_LIMIT_S", 0.05)
    real = image.client.transport.perform_request

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        if PERIODS_SERIES in url:
            await asyncio.sleep(30)
        return await real(method, url, *args, **kwargs)

    image.client.transport.perform_request = request
    before = _failures()
    async with asyncio.timeout(10):
        assert await image.push(_scan(2, 7, _f("1-a"))) == 1  # the findings cache has its row
    warned = [(e["step"], e["error"]) for e in logs if e["log_level"] == "warning"]
    assert warned == [("mark", "TimeoutError: "), ("rows", "TimeoutError: ")]
    assert _failures() == before + 2


async def test_a_scan_with_no_mark_writes_no_rows(image: Image) -> None:
    await image.push(_scan(1, 1, _f("1-a")))
    rows = await image.rows()
    with _stop(image.client, 1, error=_AWAY):
        await image.push(_scan(2, 7, _f("2-a")))
    assert await image.rows() == rows
    assert await image.check() == "build"


async def test_the_first_scan_of_a_cluster_with_no_mark_asks_for_a_build(image: Image) -> None:
    with _stop(image.client, 1, error=_AWAY):  # before the index exists
        await image.push(_scan(1, 1, _f("1-a")))
    assert await image.check() == "build"


async def test_a_write_after_a_cluster_delete_makes_no_index(image: Image) -> None:
    await image.push(_scan(1, 1, _f("1-a")))
    run = build_docs(image.env(_scan(2, 7, _f("2-a"))))["scan_event"]
    assert await mark_scan(image.client, run, prefix=image.prefix)
    await image.client.indices.delete(index=f"{image.index}-000001")  # the delete drops it here
    before = _failures()
    await write_scan(image.client, run, [], marked=True, prefix=image.prefix)
    assert _failures() == before + 1
    # an index with the name of the alias stops each later push of the cluster
    assert not await image.client.indices.exists(index=image.index)


async def test_a_push_that_the_store_refuses_leaves_no_mark(
    image: Image, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the history rows go first: a scan that the store refuses never gets a commit record
    await image.push(_scan(1, 1, _f("1-a")))
    before = await image.state()

    async def refuse(*_: Any, **__: Any) -> None:
        raise _AWAY

    monkeypatch.setattr("backend.services.ingest.bulk_write", refuse)
    with pytest.raises(ConnectionError):
        await image.push(_scan(2, 7, _f("2-a")))
    assert await image.state() == before


# --- all of it, mixed -----------------------------------------------------------------------


async def random_mix(image: Image, seed: int) -> Counter[str]:
    """Scans of two scanners with stops, repeats, errors and late arrivals. Returns the number of
    each result of the check."""
    rng, results = random.Random(seed), Counter[str]()
    last: dict[tuple[str, int], dict[str, Any]] = {}
    todo: list[IngestEnvelope] = []
    for n in range(1, 7):
        for scanner, hour in rng.sample([("trivy", 6.0 * n), ("grype", 6 * n + 0.5)], 2):
            for key in ((scanner, i) for i in range(5)):
                if rng.random() < 0.3 or key not in last:
                    last[key] = _f(f"{key[1] % 3}-{key[1]}", cvss=float(rng.randrange(1, 9)))
            found = [last[scanner, i] for i in range(5) if rng.random() < 0.7]
            todo.append(_scan(n, hour, *found, scanner=scanner))
    while todo:
        batch = [todo.pop(0) for _ in range(min(len(todo), rng.choice((1, 1, 1, 2, 3))))]
        batch += [env for env in batch if rng.random() < 0.15]
        error = rng.choice((None, None, Killed, _AWAY))
        at = rng.randrange(1, 10 * len(batch)) if error else 0
        with _stop(image.client, at, after=rng.random() < 0.5, error=error):
            done = await asyncio.gather(*(image.push(env) for env in batch), return_exceptions=True)
        assert all(isinstance(r, int | Killed) for r in done), done
        stopped = [env for env, r in zip(batch, done, strict=True) if isinstance(r, Killed)]
        todo[:0] = [env for env in stopped if rng.random() < 0.5]
        result = await image.check()
        results[result] += 1
        if result != "equal" and rng.random() < 0.6:
            await image.build()
    return results


@pytest.mark.usefixtures("no_cache")
async def test_a_random_mix_never_hides_wrong_rows(image: Image) -> None:
    total = Counter[str]()
    for seed in range(3):
        total += await random_mix(image.new(), seed)
    assert min(total[r] for r in ("equal", "build", "in work")) > 0, total  # the mix has each one
