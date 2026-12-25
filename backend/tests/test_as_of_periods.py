"""The reads at a past time from the period rows (issue 1429, `query/as_of_periods.py`).

`test_as_of_t_parity.py` compares each answer with the rebuild of the history. This file has the
other half: when a read must not use the rows, and what it gives while the ingest writes them.
"""

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import structlog
from opensearchpy import TransportError

from backend.core.metrics import PAST_TIME_HISTORY_READS
from backend.core.settings import get_settings
from backend.jobs import periods_sync
from backend.query import as_of_periods, as_of_t
from backend.query.as_of_periods import NotFromPeriods, ScanInWork, _usable, check_sort_value
from backend.query.as_of_t import AsOfTQuery
from backend.query.search import SearchFilters
from backend.snapshots import period_sync
from backend.snapshots.period_build import build_image
from backend.snapshots.periods import ALL_TIMES, PERIODS_SERIES
from os_env import requires_opensearch
from test_as_of_t_parity import RebuildReader, _canonical, _decide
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


@pytest.mark.parametrize(
    ("sort", "good", "bad"),
    [
        ("severity_rank", [0, 5], [None, True, 2.5, "5", 400, [1]]),
        ("first_seen_at", [0, 1_790_000_000_000], [None, "2026-11-02", 2**60, 1.5]),
        (
            "cvss",
            [0, 9.8, "Infinity"],
            [None, False, "x", 1e39, 10**400, float("nan"), -float("inf")],
        ),
    ],
)
def test_the_sort_value_of_a_cursor(sort: str, good: list[Any], bad: list[Any]) -> None:
    for value in good:
        check_sort_value(sort, value)
    for value in bad:
        with pytest.raises(ValueError, match="invalid cursor"):
            check_sort_value(sort, value)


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


async def _all_reads(image: Image, t: datetime, reader: AsOfTQuery) -> list[str]:  # noqa: F811
    base: dict[str, Any] = {"cluster_id": image.cluster, "t": t, "prefix": image.prefix}
    f = _of(image)
    reads = [
        _page(image, t, reader),
        reader.findings_facets(image.client, filters=f, fields=None, **base),
        reader.trends_new_findings(image.client, filters=f, days=30, **base),
        reader.findings_top_images(image.client, filters=f, digests=[image.digest], **base),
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
        (how,) = {(e["path"], e.get("history_reason")) for e in ends}
        seen.add((how, during == after))
    on_rows, on_history = ("periods", None), ("present_rows", "scan_in_work")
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
    await _page(checked, filters=SearchFilters())
    assert lines[-1]["history_reason"] == "image_waits"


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
    assert await _reason(checked, lines, sort="last_scan_at") == ("present_rows", None)
    assert await _reason(checked, lines, filters=_of(checked, present=False)) == (
        "full_rebuild",
        None,
    )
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
    assert seen == {"open": 4, "closed": 4}
    period_sync.distrust(checked.cluster)
    assert await _reason(checked, lines) == ("present_rows", "not_checked")
    assert seen == {"open": 5, "closed": 5}

    async def fail(*_: Any, **__: Any) -> Any:
        raise RuntimeError("a fault in the read")

    await _job(checked)
    monkeypatch.setattr(as_of_periods.PeriodsAt, "_last_scans", fail)
    with pytest.raises(RuntimeError):
        await _page(checked)
    assert seen == {"open": 6, "closed": 6}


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
@pytest.mark.parametrize("sort", ["severity_rank", "first_seen_at", "cvss"])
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
            cursor, on = page["next_cursor"], not on
            if cursor is None:
                break
        assert keys == want, first
        # a cursor of the history has no sort value, so the page after it is of the history too
        assert paths[0] == ("periods" if first else "present_rows")
        assert set(paths[1:]) == {"present_rows"}


@requires_opensearch
async def test_a_changed_cursor_is_refused(many: Image) -> None:
    page = await _page(many, sort="cvss", size=1)
    good = _payload(page["next_cursor"])
    assert good["v"] == "Infinity"  # the rows with no score come first
    for change in ({"v": None}, {"v": "x"}, {"v": 1e39}, {"k": 7}, {"k": None}, {"s": "epss"}):
        with pytest.raises(ValueError, match="invalid cursor"):
            await _page(many, sort="cvss", size=1, cursor=_cursor(good | change))
    # values that OpenSearch takes, at the limits of the check
    for sort, value in (("severity_rank", 127), ("first_seen_at", 2**53 - 1), ("cvss", -9e29)):
        cursor = _cursor({"k": "x", "s": sort, "o": "desc", "v": value})
        await _page(many, sort=sort, size=1, cursor=cursor)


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


# --- the end line ---------------------------------------------------------------------------


@requires_opensearch
async def test_a_read_from_the_period_rows_logs_its_steps(checked: Image, lines: list[Any]) -> None:
    await _all_reads(checked, T, AsOfTQuery())
    ends = {e["read"]: e for e in lines if e["event"] == "past-time read"}
    steps = {read: {k for k in e if k.endswith("_ms")} for read, e in ends.items()}
    common = {"total_ms", "loop_block_max_ms", "check_ms", "search_ms"}
    of_rows = {"last_scans_ms", "replay_ms", "decisions_ms", "build_ms", "sla_ms"}
    assert steps == {
        "findings_page": common | of_rows,
        "findings_facets": common | {"triage_ms"},
        "trends_new_findings": common,
        "findings_top_images": common,
    }
    page = ends["findings_page"]
    assert (page["path"], page["log_level"]) == ("periods", "info")
    assert page["rows"] == len((await _page(checked))["data"]) > 0
    assert "history_reason" not in page
