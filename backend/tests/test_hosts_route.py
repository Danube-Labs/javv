"""The list of the hosts, its filter counts and the scans of one host, now and at a past time
(issue 1461).

The seed has random scan cycles of two scanners. From scan to scan, a host gets another kernel, node
pool or restart mark. Hosts leave, nobody scans them, and some cycles do not end. A model in memory
takes the values from the pushes only, and each answer must be equal to it. Real OpenSearch.
"""

import asyncio
import random
from collections import defaultdict
from collections.abc import Callable
from dataclasses import fields
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

import httpx
import pytest
import structlog
from opensearchpy import AsyncOpenSearch

from backend.jobs.staleness import StalenessTimers, write_staleness_timers
from backend.models.envelope import HostEnvelope, HostRun
from backend.query import host_findings, host_list, hosts
from backend.query.host_list import (
    LIST_FACET_FIELDS,
    LIST_SEARCHABLE_FACETS,
    LIST_SORTS,
    SCAN_FIELDS,
    HostListFilters,
)
from backend.query.ingest_failures import encode_cursor
from backend.services.host_ingest import ingest_host
from os_env import OS_URL, requires_opensearch
from test_findings_route import env as env  # the fixture
from test_host_findings_route import (
    SHORT,
    _cycle,
    _entries,
    _forget_the_end_of,
    _get,
    _one,
    _replay,
    _scan,
    _walk,
    _write,
)
from test_host_findings_route import client as client  # the fixture
from test_hosts_at_a_past_time import (
    COPIES,
    OLD,
    _hosts_at,
    _new_cluster,
    _pits,
    _with_a_push_in_work,
)
from test_hosts_at_a_past_time import _at as _past

pytestmark = requires_opensearch

URL = "/api/v1/hosts"
# the last cycle is half a day old. The limit for `stale` is 3 days, in the middle of two cycles
START = datetime.now(UTC).replace(microsecond=0) - timedelta(days=5, hours=12)
NOW = START + timedelta(days=5, hours=12)
HOSTS = ("node-a", "node-b", "node-c", "node-d", "node-e", "node-f", "node-g", "node-h")
Push = HostEnvelope | HostRun
SEED = 9  # `test_the_seed_has_each_hard_case` tells when another one is necessary


def _at(hours: float) -> datetime:
    return START + timedelta(hours=hours)


def _system(rng: random.Random) -> dict[str, Any]:
    return {
        "host_group": rng.choice(["workers", "gpu", "GPU-large", None]),
        "os": rng.choice(["Ubuntu 24.04", "Debian 12"]),
        "kernel": rng.choice(["6.8.0-40", "6.8.0-45", "6.12.1"]),
    }


def _with(push: HostEnvelope, **values: Any) -> HostEnvelope:
    return HostEnvelope.model_validate(push.model_dump() | values)


def _end(push: HostRun, **hosts: dict[str, Any]) -> HostRun:
    """`push` with these values for its hosts."""
    listed = [host.model_dump() | hosts.get(host.host_id, {}) for host in push.hosts]
    return HostRun.model_validate(push.model_dump() | {"hosts": listed})


class World(NamedTuple):
    cluster: str
    pushes: list[Push]  # in the order of their times


def _pushes(cluster: str, rng: random.Random) -> list[Push]:
    pushes: list[Push] = []
    for cycle in range(6):
        for scanner, order, start in (("trivy", 10, 0.0), ("grype", 11, 0.5)):
            order, at = order + cycle * 10, _at(cycle * 24 + start)
            states = {
                host: rng.choices(
                    ["scanned", "not_scanned", "not_supported", "left"], [5, 2, 1, 1]
                )[0]
                for host in HOSTS[:-1]
            }
            # nobody ever scans the last one, and `grype` does not know it
            states |= {HOSTS[-1]: "not_supported"} if scanner == "trivy" else {}
            here = {host: state for host, state in states.items() if state != "left"}
            for minute, host in enumerate(h for h, state in here.items() if state == "scanned"):
                scan = _scan(
                    cluster, scanner, host, order, at + timedelta(minutes=minute), _entries(rng, 12)
                )
                restart = rng.choice([True, False, None])
                pushes.append(_with(scan, **_system(rng), restart_needed=restart))
            # `trivy` does not end its last cycle, so many hosts have two records that count
            if (scanner, cycle) not in {("trivy", 3), ("grype", 2), ("trivy", 5)}:
                end = _cycle(cluster, scanner, order, at + timedelta(minutes=20), **here)
                # some scanners send no system for a host that they did not scan
                known = {h: _system(rng) for h in here if rng.random() < 0.5}
                pushes.append(_end(end, **known))
    return pushes


@pytest.fixture(scope="module")
def world() -> World:
    cluster = _new_cluster()
    pushes = _pushes(cluster, random.Random(SEED))

    async def run() -> None:
        store = AsyncOpenSearch(hosts=[OS_URL])
        await _write(store, *pushes)
        await store.close()

    asyncio.run(run())
    return World(cluster, pushes)


# --- the model ------------------------------------------------------------------------------


def _records(pushes: list[Push], scanner: str, host: str, t: datetime) -> list[dict[str, Any]]:
    """The newest record of a host, then its last scan. One record is the two of them for most."""
    scans = [
        p
        for p in pushes
        if isinstance(p, HostEnvelope) and (p.scanner, p.host_id) == (scanner, host)
    ]
    scans = sorted((p for p in scans if p.last_seen_at <= t), key=lambda p: p.scan_order)
    ended = [p for p in pushes if isinstance(p, HostRun) and p.scanner == scanner]
    newest = max(
        (p for p in ended if p.last_seen_at <= t), key=lambda p: p.scan_order, default=None
    )
    values = ("host_group", "os", "kernel", "restart_needed")
    last = []
    if scans:
        last = [{v: getattr(scans[-1], v) for v in values} | {"time": scans[-1].last_seen_at}]
        last[0] |= {"state": "scanned", "reason": None}
    if newest is None or (scans and scans[-1].scan_order >= newest.scan_order):
        return last
    (entry,) = (entry for entry in newest.hosts if entry.host_id == host)
    return [
        entry.model_dump() | {"time": newest.last_seen_at, "restart_needed": None},
        *last,
    ]


def _counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts = dict.fromkeys(SHORT.values(), 0)
    for row in rows:
        counts[SHORT[row["severity"]]] += 1
    return counts | {
        "total": len(rows),
        "fixable": sum(row["fixable"] for row in rows),
        "package_count": sum(row["package_count"] for row in rows),
    }


def model_of(pushes: list[Push], t: datetime, *, days: float = 3) -> list[dict[str, Any]]:
    """Each host in the cluster at `t`, as the answer must have it."""
    scans = [p for p in pushes if isinstance(p, HostEnvelope) and p.last_seen_at <= t]
    rows: dict[tuple[str, str], list[Any]] = defaultdict(list)
    for row in _replay(scans):
        if row["present"]:
            rows[row["host_id"], row["scanner"]].append(row)
    of_host: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(dict)
    for scanner, names in _hosts_at(pushes, t).items():
        for name in names:
            of_host[name][scanner] = _records(pushes, scanner, name, t)
    model = []
    for name, scanners in of_host.items():
        records = sorted(
            (r for mine in scanners.values() for r in mine), key=lambda r: r["time"], reverse=True
        )
        newest = {
            field: next((r[field] for r in records if r[field]), None)
            for field in ("host_group", "os", "kernel")
        }
        marks = [r["restart_needed"] for r in records if r["kernel"] == newest["kernel"]]
        last = {
            s: [r["time"] for r in mine if r["state"] == "scanned"] for s, mine in scanners.items()
        }
        model.append(
            {
                "host_id": name,
                **newest,
                "restart_needed": next((mark for mark in marks if mark is not None), None),
                "last_scan_at": max((times[0] for times in last.values() if times), default=None),
                "by_scanner": {
                    scanner: {
                        "state": mine[0]["state"],
                        "reason": mine[0]["reason"],
                        "last_scan_at": last[scanner][0] if last[scanner] else None,
                        "stale": t - last[scanner][0] > timedelta(days=days)
                        if last[scanner]
                        else None,
                        "counts": _counts(rows[name, scanner]) if last[scanner] else None,
                    }
                    for scanner, mine in scanners.items()
                },
            }
        )
    return sorted(model, key=lambda host: host["host_id"])


def _of_scanner(host: dict[str, Any], query: dict[str, Any]) -> dict[str, Any] | None:
    """The host with the chosen scanners only, or `None` when they do not know it."""
    parts = {
        scanner: part
        for scanner, part in host["by_scanner"].items()
        if query.get("scanner") in (None, scanner) and query.get("exclude_scanner") != scanner
    }
    times = [part["last_scan_at"] for part in parts.values() if part["last_scan_at"]]
    return host | {"by_scanner": parts, "last_scan_at": max(times, default=None)} if parts else None


def _has(host: dict[str, Any], field: str) -> dict[str, Any]:
    """The value of each scanner."""
    if field == "scanner":
        return {scanner: scanner for scanner in host["by_scanner"]}
    if field in ("state", "stale"):
        return {scanner: part[field] for scanner, part in host["by_scanner"].items()}
    return dict.fromkeys(host["by_scanner"], host[field])


def _text(value: Any) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def _matches(host: dict[str, Any], query: dict[str, Any]) -> bool:
    for name, want in query.items():
        if want is None or name in ("scanner", "exclude_scanner"):
            continue
        if name == "q":
            words = [host[f] or "" for f in ("host_id", "host_group", "os", "kernel")]
            good = any(want.lower() in word.lower() for word in words)
        else:
            mine = {_text(v) for v in _has(host, name.removeprefix("exclude_")).values()}
            found = bool(mine & set(want if isinstance(want, list) else [want]))
            good = found != name.startswith("exclude_")
        if not good:
            return False
    return True


def _plain(host: dict[str, Any]) -> dict[str, Any]:
    """An answer with times and not texts."""

    def time(value: str | None) -> datetime | None:
        return None if value is None else datetime.fromisoformat(value)

    parts = {
        s: p | {"last_scan_at": time(p["last_scan_at"])} for s, p in host["by_scanner"].items()
    }
    return host | {"last_scan_at": time(host["last_scan_at"]), "by_scanner": parts}


def _severity(host: dict[str, Any]) -> tuple[int, ...]:
    """The rank. A host with other findings only comes before one with none."""
    counts = [part["counts"] for part in host["by_scanner"].values() if part["counts"]]
    of_all = [sum(c[bucket] for c in counts) for bucket in ("crit", "high", "med", "low")]
    return (*of_all, int(any(c["total"] for c in counts)))


def _sorted(model: list[dict[str, Any]], sort: str, order: str) -> list[dict[str, Any]]:
    value: Callable[[Any], Any] = _severity if sort == "severity" else lambda host: host[sort]
    down = order == "desc"
    known = sorted((h for h in model if value(h) is not None), key=lambda h: h["host_id"])
    known.sort(key=value, reverse=down)
    return known + [h for h in model if value(h) is None]


async def assert_list(
    http: httpx.AsyncClient, cluster: str, model: list[dict[str, Any]], query: Any, **at: str
) -> None:
    """The list and its filter counts give the hosts of `model` that `query` keeps."""
    chosen = [h for host in model if (h := _of_scanner(host, query)) is not None]
    want = [host for host in chosen if _matches(host, query)]
    for sort in LIST_SORTS:
        for order in ("asc", "desc"):
            page = await _get(http, URL, cluster, **query, sort=sort, order=order, **at)
            assert page["total"] == len(want)
            assert [_plain(h) for h in page["hosts"]] == _sorted(want, sort, order), (sort, order)
    facets = (await _get(http, f"{URL}/facets", cluster, **query, **at))["facets"]
    assert set(facets) == set(LIST_FACET_FIELDS)
    for field, values in facets.items():
        free = {field: None, f"exclude_{field}": None} if field in LIST_SEARCHABLE_FACETS else {}
        under = [host for host in chosen if _matches(host, query | free)]
        assert values == _values(under, field), field


def _values(under: list[dict[str, Any]], field: str) -> list[dict[str, Any]]:
    known: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for host in under:
        for scanner, value in _has(host, field).items():
            if value is not None:
                known[_text(value)][scanner].append(host["host_id"])
    each = [
        {
            "key": value,
            "count": len({name for names in of.values() for name in names}),
            "by_scanner": {scanner: len(names) for scanner, names in of.items()},
        }
        for value, of in known.items()
    ]
    return sorted(each, key=lambda row: (-row["count"], row["key"]))


# --- the model against the routes -----------------------------------------------------------

CASES: dict[str, Any] = {
    "host_id": ["node-a", "node-h"],
    "host_group": ["gpu", "workers"],
    "os": ["Debian 12"],
    "kernel": ["6.8.0-40", "6.12.1"],
    "state": ["not_scanned", "not_supported"],
    "scanner": "grype",
    "stale": "true",
    "restart_needed": "true",
    "q": "gPu",
}
CASES |= {f"exclude_{name}": value for name, value in CASES.items() if isinstance(value, list)}
CASES |= {"exclude_scanner": "grype"}
QUERIES: list[dict[str, Any]] = [
    {},
    *({name: value} for name, value in CASES.items()),
    {"stale": "false"},
    {"restart_needed": "false"},
    {"q": "6.8"},
    {"q": "debian"},
    {"q": "NODE-B"},
    {"scanner": "trivy", "state": ["scanned"], "stale": "false"},
    {"host_group": ["gpu"], "exclude_kernel": ["6.12.1"], "q": "node"},
]


def test_each_filter_has_a_case() -> None:
    assert set(CASES) == {f.name for f in fields(HostListFilters)}


@pytest.mark.parametrize("query", QUERIES, ids=str)
async def test_the_list_now_has_the_hosts_of_the_scans(env: Any, world: World, query: Any) -> None:
    http = await env[0]()
    await assert_list(http, world.cluster, model_of(world.pushes, NOW), query)


# before the first scan, in a cycle, between two cycles, and after the ones that did not end
@pytest.mark.parametrize("hours", [-1, 0.03, 0.4, 12, 24.05, 36, 60, 72.55, 84, 108.02, 130])
async def test_the_list_at_a_past_time_has_the_hosts_of_then(
    env: Any, world: World, hours: float
) -> None:
    http = await env[0]()
    model = model_of(world.pushes, _at(hours))
    assert bool(model) == (hours > 0)
    for query in ({}, {"kernel": ["6.8.0-45"]}, {"scanner": "trivy", "stale": "true"}):
        await assert_list(http, world.cluster, model, query, as_of=_at(hours).isoformat())


def test_the_seed_has_each_hard_case(world: World) -> None:
    """Without these, the tests above prove less than they say."""
    model = model_of(world.pushes, NOW)
    parts = [part for host in model for part in host["by_scanner"].values()]
    assert {part["state"] for part in parts} == {"scanned", "not_scanned", "not_supported"}
    assert {part["stale"] for part in parts} == {True, False, None}
    # a host with no scan now, and with the counts of an old one
    assert any(part["state"] != "scanned" and part["counts"] for part in parts)
    # the scanners know different kernels of a host, and the older one has the other kernel
    kernels = [
        {_records(world.pushes, s, host["host_id"], NOW)[0]["kernel"] for s in host["by_scanner"]}
        for host in model
    ]
    assert any(len(of_host - {None}) == 2 for of_host in kernels)
    assert {host["restart_needed"] for host in model} >= {True, None}


async def test_a_record_of_the_last_cycle_does_not_count_beside_a_later_scan(env: Any) -> None:
    """The reason why the backend compares the records: a search finds the two."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    old = {"kernel": "6.8.0-40", "os": "Ubuntu", "host_group": "blue"}
    new = {"kernel": "6.8.0-45", "os": "Debian", "host_group": "green"}
    await _write(
        client,
        _with(_scan(cluster, "trivy", "a", 1, _at(0), _one()), **old, restart_needed=True),
        _cycle(cluster, "trivy", 1, _at(1), a="scanned", b="not_scanned"),
        _with(_scan(cluster, "trivy", "a", 2, _at(6), _one()), **new, restart_needed=False),
        _with(_scan(cluster, "trivy", "b", 2, _at(6), _one()), **new),
    )
    for field, value in old.items():
        page = await _get(http, URL, cluster, **{field: value})
        assert (page["hosts"], page["total"]) == ([], 0), field
    assert (await _get(http, URL, cluster, state="not_scanned"))["total"] == 0
    facets = (await _get(http, f"{URL}/facets", cluster))["facets"]
    for field, value in new.items():
        assert facets[field] == [{"key": value, "count": 2, "by_scanner": {"trivy": 2}}]


async def test_a_host_that_started_again_loses_the_restart_mark_of_the_old_kernel(env: Any) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    scan = _scan(cluster, "trivy", "a", 1, _at(0), _one())
    scan = _with(scan, kernel="6.8.0-40", os="Ubuntu", restart_needed=True, host_group="blue")
    end = _cycle(cluster, "trivy", 2, _at(6), a="not_scanned")
    await _write(client, scan, _end(end, a={"kernel": "6.8.0-45"}))
    (host,) = (await _get(http, URL, cluster))["hosts"]
    assert (host["kernel"], host["restart_needed"]) == ("6.8.0-45", None)
    # the record with the new kernel does not tell these two
    assert (host["os"], host["host_group"]) == ("Ubuntu", "blue")


async def test_a_record_with_no_mark_or_kernel_does_not_hide_the_ones_of_a_scan(env: Any) -> None:
    """The end of a cycle has no restart mark. With `grype` always after `trivy`, no host would show
    its mark."""
    login, client = env
    http = await login()
    for known in ({"kernel": "6.8.0-40"}, {"os": "Ubuntu"}):
        cluster = _new_cluster()
        scan = _scan(cluster, "trivy", "a", 1, _at(0), _one())
        end = _cycle(cluster, "grype", 1, _at(6), a="not_supported")
        await _write(
            client,
            _with(scan, kernel="6.8.0-40", os="Ubuntu", restart_needed=True),
            _end(end, a=known),
        )
        (host,) = (await _get(http, URL, cluster, restart_needed="true"))["hosts"]
        assert (host["kernel"], host["os"]) == ("6.8.0-40", "Ubuntu")


async def test_in_one_scanner_the_scan_order_decides_and_not_the_time(env: Any) -> None:
    """The clock of the scanner went back between the two."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    end = _cycle(cluster, "trivy", 2, _at(4), a="not_scanned")
    await _write(
        client,
        _with(_scan(cluster, "trivy", "a", 1, _at(5), _one()), kernel="old"),
        _end(end, a={"kernel": "new"}),
    )
    (host,) = (await _get(http, URL, cluster))["hosts"]
    assert (host["by_scanner"]["trivy"]["state"], host["kernel"]) == ("not_scanned", "new")


async def test_a_host_has_no_counts_before_its_first_scan_and_0_after_a_clean_one(env: Any) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _write(
        client,
        _scan(cluster, "trivy", "clean", 1, _at(0), []),
        _cycle(cluster, "trivy", 1, _at(1), clean="scanned", old="not_supported", lost="scanned"),
    )
    for at in ({}, {"as_of": _at(2).isoformat()}):
        found = {
            h["host_id"]: h["by_scanner"]["trivy"]
            for h in (await _get(http, URL, cluster, **at))["hosts"]
        }
        assert found["clean"]["counts"] == _counts([])
        for name, state, reason in (
            ("old", "not_supported", "a_reason"),
            ("lost", "not_scanned", "push_missing"),  # the scanner said that it scanned this one
        ):
            want = {"state": state, "reason": reason, "last_scan_at": None, "stale": None}
            assert found[name] == want | {"counts": None}


async def test_a_clean_host_keeps_its_0_when_nobody_scans_it_again(env: Any) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _write(
        client,
        _scan(cluster, "trivy", "a", 1, _at(1), []),
        _cycle(cluster, "trivy", 2, _at(6), a="not_scanned"),
    )
    (host,) = (await _get(http, URL, cluster))["hosts"]
    part = _plain(host)["by_scanner"]["trivy"]
    assert (part["state"], part["last_scan_at"]) == ("not_scanned", _at(1))
    assert part["counts"] == _counts([])


async def test_the_retention_deletes_the_last_scan_and_not_the_counts(env: Any) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _write(
        client,
        _scan(cluster, "trivy", "a", 1, _at(0), _one()),
        _cycle(cluster, "trivy", 2, _at(6), a="not_scanned"),
    )
    body = {"query": {"term": {"state": "scanned"}}}
    records = f"javv-host-scans-{cluster}-*"
    await client.delete_by_query(index=records, body=body, params={"refresh": "true"})
    (host,) = (await _get(http, URL, cluster))["hosts"]
    part = host["by_scanner"]["trivy"]
    assert (part["last_scan_at"], part["stale"], part["counts"]["total"]) == (None, None, 1)
    # with no record, JAVV does not know that a host with no finding had a clean scan
    await ingest_host(client, _scan(cluster, "trivy", "a", 3, _at(9), []))
    await _write(client, _cycle(cluster, "trivy", 4, _at(12), a="not_scanned"))
    await client.delete_by_query(index=records, body=body, params={"refresh": "true"})
    (host,) = (await _get(http, URL, cluster))["hosts"]
    assert host["by_scanner"]["trivy"]["counts"] is None


async def test_a_second_scan_in_a_cycle_does_not_give_its_time_to_the_past(env: Any) -> None:
    """It replaces the record of the first scan, so JAVV knows no earlier time. The counts come from
    the rows, and they know it."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    first = _with(_scan(cluster, "trivy", "a", 2, _at(5), _one()), kernel="6.8.0-40", os="Ubuntu")
    again = _with(_scan(cluster, "trivy", "a", 2, _at(9), []), kernel="6.8.0-45", os="Ubuntu")
    await _write(
        client,
        _with(_scan(cluster, "trivy", "a", 1, _at(0), _one()), kernel="6.8.0-31", os="Ubuntu"),
        first,
        _cycle(cluster, "trivy", 2, _at(6), a="scanned"),
        again,
    )
    for hours, scan, kernel, total in ((7, 0, "6.8.0-31", 1), (10, 9, "6.8.0-45", 0)):
        (host,) = (await _get(http, URL, cluster, as_of=_at(hours).isoformat()))["hosts"]
        part = _plain(host)["by_scanner"]["trivy"]
        assert (part["state"], part["last_scan_at"]) == ("scanned", _at(scan))
        assert (host["kernel"], part["counts"]["total"]) == (kernel, total)

    # with no older scan and no finding, JAVV does not know if the first scan was clean
    cluster = _new_cluster()
    await _write(
        client,
        _scan(cluster, "trivy", "a", 1, _at(5), []),
        _cycle(cluster, "trivy", 1, _at(6), a="scanned"),
        _scan(cluster, "trivy", "a", 1, _at(9), _one()),
    )
    (host,) = (await _get(http, URL, cluster, as_of=_at(7).isoformat()))["hosts"]
    part = host["by_scanner"]["trivy"]
    assert (part["state"], part["last_scan_at"], part["counts"]) == ("scanned", None, None)


async def test_a_host_does_not_look_clean_before_its_first_scan(env: Any) -> None:
    """Its scan arrives after the end of the cycle, and replaces the record of a host with no
    scan."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _write(client, _cycle(cluster, "trivy", 1, _at(6), a="not_scanned"))
    for push in (None, _scan(cluster, "trivy", "a", 1, _at(9), _one())):
        if push is not None:
            await _write(client, push)
        (host,) = (await _get(http, URL, cluster, as_of=_at(7).isoformat()))["hosts"]
        part = host["by_scanner"]["trivy"]
        assert (part["last_scan_at"], part["counts"]) == (None, None)


async def test_a_late_scan_gives_no_counts_and_no_time(env: Any) -> None:
    """A newer scan came before it, so its findings never counted."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _write(client, _scan(cluster, "trivy", "a", 5, _at(5), _one()))
    await _write(client, _scan(cluster, "trivy", "a", 4, _at(4), _one()))

    async def part(hours: float) -> dict[str, Any]:
        (host,) = (await _get(http, URL, cluster, as_of=_at(hours).isoformat()))["hosts"]
        return _plain(host)["by_scanner"]["trivy"]

    late = await part(4.5)
    assert (late["last_scan_at"], late["counts"]) == (None, None)
    await _write(client, _scan(cluster, "trivy", "b", 1, _at(1), _one()))
    await _write(client, _cycle(cluster, "trivy", 6, _at(6), a="not_scanned"))
    after = await part(7)
    assert (after["last_scan_at"], after["counts"]["total"]) == (_at(5), 1)
    scans = (await _get(http, f"{URL}/scans", cluster, host_id="a", scanner="trivy"))["data"]
    assert [row["applied"] for row in scans] == [None, True, False]


async def test_a_host_with_two_records_in_one_cycle_shows_its_scan(env: Any) -> None:
    """The index can roll over between them."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _write(client, _cycle(cluster, "trivy", 1, _at(1), a="scanned"))
    await client.indices.rollover(alias=f"javv-host-scans-{cluster}", body={})
    await _write(client, _scan(cluster, "trivy", "a", 1, _at(0), _one()))
    page = await _get(http, URL, cluster)
    part = page["hosts"][0]["by_scanner"]["trivy"]
    assert (page["total"], part["state"], part["reason"]) == (1, "scanned", None)


@pytest.mark.parametrize("scan_first", [True, False])
async def test_the_order_of_two_records_in_one_cycle_does_not_count(
    env: Any, scan_first: bool
) -> None:
    """A scan counts more than no scan. Of two scans, the newer one counts."""
    login, client = env
    http, cluster = await login(), _new_cluster()
    scan = _with(_scan(cluster, "trivy", "a", 1, _at(0), _one()), kernel="first")
    other: Push = _cycle(cluster, "trivy", 1, _at(0), a="not_scanned")
    if scan_first:
        # without the end of a cycle, a record of no scan does not count at all
        await _write(client, scan, _cycle(cluster, "trivy", 1, _at(0), a="scanned"))
        await client.indices.rollover(alias=f"javv-host-scans-{cluster}", body={})
        body = {"query": {"term": {"kind": "host"}}}
        found = await client.search(index=f"javv-host-scans-{cluster}-*", body=body)
        (hit,) = found["hits"]["hits"]
        later = {"state": "not_scanned", "reason": "a", "ingested_at": "2099-01-01T00:00:00Z"}
        record = hit["_source"] | later
        alias = f"javv-host-scans-{cluster}"
        await client.index(index=alias, body=record, params={"refresh": "true"})
    else:
        await _write(client, other)
        await client.indices.rollover(alias=f"javv-host-scans-{cluster}", body={})
        await _write(client, scan)
    page = await _get(http, URL, cluster)
    assert page["hosts"][0]["by_scanner"]["trivy"]["state"] == "scanned"
    # the walk has the two records, also when each page ends between them
    pages = await _walk(http, f"{URL}/scans", cluster, host_id="a", size=1)
    states = [row["state"] for page in pages for row in page["data"]]
    assert (
        sorted(states) == ["not_scanned", "scanned"] and len(states) == pages[0]["total"]["value"]
    )
    await client.indices.rollover(alias=f"javv-host-scans-{cluster}", body={})
    await _write(client, _with(scan, kernel="second"))
    assert (await _get(http, URL, cluster))["hosts"][0]["kernel"] == "second"


async def test_a_scanner_that_ends_no_cycle_has_one_record_for_each_host(env: Any) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    scans = [_scan(cluster, "trivy", "a", n, _at(n), _one()) for n in range(1, 6)]
    await _write(client, *(_with(s, kernel=f"6.{n}", os="Ubuntu") for n, s in enumerate(scans)))
    facets = (await _get(http, f"{URL}/facets", cluster, fields="kernel"))["facets"]
    assert facets == {"kernel": [{"key": "6.4", "count": 1, "by_scanner": {"trivy": 1}}]}
    await _write(client, _cycle(cluster, "trivy", 5, _at(6), a="scanned"))
    await _forget_the_end_of(client, cluster, 5)
    assert (await _get(http, URL, cluster, kernel="6.4"))["total"] == 1


async def test_stale_takes_the_timer_of_the_cluster(env: Any) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _write(client, _scan(cluster, "trivy", "a", 1, NOW - timedelta(days=2), _one()))

    async def stale(**at: str) -> Any:
        return (await _get(http, URL, cluster, **at))["hosts"][0]["by_scanner"]["trivy"]["stale"]

    assert await stale() is False
    timers = StalenessTimers(freshness_days=1, scanner_down_days=7)
    await write_staleness_timers(client, timers, updated_by="test", cluster_id=cluster)
    assert await stale() is True
    # at a past time, the age is the one of then
    assert await stale(as_of=(NOW - timedelta(days=1.5)).isoformat()) is False


@pytest.mark.parametrize("sort", ["severity", "host_id"])
async def test_a_push_in_work_counts_no_finding_two_times(
    env: Any, monkeypatch: pytest.MonkeyPatch, sort: str
) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _with_a_push_in_work(client, monkeypatch, cluster, COPIES + 5)
    at = {"cluster_id": cluster, "as_of": _past(15).isoformat(), "sort": sort}
    hosts = (await http.get(URL, params=at)).json()["hosts"]
    counts = [part["counts"]["total"] for host in hosts for part in host["by_scanner"].values()]
    assert counts == [len(OLD)] * 4
    monkeypatch.setattr(host_findings, "MOST_COPIES", len(OLD) - 1)
    r = await http.get(URL, params=at)
    assert (r.status_code, r.headers["Retry-After"]) == (503, "5")


# --- pages, and more hosts than one answer holds --------------------------------------------


@pytest.mark.parametrize("sort", LIST_SORTS)
async def test_the_pages_have_each_host_one_time(env: Any, world: World, sort: str) -> None:
    http = await env[0]()
    want = _sorted(model_of(world.pushes, NOW), sort, "desc")
    found = []
    for offset in range(0, len(want) + 3, 3):
        page = await _get(http, URL, world.cluster, sort=sort, size=3, offset=offset)
        assert page["total"] == len(want)
        found += page["hosts"]
    assert [_plain(host) for host in found] == want


async def test_the_list_counts_the_findings_of_its_page_only(
    env: Any, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the counts of all hosts, the answer is correct, and grows with the cluster."""
    login, client = env
    http, sizes, real = await login(), [], client.search

    async def search(**kw: Any) -> Any:
        found = await real(**kw)
        of_hosts = found.get("aggregations", {}).get("hosts", {}).get("buckets", [])
        sizes.extend([len(of_hosts)] if of_hosts and "by_scanner" in of_hosts[0] else [])
        return found

    monkeypatch.setattr(client, "search", search)
    for sort in LIST_SORTS:
        await _get(http, URL, world.cluster, sort=sort, size=2)
    # a host that nobody scanned has no findings to count
    assert len(sizes) == len(LIST_SORTS) and max(sizes) == 2


@pytest.mark.parametrize("url", [URL, f"{URL}/findings/top-hosts"])
async def test_a_push_between_the_order_and_the_counts_changes_neither(
    env: Any, monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    login, client = env
    http, cluster, real = await login(), _new_cluster(), client.search
    critical = [e | {"severity": "Critical"} for e in _one()]
    await _write(
        client,
        _scan(cluster, "trivy", "a", 1, _at(0), critical),
        _scan(cluster, "trivy", "b", 1, _at(0), _one()),
    )
    before = await _get(http, url, cluster)

    pushes = [_scan(cluster, "trivy", "a", 2, _at(1), [])]

    async def search(**kw: Any) -> Any:
        found = await real(**kw)
        if pushes and "shard_size" in str(kw["body"]):  # the order
            await _write(client, pushes.pop())
        return found

    monkeypatch.setattr(client, "search", search)
    pits = _pits(client, monkeypatch)
    assert await _get(http, url, cluster) == before
    assert await _get(http, url, cluster) != before
    assert not pits


async def test_a_field_that_comes_many_times_counts_one_time(
    env: Any, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The backend counts the hosts itself, and each time holds all other requests."""
    counted: list[str] = []
    real = host_list._count

    def count(found: Any, field: str) -> Any:
        counted.append(field)
        return real(found, field)

    monkeypatch.setattr(host_list, "_count", count)
    http = await env[0]()
    await _get(http, f"{URL}/facets", world.cluster, fields=["kernel"] * 50 + ["os"])
    assert counted == ["kernel", "os"]


async def test_a_cluster_with_more_hosts_than_one_search_gives(
    env: Any, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OpenSearch gives at most 10,000 documents in one answer."""
    monkeypatch.setattr(hosts, "_PAGE", 2)
    http = await env[0]()
    await assert_list(http, world.cluster, model_of(world.pushes, NOW), {})


async def test_the_top_hosts_stop_at_100_and_the_list_does_not(env: Any) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    severe = {"vuln_id": "CVE-2026-2", "severity": "Critical"}

    def findings(n: int) -> list[dict[str, Any]]:
        critical = [e | severe | {"source_package": f"s-{i}"} for i in range(n % 7) for e in _one()]
        return critical + _one()

    each = {f"node-{n:03d}": n for n in range(103)}
    scans = [_scan(cluster, "trivy", name, 1, _at(1), findings(n)) for name, n in each.items()]
    await ingest_host(client, scans[0])  # the first one makes the indices
    for start in range(1, len(scans), 10):
        await asyncio.gather(*(ingest_host(client, s) for s in scans[start : start + 10]))
    await client.indices.refresh(index=f"javv-host-*-{cluster}-*")
    want = sorted(each, key=lambda name: (-(each[name] % 7), name))
    top = (await _get(http, f"{URL}/findings/top-hosts", cluster))["hosts"]
    assert [host["host_id"] for host in top] == want[:100]
    page = await _get(http, URL, cluster, size=10, offset=95)
    assert page["total"] == 103
    assert [host["host_id"] for host in page["hosts"]] == want[95:]


@pytest.mark.parametrize(("field", "text"), [("host_group", "gPU"), ("kernel", "8.0-4")])
async def test_a_value_search_finds_the_values_that_contain_the_text(
    env: Any, world: World, field: str, text: str
) -> None:
    http = await env[0]()
    # the filter of the list itself does not count
    search = {"fields": field, "contains": text, field: "none"}
    got = await _get(http, f"{URL}/facets", world.cluster, **search)
    each = _values(model_of(world.pushes, NOW), field)
    want = [value for value in each if text.lower() in value["key"].lower()]
    assert want and got == {"facets": {field: want}, "more": False}


async def test_a_filter_list_shows_32_values_and_tells_of_more(env: Any) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    end = _cycle(cluster, "trivy", 1, _at(1), **{f"n{i}": "not_scanned" for i in range(33)})
    await _write(client, _end(end, **{f"n{i}": {"kernel": f"6.{i:02d}"} for i in range(33)}))
    keys = [f"6.{i:02d}" for i in range(33)]
    url = f"{URL}/facets"
    got = await _get(http, url, cluster, fields="kernel", contains="6.")
    assert ([v["key"] for v in got["facets"]["kernel"]], got["more"]) == (keys[:32], True)
    got = await _get(http, url, cluster, fields="kernel", contains="6.32")
    assert ([v["key"] for v in got["facets"]["kernel"]], got["more"]) == (["6.32"], False)


# --- the scans of one host ------------------------------------------------------------------


def _scan_rows(pushes: list[Push], host: str, t: datetime) -> list[tuple[Any, ...]]:
    """(time, scanner, state) from the newest to the oldest."""
    rows = []
    for push in pushes:
        if isinstance(push, HostEnvelope) and push.host_id == host:
            rows.append((push.last_seen_at, push.scanner, "scanned"))
        if isinstance(push, HostRun):
            states = {h.host_id: h.state for h in push.hosts}
            if states.get(host, "scanned") != "scanned":
                rows.append((push.last_seen_at, push.scanner, states[host]))
    return sorted((row for row in rows if row[0] <= t), key=lambda row: row[0], reverse=True)


@pytest.mark.parametrize("hours", [None, 60, 0.01, -1])
@pytest.mark.parametrize("host", ["node-a", "node-h", "nobody"])
async def test_the_scans_of_a_host_are_all_of_its_records(
    env: Any, world: World, host: str, hours: float | None
) -> None:
    http = await env[0]()
    at = {} if hours is None else {"as_of": _at(hours).isoformat()}
    want = _scan_rows(world.pushes, host, NOW if hours is None else _at(hours))
    pages = await _walk(http, f"{URL}/scans", world.cluster, host_id=host, size=2, **at)
    rows = [row for page in pages for row in page["data"]]
    found = [(datetime.fromisoformat(r["@timestamp"]), r["scanner"], r["state"]) for r in rows]
    assert found == want
    for page in pages:
        assert page["total"] == {"value": len(want), "relation": "eq"}
    assert all(set(row) == set(SCAN_FIELDS) for row in rows)
    of_one = await _get(http, f"{URL}/scans", world.cluster, host_id=host, scanner="grype", **at)
    assert len(of_one["data"]) == sum(scanner == "grype" for _, scanner, _ in want)


async def test_a_scan_has_its_counts_and_a_host_with_none_has_no_0(env: Any, world: World) -> None:
    http = await env[0]()
    for host in ("node-a", "node-h"):
        rows = (await _get(http, f"{URL}/scans", world.cluster, host_id=host))["data"]
        scans = {
            (p.scanner, p.scan_order): _counts(_replay([p]))
            for p in world.pushes
            if isinstance(p, HostEnvelope) and p.host_id == host
        }
        for row in rows:
            counts = scans.get((row["scanner"], row["scan_order"]))
            fields_of = (*SHORT.values(), "total", "fixable")
            want = {f: None if counts is None else counts[f] for f in fields_of}
            assert {f: row[f] for f in fields_of} == want
            assert (row["state"] == "scanned") == (counts is not None)


async def test_two_scans_at_one_time_are_both_in_the_walk(env: Any) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    large = 1_750_000_000_000_000_000  # a float64 cannot tell these orders apart
    for scanner, order in (("trivy", large), ("trivy", large + 1), ("grype", 1)):
        await _write(client, _scan(cluster, scanner, "a", order, _at(1), _one()))
    pages = await _walk(http, f"{URL}/scans", cluster, host_id="a", size=1)
    rows = [(row["scanner"], row["scan_order"]) for page in pages for row in page["data"]]
    assert rows == [("grype", 1), ("trivy", large + 1), ("trivy", large)]


async def test_a_host_that_left_keeps_its_scans(env: Any) -> None:
    login, client = env
    http, cluster = await login(), _new_cluster()
    await _write(
        client,
        _scan(cluster, "trivy", "a", 1, _at(1), _one()),
        _cycle(cluster, "trivy", 2, _at(6), b="not_scanned"),
    )
    assert [h["host_id"] for h in (await _get(http, URL, cluster))["hosts"]] == ["b"]
    assert len((await _get(http, f"{URL}/scans", cluster, host_id="a"))["data"]) == 1


# --- the requests that the routes refuse, the tenant filter and the log ---------------------

EACH: dict[str, dict[str, Any]] = {
    URL: {},
    f"{URL}/facets": {},
    f"{URL}/scans": {"host_id": "node-a"},
}


@pytest.mark.parametrize("url", EACH)
async def test_each_route_needs_a_session_and_a_cluster(env: Any, world: World, url: str) -> None:
    http = await env[0]()
    params = EACH[url] | {"cluster_id": world.cluster}
    for change, status in (
        ({}, 200),
        ({"as_of": (NOW + timedelta(days=1)).isoformat()}, 200),
        ({"as_of": "yesterday"}, 422),
        ({"cluster_id": "UPPER"}, 422),
    ):
        assert (await http.get(url, params=params | change)).status_code == status, change
    assert (await http.get(url, params=EACH[url])).status_code == 422
    http.cookies.clear()
    assert (await http.get(url, params=params)).status_code == 401


@pytest.mark.parametrize(
    ("url", "params"),
    [
        ("", {"sort": "kernel"}),
        ("", {"order": "up"}),
        ("", {"size": 501}),
        ("", {"offset": -1}),
        ("", {"offset": 65_537}),
        ("", {"kernel": "a", "exclude_kernel": "b"}),
        ("", {"scanner": "trivy", "exclude_scanner": "grype"}),
        ("", {"host_id": [str(n) for n in range(33)]}),
        ("", {"q": "a"}),
        ("/facets", {"fields": "host_id"}),
        ("/facets", {"fields": "state", "contains": "scan"}),
        ("/facets", {"contains": "gpu"}),
        ("/facets", {"os": "a", "exclude_os": "b"}),
        ("/scans", {}),
        ("/scans", {"host_id": "a", "cursor": "bad"}),
        ("/scans", {"host_id": "a", "cursor": encode_cursor([1, "trivy"])}),
        ("/scans", {"host_id": "a", "cursor": encode_cursor([1, "trivy", True, 1])}),
        ("/scans", {"host_id": "a", "cursor": encode_cursor([2**70, "trivy", 1, 1])}),
    ],
    ids=str,
)
async def test_a_value_that_is_not_on_the_list_gets_422(
    env: Any, world: World, url: str, params: dict[str, Any]
) -> None:
    http = await env[0]()
    r = await http.get(URL + url, params={"cluster_id": world.cluster, **params})
    assert r.status_code == 422, r.text


async def test_each_search_has_the_filter_for_the_cluster_and_refuses_a_part(
    env: Any, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An index has one cluster, so no answer shows a filter that is missing. And a test cannot stop
    a shard: with one missing, hosts look like they left."""
    login, client = env
    http, sent, real = await login(), [], client.search

    async def search(**kw: Any) -> Any:
        sent.append(kw)
        return await real(**kw)

    monkeypatch.setattr(client, "search", search)
    for at in ({}, {"as_of": _at(84).isoformat()}):
        for url, params in EACH.items():
            sent.clear()
            await _get(http, url, world.cluster, **params, **at)
            assert sent
            for kw in sent:
                clauses = kw["body"]["query"]["bool"]["filter"]
                assert clauses == [{"term": {"cluster_id": world.cluster}}]
                if "pit" not in kw["body"]:  # the searches of the findings at a past time share one
                    assert not at or "host-scans" in kw["index"]
                if "host-scans" in kw.get("index", ""):
                    assert kw["params"]["allow_partial_search_results"] == "false"


@pytest.mark.parametrize("sort", ["severity", "host_id"])
async def test_the_list_at_a_past_time_leaves_no_search_open(
    env: Any, world: World, monkeypatch: pytest.MonkeyPatch, sort: str
) -> None:
    login, client = env
    http, pits, real = await login(), _pits(client, monkeypatch), client.search
    params = {"cluster_id": world.cluster, "as_of": _at(84).isoformat(), "sort": sort}
    assert (await http.get(URL, params=params)).status_code == 200
    assert not pits

    async def search(**kw: Any) -> Any:
        if "pit" in kw["body"]:
            raise ConnectionError("the store went away")
        return await real(**kw)

    monkeypatch.setattr(client, "search", search)
    with pytest.raises(ConnectionError):
        await http.get(URL, params=params)
    assert not pits


async def test_a_cluster_with_no_host_has_empty_answers(env: Any) -> None:
    http = await env[0]()
    for at in ({}, {"as_of": _at(1).isoformat()}):
        assert await _get(http, URL, "c-hosts-none", **at) == {"hosts": [], "total": 0}
        facets = await _get(http, f"{URL}/facets", "c-hosts-none", **at)
        assert facets == {"facets": {field: [] for field in LIST_FACET_FIELDS}}
        scans = await _get(http, f"{URL}/scans", "c-hosts-none", host_id="a", **at)
        nothing = {"value": 0, "relation": "eq"}
        assert scans == {"data": [], "next_cursor": None, "total": nothing}


async def test_each_read_logs_its_size_and_its_steps(
    env: Any, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(host_findings, "log", structlog.wrap_logger(None, processors=[capture]))
    http = await env[0]()
    steps = {
        "list": {"hosts_ms", "records_ms", "open_ms", "order_ms", "counts_ms"},
        "list_facets": {"hosts_ms", "records_ms"},
        "scans": {"search_ms"},
    }
    for past in (False, True):
        t = _at(84)
        capture.entries.clear()
        at = {"as_of": t.isoformat()} if past else {}
        model = model_of(world.pushes, t if past else NOW)
        await _get(http, URL, world.cluster, q="node-a", **at)
        await _get(http, f"{URL}/facets", world.cluster, fields="scanner", **at)
        await _get(http, f"{URL}/scans", world.cluster, host_id="node-a", **at)
        for entry, read in zip(capture.entries, steps, strict=True):
            event = ("past-time read", f"host_{read}") if past else ("host read", read)
            assert (entry["event"], entry["read"], entry["log_level"]) == (*event, "info")
            assert (entry["cluster_id"], entry.get("as_of")) == (world.cluster, at.get("as_of"))
            assert entry["hosts"] == (1 if read == "scans" else len(model))
            want = steps[read] | ({"in_work_ms"} if past and read == "list" else set())
            assert {k for k in entry if k.endswith("_ms")} == want | {"total_ms"}
            assert "node-a" not in str(entry)  # no value of a filter
        page, facets, scans = capture.entries
        assert page["rows"] == 1 and facets["values"] == 2
        assert scans["rows"] == len(_scan_rows(world.pushes, "node-a", t if past else NOW))
