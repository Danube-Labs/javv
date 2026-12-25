"""The reads at a past time from the period rows (issue 1429, `query/as_of_periods.py`).

`test_as_of_t_parity.py` compares each answer with the rebuild of the history. This file has the
other half: when a read must not use the rows, and what it gives while the ingest writes them.
"""

import asyncio
import base64
import json
from collections import Counter
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing, nullcontext
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
import structlog
from opensearchpy import TransportError

from backend.core.metrics import PAST_TIME_HISTORY_READS
from backend.core.settings import get_settings
from backend.jobs import periods_sync
from backend.query import as_of_periods, as_of_t
from backend.query.as_of_periods import NotFromPeriods, ScanInWork, _usable, whole_groups
from backend.query.as_of_t import AsOfTQuery
from backend.query.search import SearchFilters
from backend.snapshots import period_sync
from backend.snapshots.period_build import build_image
from backend.snapshots.periods import ALL_TIMES, PERIODS_SERIES
from backend.triage.service import TriagePatch, apply_triage
from os_env import requires_opensearch
from test_as_of_t_parity import RebuildReader, _canonical, _decide, all_rows
from test_periods_sync import (  # noqa: F401 - the fixtures
    _FIRST,
    _MOVES,
    _PLAIN,
    Image,
    Killed,
    _f,
    _scan,
    _stop,
    image,
    no_cache,
    prefix,
)

NOW = datetime(2026, 11, 2, 12, tzinfo=UTC)
T = datetime(2026, 11, 2, tzinfo=UTC)


# --- when the rows are right at T -----------------------------------------------------------


def _check(**over: Any) -> dict[str, Any]:
    return {"checked_to": "2026-11-02T11:00:00+00:00", "history_from": None, **over}


def _mark(at: datetime = T, order: int = 5, **over: Any) -> dict[str, Any]:
    return {
        "scanner": "trivy",
        "scan_order": order,
        "at": at.isoformat(),
        "marked_at": (NOW - timedelta(seconds=5)).isoformat(),
        **over,
    }


def _state(*marks: dict[str, Any], applied: Any = None, **over: Any) -> dict[str, Any]:
    before = {"scan_order": 4, "at": (T - timedelta(hours=6)).isoformat(), "commit_key": "k4"}
    return {
        "image_digest": "sha256:a",
        "in_work_from": min((m["at"] for m in marks), default=None),
        "scans_in_work": {f"k{i}": m for i, m in enumerate(marks, 5)},
        "applied_orders": {"trivy": before if applied is None else applied},
        **over,
    }


def _look(check: Any, *states: dict[str, Any]) -> list[ScanInWork]:
    trusted = datetime(2026, 11, 2, 10, tzinfo=UTC)
    return _usable(check, states, T, trusted=trusted, now=NOW)


def test_the_rows_with_no_sign_are_right() -> None:
    assert _look(_check()) == []
    assert _look(_check(history_from=T.isoformat())) == []  # from this time on


@pytest.mark.parametrize(
    ("check", "states", "reason"),
    [
        (None, [], "not_checked"),
        # the check began at the time from which on it counts, not after it
        (_check(checked_to="2026-11-02T10:00:00+00:00"), [], "not_checked"),
        (_check(history_from="2026-11-02T00:00:00.001+00:00"), [], "before_history"),
        (_check(), [_state(in_work_from=ALL_TIMES)], "image_waits"),
        (_check(), [_state(_mark(marked_at="2026-11-02T11:58:59+00:00"))], "old_mark"),
        (_check(), [_state(_mark(moves_clocks=True))], "scan_in_work"),
        (_check(), [_state(_mark(order=4))], "scan_in_work"),  # a second run with one order
        (_check(), [_state(_mark(order=3))], "scan_in_work"),  # a late scan
        # its clock is behind the scan before it
        (_check(), [_state(_mark(T - timedelta(hours=6)))], "scan_in_work"),
        (_check(), [_state(_mark(), applied={"scan_order": 4})], "scan_in_work"),
        (
            _check(),
            [_state(_mark(), image_digest=f"sha256:{i}") for i in range(11)],
            "scan_in_work",
        ),
    ],
)
def test_a_sign_that_the_rows_are_wrong(check: Any, states: Any, reason: str) -> None:
    with pytest.raises(NotFromPeriods) as no:
        _look(check, *states)
    assert no.value.reason == reason


def test_a_plain_scan_in_work_leaves_only_its_scanner_as_before_it() -> None:
    hour = timedelta(hours=1)
    first, second = _mark(T - 2 * hour, 5), _mark(T - hour, 6)
    grype = _mark(T - 3 * hour, 1, scanner="grype")  # the first scan of this scanner
    later = _mark(T + hour, 2, scanner="grype", marked_at="2026-11-01T00:00:00+00:00")
    assert _look(_check(), _state(first, second, grype, later)) == [
        ScanInWork("sha256:a", "trivy", T - 2 * hour),  # the earliest one
        ScanInWork("sha256:a", "grype", T - 3 * hour),
    ]
    assert _look(_check(), _state(later)) == []  # it changes nothing at T


# --- the reads on a store -------------------------------------------------------------------


@pytest.fixture
def lines(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(as_of_t, "log", structlog.wrap_logger(None, processors=[capture]))
    return capture.entries


@pytest.fixture
async def checked(image: Image, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Image]:  # noqa: F811
    """An image in a cluster that the job checked."""
    monkeypatch.setattr(as_of_periods, "WAIT_S", 0)
    monkeypatch.setattr(period_sync, "_distrusted", {})
    for env in _FIRST:
        await image.push(env)
    await _job(image)
    yield image


async def _job(image: Image) -> None:  # noqa: F811
    """A run of the job for this cluster only."""
    waiting, _ = await periods_sync._check(
        image.client, image.cluster, image.prefix, all_images=False
    )
    for digest in waiting:
        assert await build_image(image.client, image.cluster, digest, prefix=image.prefix)
    await _refresh(image)


async def _refresh(image: Image) -> None:  # noqa: F811
    for series in ("javv-scan-events", "javv-finding-occurrences", PERIODS_SERIES):
        await image.client.indices.refresh(index=f"{image.prefix}{series}-{image.cluster}")


def _of(image: Image, **filters: Any) -> SearchFilters:  # noqa: F811
    return SearchFilters(image_digest=image.digest, **filters)


async def _page(image: Image, t: datetime = T, reader: Any = None, **kw: Any) -> dict[str, Any]:  # noqa: F811
    args = {"sort": "severity_rank", "order": "desc", "size": 50, "cursor": None}
    return await (reader or AsOfTQuery()).findings_page(
        image.client,
        cluster_id=image.cluster,
        t=t,
        prefix=image.prefix,
        **{"filters": _of(image), **args, **kw},
    )


def _export(image: Image, t: datetime = T, reader: Any = None, **kw: Any) -> AsyncGenerator[Any]:  # noqa: F811
    args = {"sort": "severity_rank", "order": "desc", "locations": True}
    return (reader or AsOfTQuery()).findings_snapshot(
        image.client,
        cluster_id=image.cluster,
        t=t,
        prefix=image.prefix,
        **{"filters": _of(image), **args, **kw},
    )


async def _all_reads(image: Image, t: datetime, reader: AsOfTQuery) -> list[str]:  # noqa: F811
    base: dict[str, Any] = {"cluster_id": image.cluster, "t": t, "prefix": image.prefix}
    f = _of(image)
    reads = [
        _page(image, t, reader),
        reader.findings_facets(image.client, filters=f, fields=None, **base),
        reader.trends_new_findings(image.client, filters=f, days=30, **base),
        reader.findings_top_images(image.client, filters=f, digests=[image.digest], **base),
        reader.findings_groups(image.client, filters=f, by="cve_id", size=50, cursor=None, **base),
        reader.trends_findings(image.client, days=30, **base),
        _page(image, t, reader, filters=_of(image, present=False)),
        _page(image, t, reader, sort="last_scan_at"),
        all_rows(_export(image, t, reader)),
    ]
    return [_canonical(await read) for read in reads]


@requires_opensearch
@pytest.mark.usefixtures("no_cache")
@pytest.mark.parametrize(("env", "requests"), [(_MOVES, 17), (_PLAIN, 10)], ids=["clock", "plain"])
async def test_a_read_during_a_push_gives_the_answer_before_or_after_the_scan(
    checked: Image, lines: list[Any], env: Any, requests: int
) -> None:
    t = env.last_seen_at + timedelta(minutes=1)
    seen = set()
    for n in range(1, requests + 1):
        one = checked.new()
        for first in _FIRST:
            await one.push(first)
        await _refresh(one)
        before = await _all_reads(one, t, RebuildReader())
        with _stop(one.client, n, after=True), pytest.raises(Killed):
            await one.push(env)
        await _refresh(one)
        lines.clear()
        during = await _all_reads(one, t, AsOfTQuery())
        ends = [e for e in lines if e["event"] == "past-time read"]
        await one.push(env)
        await _refresh(one)
        after = await _all_reads(one, t, RebuildReader())
        assert before != after
        # each read of a screen gives the same side
        assert during in (before, after), f"stopped after request {n}"
        (how,) = {(e["path"] == "periods", e.get("history_reason")) for e in ends}
        seen.add((how, during == after))
    on_rows, on_history = (True, None), (False, "scan_in_work")
    # a read cannot take a scan that moves the clocks of the other scanner out of the rows
    waits = {(on_history, True)} if env is _MOVES else set()
    assert seen == {(on_rows, False), (on_rows, True)} | waits


@requires_opensearch
async def test_a_scan_counts_from_its_own_millisecond_on(checked: Image, lines: list[Any]) -> None:
    await checked.push(_PLAIN)
    await _refresh(checked)
    answers = []
    for ms in (-1, 0, 1):
        t = _PLAIN.last_seen_at + timedelta(milliseconds=ms)
        answers.append(await _all_reads(checked, t, AsOfTQuery()))
        assert {e["path"] for e in lines if e["event"] == "past-time read"} == {"periods"}
        lines.clear()
        assert answers[-1] == await _all_reads(checked, t, RebuildReader()), ms
        lines.clear()
    assert answers[0] != answers[1] == answers[2]


@requires_opensearch
@pytest.mark.usefixtures("no_cache")
async def test_a_read_waits_for_the_end_of_a_scan_that_moves_the_clocks(
    checked: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(as_of_periods, "WAIT_S", 20.0)
    t = _MOVES.last_seen_at + timedelta(minutes=1)
    with _stop(checked.client, 10, after=True), pytest.raises(Killed):
        await checked.push(_MOVES)
    await _refresh(checked)
    assert (await checked.state())["scans_in_work"]
    read = asyncio.create_task(_page(checked, t))
    await asyncio.sleep(0.4)
    assert not read.done()
    await checked.push(_MOVES)  # the same scan again completes the rows
    got = await read
    assert lines[-1]["path"] == "periods" and lines[-1]["check_ms"] >= 300
    assert _canonical(got) == _canonical(await _page(checked, t, RebuildReader()))


@requires_opensearch
async def test_a_late_scan_and_an_image_that_waits(checked: Image, lines: list[Any]) -> None:
    other = checked.new()
    for order, hour in ((1, 1), (3, 13), (2, 7)):  # the scan 2 comes late
        await other.push(_scan(order, hour, _f(f"{order}-a")))
    await _refresh(other)
    want = _canonical(await _page(other, reader=RebuildReader()))
    lines.clear()
    assert _canonical(await _page(other)) == want
    assert (lines[-1]["path"], lines[-1]["history_reason"]) == ("present_rows", "image_waits")
    # a read of another image does not depend on it, and a read of the cluster does
    await _page(checked)
    assert lines[-1]["path"] == "periods"
    assert await all_rows(_export(checked)) != []
    assert (lines[-1]["read"], lines[-1]["path"]) == ("findings_snapshot", "periods")
    await _page(checked, filters=SearchFilters())
    assert lines[-1]["history_reason"] == "image_waits"


@requires_opensearch
async def test_a_read_right_after_a_push_shows_one_scan(checked: Image, lines: list[Any]) -> None:
    # no refresh here: the push itself must make its scan record searchable, also with no kept
    # copies, as in all tests
    for n in range(3, 7):
        scan = _scan(n, 6 * n, _f("1-a", cvss=float(n)), scanner="grype")
        await checked.push(scan)
        page = await _page(checked, scan.last_seen_at + timedelta(minutes=1))
        assert lines[-1]["path"] == "periods"
        (row,) = page["data"]
        assert (row["cvss"], row["last_scan_order"]) == (float(n), n)


@requires_opensearch
async def test_a_time_near_the_year_1(checked: Image, lines: list[Any]) -> None:
    t = datetime(1, 1, 5, tzinfo=UTC)
    page = await _page(checked, t, filters=_of(checked, overdue=False))
    assert page["data"] == [] and lines[-1]["path"] == "periods"


@requires_opensearch
async def test_the_scan_record_goes_during_the_read(checked: Image, lines: list[Any]) -> None:
    await checked.client.delete_by_query(
        index=f"{checked.prefix}javv-scan-events-{checked.cluster}",
        body={"query": {"term": {"image_digest": checked.digest}}},
        params={"refresh": "true"},
    )
    await _page(checked)
    assert (lines[-1]["path"], lines[-1]["history_reason"]) == ("present_rows", "before_history")


async def _reason(image: Image, lines: list[Any], **kw: Any) -> Any:  # noqa: F811
    """The reason in the end line and in the metric, which must agree."""

    def counts() -> dict[str, float]:
        (metric,) = PAST_TIME_HISTORY_READS.collect()
        return {s.labels["reason"]: s.value for s in metric.samples if s.name.endswith("_total")}

    before = counts()
    await _page(image, **kw)
    after = counts()
    reason = lines[-1].get("history_reason")
    more = {k: v - before.get(k, 0) for k, v in after.items() if v != before.get(k, 0)}
    assert more == ({} if reason is None else {reason: 1})
    return lines[-1]["path"], reason


@requires_opensearch
async def test_a_failed_push_and_a_drop_of_history_need_a_new_check(
    checked: Image, lines: list[Any]
) -> None:
    assert await _reason(checked, lines) == ("periods", None)
    period_sync.distrust(checked.cluster)
    assert await _reason(checked, lines) == ("present_rows", "not_checked")
    await _job(checked)
    assert await _reason(checked, lines) == ("periods", None)


@requires_opensearch
async def test_a_time_before_the_history_reads_the_history(
    checked: Image, lines: list[Any]
) -> None:
    row = {"history_from": (T + timedelta(hours=1)).isoformat()}
    await checked.client.update(
        index=checked.index, id="check", body={"doc": row}, params={"refresh": "true"}
    )
    assert await _reason(checked, lines) == ("present_rows", "before_history")
    assert await _reason(checked, lines, t=T + timedelta(hours=1)) == ("periods", None)


@requires_opensearch
async def test_too_much_triage_reads_the_history(
    checked: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def too_much(*_: Any, **__: Any) -> Any:
        raise as_of_periods.TooMuchTriage("findings")

    monkeypatch.setattr(as_of_periods, "read_triage", too_much)
    owned = _of(checked, unassigned=True)
    assert await _reason(checked, lines, filters=owned) == ("present_rows", "too_much_triage")
    # a page with no filter on the triage does not read the triage of the cluster
    assert await _reason(checked, lines) == ("periods", None)


@requires_opensearch
async def test_the_reads_that_the_rows_do_not_have_are_not_counted(
    checked: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = _of(checked, present=False)
    assert await _reason(checked, lines, filters=gone) == ("periods", None)
    of_gone = await _reason(checked, lines, filters=gone, sort="last_scan_at")
    assert of_gone == ("full_rebuild", None)
    monkeypatch.setenv("JAVV_PAST_TIME_PERIODS", "false")
    get_settings.cache_clear()
    try:
        assert await _reason(checked, lines) == ("present_rows", None)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@requires_opensearch
@pytest.mark.parametrize("path", ["point_in_time", "/_search"])
async def test_an_index_that_does_not_answer(
    checked: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    transport = checked.client.transport
    real = transport.perform_request

    def failing(status: int) -> Any:
        async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
            pit = "point_in_time" in url if path == "point_in_time" else url == "/_search"
            if pit and method != "DELETE":
                raise TransportError(status, "search_phase_execution_exception", {})
            return await real(method, url, *args, **kwargs)

        return request

    monkeypatch.setattr(transport, "perform_request", failing(503))
    assert await _reason(checked, lines) == ("present_rows", "no_index")
    # the store has too much work: the read of the history is more work, so it does not start
    monkeypatch.setattr(transport, "perform_request", failing(429))
    with pytest.raises(TransportError) as busy:
        await _page(checked)
    assert busy.value.status_code == 429


@requires_opensearch
async def test_a_cluster_with_no_period_index(checked: Image, lines: list[Any]) -> None:
    await checked.client.indices.delete(index=f"{checked.index}-000001")
    assert await _reason(checked, lines) == ("present_rows", "no_index")


@requires_opensearch
async def test_each_read_closes_what_it_opened(
    checked: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = checked.client.transport
    real, seen = transport.perform_request, {"open": 0, "closed": 0}

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        if "point_in_time" in url:
            seen["closed" if method == "DELETE" else "open"] += 1
        return await real(method, url, *args, **kwargs)

    monkeypatch.setattr(transport, "perform_request", request)
    await _all_reads(checked, T, AsOfTQuery())
    assert seen == {"open": 9, "closed": 9}
    period_sync.distrust(checked.cluster)
    assert await _reason(checked, lines) == ("present_rows", "not_checked")
    assert seen == {"open": 10, "closed": 10}

    async def fail(*_: Any, **__: Any) -> Any:
        raise RuntimeError("a fault in the read")

    await _job(checked)
    monkeypatch.setattr(as_of_periods.PeriodsAt, "_last_scans", fail)
    with pytest.raises(RuntimeError):
        await _page(checked)
    assert seen == {"open": 11, "closed": 11}


@requires_opensearch
@pytest.mark.usefixtures("no_cache")
async def test_a_read_that_waits_closes_the_view_of_each_try(
    checked: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(as_of_periods, "WAIT_S", 0.5)
    with _stop(checked.client, 10, after=True), pytest.raises(Killed):
        await checked.push(_MOVES)
    await _refresh(checked)
    transport = checked.client.transport
    real, seen = transport.perform_request, {"open": 0, "closed": 0}

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        if "point_in_time" in url:
            seen["closed" if method == "DELETE" else "open"] += 1
        return await real(method, url, *args, **kwargs)

    monkeypatch.setattr(transport, "perform_request", request)
    t = _MOVES.last_seen_at + timedelta(minutes=1)
    assert await _reason(checked, lines, t=t) == ("present_rows", "scan_in_work")
    assert seen["open"] == seen["closed"] >= 3


@requires_opensearch
async def test_a_view_that_does_not_close_does_not_fail_the_read(
    checked: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = checked.client.transport
    real = transport.perform_request

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        if "point_in_time" in url and method == "DELETE":
            raise TransportError(500, "a fault of the store", {})
        return await real(method, url, *args, **kwargs)

    monkeypatch.setattr(transport, "perform_request", request)
    assert await _reason(checked, lines) == ("periods", None)


@requires_opensearch
async def test_each_search_refuses_a_part_of_the_answer(
    checked: Image, monkeypatch: pytest.MonkeyPatch
) -> None:
    # with a shard that does not answer, OpenSearch gives 200 and the rest: wrong counts, no sign
    transport = checked.client.transport
    real, seen = transport.perform_request, Counter[str]()

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        params = kwargs.get("params") or {}
        if "point_in_time" in url and method == "POST":
            seen["view"] += 1
            assert params["allow_partial_pit_creation"] in ("false", b"false")
        elif url == "/_search":
            seen["rows"] += 1
            if "ids" in str(kwargs["body"]["query"]):  # not the keys of the last 30 scans
                assert "applied_orders.*.scan_order" in kwargs["body"]["_source"]
            assert params["allow_partial_search_results"] in ("false", b"false")
        elif "/_search" in url and (
            "'filters'" in str(kwargs["body"]) or "occurrences" in url
        ):  # the last scans of the gone findings
            seen["last scans"] += 1
            assert params["allow_partial_search_results"] in ("false", b"false")
            assert {"term": {"cluster_id": checked.cluster}} in kwargs["body"]["query"]["bool"][
                "filter"
            ]
        elif "audit-log" in url and "event_id" in str(kwargs["body"]["sort"][0]):
            seen["triage"] += 1
            assert params["allow_partial_search_results"] in ("false", b"false")
        return await real(method, url, *args, **kwargs)

    one = checked.new()
    await one.push(_scan(1, 1, _f("1-a"), _f("2-a")))
    await one.push(_scan(2, 7, _f("1-a")))  # a gone finding
    await _refresh(one)
    monkeypatch.setattr(transport, "perform_request", request)
    await _all_reads(one, T, AsOfTQuery())
    assert set(seen) == {"view", "rows", "triage", "last scans"} and seen["last scans"] == 2


async def test_a_top_list_keeps_each_value_of_a_slice() -> None:
    """OpenSearch searches a shard in slices, and each one keeps `shard_size` values. With the
    default, the top 32 of a large cluster can be wrong. A small test store has one slice."""
    sent: list[dict[str, Any]] = []

    class _Store(as_of_periods.PeriodsAt):
        async def _search(self, body: dict[str, Any]) -> dict[str, Any]:
            sent.append(body["aggs"])
            return {"aggregations": {"images": {"buckets": []}}}

    rows = _Store(cast(Any, None), "c", T, "", lambda _: nullcontext())
    for name in ("image_repo", "tag", "ptype"):
        assert (await rows._facet(name, None))["terms"]["shard_size"] == 50_000
    await rows.top_images(SearchFilters(), [f"sha256:{i}" for i in range(300)])
    assert sent[0]["images"]["terms"]["shard_size"] == 300


# --- the cursor -----------------------------------------------------------------------------


def _cursor(payload: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()


def _payload(cursor: str) -> dict[str, Any]:
    return json.loads(base64.urlsafe_b64decode(cursor))


@pytest.fixture
async def many(checked: Image) -> Image:
    """An image with equal and missing values in each sort."""
    one = checked.new()
    scores = (None, 5.0, 9.8, None, 5.0, 0.0, 9.8)
    found = [_f(f"{i}-a", cvss=score) for i, score in enumerate(scores)]
    await one.push(_scan(1, 1, *found[:4]))
    await one.push(_scan(2, 7, *found))
    await _refresh(one)
    return one


@requires_opensearch
@pytest.mark.parametrize("order", ["asc", "desc"])
@pytest.mark.parametrize("sort", ["severity_rank", "first_seen_at", "cvss", "last_scan_at"])
async def test_a_walk_that_changes_its_reader(
    many: Image, lines: list[Any], sort: str, order: str
) -> None:
    # the job can end between two pages, or an image can start to wait
    def reader(on: bool) -> AsOfTQuery:
        if on:
            return AsOfTQuery()

        class _History(AsOfTQuery):
            async def _from_periods(self, *_: Any, **__: Any) -> None:
                return None

        return _History()

    # all pages from the rows. The last page is full, and it has no next page
    for size, count in ((1, 7), (7, 1)):
        keys, cursor, pages = [], None, 0
        while cursor is not None or not pages:
            page = await _page(many, sort=sort, order=order, size=size, cursor=cursor)
            assert lines[-1]["path"] == "periods" and page["total"]["value"] == 7
            assert pages <= 7, "the walk does not end"
            keys, cursor, pages = keys + page["data"], page["next_cursor"], pages + 1
        assert pages == count
        full = await _page(many, reader=RebuildReader(), sort=sort, order=order)
        assert _canonical(keys) == _canonical(full["data"])

    walk: dict[str, Any] = {"sort": sort, "order": order, "size": 1}
    want = [r["finding_key"] for r in full["data"]]
    assert len(want) == 7
    for first in (True, False):
        keys, cursor, on, paths = [], None, first, []
        while True:
            page = await _page(many, reader=reader(on), cursor=cursor, **walk)
            keys += [r["finding_key"] for r in page["data"]]
            paths.append(lines[-1]["path"])
            assert len(keys) <= 7, "the walk does not end"
            cursor, on = page["next_cursor"], not on
            if cursor is None:
                break
        assert keys == want, first
        # a cursor of the history has no sort value, so the page after it is of the history too
        assert paths[0] == ("periods" if first else "present_rows")
        assert set(paths[1:]) == {"present_rows"}


@requires_opensearch
@pytest.mark.parametrize("sort", ["severity_rank", "first_seen_at", "cvss", "last_scan_at"])
async def test_a_changed_cursor_never_gives_a_fault_of_the_server(many: Image, sort: str) -> None:
    page = await _page(many, sort=sort, size=1)
    good = _payload(page["next_cursor"])
    if sort == "cvss":
        assert good["v"] == "Infinity"  # the rows with no score come first
    refused = [{"k": 7}, {"k": None}, {"k": "\ud800"}, {"v": "x"}, {"v": None}, {"s": "epss"}]
    if sort == "last_scan_at":  # a time with no zone, and no time
        refused += [{"v": "2026-11-02T00:00:00"}, {"v": 5}]
    for change in refused:
        with pytest.raises(ValueError, match="invalid cursor"):
            await _page(many, sort=sort, size=1, cursor=_cursor(good | change))
    # OpenSearch takes some of these. The answer is then a page, or a refused cursor
    for value in (
        [1],
        {"a": 1},
        True,
        2.5,
        "5",
        -1,
        2**70,
        10**400,
        1e39,
        float("nan"),
        float("-inf"),
    ):
        try:
            await _page(many, sort=sort, size=1, cursor=_cursor(good | {"v": value}))
        except ValueError as refusal:
            assert str(refusal) == "invalid cursor", value


# --- the sort on the last scan ----------------------------------------------------------------


def test_the_groups_that_fit_in_a_page() -> None:
    assert whole_groups([], 3) == 0
    assert whole_groups([4], 3) == 0
    assert whole_groups([1, 2], 3) == 2  # also the one that fills the page
    assert whole_groups([1, 1, 2, 1], 3) == 2  # not a small one after a large one


@requires_opensearch
@pytest.mark.parametrize("order", ["asc", "desc"])
async def test_a_walk_by_the_last_scan_over_many_images(
    checked: Image, lines: list[Any], order: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # two images and the two scanners of one image with one scan time, small and large ones, an
    # image with no findings and one with gone findings only
    found = [_f(f"{i}-a") for i in range(6)]
    for hour, kept, scanner in (
        (13, found[:1], "trivy"),
        (13, found[:4], "trivy"),
        (14, found[:1], "trivy"),
        (15, found, "trivy"),
        (16, [], "trivy"),
        (17, found[:2], "grype"),
        (17, found[2:3], "trivy"),
    ):
        one = checked.new()
        await one.push(_scan(1, 1, *found, scanner=scanner))
        await one.push(_scan(2, hour, *kept, scanner=scanner))
    await one.push(_scan(1, 17, *found[:3], scanner="grype"))
    # an image whose two scanners have other scan times
    one = checked.new()
    await one.push(_scan(1, 12, *found[:3]))
    await one.push(_scan(1, 18, *found[:3], scanner="grype"))
    await _refresh(checked)
    walk: dict[str, Any] = {"sort": "last_scan_at", "order": order}
    walk["filters"] = SearchFilters(severity=["critical", "high", "medium", "low"])
    want = (await _page(checked, reader=RebuildReader(), **walk))["data"]
    assert len({r["last_scan_at"] for r in want}) >= 5 and len(want) > 15
    for size in (1, 2, 3, 7, len(want) - 1, len(want)):
        rows, cursor, pages = [], None, 0
        while cursor is not None or not pages:
            page = await _page(checked, size=size, cursor=cursor, **walk)
            assert lines[-1]["path"] == "periods"
            assert page["total"] == {"value": len(want), "relation": "eq"}
            assert pages <= len(want), "the walk does not end"
            rows, cursor, pages = rows + page["data"], page["next_cursor"], pages + 1
        assert _canonical(rows) == _canonical(want), size
        assert pages == -(-len(want) // size)
    # a cluster with more images than one search gives
    monkeypatch.setattr(as_of_periods, "_PAGE", 2)
    page = await _page(checked, size=len(want), **walk)
    assert lines[-1]["path"] == "periods" and page["total"]["value"] == len(want)
    assert _canonical(page["data"]) == _canonical(want)


# --- the gone findings ------------------------------------------------------------------------


@requires_opensearch
async def test_the_paths_of_the_gone_findings(checked: Image, lines: list[Any]) -> None:
    one = checked.new()

    def with_paths(name: str, *paths: str) -> dict[str, Any]:
        return _f(name, locations=list(paths))

    five = {"schema_version": 5}
    await one.push(_scan(1, 1, with_paths("1-a", "old"), with_paths("2-a", "b"), **five))
    await one.push(_scan(2, 7, with_paths("1-a", "new"), with_paths("3-a"), **five))
    await one.push(_scan(3, 13, **five))
    await _refresh(one)
    args: dict[str, Any] = {"filters": _of(one, present=False), "locations": True}
    page = await _page(one, **args)
    assert lines[-1]["path"] == "periods"
    assert _canonical(page) == _canonical(await _page(one, reader=RebuildReader(), **args))
    # each finding has the paths of the last scan that reported it
    got = {r["cve_id"][-1]: (r["last_scan_order"], r["locations"]) for r in page["data"]}
    assert got == {"1": (2, ["new"]), "2": (1, ["b"]), "3": (2, [])}


@requires_opensearch
async def test_the_last_scan_of_a_gone_finding_reported_it(
    checked: Image, lines: list[Any]
) -> None:
    async def gone(one: Image) -> list[list[Any]]:
        await _job(one)
        args: dict[str, Any] = {"filters": _of(one, present=False), "locations": True}
        return [(await _page(one, reader=r, **args))["data"] for r in (RebuildReader(), None)]

    five = {"schema_version": 5}
    lost = _f("2-a", locations=["x"])
    # two scans with one time
    one = checked.new()
    for order, found in ((1, [_f("1-a"), lost]), (2, [_f("1-a")])):
        await one.push(_scan(order, 1, *found, **five))
    history, index = await gone(one)
    assert lines[-1]["path"] == "periods"
    assert _canonical(index) == _canonical(history)
    assert [(r["last_scan_order"], r["locations"]) for r in index] == [(1, ["x"])]

    # the clock was ahead by a day for the scan 1, so many newer scans have an earlier time
    one = checked.new()
    await one.push(_scan(1, 20, _f("1-a"), lost, **five))
    for order in range(2, 10):
        await one.push(_scan(order, order, _f("1-a"), **five))
    _, index = await gone(one)
    assert [(r["last_scan_order"], r["locations"]) for r in index] == [(1, ["x"])]

    # late scans, which did not report it
    one = checked.new()
    await one.push(_scan(5, 1, _f("1-a"), lost, **five))
    for order, hour in ((3, 0.4), (4, 0.5), (6, 13)):
        await one.push(_scan(order, hour, _f("1-a"), **five))
    history, index = await gone(one)
    assert _canonical(index) == _canonical(history)
    assert [r["last_scan_order"] for r in index] == [5]

    # the history of the scan that reported it is not there any more, and a late one is
    await one.client.delete_by_query(
        index=f"{one.prefix}javv-finding-occurrences-{one.cluster}",
        body={"query": {"bool": {"filter": [{"term": {"image_digest": one.digest}}]}}},
        params={"refresh": "true"},
    )
    page = await _page(one, filters=_of(one, present=False), locations=True)
    assert lines[-1]["path"] == "periods"
    assert [(r["last_scan_order"], r["last_scan_at"]) for r in page["data"]] == [(None, None)]


@requires_opensearch
async def test_a_gone_finding_has_the_values_of_a_scan_that_somebody_could_see(
    checked: Image, lines: list[Any]
) -> None:
    # the clock was ahead for the scan 2, so no time shows it as the latest one. The history takes
    # its values and its time for the finding, the rows do not (decision of 2026-12-25)
    one = checked.new()
    await one.push(_scan(1, 1, _f("1-a"), _f("2-a", severity="LOW", cvss=1.0)))
    await one.push(_scan(2, 9, _f("1-a"), _f("2-a", severity="CRITICAL", cvss=9.8)))
    await one.push(_scan(3, 5, _f("1-a")))
    await _job(one)
    gone, names = _of(one, present=False), ("severity", "cvss", "last_scan_order")
    (row,) = (await _page(one, filters=gone))["data"]
    assert lines[-1]["path"] == "periods"
    assert [row[name] for name in names] == ["LOW", 1.0, 1]
    assert datetime.fromisoformat(row["resolved_at"]) == _scan(3, 5).last_seen_at
    (row,) = (await _page(one, reader=RebuildReader(), filters=gone))["data"]
    assert [row[name] for name in names] == ["CRITICAL", 9.8, 2]


@requires_opensearch
async def test_a_gone_finding_stays_after_the_retention_dropped_its_scans(
    checked: Image, lines: list[Any]
) -> None:
    one = checked.new()
    scan = _scan(1, 1, _f("1-a"), _f("2-a", locations=["a"]), schema_version=5)
    await one.push(scan)
    for series in ("javv-scan-events", "javv-finding-occurrences"):
        await one.client.indices.rollover(alias=f"{one.prefix}{series}-{one.cluster}")
    await one.push(_scan(2, 13, _f("1-a")))
    await one.push(_scan(3, 19, _f("1-a")))
    for series in ("javv-scan-events", "javv-finding-occurrences"):
        await one.client.indices.delete(index=f"{one.prefix}{series}-{one.cluster}-000001")
    await _job(one)
    args: dict[str, Any] = {"filters": _of(one, present=False), "locations": True}
    assert (await _page(one, reader=RebuildReader(), **args))["data"] == []
    (row,) = (await _page(one, **args))["data"]
    assert lines[-1]["path"] == "periods"
    assert (row["cve_id"], row["present"]) == ("CVE-2026-0002", False)
    assert datetime.fromisoformat(row["resolved_at"]) == _scan(2, 13).last_seen_at
    assert datetime.fromisoformat(row["first_seen_at"]) == scan.last_seen_at
    of_scan = ("last_seen_at", "last_scan_at", "last_scan_run_id", "last_scan_order", "locations")
    assert {row[name] for name in of_scan} == {None}

    # also with no index of the scan records
    await one.client.indices.delete(index=f"{one.prefix}javv-scan-events-{one.cluster}-*")
    assert (await _page(one, **args))["data"] == [row]
    assert await all_rows(_export(one, **args)) == [row]
    assert lines[-1]["path"] == "periods"

    base: dict[str, Any] = {"cluster_id": one.cluster, "t": T, "prefix": one.prefix, "days": 30}
    trend = await AsOfTQuery().trends_findings(one.client, **base)
    days = {k: {p["date"][:10]: p["count"] for p in trend[k]["trivy"]} for k in ("new", "resolved")}
    assert days["resolved"]["2026-11-01"] >= 1 and days["new"]["2026-11-01"] >= 2


# --- the trend and the groups -------------------------------------------------------------------


@requires_opensearch
async def test_the_first_and_the_last_day_of_the_trend(checked: Image, lines: list[Any]) -> None:
    one = checked.new()
    await one.push(_scan(1, 0, _f("1-a"), _f("2-a")))  # at midnight
    await one.push(_scan(2, 23.9999, _f("1-a"), _f("3-a")))
    await one.push(_scan(3, 48, _f("3-a")))
    await _refresh(one)
    for days in (1, 2, 3):
        for hour in (23.5, 24, 47.9999, 48):
            t = _scan(9, hour).last_seen_at
            args: dict[str, Any] = {"cluster_id": one.cluster, "t": t, "prefix": one.prefix}
            got = await AsOfTQuery().trends_findings(one.client, days=days, **args)
            assert lines[-1]["path"] == "periods"
            want = await RebuildReader().trends_findings(one.client, days=days, **args)
            assert got == want, (days, hour)
    assert sum(p["count"] for p in got["resolved"]["trivy"]) >= 2


@requires_opensearch
async def test_the_groups_of_the_owners(checked: Image, lines: list[Any]) -> None:
    one = checked.new()
    await one.push(_scan(1, 1, *(_f(f"{i}-a") for i in range(6))))
    await _refresh(one)
    keys = sorted(r["finding_key"] for r in await one.rows())
    for key, owner in zip(keys, ("zoe", "bob", "", "Ann", "bob"), strict=False):
        await apply_triage(
            one.client,
            finding_key=key,
            patch=TriagePatch(assignee=owner),
            actor="alice",
            prefix=one.prefix,
        )
    await one.client.indices.refresh(index=f"{one.prefix}system-audit-log-*")
    t = datetime.now(UTC)

    async def walk(reader: AsOfTQuery, size: int, **filters: Any) -> list[Any]:
        groups, cursor, first = [], None, True
        while cursor is not None or first:
            page = await reader.findings_groups(
                one.client,
                cluster_id=one.cluster,
                t=t,
                filters=_of(one, **filters),
                by="assignee",
                size=size,
                cursor=cursor,
                prefix=one.prefix,
            )
            assert first or page["data"]  # no empty page at the end
            assert len(groups) <= 6, "the walk does not end"
            groups, cursor, first = groups + page["data"], page["next_cursor"], False
        return groups

    for size in (1, 2, 4, 50):
        got = await walk(AsOfTQuery(), size)
        assert lines[-1]["path"] == "periods" and "triage_ms" in lines[-1]
        assert got == await walk(RebuildReader(), size)
        assert [(g["key"], g["count"]) for g in got] == [
            ("", 1),
            ("Ann", 1),
            ("bob", 2),
            ("zoe", 1),
        ]
    assert await walk(AsOfTQuery(), 1, scanner="grype") == []


@requires_opensearch
@pytest.mark.parametrize("by", ["cve_id", "assignee"])
async def test_a_changed_cursor_of_the_groups(checked: Image, by: str) -> None:
    args: dict[str, Any] = {"cluster_id": checked.cluster, "t": T, "prefix": checked.prefix}
    args |= {"filters": _of(checked), "by": by, "size": 1}
    for value in (None, 7, ["x"], {"a": 1}):
        with pytest.raises(ValueError, match="invalid cursor"):
            cursor = _cursor({"a": value})
            await AsOfTQuery().findings_groups(checked.client, cursor=cursor, **args)
    if by != "assignee":  # OpenSearch cannot read this text, and the owners do not go to it
        with pytest.raises(ValueError, match="invalid cursor"):
            cursor = _cursor({"a": "\ud800"})
            await AsOfTQuery().findings_groups(checked.client, cursor=cursor, **args)
    end = await AsOfTQuery().findings_groups(checked.client, cursor=_cursor({"a": "~"}), **args)
    assert end == {"data": [], "next_cursor": None}


# --- the number of clauses ------------------------------------------------------------------


@requires_opensearch
async def test_opensearch_takes_the_largest_search_of_a_read(
    checked: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from backend.query import triage_at
    from backend.sla.policy import SlaPolicy

    scope = {"namespaces": []}
    decision = await _decide(checked.client, checked.prefix, "CVE-0")
    many_scopes = [
        decision | {"cve_id": f"CVE-{i}", "scope": scope | {"images": [f"sha256:{i}"]}}
        for i in range(triage_at.MAX_DECISION_CLAUSES // 2)
    ]
    at = datetime.now(UTC)
    triage = triage_at.triage_of(
        {"state": {}, "assignee": {}}, many_scopes, SlaPolicy(), at, touched=0
    )
    assert triage.by_decision

    async def given(*_: Any, **__: Any) -> Any:
        return triage

    monkeypatch.setattr(as_of_periods, "read_triage", given)

    async def ten(self: Any, _: Any) -> list[ScanInWork]:
        return [ScanInWork(f"sha256:{i}", "trivy", T) for i in range(10)]

    monkeypatch.setattr(as_of_periods.PeriodsAt, "_signs", ten)
    each = ["x"]
    filters = _of(
        checked,
        severity=["critical"],
        state=["risk_accepted"],
        scanner="trivy",
        fixable=True,
        q="x",
        overdue=False,
        unassigned=True,
        untagged=False,
        cve_id=each,
        image_repo=each,
        namespace=each,
        ptype=each,
        package_name=each,
        exclude_tag=each,
        exclude_assignee=each,
    )
    await _page(checked, filters=filters)
    assert lines[-1]["path"] == "periods"
    base: dict[str, Any] = {"cluster_id": checked.cluster, "t": T, "prefix": checked.prefix}
    await AsOfTQuery().findings_facets(checked.client, filters=filters, fields=None, **base)
    assert lines[-1]["path"] == "periods"
    await _page(checked, filters=filters, sort="last_scan_at")
    assert lines[-1]["path"] == "periods"


# --- the end line ---------------------------------------------------------------------------


@requires_opensearch
async def test_a_read_from_the_period_rows_logs_its_steps(checked: Image, lines: list[Any]) -> None:
    await _all_reads(checked, T, AsOfTQuery())
    # the first page: the last ones are of the gone findings and of the sort on the last scan
    ends: dict[str, Any] = {}
    for line in lines:
        if line["event"] == "past-time read":
            ends.setdefault(line["read"], line)
    steps = {read: {k for k in e if k.endswith("_ms")} for read, e in ends.items()}
    common = {"total_ms", "loop_block_max_ms", "check_ms", "search_ms"}
    of_rows = {"last_scans_ms", "replay_ms", "decisions_ms", "build_ms", "sla_ms"}
    assert steps == {
        "findings_page": common | of_rows,
        "findings_facets": common | {"triage_ms"},
        "trends_new_findings": common,
        "findings_top_images": common,
        "findings_groups": common,
        "trends_findings": common,
        "findings_snapshot": common | of_rows | {"paths_ms", "write_ms"},
    }
    page = ends["findings_page"]
    assert (page["path"], page["log_level"]) == ("periods", "info")
    assert page["rows"] == len((await _page(checked))["data"]) > 0
    assert "history_reason" not in page


@requires_opensearch
async def test_each_step_has_its_own_time(
    checked: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = as_of_periods.read_triage

    async def slow(*args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(1)
        return await real(*args, **kwargs)

    monkeypatch.setattr(as_of_periods, "read_triage", slow)
    for sort in ("severity_rank", "last_scan_at"):
        await _page(checked, sort=sort, filters=_of(checked, state=["open"]))
        end = lines[-1]
        assert end["path"] == "periods" and end["triage_ms"] >= 1000, sort
        assert end["search_ms"] < 1000 > end["last_scans_ms"], sort


# --- the exports ----------------------------------------------------------------------------


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(as_of_t, "_EXPORT_PAGE", 2)


@requires_opensearch
@pytest.mark.usefixtures("small_pages")
async def test_an_export_gives_its_rows_in_pages(many: Image, lines: list[Any]) -> None:
    pages = []
    async for rows in _export(many):
        pages.append(rows)
        await asyncio.sleep(0.1)  # the work of the caller
    assert [len(rows) for rows in pages] == [2, 2, 2, 1]
    whole = [r async for rows in _export(many, reader=RebuildReader()) for r in rows]
    assert _canonical([r for rows in pages for r in rows]) == _canonical(whole)
    end = next(e for e in lines if e["event"] == "past-time read")
    assert (end["read"], end["path"], end["rows"]) == ("findings_snapshot", "periods", 7)
    assert 400 <= end["write_ms"] <= end["total_ms"]


@requires_opensearch
@pytest.mark.usefixtures("small_pages")
async def test_an_export_with_no_rows_does_not_read_the_history(
    many: Image, lines: list[Any]
) -> None:
    pages = [rows async for rows in _export(many, filters=_of(many, cve_id=["CVE-0000-0000"]))]
    assert pages == [[]]
    assert (lines[-1]["path"], lines[-1]["rows"]) == ("periods", 0)


@requires_opensearch
async def test_the_scan_records_go_during_an_export(
    many: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The retention can delete a scan record while the export runs. The last scans of all rows
    are there before the first page, so each page has them, also of an image that starts later."""
    monkeypatch.setattr(as_of_t, "_EXPORT_PAGE", 1)
    want = _canonical(await all_rows(_export(many, filters=SearchFilters())))
    pages = []
    async for rows in _export(many, filters=SearchFilters()):
        if not pages:
            await many.client.delete_by_query(
                index=f"{many.prefix}javv-scan-events-{many.cluster}",
                body={"query": {"match_all": {}}},
                params={"refresh": "true"},
            )
        pages.append(rows)
    assert len({r["image_digest"] for rows in pages for r in rows}) == 2 < len(pages)
    assert _canonical([r for rows in pages for r in rows]) == want
    assert lines[-1]["path"] == "periods"


@requires_opensearch
@pytest.mark.usefixtures("small_pages")
@pytest.mark.parametrize("failed_page", [1, 2])
async def test_an_export_reads_the_history_only_before_its_first_page(
    many: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch, failed_page: int
) -> None:
    want = _canonical(await all_rows(_export(many)))
    real, asked = as_of_periods.PeriodsAt.page, 0

    async def page(self: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal asked
        asked += 1
        if asked == failed_page:
            raise TransportError(503, "search_phase_execution_exception", {})
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(as_of_periods.PeriodsAt, "page", page)
    lines.clear()
    pages = []
    if failed_page == 1:
        pages = [rows async for rows in _export(many)]
        assert _canonical([r for rows in pages for r in rows]) == want
        assert (lines[-1]["path"], lines[-1]["history_reason"]) == ("present_rows", "no_index")
        return
    # the rows of the history can be other rows, so a file never mixes the two
    with pytest.raises(TransportError) as failed:
        async for rows in _export(many):
            pages.append(rows)
    assert (failed.value.status_code, len(pages)) == (503, 1)
    assert [e["event"] for e in lines] == ["past-time read started"]


@requires_opensearch
@pytest.mark.usefixtures("small_pages")
async def test_an_export_that_stops_early_closes_its_view(
    many: Image, lines: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = many.client.transport
    real, seen = transport.perform_request, {"open": 0, "closed": 0}

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        if "point_in_time" in url:
            seen["closed" if method == "DELETE" else "open"] += 1
        return await real(method, url, *args, **kwargs)

    monkeypatch.setattr(transport, "perform_request", request)
    async with aclosing(_export(many)) as pages:
        assert len(await anext(pages)) == 2
        assert seen == {"open": 1, "closed": 0}
    assert seen == {"open": 1, "closed": 1}
    assert [e["event"] for e in lines] == ["past-time read started"]


@requires_opensearch
async def test_an_export_of_gone_findings_by_the_last_scan_reads_the_history(
    checked: Image, lines: list[Any]
) -> None:
    one = checked.new()
    await one.push(_scan(1, 1, _f("1-a"), _f("2-a")))
    await one.push(_scan(2, 7, _f("1-a")))
    await _refresh(one)
    gone: dict[str, Any] = {"filters": _of(one, present=False), "sort": "last_scan_at"}
    want = await all_rows(_export(one, reader=RebuildReader(), **gone))
    assert await all_rows(_export(one, **gone)) == want != []
    assert lines[-1]["path"] == "full_rebuild" and "history_reason" not in lines[-1]


@requires_opensearch
async def test_an_export_refuses_a_wrong_order_before_any_work(
    checked: Image, lines: list[Any]
) -> None:
    wrongs: list[dict[str, Any]] = [
        {"sort": "epss"},
        {"order": "up"},
        {"filters": SearchFilters(kev=True)},
    ]
    for wrong in wrongs:
        with pytest.raises(ValueError):
            await all_rows(_export(checked, **wrong))
    assert lines == []
