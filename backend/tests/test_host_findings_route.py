"""The findings of the hosts now: a page, the filter counts, the groups and the top hosts (issue
1461).

The seed has two clusters with the same host names, hosts that left, hosts that nobody scanned, and
a cycle in work. A model in memory replays its scans, and each answer must be equal to the model,
for each filter. So the expected values do not come from the code of the reads. Real OpenSearch.
"""

import asyncio
import random
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import fields
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

import httpx
import pytest
import structlog
from opensearchpy import AsyncOpenSearch

from backend.core.settings import get_settings
from backend.models.envelope import HostEnvelope, HostRun
from backend.query import host_findings
from backend.query.aggs import encode_after
from backend.query.host_findings import FACET_FIELDS, GROUP_FIELDS, ROW_FIELDS, HostFilters
from backend.query.hosts import hosts_in_cluster
from backend.query.search import cursor_pit_id, decode_cursor, encode_cursor
from backend.services.host_ingest import ingest_host
from backend.services.host_run import close_host_run
from os_env import OS_URL, requires_opensearch
from test_cursor_close_route import _pit_alive
from test_findings_route import _seed as seed_findings
from test_findings_route import env as env  # the fixture

pytestmark = requires_opensearch

URL = "/api/v1/hosts/findings"
# The routes use the real clock, and a slow run of all tests takes half an hour. So each time in the
# seed is more than an hour from the edge of a range in `CASES`
NOW = datetime.now(UTC)
LONG_AGO, TODAY, LATEST = (NOW - timedelta(minutes=m) for m in (14_400, 300, 15))
POOLS = {"a": "workers", "b": "workers", "c": "gpu", "d": "gpu", "f": "gpu-large"}  # "g" has none
WORDS = ("CRITICAL", "High", "medium", "Low", "Negligible", "UNKNOWN")
NAMES = {  # as a scanner writes them -> as the filters name them
    "critical": "critical",
    "high": "high",
    "medium": "medium",
    "low": "low",
    "negligible": "negligible",
    "unknown": "unknown",
}


SHORT = {  # a severity -> its name in the counts
    "critical": "crit",
    "high": "high",
    "medium": "med",
    "low": "low",
    "negligible": "negligible",
    "unknown": "unknown",
}


def _scan(
    cluster: str, scanner: str, host: str, order: int, at: datetime, findings: list[dict[str, Any]]
) -> HostEnvelope:
    return HostEnvelope.model_validate(
        {
            "schema_version": 1,
            "cluster_id": cluster,
            "scanner": scanner,
            "host_id": host,
            "host_group": POOLS.get(host),
            "scan_run_id": f"run-{order}",
            "scan_order": order,
            "last_seen_at": at.isoformat(),
            "findings": findings,
        }
    )


def _cycle(cluster: str, scanner: str, order: int, at: datetime, **hosts: str) -> HostRun:
    return HostRun.model_validate(
        {
            "schema_version": 1,
            "cluster_id": cluster,
            "scanner": scanner,
            "scan_run_id": f"run-{order}",
            "scan_order": order,
            "last_seen_at": at.isoformat(),
            "hosts": [
                {"host_id": host, "state": state}
                | ({} if state == "scanned" else {"reason": "a_reason"})
                for host, state in hosts.items()
            ],
        }
    )


def _entries(rng: random.Random, count: int = 70) -> list[dict[str, Any]]:
    """The findings of one scan, some of them for two packages of one source."""
    entries = []
    for _ in range(count):
        source, severity = rng.randrange(45), rng.choice(WORDS)
        entry = {
            "vuln_id": f"CVE-2026-{rng.randrange(25):04d}",
            "source_package": f"src-{source:02d}",
            "package_version": "1.0",
            "severity": severity,
            "cvss": rng.choice([None, 4.5, 7.5, 9.8]),
            "epss": rng.choice([None, 0.1, 0.9]),
            "kev": rng.random() < 0.2,
            "fixable": rng.random() < 0.5,
        }
        for part in range(rng.randint(1, 3)):
            entries.append(entry | {"package_name": f"lib{source:02d}-{part}"})
    return entries


class World(NamedTuple):
    cluster: str
    other: str  # a second cluster, with the same names of hosts
    rows: list[dict[str, Any]]  # the model: each finding of each host in `cluster`
    hosts: dict[str, set[str]]


async def _write(client: AsyncOpenSearch, *pushes: HostEnvelope | HostRun) -> None:
    for push in pushes:
        if isinstance(push, HostRun):
            await close_host_run(client, push)
        else:
            await ingest_host(client, push)
    cluster = pushes[0].cluster_id
    await client.indices.refresh(
        index=f"javv-host-findings-{cluster}-*,javv-host-scans-{cluster}-*"
    )


def _replay(scans: Iterable[HostEnvelope]) -> list[dict[str, Any]]:
    """What the rows must be after these scans, from the scans only."""
    model: dict[tuple[str, ...], dict[str, Any]] = {}
    for scan in scans:
        here: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
        for f in (dict(f) for f in scan.findings):
            here[(scan.scanner, scan.host_id, f["vuln_id"], f["source_package"])].append(f)
        for key, row in model.items():
            if key[:2] == (scan.scanner, scan.host_id) and key not in here:
                row["present"] = False
        for key, found in here.items():
            words = [NAMES[f["severity"].lower()] for f in found]
            packages = {(f["package_name"], f["package_version"]) for f in found}
            model[key] = {
                "scanner": scan.scanner,
                "host_id": scan.host_id,
                "host_group": scan.host_group,
                "cve_id": key[2],
                "source_package": key[3],
                "severity": min(words, key=list(NAMES).index),
                "packages": {name for name, _ in packages},
                "package_count": len(packages),
                "kev": any(f["kev"] for f in found),
                "fixable": any(f["fixable"] for f in found),
                "cvss": max((f["cvss"] for f in found if f["cvss"] is not None), default=None),
                "present": True,
                "first_seen": model.get(key, {"first_seen": scan.last_seen_at})["first_seen"],
            }
    return list(model.values())


@pytest.fixture(scope="module")
def world() -> World:
    # the index names of the first one with a `*` also match the second one
    cluster = f"c-hosts-{uuid.uuid4().hex[:8]}"
    other = f"{cluster}-b"
    rng = random.Random(1461)

    def scans(
        scanner: str, hosts: str, order: int, at: datetime, of: str = cluster
    ) -> list[HostEnvelope]:
        return [_scan(of, scanner, host, order, at, _entries(rng)) for host in hosts]

    everybody = {host: "scanned" for host in "abcd"}
    pushes = [
        *scans("trivy", "abcd", 10, LONG_AGO),
        _cycle(cluster, "trivy", 10, LONG_AGO, **everybody),
        *scans("trivy", "abf", 20, TODAY),
        # `d` left. Nobody scanned `c` and `e`
        _cycle(
            cluster, "trivy", 20, TODAY, a="scanned", b="scanned", f="scanned",
            c="not_scanned", e="not_supported",
        ),
        *scans("trivy", "g", 30, LATEST),  # a new host, in the cycle that runs now
        *scans("grype", "abd", 11, LONG_AGO),  # and this scanner ended no cycle yet
        *scans("grype", "b", 21, TODAY),
    ]  # fmt: skip
    hosts = {"trivy": set("abcefg"), "grype": set("abd")}

    async def run() -> None:
        client = AsyncOpenSearch(hosts=[OS_URL])
        await _write(client, *pushes)
        await _write(
            client,
            *scans("trivy", "abd", 10, LONG_AGO, other),
            _cycle(other, "trivy", 10, LONG_AGO, a="scanned", b="scanned", d="scanned"),
        )
        await client.close()

    asyncio.run(run())
    model = _replay(push for push in pushes if isinstance(push, HostEnvelope))
    here = [row for row in model if row["host_id"] in hosts[row["scanner"]]]
    assert len(here) < len(model)  # a host that left has rows
    return World(cluster, other, here, hosts)


# --- the model against the routes -----------------------------------------------------------

# each filter, with the values that the test sends
CASES: dict[str, Any] = {
    "severity": ["critical", "low"],
    "scanner": "trivy",
    "cve_id": ["CVE-2026-0003", "CVE-2026-0004"],
    "host_id": ["a", "c"],
    "host_group": ["workers", "gpu-large"],
    "source_package": ["src-03", "src-04", "src-05"],
    "package_name": ["lib07-1", "lib08-0"],
    "kev": "true",
    "fixable": "false",
    "q": "GPU",
    "present": "false",
    "new_within_days": "5",
    "new_within_seconds": "7200",
}
CASES |= {f"exclude_{name}": CASES[name] for name in CASES if isinstance(CASES[name], list)}
CASES |= {"exclude_scanner": "trivy"}
QUERIES: list[dict[str, Any]] = [
    {},
    *({name: value} for name, value in CASES.items()),
    {"q": "src-1"},
    {"q": "ib07-"},  # the name of an installed package
    {"q": "2026-002"},
    {"fixable": "true", "kev": "false"},
    {"host_id": ["a", "b"], "severity": ["high"], "scanner": "grype"},
    {"host_id": ["a"], "exclude_source_package": ["src-03"], "q": "src"},
    {"host_group": ["workers"], "exclude_host_id": ["a"], "present": "false"},
    {"host_id": ["d"], "scanner": "trivy"},  # it left
]


def _matches(row: dict[str, Any], query: dict[str, Any]) -> bool:
    def has(name: str, values: Any) -> bool:
        values = values if isinstance(values, list) else [values]
        mine = row["packages"] if name == "package_name" else {row[name]}
        return any(value in mine for value in values)

    for name, value in ({"present": "true"} | query).items():
        if value is None or name == "as_of":
            continue
        if name in ("kev", "fixable", "present"):
            good = row[name] == (value == "true")
        elif name == "q":
            words = [row["cve_id"], row["host_id"], row["host_group"] or "", row["source_package"]]
            good = any(value.lower() in word.lower() for word in (*words, *row["packages"]))
        elif name == "new_within_days":
            good = row["first_seen"] > NOW - timedelta(days=int(value) + 1)
        elif name == "new_within_seconds":
            good = row["first_seen"] > NOW - timedelta(seconds=int(value))
        elif name.startswith("exclude_"):
            good = not has(name.removeprefix("exclude_"), value)
        else:
            good = has(name, value)
        if not good:
            return False
    return True


def _name(row: dict[str, Any]) -> tuple[str, ...]:
    return tuple(row[f] for f in ("scanner", "host_id", "cve_id", "source_package"))


async def _get(http: httpx.AsyncClient, url: str, cluster: str, **params: Any) -> Any:
    params = {k: v for k, v in params.items() if v is not None}
    r = await http.get(url, params={"cluster_id": cluster, **params})
    assert r.status_code == 200, r.text
    return r.json()


async def _walk(http: httpx.AsyncClient, url: str, cluster: str, **params: Any) -> list[Any]:
    """Each page, to the last one."""
    pages = [await _get(http, url, cluster, **params)]
    while cursor := pages[-1]["next_cursor"]:
        pages.append(await _get(http, url, cluster, **params, cursor=cursor))
    return pages


def test_each_filter_has_a_case() -> None:
    assert set(CASES) == {f.name for f in fields(HostFilters)}


async def assert_answers(
    http: httpx.AsyncClient, cluster: str, model: list[dict[str, Any]], query: Any, **at: str
) -> None:
    """Each of the four reads gives the rows of `model` that `query` keeps. `at` is the time."""
    query = query | at
    want = [row for row in model if _matches(row, query)]
    pages = await _walk(http, URL, cluster, size=97, **query)
    rows = [row for page in pages for row in page["data"]]
    assert Counter(map(_name, rows)) == Counter(map(_name, want))
    for page in pages:
        assert page["total"] == {"value": len(want), "relation": "eq"}
        assert page["package_count"] == sum(row["package_count"] for row in want)
    by_name = {_name(row): row for row in want}
    for row in rows:
        values = by_name[_name(row)]
        same = ("host_group", "package_count", "kev", "fixable", "cvss", "present")
        assert {f: row[f] for f in same} == {f: values[f] for f in same}
        assert row["severity_canonical"] == values["severity"]
        assert {package["name"] for package in row["packages"]} == values["packages"]
        assert datetime.fromisoformat(row["first_seen_at"]) == values["first_seen"]

    facets = (await _get(http, f"{URL}/facets", cluster, **query))["facets"]
    assert set(facets) == set(FACET_FIELDS)
    for field, buckets in facets.items():
        free = {}
        if field in ("host_id", "host_group", "source_package"):
            free = {field: None, f"exclude_{field}": None}
        under = [row for row in model if _matches(row, query | free)]
        assert buckets == _buckets(under, field)[:32], field

    for by in GROUP_FIELDS:
        groups = await _walk(http, f"{URL}/groups", cluster, by=by, size=10, **query)
        data = [group for page in groups for group in page["data"]]
        hosts: dict[str, set[str]] = defaultdict(set)
        for row in want:
            hosts[row[by]].add(row["host_id"])
        counts = {bucket["key"]: bucket for bucket in _buckets(want, by)}
        assert data == [counts[key] | {"hosts": len(hosts[key])} for key in sorted(counts)], by

    top = await _get(http, f"{URL}/top-hosts", cluster, **query)
    assert top == {"hosts": _top_hosts(want)}


def _top_hosts(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each host with a critical, high, medium or low finding, in the order of these counts."""
    hosts: dict[str, dict[str, dict[str, int]]] = defaultdict(dict)
    for row in rows:
        new = dict.fromkeys((*SHORT.values(), "total", "fixable", "package_count"), 0)
        counts = hosts[row["host_id"]].setdefault(row["scanner"], new)
        counts[SHORT[row["severity"]]] += 1
        counts["total"] += 1
        counts["fixable"] += row["fixable"]
        counts["package_count"] += row["package_count"]

    def rank(name: str) -> tuple[int, ...]:
        each = hosts[name].values()
        return tuple(sum(c[bucket] for c in each) for bucket in ("crit", "high", "med", "low"))

    names = sorted(
        (name for name in hosts if any(rank(name))), key=lambda n: (*(-v for v in rank(n)), n)
    )
    return [{"host_id": name, "severity_by_scanner": hosts[name]} for name in names]


def test_no_part_of_a_search_leaves_a_host_out_of_the_order() -> None:
    """On a node with more CPUs, OpenSearch divides the search. Each part gives `shard_size` hosts,
    and a host with some findings in each part is missing from a shorter list. A small store does
    not divide it, so no answer here shows the fault."""
    now = datetime.now(UTC)
    body = host_findings.build_rank_body([], HostFilters(), size=100, hosts=2_000, now=now)
    terms = body["aggs"]["hosts"]["terms"]
    assert (terms["size"], terms["shard_size"]) == (100, 2_000)


@pytest.mark.parametrize("query", QUERIES, ids=str)
async def test_the_answers_are_the_rows_of_the_scans(env: Any, world: World, query: Any) -> None:
    http = await env[0]()
    want = [row for row in world.rows if _matches(row, query)]
    gone = query == {"host_id": ["d"], "scanner": "trivy"}
    assert bool(want) != gone and (not query or len(want) < len(world.rows))
    await assert_answers(http, world.cluster, world.rows, query)


def _buckets(rows: list[dict[str, Any]], field: str) -> list[dict[str, Any]]:
    """The counts of each value, from the most rows to the fewest."""
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        if row[field] is not None:
            value = str(row[field]).lower() if isinstance(row[field], bool) else row[field]
            counts[value][row["scanner"]] += 1
    each = [{"key": k, "count": n.total(), "by_scanner": dict(n)} for k, n in counts.items()]
    return sorted(each, key=lambda bucket: (-bucket["count"], bucket["key"]))


@pytest.mark.parametrize("order", ["asc", "desc"])
@pytest.mark.parametrize("sort", host_findings.SORTS)
async def test_a_walk_has_each_row_one_time_in_order(
    env: Any, world: World, sort: str, order: str
) -> None:
    http = await env[0]()
    pages = await _walk(http, URL, world.cluster, sort=sort, order=order, size=50)
    rows = [row for page in pages for row in page["data"]]
    keys = [row["finding_key"] for row in rows]
    assert len(set(keys)) == len(keys) == pages[0]["total"]["value"] > 100
    values = [row[sort] for row in rows]
    known = [v for v in values if v is not None]
    assert known == sorted(known, reverse=order == "desc")
    assert values == known + [None] * (len(values) - len(known))  # no value comes last
    ties = [(v, k) for v, k in zip(values, keys, strict=True) if v == known[0]]
    assert ties == sorted(ties)


@pytest.mark.parametrize(("field", "text"), [("host_group", "GPU"), ("source_package", "RC-")])
async def test_a_value_search_finds_the_values_past_the_list(
    env: Any, world: World, field: str, text: str
) -> None:
    http = await env[0]()
    now = [row for row in world.rows if row["present"]]
    # the filter of the list itself does not count
    search = {"fields": field, "contains": text, field: "none"}
    got = await _get(http, f"{URL}/facets", world.cluster, **search)
    want = [b for b in _buckets(now, field) if text.lower() in b["key"]]
    assert got == {"facets": {field: want[:32]}, "more": len(want) > 32}
    assert (len(want) > 32) == (field == "source_package")


# --- the hosts in the cluster ---------------------------------------------------------------


@pytest.fixture
async def client() -> Any:
    connection = AsyncOpenSearch(hosts=[OS_URL])
    yield connection
    await connection.close()


def _one(source: str = "openssl") -> list[dict[str, Any]]:
    return [
        {
            "vuln_id": "CVE-2026-1",
            "source_package": source,
            "package_name": source,
            "package_version": "1",
            "severity": "High",
        }
    ]


async def test_each_scanner_has_the_hosts_of_its_newest_cycle_and_of_later_scans(
    client: AsyncOpenSearch, world: World
) -> None:
    got = await hosts_in_cluster(client, world.cluster)
    assert got == {scanner: sorted(hosts) for scanner, hosts in world.hosts.items()}
    assert await hosts_in_cluster(client, world.other) == {"trivy": ["a", "b", "d"]}
    assert await hosts_in_cluster(client, "c-hosts-none") == {}


async def test_a_host_that_comes_back_has_its_findings_again(env: Any) -> None:
    login, client = env
    http, cluster = await login(), f"c-hosts-{uuid.uuid4().hex[:8]}"

    async def first_seen() -> dict[str, str]:
        page = await _get(http, URL, cluster)
        return {row["host_id"]: row["first_seen_at"] for row in page["data"]}

    await _write(client, *(_scan(cluster, "trivy", h, 1, LONG_AGO, _one()) for h in "ab"))
    both = await first_seen()
    assert set(both) == {"a", "b"}
    # a scan of one host tells nothing of the other one. The end of its cycle does
    await _write(client, _scan(cluster, "trivy", "a", 2, TODAY, _one()))
    assert await first_seen() == both
    await _write(client, _cycle(cluster, "trivy", 2, TODAY, a="scanned"))
    assert await first_seen() == {"a": both["a"]}
    await _write(client, _scan(cluster, "trivy", "b", 3, LATEST, _one()))
    assert await first_seen() == both


async def test_the_scan_order_decides_and_each_digit_of_it_counts(client: AsyncOpenSearch) -> None:
    """A float64 cannot tell these orders apart. The times are in the other direction."""
    cluster, order = f"c-hosts-{uuid.uuid4().hex[:8]}", 1_750_000_000_000_000_000
    await _write(
        client,
        _scan(cluster, "trivy", "a", order, TODAY, _one()),
        _cycle(cluster, "trivy", order, TODAY, a="scanned"),
        _scan(cluster, "trivy", "b", order + 1, LONG_AGO, _one()),
        _cycle(cluster, "trivy", order + 1, LONG_AGO, b="scanned"),
    )
    assert await hosts_in_cluster(client, cluster) == {"trivy": ["b"]}


async def test_a_cluster_whose_hosts_nobody_scanned_has_no_findings(env: Any) -> None:
    """It has the names of its hosts, and no index for their findings."""
    login, client = env
    http, cluster = await login(), f"c-hosts-{uuid.uuid4().hex[:8]}"
    await _write(client, _cycle(cluster, "trivy", 1, TODAY, a="not_supported"))
    assert await hosts_in_cluster(client, cluster) == {"trivy": ["a"]}
    page = await _get(http, URL, cluster)
    nothing = {"value": 0, "relation": "eq"}
    assert page == {"data": [], "next_cursor": None, "total": nothing, "package_count": 0}
    facets = await _get(http, f"{URL}/facets", cluster)
    assert facets == {"facets": {field: [] for field in FACET_FIELDS}}
    groups = await _get(http, f"{URL}/groups", cluster, by="cve_id")
    assert groups == {"data": [], "next_cursor": None}


async def _forget_the_end_of(client: AsyncOpenSearch, cluster: str, order: int) -> None:
    index = f"javv-host-scans-{cluster}-000001"
    of_cycle = [{"term": {"kind": "run"}}, {"term": {"scan_order": order}}]
    end = await client.search(index=index, body={"query": {"bool": {"filter": of_cycle}}})
    (record,) = end["hits"]["hits"]
    await client.delete(index=index, id=record["_id"], params={"refresh": "true"})


async def test_before_its_first_cycle_ends_a_scanner_has_the_hosts_that_it_scanned(
    client: AsyncOpenSearch,
) -> None:
    """The end of a cycle writes the hosts with no scan first. When it stops there, the cycle did
    not end."""
    cluster = f"c-hosts-{uuid.uuid4().hex[:8]}"
    await _write(
        client,
        _scan(cluster, "trivy", "a", 1, TODAY, _one()),
        _cycle(cluster, "trivy", 1, TODAY, a="scanned", b="not_scanned"),
    )
    assert await hosts_in_cluster(client, cluster) == {"trivy": ["a", "b"]}
    await _forget_the_end_of(client, cluster, 1)
    assert await hosts_in_cluster(client, cluster) == {"trivy": ["a"]}


async def test_a_later_cycle_that_did_not_end_adds_only_the_hosts_that_it_scanned(
    client: AsyncOpenSearch,
) -> None:
    cluster = f"c-hosts-{uuid.uuid4().hex[:8]}"
    await _write(
        client,
        _cycle(cluster, "trivy", 1, LONG_AGO, a="not_scanned"),
        _scan(cluster, "trivy", "b", 2, TODAY, _one()),
        _cycle(cluster, "trivy", 2, TODAY, b="scanned", c="not_scanned"),
    )
    assert await hosts_in_cluster(client, cluster) == {"trivy": ["b", "c"]}
    await _forget_the_end_of(client, cluster, 2)
    assert await hosts_in_cluster(client, cluster) == {"trivy": ["a", "b"]}


async def test_the_read_of_the_names_refuses_an_answer_with_a_shard_missing(
    client: AsyncOpenSearch, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A test cannot stop a shard. Without this guard, hosts look like they left the cluster."""
    params: list[Any] = []
    real = client.search

    async def search(**kw: Any) -> Any:
        params.append(kw["params"])
        return await real(**kw)

    monkeypatch.setattr(client, "search", search)
    await hosts_in_cluster(client, world.cluster)
    assert params == [{"allow_partial_search_results": "false"}] * 2


async def test_a_new_host_shows_its_findings_as_soon_as_it_is_in_the_cluster(env: Any) -> None:
    """The index of the rows refreshes only when the push asks for it."""
    login, client = env
    http, cluster = await login(), f"c-hosts-{uuid.uuid4().hex[:8]}"
    await _write(client, _scan(cluster, "trivy", "a", 1, TODAY, _one()))
    off = {"index": {"refresh_interval": "-1"}}
    await client.indices.put_settings(index=f"javv-host-findings-{cluster}-*", body=off)
    await ingest_host(client, _scan(cluster, "trivy", "b", 2, LATEST, _one()))
    await client.indices.refresh(index=f"javv-host-scans-{cluster}-*")
    page = await _get(http, URL, cluster)
    assert sorted(row["host_id"] for row in page["data"]) == ["a", "b"]


# --- the walk -------------------------------------------------------------------------------


async def test_a_walk_keeps_its_rows_and_a_host_that_leaves_leaves_it(env: Any) -> None:
    login, client = env
    http, cluster = await login(), f"c-hosts-{uuid.uuid4().hex[:8]}"
    await _write(client, *(_scan(cluster, "trivy", h, 1, LONG_AGO, _one()) for h in "abc"))
    page = await _get(http, URL, cluster, size=1, host_id=["a", "b", "c"])
    seen = page["data"][0]["host_id"]
    left, stays = (h for h in "abc" if h != seen)
    await _write(
        client,
        _scan(cluster, "trivy", stays, 2, TODAY, _one("curl")),
        _cycle(cluster, "trivy", 2, TODAY, **{stays: "scanned", seen: "scanned"}),
    )
    rest = []
    while page["next_cursor"]:
        page = await _get(http, URL, cluster, size=1, cursor=page["next_cursor"])
        rest += page["data"]
    assert [(row["host_id"], row["source_package"]) for row in rest] == [(stays, "openssl")]
    now = (await _get(http, URL, cluster))["data"]
    assert {(row["host_id"], row["source_package"]) for row in now} == {
        (seen, "openssl"),
        (stays, "curl"),
    }


async def test_new_in_range_ends_at_the_time_of_the_first_page(env: Any, world: World) -> None:
    """Else a row can leave the range between two pages."""
    http = await env[0]()
    new = {"new_within_seconds": 3600 * 24}
    first = await _get(http, URL, world.cluster, size=1, **new)
    pit_id, after, sort, order, _, started = decode_cursor(first["next_cursor"], walk="hosts")
    assert started is not None and NOW < started < datetime.now(UTC)
    page = {"pit_id": pit_id, "search_after": after, "sort": sort, "order": order, "walk": "hosts"}
    earlier = encode_cursor(**page, now=LONG_AGO + timedelta(hours=1))
    second = await _get(http, URL, world.cluster, size=1, **new, cursor=earlier)
    long_ago = [r for r in world.rows if r["present"] and r["first_seen"] == LONG_AGO]
    assert second["total"]["value"] == len(long_ago) != first["total"]["value"]


async def test_the_search_of_a_walk_ends_with_its_last_page(
    env: Any, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    login, client = env
    http = await login()
    monkeypatch.setenv("JAVV_MAX_CONCURRENT_PITS_PER_PRINCIPAL", "1")
    get_settings.cache_clear()
    try:
        first = await _get(http, URL, world.cluster, size=500)
        second = first["next_cursor"]
        busy = await http.get(URL, params={"cluster_id": world.cluster})
        assert busy.status_code == 429 and busy.headers["Retry-After"]
        last = await _get(http, URL, world.cluster, size=500, cursor=second, keep_open="true")
        assert last["next_cursor"] is None
        assert await _pit_alive(client, cursor_pit_id(second))
        closed = await http.post("/api/v1/cursors/close", json={"cursor": second})
        assert closed.status_code == 204
        assert not await _pit_alive(client, cursor_pit_id(second))
        gone = await http.get(URL, params={"cluster_id": world.cluster, "cursor": second})
        assert gone.status_code == 410

        second = (await _get(http, URL, world.cluster, size=500))["next_cursor"]
        await _get(http, URL, world.cluster, size=500, cursor=second)
        assert not await _pit_alive(client, cursor_pit_id(second))
        await _get(http, URL, world.cluster, size=1, cve_id="none")  # one page, and no walk
        await _get(http, URL, world.cluster, size=1, cve_id="none")
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


async def test_a_route_refuses_the_cursor_of_another_list(env: Any, world: World) -> None:
    login, client = env
    http = await login()
    images = f"c-hosts-{uuid.uuid4().hex[:8]}"
    rows = [{"finding_key": f"{images}-{n}", "cve_id": "CVE-1", "image_digest": n} for n in "ab"]
    await seed_findings(client, images, [row | {"severity": "high"} for row in rows])
    of_hosts = (await _get(http, URL, world.cluster, size=1))["next_cursor"]
    of_images = (await _get(http, "/api/v1/findings", images, size=1))["next_cursor"]
    of_others = [("/api/v1/findings", of_hosts), ("/api/v1/audit", of_hosts), (URL, of_images)]
    for url, cursor in of_others:
        r = await http.get(url, params={"cluster_id": world.cluster, "cursor": cursor})
        assert r.status_code == 422, url


async def test_a_cursor_of_one_cluster_gives_no_row_of_another(env: Any, world: World) -> None:
    http = await env[0]()
    cursor = (await _get(http, URL, world.cluster, size=1))["next_cursor"]
    page = await _get(http, URL, world.other, size=1, cursor=cursor)
    assert (page["data"], page["total"]["value"]) == ([], 0)


# --- the requests that the routes refuse ----------------------------------------------------

EACH = {
    URL: {},
    f"{URL}/facets": {},
    f"{URL}/groups": {"by": "cve_id"},
    f"{URL}/top-hosts": {},
}


@pytest.mark.parametrize("url", EACH)
async def test_each_route_needs_a_session_a_cluster_and_the_time_of_now(
    env: Any, world: World, url: str
) -> None:
    http = await env[0]()
    params = EACH[url] | {"cluster_id": world.cluster}
    past = (NOW - timedelta(days=1)).isoformat()
    later = (NOW + timedelta(days=1)).isoformat()
    for change, status in (
        ({}, 200),
        ({"as_of": "now"}, 200),
        ({"as_of": later}, 200),
        ({"as_of": past}, 200),
        ({"as_of": "yesterday"}, 422),
        ({"cluster_id": "UPPER"}, 422),
        ({"cve_id": "a", "exclude_cve_id": "b"}, 422),
        ({"scanner": "trivy", "exclude_scanner": "grype"}, 422),
        ({"new_within_days": 1, "new_within_seconds": 60}, 422),
        ({"host_id": [str(n) for n in range(33)]}, 422),
        ({"q": "a"}, 422),
    ):
        r = await http.get(url, params=params | change)
        assert r.status_code == status, (change, r.text)
    assert (await http.get(url, params=EACH[url])).status_code == 422
    http.cookies.clear()
    assert (await http.get(url, params=params)).status_code == 401


@pytest.mark.parametrize(
    ("url", "params"),
    [
        ("", {"sort": "last_scan_at"}),
        ("", {"order": "up"}),
        ("", {"cursor": "bad"}),
        ("", {"size": 501}),
        ("/facets", {"fields": "state"}),
        ("/facets", {"fields": "severity", "contains": "crit"}),
        ("/facets", {"contains": "src"}),
        ("/facets", {"fields": ["host_id", "host_group"], "contains": "gpu"}),
        ("/groups", {"by": "severity"}),
        ("/groups", {"by": "cve_id", "cursor": "bad"}),
        ("/groups", {"by": "cve_id", "cursor": encode_after({"wrong": "x"})}),
        ("/groups", {}),
    ],
    ids=str,
)
async def test_a_value_that_is_not_on_the_list_gets_422(
    env: Any, world: World, url: str, params: dict[str, Any]
) -> None:
    http = await env[0]()
    r = await http.get(URL + url, params={"cluster_id": world.cluster, **params})
    assert r.status_code == 422, r.text
    # and it leaves no search open, so the slots stay free
    assert (await http.get(URL, params={"cluster_id": world.cluster})).status_code == 200


# --- the answer and the log -----------------------------------------------------------------


async def test_a_row_has_no_triage_and_no_time_of_the_store(env: Any, world: World) -> None:
    """The triage comes with issue 1463."""
    http = await env[0]()
    rows = (await _get(http, URL, world.cluster, size=500))["data"]
    assert {key for row in rows for key in row} == set(ROW_FIELDS)
    assert not {"state", "assignee", "overdue", "valid_from", "valid_to"} & set(ROW_FIELDS)


async def test_each_read_logs_its_size_and_its_steps(
    env: Any, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture = structlog.testing.LogCapture()
    log = structlog.wrap_logger(None, processors=[capture])
    monkeypatch.setattr(host_findings, "log", log)
    http = await env[0]()
    now = [row for row in world.rows if row["present"]]
    await _get(http, URL, world.cluster, q="src-0")
    await _get(http, f"{URL}/facets", world.cluster, fields="host_group")
    await _get(http, f"{URL}/groups", world.cluster, by="host_id")
    await _get(http, f"{URL}/groups", world.cluster, by="host_id", scanner="grype")
    await _get(http, URL, "c-hosts-none")
    await _get(http, f"{URL}/top-hosts", world.cluster, severity="negligible")
    await _get(http, f"{URL}/top-hosts", world.cluster, q="src-0")
    page, facets, groups, grype, empty, none, top = capture.entries
    assert {e["event"] for e in capture.entries} == {"host read"}
    assert {e["log_level"] for e in capture.entries} == {"info"}
    reads = ["page", "facets", "groups", "groups", "page", "top_hosts", "top_hosts"]
    assert [e["read"] for e in capture.entries] == reads
    assert page["rows"] == sum(_matches(row, {"q": "src-0"}) for row in now)
    assert facets["values"] == 3 and groups["groups"] == len({row["host_id"] for row in now})
    each_host = world.hosts["trivy"] | world.hosts["grype"]
    assert page["hosts"] == groups["hosts"] == len(each_host) and grype["hosts"] == 3
    assert (empty["hosts"], empty["rows"]) == (0, 0)
    assert none["rows"] == 0 < top["rows"] <= top["hosts"]
    assert {k for k in top if k.endswith("_ms")} == {
        "total_ms",
        "hosts_ms",
        "order_ms",
        "counts_ms",
    }
    steps = {k for k in page if k.endswith("_ms")}
    assert steps == {"total_ms", "hosts_ms", "open_ms", "search_ms"}
    for entry in capture.entries:
        assert entry["cluster_id"] and "src-0" not in str(entry)  # no value of a filter
