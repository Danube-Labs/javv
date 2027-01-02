"""The findings of the hosts at a past time (issue 1461): the page, the filter counts, the groups
and the top hosts. `test_hosts_route.py` has the list of the hosts at a past time.

The seed has random scan cycles of two scanners, hosts that leave and come back, hosts that nobody
scanned and cycles that did not end. At each time, a model in memory replays the scans up to then,
and each answer must be equal to it. Real OpenSearch.
"""

import asyncio
import random
import uuid
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, NamedTuple

import pytest
import structlog
from opensearchpy import AsyncOpenSearch
from opensearchpy.helpers import async_bulk
from prometheus_client import REGISTRY

from backend.models.envelope import HostEnvelope, HostRun
from backend.query import host_findings, search
from backend.query.host_findings import FACET_FIELDS, PAST_SORTS
from backend.query.hosts import hosts_in_cluster
from backend.services import host_ingest
from backend.services.host_ingest import ingest_host
from os_env import OS_URL, requires_opensearch
from test_findings_route import env as env  # the fixture
from test_host_findings_route import (
    EACH,
    POOLS,
    QUERIES,
    URL,
    _cycle,
    _entries,
    _forget_the_end_of,
    _get,
    _name,
    _one,
    _replay,
    _scan,
    _walk,
    _write,
    assert_answers,
)
from test_host_findings_route import client as client  # the fixture

pytestmark = requires_opensearch

START = datetime.now(UTC).replace(microsecond=0) - timedelta(days=9)
CYCLES = 6


def _at(hours: float) -> datetime:
    return START + timedelta(hours=hours)


def _new_cluster() -> str:
    return f"c-hosts-{uuid.uuid4().hex[:8]}"


def _hosts_at(pushes: list[HostEnvelope | HostRun], t: datetime) -> dict[str, set[str]]:
    """The hosts of the newest cycle that ended up to `t`, and of each later scan."""
    hosts: dict[str, set[str]] = {}
    for scanner in ("trivy", "grype"):
        mine = [p for p in pushes if p.scanner == scanner and p.last_seen_at <= t]
        ended = [p for p in mine if isinstance(p, HostRun)]
        newest = max(ended, key=lambda run: run.scan_order, default=None)
        names = set() if newest is None else {host.host_id for host in newest.hosts}
        after = 0 if newest is None else newest.scan_order
        names |= {p.host_id for p in mine if isinstance(p, HostEnvelope) and p.scan_order >= after}
        if names:
            hosts[scanner] = names
    return hosts


def _model(pushes: list[HostEnvelope | HostRun], t: datetime) -> list[dict[str, Any]]:
    hosts = _hosts_at(pushes, t)
    scans = [p for p in pushes if isinstance(p, HostEnvelope) and p.last_seen_at <= t]
    return [row for row in _replay(scans) if row["host_id"] in hosts.get(row["scanner"], ())]


class World(NamedTuple):
    cluster: str
    pushes: list[HostEnvelope | HostRun]  # in the order of their times


@pytest.fixture(scope="module")
def world() -> World:
    cluster, rng = _new_cluster(), random.Random(14612)
    pushes: list[HostEnvelope | HostRun] = []
    for cycle in range(CYCLES):
        for scanner, order, start in (("trivy", 10, 0.0), ("grype", 11, 0.5)):
            order, at = order + cycle * 10, _at(cycle * 24 + start)
            states = {
                host: rng.choices(
                    ["scanned", "not_scanned", "not_supported", "left"], [6, 1, 1, 2]
                )[0]
                for host in (*POOLS, "g")
            }
            here = {host: state for host, state in states.items() if state != "left"}
            for minute, host in enumerate(h for h, state in here.items() if state == "scanned"):
                # many findings stay the same from scan to scan, and some come back
                seed = random.Random(f"{scanner}{host}{rng.randrange(3)}")
                when = at + timedelta(minutes=minute)
                pushes.append(_scan(cluster, scanner, host, order, when, _entries(seed, 30)))
            if cycle != 3:  # one cycle of each scanner does not end
                pushes.append(_cycle(cluster, scanner, order, at + timedelta(minutes=20), **here))

    async def run() -> None:
        store = AsyncOpenSearch(hosts=[OS_URL])
        await _write(store, *pushes)
        await store.close()

    asyncio.run(run())
    return World(cluster, pushes)


# --- the model against the routes -----------------------------------------------------------

# before the first scan, in a cycle, between two cycles and after the cycle that did not end
TIMES = [_at(hours) for hours in (-1, 0.03, 12, 24.05, 36, 60, 72.55, 84, 108.02, 130)]


@pytest.mark.parametrize("t", TIMES, ids=lambda t: f"{(t - START) / timedelta(hours=1):.2f}h")
async def test_the_answers_at_each_time_are_the_rows_of_the_scans(
    env: Any, world: World, t: datetime
) -> None:
    http = await env[0]()
    model = _model(world.pushes, t)
    assert bool(model) == (t > START)
    at = t.isoformat()
    for query in ({}, {"present": "false"}, {"host_group": ["workers"], "kev": "true"}):
        await assert_answers(http, world.cluster, model, query, as_of=at)


def test_the_times_show_hosts_that_leave_and_come_back(world: World) -> None:
    """Without these, the test above proves less than it says."""
    each = [_hosts_at(world.pushes, t).get("trivy", set()) for t in TIMES]
    changes = list(zip(each, each[1:], strict=False))
    assert any(before - after for before, after in changes)
    left: set[str] = set()
    back: set[str] = set()
    for before, after in changes:
        back |= after & left
        left |= before - after
    assert back


@pytest.mark.parametrize("query", [q for q in QUERIES if "new_within" not in str(q)], ids=str)
async def test_each_filter_works_at_a_past_time(env: Any, world: World, query: Any) -> None:
    http = await env[0]()
    t = _at(84)
    await assert_answers(http, world.cluster, _model(world.pushes, t), query, as_of=t.isoformat())


@pytest.mark.parametrize("order", ["asc", "desc"])
@pytest.mark.parametrize("sort", PAST_SORTS)
async def test_a_walk_has_each_row_one_time_in_order(
    env: Any, world: World, sort: str, order: str
) -> None:
    http = await env[0]()
    at = {"as_of": _at(84).isoformat(), "sort": sort, "order": order}
    pages = await _walk(http, URL, world.cluster, size=40, **at)
    rows = [row for page in pages for row in page["data"]]
    keys = [row["finding_key"] for row in rows]
    assert len(set(keys)) == len(keys) == pages[0]["total"]["value"] > 80
    known = [row[sort] for row in rows if row[sort] is not None]
    assert known == sorted(known, reverse=order == "desc")


# --- a push in work -------------------------------------------------------------------------


class Stopped(ConnectionError):
    pass


def _stop_after(monkeypatch: pytest.MonkeyPatch, rows: int) -> None:
    """A push stops after it wrote its mark and so many rows: new rows and copies first, then the
    updates."""
    real, left, marked = host_ingest.bulk_write_pairs, [rows], []

    async def write(client: Any, pairs: Any, **kw: Any) -> None:
        pairs = list(pairs)
        if "per_request" not in kw:  # the mark of the push, or its record
            if marked:
                raise Stopped
            marked.append(True)
            return await real(client, pairs, **kw)
        await real(client, pairs[: left[0]], **kw)
        stops = len(pairs) > left[0]
        left[0] = max(0, left[0] - len(pairs))
        if stops:
            raise Stopped

    monkeypatch.setattr(host_ingest, "bulk_write_pairs", write)


def _versions(version: str, *names: int) -> list[dict[str, Any]]:
    return [
        entry | {"vuln_id": f"CVE-2026-{n:04d}", "package_version": version, "epss": 0.5}
        for n in names
        for entry in _one()
    ]


OLD, NEW = range(20), range(5, 25)  # 5 findings go, 15 change, and 5 are new
COPIES = 25  # the rows that the push writes first: 5 new ones and 20 copies. Then 20 updates


async def _with_a_push_in_work(
    client: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch, cluster: str, rows: int
) -> list[HostEnvelope | HostRun]:
    """Two hosts and two scanners, and the second scan of one host stops. Gives all pushes."""
    pushes: list[HostEnvelope | HostRun] = [
        *(
            _scan(cluster, scanner, host, 1, _at(0), _versions("1", *OLD))
            for scanner in ("trivy", "grype")
            for host in "ab"
        ),
        # an older change of the same rows: its copies do not count for a later time
        _scan(cluster, "trivy", "a", 2, _at(10), _versions("2", *OLD)),
    ]
    await _write(client, *pushes)
    last = _scan(cluster, "trivy", "a", 3, _at(20), _versions("3", *NEW))
    _stop_after(monkeypatch, rows)
    with pytest.raises(Stopped):
        await ingest_host(client, last)
    monkeypatch.undo()
    await client.indices.refresh(index=f"javv-host-findings-{cluster}-*")
    return [*pushes, last]


@pytest.mark.parametrize("rows", [0, 3, 12, COPIES, COPIES + 1, COPIES + 13, COPIES + 20])
async def test_a_push_in_work_counts_no_finding_two_times(
    env: Any, monkeypatch: pytest.MonkeyPatch, rows: int
) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    pushes = await _with_a_push_in_work(client, monkeypatch, cluster, rows)
    for hours in (5, 15, 19.9):
        model = _model(pushes, _at(hours))
        assert len(model) == 80
        await assert_answers(http, cluster, model, {}, as_of=_at(hours).isoformat())

    # after the start of the push, a read can show a part of its changes. But each finding has one
    # row, and none is missing
    after = {"as_of": _at(21).isoformat()}
    found = []
    for present in ("true", "false"):
        pages = await _walk(http, URL, cluster, size=30, present=present, **after)
        found += [_name(row) for page in pages for row in page["data"]]
    assert len(set(found)) == len(found)
    assert set(found) >= {_name(row) for row in _model(pushes, _at(19))}

    # the scanner sends the scan again
    await _write(client, pushes[-1])
    for hours in (5, 15, 19.9, 20, 21):
        model = _model(pushes, _at(hours))
        await assert_answers(http, cluster, model, {}, as_of=_at(hours).isoformat())


async def test_a_walk_goes_on_while_a_push_ends(env: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    pushes = await _with_a_push_in_work(client, monkeypatch, cluster, COPIES + 5)
    at = {"as_of": _at(15).isoformat(), "size": 30}
    page = await _get(http, URL, cluster, **at)
    await _write(client, pushes[-1], _cycle(cluster, "trivy", 3, _at(20), a="scanned"))
    rows = page["data"]
    while page["next_cursor"]:
        page = await _get(http, URL, cluster, **at, cursor=page["next_cursor"])
        rows += page["data"]
    assert sorted(map(_name, rows)) == sorted(map(_name, _model(pushes, _at(15))))


async def test_each_search_has_the_filter_for_the_cluster(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An index has one cluster, so no answer shows a filter that is missing. And the searches of
    the findings share one PIT: else a push can change the rows between two of them."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _with_a_push_in_work(client, monkeypatch, cluster, COPIES + 1)
    queries: list[Any] = []
    real = client.search

    async def search(**kw: Any) -> Any:
        queries.append(kw["body"]["query"])
        assert "pit" in kw["body"] or "host-scans" in kw["index"]
        return await real(**kw)

    monkeypatch.setattr(client, "search", search)
    for url, params in EACH.items():
        queries.clear()
        await _get(http, url, cluster, **params, as_of=_at(15).isoformat())
        # the cycles, the hosts, the marks, the copies, and the rows: for facets, of each scanner,
        # and for the top hosts, their order and their counts
        assert len(queries) == (6 if url.endswith(("/facets", "/top-hosts")) else 5)
        for query in queries:
            assert query["bool"]["filter"] == [{"term": {"cluster_id": cluster}}]


async def test_a_clock_that_goes_back_counts_no_finding_two_times(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The changes of such a scan count from the start of the newest row, after its own time."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    first = _scan(cluster, "trivy", "a", 1, _at(0), _versions("1", *OLD))
    second = _scan(cluster, "trivy", "a", 2, _at(10), _versions("2", 0, 1, 2))
    await _write(client, first, second)
    back = _scan(cluster, "trivy", "a", 3, _at(5), _versions("3", *OLD))
    _stop_after(monkeypatch, 4)
    with pytest.raises(Stopped):
        await ingest_host(client, back)
    monkeypatch.undo()
    await client.indices.refresh(index=f"javv-host-findings-{cluster}-*")
    page = await _get(http, URL, cluster, as_of=_at(7).isoformat())
    assert page["total"]["value"] == len({_name(row) for row in page["data"]}) == len(OLD)


async def test_pushes_that_stopped_at_different_times_count_no_finding_two_times(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each mark has its own time, and the earliest one of a scanner decides."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    pushes: list[HostEnvelope | HostRun] = [
        _scan(cluster, scanner, host, 1, _at(0), _versions("1", *OLD))
        for scanner in ("trivy", "grype")
        for host in "abc"
    ]
    await _write(client, *pushes)
    # the scans of host `c` are complete, and none of its rows is in question
    pushes.append(_scan(cluster, "trivy", "c", 2, _at(30), _versions("2", *NEW)))
    await _write(client, pushes[-1])
    for scanner, host, hours in (("trivy", "a", 10), ("trivy", "b", 20), ("grype", "a", 15)):
        last = _scan(cluster, scanner, host, 2, _at(hours), _versions("2", *NEW))
        pushes.append(last)
        _stop_after(monkeypatch, COPIES + 7)
        with pytest.raises(Stopped):
            await ingest_host(client, last)
        monkeypatch.undo()
    await client.indices.refresh(index=f"javv-host-findings-{cluster}-*")
    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(host_findings, "log", structlog.wrap_logger(None, processors=[capture]))
    for query in ({}, {"host_id": ["a"]}, {"scanner": "grype"}):
        at = _at(5)
        await assert_answers(http, cluster, _model(pushes, at), query, as_of=at.isoformat())
    # the copies of host `c`, and for the last read those of the other scanner, are not in the list
    sizes = [(line["in_work"], line["copies"]) for line in capture.entries]
    assert (sizes[0], sizes[-1]) == ((2, 60), (1, 20))


async def test_the_limit_is_the_one_of_the_store(env: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """OpenSearch fails a search with one value more than its own limit. Then the answer tells that
    the store is down, and not that pushes are in work."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _with_a_push_in_work(client, monkeypatch, cluster, COPIES + 20)
    index = f"javv-host-findings-{cluster}"
    copy = {
        "kind": "finding",
        "cluster_id": cluster,
        "scanner": "trivy",
        "host_id": "a",
        "present": True,
        "valid_from": _at(10).isoformat(),
        "valid_to": _at(20).isoformat(),
    }
    more = host_findings.MOST_COPIES - 20  # the push has 20
    at = {"cluster_id": cluster, "as_of": _at(15).isoformat()}
    for keys, status in ((range(more), 200), (range(more, more + 1), 503)):
        lines = ({"_index": index, **copy, "finding_key": f"made-up-{n}"} for n in keys)
        await async_bulk(client, lines, chunk_size=10_000, refresh=True)
        r = await http.get(f"{URL}/groups", params={"by": "host_id", **at})
        assert r.status_code == status, r.text
    assert r.headers["Retry-After"] == "5" and "in work" in r.json()["title"]


async def test_too_many_copies_give_no_answer(env: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A filter of OpenSearch takes only so many values. Without all of them, a count is wrong."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _with_a_push_in_work(client, monkeypatch, cluster, COPIES + 1)
    capture = structlog.testing.LogCapture()
    log = structlog.wrap_logger(None, processors=[capture])
    monkeypatch.setattr(host_findings, "log", log)
    monkeypatch.setattr(search, "log", log)  # one refusal is one line, also of a page
    opened = _pits(client, monkeypatch)
    at = {"cluster_id": cluster, "as_of": _at(15).isoformat()}
    for most, status in ((20, 200), (19, 503)):
        monkeypatch.setattr(host_findings, "MOST_COPIES", most)
        for url, params in EACH.items():
            capture.entries.clear()
            before = REGISTRY.get_sample_value("javv_host_past_time_refused_total") or 0
            r = await http.get(url, params=params | at | {"scanner": "trivy"})
            assert r.status_code == status, r.text
            refused = REGISTRY.get_sample_value("javv_host_past_time_refused_total") or 0
            assert refused - before == (status == 503)
            if status == 503:
                assert r.headers["Retry-After"] == "5"
                (line,) = capture.entries
                assert line == {
                    "event": "past-time read of hosts refused",
                    "log_level": "warning",
                    "cluster_id": cluster,
                    "in_work": 1,
                    "most_copies": 19,
                }
    assert not opened
    # of now, each finding has one open row at each step of a push
    assert (await http.get(URL, params={"cluster_id": cluster})).status_code == 200


def _pits(client: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """The PITs that the reads opened and did not delete."""
    pits: set[str] = set()
    create, delete = client.create_pit, client.delete_pit

    async def create_pit(**kw: Any) -> Any:
        opened = await create(**kw)
        pits.add(opened["pit_id"])
        return opened

    async def delete_pit(**kw: Any) -> Any:
        pits.difference_update(kw["body"]["pit_id"])
        return await delete(**kw)

    monkeypatch.setattr(client, "create_pit", create_pit)
    monkeypatch.setattr(client, "delete_pit", delete_pit)
    return pits


@pytest.mark.parametrize("url", EACH)
async def test_a_read_that_fails_leaves_no_search_open(
    env: Any, world: World, monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    login, client = env
    http, pits, real = await login(), _pits(client, monkeypatch), client.search
    params = EACH[url] | {"cluster_id": world.cluster, "as_of": _at(84).isoformat()}
    assert (await http.get(url, params=params | {"size": 500})).status_code == 200
    assert not pits

    async def search(**kw: Any) -> Any:
        if "pit" in kw["body"]:
            raise ConnectionError("the store went away")
        return await real(**kw)

    monkeypatch.setattr(client, "search", search)
    with pytest.raises(ConnectionError):
        await http.get(url, params=params)
    assert not pits


# --- the hosts in the cluster ---------------------------------------------------------------


async def test_a_second_scan_in_a_cycle_does_not_hide_the_host_before_it(
    client: AsyncOpenSearch,
) -> None:
    """The second scan replaces the record of the host, so that record has the later time."""
    cluster = _new_cluster()
    await _write(
        client,
        _scan(cluster, "trivy", "a", 1, _at(0), _one()),
        _cycle(cluster, "trivy", 1, _at(1), a="scanned"),
        _scan(cluster, "trivy", "a", 1, _at(5), _one("curl")),
    )
    for hours, hosts in ((0.5, {}), (2, {"trivy": ["a"]}), (6, {"trivy": ["a"]})):
        assert await hosts_in_cluster(client, cluster, _at(hours)) == hosts


async def test_the_scan_order_decides_which_cycle_is_the_newest_one_at_a_time(
    client: AsyncOpenSearch,
) -> None:
    """The times are in the other direction, and a float64 cannot tell the orders apart."""
    cluster, order = _new_cluster(), 1_750_000_000_000_000_000
    await _write(
        client,
        _cycle(cluster, "trivy", order, _at(10), a="not_scanned"),
        _cycle(cluster, "trivy", order + 1, _at(5), b="not_scanned"),
        _cycle(cluster, "trivy", order + 2, _at(20), c="not_scanned"),
    )
    for hours, host in ((7, "b"), (15, "b"), (20, "c")):
        assert await hosts_in_cluster(client, cluster, _at(hours)) == {"trivy": [host]}


async def test_a_cycle_that_did_not_end_adds_its_scans_from_their_own_time(
    client: AsyncOpenSearch,
) -> None:
    cluster = _new_cluster()
    await _write(
        client,
        _cycle(cluster, "trivy", 1, _at(0), a="not_scanned"),
        _scan(cluster, "trivy", "b", 2, _at(5), _one()),
        _scan(cluster, "trivy", "c", 2, _at(6), _one()),
        _cycle(cluster, "trivy", 2, _at(7), b="scanned", c="scanned", d="not_scanned"),
    )
    await _forget_the_end_of(client, cluster, 2)
    for hours, hosts in ((4, ["a"]), (5.5, ["a", "b"]), (9, ["a", "b", "c"])):
        assert await hosts_in_cluster(client, cluster, _at(hours)) == {"trivy": hosts}


async def test_a_time_before_the_data_gives_an_empty_answer(env: Any, world: World) -> None:
    login, client = env
    http, no_scan = await login(), _new_cluster()
    # a cluster whose hosts nobody scanned has no index for the findings
    await _write(client, _cycle(no_scan, "trivy", 1, _at(0), a="not_supported"))
    for cluster, hours in ((world.cluster, -1), ("c-hosts-none", 1), (no_scan, 1)):
        at = {"as_of": _at(hours).isoformat()}
        page = await _get(http, URL, cluster, **at)
        nothing = {"value": 0, "relation": "eq"}
        assert page == {"data": [], "next_cursor": None, "total": nothing, "package_count": 0}
        facets = await _get(http, f"{URL}/facets", cluster, **at)
        assert facets == {"facets": {field: [] for field in FACET_FIELDS}}
        groups = await _get(http, f"{URL}/groups", cluster, by="cve_id", **at)
        assert groups == {"data": [], "next_cursor": None}
        assert await _get(http, f"{URL}/top-hosts", cluster, **at) == {"hosts": []}


# --- what a past time does not have ---------------------------------------------------------


@pytest.mark.parametrize("url", EACH)
@pytest.mark.parametrize("new", [{"new_within_days": 7}, {"new_within_seconds": 3600}], ids=str)
async def test_new_in_range_gets_422(env: Any, world: World, url: str, new: Any) -> None:
    http = await env[0]()
    at = {"cluster_id": world.cluster, "as_of": _at(84).isoformat()}
    r = await http.get(url, params=EACH[url] | at | new)
    assert r.status_code == 422 and "past as_of" in r.text


async def test_epss_is_empty_and_gives_no_order(env: Any, world: World) -> None:
    """The open rows count at a past time too, and they hold the value of now."""
    http = await env[0]()
    now = (await _get(http, URL, world.cluster, size=500))["data"]
    assert any(row["epss"] is not None for row in now)
    at = {"as_of": _at(130).isoformat()}
    past = (await _get(http, URL, world.cluster, size=500, **at))["data"]
    assert {row["finding_key"] for row in past} & {row["finding_key"] for row in now}
    assert past[0].keys() == now[0].keys() and {row["epss"] for row in past} == {None}
    r = await http.get(URL, params={"cluster_id": world.cluster, "sort": "epss", **at})
    assert r.status_code == 422


async def test_a_cursor_belongs_to_its_time(env: Any, world: World) -> None:
    http = await env[0]()
    t = _at(84)
    at, later = t.isoformat(), _at(100).isoformat()
    of_then = (await _get(http, URL, world.cluster, size=1, as_of=at))["next_cursor"]
    of_now = (await _get(http, URL, world.cluster, size=1))["next_cursor"]
    for cursor, as_of in ((of_then, later), (of_then, "now"), (of_now, at)):
        params = {"cluster_id": world.cluster, "cursor": cursor, "as_of": as_of}
        assert (await http.get(URL, params=params)).status_code == 422
    # the same moment in another time zone
    there = t.astimezone(timezone(timedelta(hours=2))).isoformat()
    page = await _get(http, URL, world.cluster, size=1, as_of=there, cursor=of_then)
    assert len(page["data"]) == 1
    closed = await http.post("/api/v1/cursors/close", json={"cursor": page["next_cursor"]})
    assert closed.status_code == 204


# --- the log --------------------------------------------------------------------------------


async def test_each_read_logs_its_time_its_size_and_its_steps(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _with_a_push_in_work(client, monkeypatch, cluster, COPIES + 1)
    capture = structlog.testing.LogCapture()
    log = structlog.wrap_logger(None, processors=[capture])
    monkeypatch.setattr(host_findings, "log", log)
    at = {"as_of": _at(15).isoformat()}
    await _get(http, URL, cluster, q="openss", **at)
    await _get(http, f"{URL}/facets", cluster, fields="host_id", **at)
    await _get(http, f"{URL}/groups", cluster, by="host_id", **at)
    page, facets, groups = capture.entries
    assert [e["read"] for e in capture.entries] == ["host_page", "host_facets", "host_groups"]
    assert (page["rows"], facets["values"], groups["groups"]) == (80, 2, 2)
    for entry in capture.entries:
        same = ("event", "log_level", "cluster_id", "as_of", "hosts", "in_work", "copies")
        want = ("past-time read", "info", cluster, at["as_of"], 2, 1, 20)
        assert tuple(entry[f] for f in same) == want
        steps = {k for k in entry if k.endswith("_ms")}
        assert steps == {"total_ms", "hosts_ms", "open_ms", "in_work_ms", "search_ms"}
        assert "openss" not in str(entry)  # no value of a filter
    # the copies of the scan before the push do not go into the limit
    await _get(http, URL, cluster, as_of=_at(5).isoformat())
    assert (capture.entries[-1]["in_work"], capture.entries[-1]["copies"]) == (1, 0)
