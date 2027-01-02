"""The work of a read does not grow with the data of a cluster (issue 1457).

A read that loads all rows of a cluster gives the correct answer, so the other tests pass, and on a
large cluster it takes a minute. This test sends each read to five clusters and measures what the
backend gets from OpenSearch:

- 4 times the findings: the same number of requests, and answers of the same size.
- The same findings on 4 times the images, and on 4 times the hosts: the same number of requests.
- 4 times the triaged findings: the same number of requests, and answers of the same size.

It measures no time, so a slow machine does not change the result. The routes come from the API
schema. So the test measures a new route with a `cluster_id` with no change here, and a new route
without one fails until `OTHERS` has it. A read that must break a rule goes in `GROWS` with its
reason. The push and the export of the report job have a test of their own. The last two tests show
that the rules find the readers of 0.9.14 and 0.10.2, which loaded all rows. Real OpenSearch.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterable, Iterator
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

import httpx
import pytest
from opensearchpy import AIOHttpConnection, AsyncOpenSearch

from backend.core.settings import get_settings
from backend.decisions.lifecycle import DecisionPayload, create_decision
from backend.jobs import periods_sync, report_drain
from backend.main import create_app
from backend.models.envelope import HostEnvelope, HostRun, IngestEnvelope
from backend.query import as_of_t
from backend.query.as_of import register_as_of_t
from backend.query.as_of_t import AsOfTQuery
from backend.query.search import SearchFilters
from backend.services.host_ingest import ingest_host
from backend.services.host_run import close_host_run
from backend.services.ingest import ingest_envelope
from backend.services.ingest_failures import record_ingest_failure
from backend.snapshots.period_build import build_image
from backend.triage.service import TriagePatch, apply_triage
from os_env import OS_URL, requires_opensearch
from test_as_of_t_parity import GOLDEN, RebuildReader, _counts
from test_findings_filters_on_each_route import NEEDS, ROUTES
from test_findings_route import env as env  # the fixture
from test_images_route import _manifest, _refresh
from test_periods_sync import _f

pytestmark = requires_opensearch

NOW = datetime.now(UTC)
FIRST_SCAN, LAST_SCAN = NOW - timedelta(days=20), NOW - timedelta(hours=2)

# A read of a page or of counts got less than 1 byte for each added finding, and a read that loads
# the rows about 1,000 (2026-12-29). The smallest thing to load for a finding, its key, has 64
MOST_BYTES = 5

# each GET route, with the names of its parameters
GETS: dict[str, set[str]] = {
    path: {p["name"] for p in methods["get"].get("parameters", [])}
    for path, methods in create_app().openapi()["paths"].items()
    if "get" in methods
}
FINDINGS, HOST_FINDINGS = "/api/v1/findings", "/api/v1/hosts/findings"
# the audit log also shows the rows with no cluster, such as jobs and settings. The other tests add
# such rows at any time, so the audit reads ask for one action of the seed: a row for each triaged
# finding, so each page of rows has the same number of findings
_OF_CLUSTER = {"action": "acknowledge"}
NEEDS = NEEDS | {
    "/api/v1/audit": _OF_CLUSTER,
    "/api/v1/audit/export.csv": _OF_CLUSTER,
    "/api/v1/audit/facets": _OF_CLUSTER,
    "/api/v1/hosts/findings/groups": {"by": "cve_id"},
    "/api/v1/hosts/scans": {"host_id": "node-0"},
    "/api/v1/images/timeline": {"image_repo": "app-0", "tag": "1"},
    "/api/v1/scanners/ingest-failures": {"scanner": "trivy"},
}
READS: dict[str, tuple[str, dict[str, str]]] = {
    **{
        path.removeprefix("/api/v1/"): (path, NEEDS.get(path, {}))
        for path, params in GETS.items()
        if "cluster_id" in params
    },
    # the page has a code path of its own for some sorts and filters
    "findings, sort first_seen_at": (FINDINGS, {"sort": "first_seen_at"}),
    "findings, sort cvss": (FINDINGS, {"sort": "cvss"}),
    "findings, sort last_scan_at": (FINDINGS, {"sort": "last_scan_at"}),
    "findings, gone": (FINDINGS, {"present": "false"}),
    "findings, gone, sort last_scan_at": (FINDINGS, {"present": "false", "sort": "last_scan_at"}),
    "findings, overdue": (FINDINGS, {"overdue": "true"}),
    "findings, with paths": (FINDINGS, {"locations": "true"}),
    # at a past time, these need the triage of the cluster
    "findings, q": (FINDINGS, {"q": "pkg"}),
    "findings, state": (FINDINGS, {"state": "open"}),
    "findings, assignee": (FINDINGS, {"assignee": "alice"}),
    "findings/groups, by assignee": (f"{FINDINGS}/groups", {"by": "assignee"}),
    "hosts, sort host_id": ("/api/v1/hosts", {"sort": "host_id"}),
    "hosts/findings, gone": (HOST_FINDINGS, {"present": "false"}),
    "hosts/findings, q": (HOST_FINDINGS, {"q": "pkg"}),
}
PAGED = {path for path, params in GETS.items() if "size" in params}
# the routes with no `cluster_id`, and why their work does not follow the data of a cluster
OTHERS = {
    "/api/v1/admin/jobs": "one row for each kind of job",
    "/api/v1/admin/mcp-tokens": "one row for each token",
    "/api/v1/admin/opensearch-runtime": "the state of the store",
    "/api/v1/admin/roles": "one row for each role",
    "/api/v1/admin/snapshots": "one row for each snapshot",
    "/api/v1/admin/users": "one row for each user",
    "/api/v1/clusters": "one row for each cluster",
    "/api/v1/dashboards": "one row for each dashboard",
    "/api/v1/dashboards/export.ndjson": "one row for each dashboard",
    "/api/v1/dashboards/roles": "one row for each role",
    "/api/v1/dashboards/{dashboard_id}": "one dashboard",
    "/api/v1/meta": "the versions of the app",
    "/api/v1/notifications": "the notifications of one user",
    "/api/v1/reports/{report_id}": "one report",
    "/api/v1/reports/{report_id}/download": "the file of one report, which the job made",
    "/api/v1/scan-scope": "a setting that a scanner reads with its token",
    "/api/v1/settings/sla": "a setting",
    "/api/v1/views": "one row for each saved view",
    "/auth/me": "one user",
    "/healthz": "no read of the store",
    "/metrics": "no read of the store",
    "/readyz": "the state of the store",
}
# the reads that give the seed the answer of an empty cluster, and why
NO_DATA = {
    "admin/tokens": "the seed makes no token",
    "scanners/freshness": "it reads the tokens of the cluster",
    "settings/data": "a setting",
    "settings/retirement": "a setting",
    "settings/scan-scope": "a setting",
    "settings/staleness": "a setting",
}
# the reads that the readers of 0.9.14 and 0.10.2 answer from the rows of the cluster
OF_FINDINGS = {r for r, (path, _) in READS.items() if path in (*ROUTES, "/api/v1/trends/findings")}
# the reads that refuse a past time, with their answer. A route with no `as_of` is not here
NOW_ONLY = {
    "findings/top-components": 422,
    "findings/top-values": 422,
    "findings/export.csv": 501,  # at a past time, a job makes the export
    "findings/export.vex": 501,
}
# the rules that a read breaks, and why it must
_AUDIT = ({"size for triage"}, "the file has a row for each change")
_PEOPLE = ({"size for triage"}, "it takes the time to fix from each finding")
_FILE = ({"size for findings", "size for triage"}, "the file has a row for each finding")
_TRIAGE = ({"size for triage"}, "it loads the triage, up to JAVV_PAST_TIME_TRIAGE_LIMIT")
GROWS: dict[str, dict[str, tuple[set[str], str]]] = {
    "now": {
        "audit/export.csv": _AUDIT,
        "contributors": _PEOPLE,
        "contributors/export.csv": _PEOPLE,
        "findings/export.csv": _FILE,
        "findings/export.vex": _FILE,
    },
    "past": {
        "audit/export.csv": _AUDIT,
        "contributors": _PEOPLE,
        "contributors/export.csv": _PEOPLE,
        "findings/facets": _TRIAGE,
        "findings/groups, by assignee": _TRIAGE,
        "findings, assignee": _TRIAGE,
        "findings, overdue": _TRIAGE,
        "findings, q": _TRIAGE,
        "findings, state": _TRIAGE,
        "findings, gone, sort last_scan_at": (
            {"size for findings", "size for triage", "requests for images"},
            "the one page that stays on the scan history (R6 of issue 1429)",
        ),
    },
}


class Work(NamedTuple):
    requests: int
    size: int


class Seed(NamedTuple):
    clusters: dict[str, str]  # by the names of SIZES
    t: datetime  # a past time, after all scans and all triage


class Size(NamedTuple):
    images: int
    findings: int  # of the first scan of each image. The last one has 3 of 4, so one of 4 is gone
    triaged: int
    hosts: int
    host_findings: int  # as `findings`, for each host


# The small cluster must fill the lists of top values (100) and each page, also the page of triaged
# findings. In `more_triage`, the open findings must fill a page. If not, a longer list looks like a
# read that grows. The CSV and VEX exports have pages of 500 rows, so each file here has one page.
# `empty` gives the answer of a read that finds nothing
PAGE = 20
SIZES = {
    "small": Size(1, 160, 20, 1, 160),
    "more_findings": Size(1, 640, 20, 1, 640),
    "more_images": Size(4, 40, 20, 1, 160),
    "more_hosts": Size(1, 160, 20, 4, 40),
    "more_triage": Size(1, 160, 80, 1, 160),
    "empty": Size(0, 0, 0, 0, 0),
}
ADDED_FINDINGS = SIZES["more_findings"].findings - SIZES["small"].findings
ADDED_TRIAGE = SIZES["more_triage"].triaged - SIZES["small"].triaged


def _scan(cluster: str, image: int, order: int, at: datetime, findings: int) -> IngestEnvelope:
    entries = [
        _f(f"{n}-a", severity="CRITICAL", locations=[f"usr/lib/{n}"]) for n in range(findings)
    ]
    return IngestEnvelope.model_validate(
        dict(GOLDEN)
        | {
            "schema_version": 5,  # the first one with file paths
            "cluster_id": cluster,
            # nothing in common: a read can send a request for each image, repository or namespace
            "image_digest": f"sha256:{image + 1:064x}",
            "image_ref": f"app-{image}:1",
            "namespaces": [f"ns-{image}"],
            "scan_run_id": f"run-{order}",
            "scan_order": order,
            "last_seen_at": at.isoformat(),
            "findings": entries,
            "counts": _counts(entries),
        }
    )


async def _seed(client: AsyncOpenSearch, cluster: str, images: int, findings: int) -> None:
    for image in range(images):
        await ingest_envelope(client, _scan(cluster, image, 1, FIRST_SCAN, findings))
        await ingest_envelope(client, _scan(cluster, image, 2, LAST_SCAN, findings * 3 // 4))
    await _manifest(
        client,
        cluster_id=cluster,
        inventory_run_id="run-2",
        inventory_order=1,
        ts=LAST_SCAN.isoformat(),
    )
    await _refresh(client, cluster)
    if not images:
        return
    # the job looked at the cluster, so the reads at a past time take the period rows
    waiting, _ = await periods_sync._check(client, cluster, "", all_images=False)
    for digest in waiting:
        assert await build_image(client, cluster, digest, prefix="")
    await _refresh(client, cluster)


# The filter counts of the hosts get each source package. A host has the packages of its system, so
# more findings do not add packages. The small cluster has all of them
HOST_PACKAGES = 120


async def _seed_hosts(client: AsyncOpenSearch, cluster: str, hosts: int, findings: int) -> None:
    for order, at, count in ((1, FIRST_SCAN, findings), (2, LAST_SCAN, findings * 3 // 4)):
        cycle = {
            "schema_version": 1,
            "cluster_id": cluster,
            "scanner": "trivy",
            "scan_run_id": f"hosts-{order}",
            "scan_order": order,
            "last_seen_at": at.isoformat(),
        }
        entries = [
            {
                "vuln_id": f"CVE-2026-{n:04d}",
                "source_package": f"pkg-{n % HOST_PACKAGES}",
                "package_name": f"lib-{n}",
                "package_version": "1",
                "severity": "CRITICAL",
            }
            for n in range(count)
        ]
        names = [f"node-{n}" for n in range(hosts)]
        for name in names:
            env = {**cycle, "host_id": name, "host_group": f"pool-{name}", "findings": entries}
            await ingest_host(client, HostEnvelope.model_validate(env))
        if names:
            scanned = [{"host_id": name, "state": "scanned"} for name in names]
            await close_host_run(client, HostRun.model_validate({**cycle, "hosts": scanned}))
            if order == 2:
                # nobody scans the hosts in a third cycle, so the list also reads their last scans
                later = {"scan_run_id": "hosts-3", "scan_order": 3, "last_seen_at": NOW.isoformat()}
                none = [{"host_id": n, "state": "not_scanned", "reason": "a_reason"} for n in names]
                run = HostRun.model_validate({**cycle, **later, "hosts": none})
                await close_host_run(client, run)
    await client.indices.refresh(
        index=f"javv-host-findings-{cluster}-*,javv-host-scans-{cluster}-*"
    )


async def _people(client: AsyncOpenSearch, cluster: str, triaged: int) -> None:
    """What people and a failed push add to a cluster."""
    query = {"bool": {"filter": [{"term": {"cluster_id": cluster}}, {"term": {"present": True}}]}}
    # in the order of the page, so each cluster has the triaged rows on its first page
    body = {"size": triaged, "query": query, "sort": ["finding_key"]}
    found = await client.search(index="findings", body=body)
    patch = TriagePatch(state="acknowledged", assignee="alice")
    decision = DecisionPayload.model_validate(
        {
            "type": "risk_accepted",
            "cve_id": "CVE-2026-0003",
            "scope": {"namespaces": [], "images": []},
            "apply_both_scanners": True,
            "justification": "a test",
            "expiry": (NOW + timedelta(days=9)).isoformat(),
            "cluster_id": cluster,
        }
    )
    failure = {"reason": "clock_skew", "status": 422, "error": "a test"}
    # each write waits for the next refresh of the index, so they wait together
    await asyncio.gather(
        *(
            apply_triage(client, actor="u-grow", finding_key=hit["_id"], patch=patch)
            for hit in found["hits"]["hits"]
        )
    )
    await create_decision(client, actor="u-grow", payload=decision)
    await record_ingest_failure(
        client, failure_id=uuid.uuid4().hex, cluster_id=cluster, scanner="trivy", **failure
    )


@pytest.fixture(scope="module")
def seed() -> Seed:
    """One seed for the file: it takes most of the time."""
    clusters = {name: f"c-grow-{uuid.uuid4().hex[:8]}" for name in SIZES}

    async def run() -> None:
        # a connection for each triage write: with the usual 10, the last ones run out of time
        writes = sum(size.triaged for size in SIZES.values())
        client = AsyncOpenSearch(hosts=[OS_URL], maxsize=writes)
        for name, size in SIZES.items():
            await _seed(client, clusters[name], size.images, size.findings)
            await _seed_hosts(client, clusters[name], size.hosts, size.host_findings)
        full = {name: size.triaged for name, size in SIZES.items() if size.images}
        await asyncio.gather(*(_people(client, clusters[name], n) for name, n in full.items()))
        await client.indices.refresh(index="javv-ingest-failures-c-grow-*")
        await client.close()

    asyncio.run(run())
    return Seed(clusters, datetime.now(UTC))


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[int]]:
    """One entry for each request to OpenSearch of this process: the size of its answer, as it comes
    from the network. A request that ends with an error counts too, with the size 0."""
    sizes: list[int] = []
    real = AIOHttpConnection.perform_request

    async def perform_request(self: AIOHttpConnection, *args: Any, **kwargs: Any) -> Any:
        sizes.append(0)
        entry = len(sizes) - 1
        status, headers, data = await real(self, *args, **kwargs)
        sizes[entry] = len(data)
        return status, headers, data

    monkeypatch.setattr(AIOHttpConnection, "perform_request", perform_request)
    # each page of the test leaves its search open, and a user can have 10
    monkeypatch.setenv("JAVV_MAX_CONCURRENT_PITS_PER_PRINCIPAL", "100")
    get_settings.cache_clear()
    yield sizes
    monkeypatch.undo()
    get_settings.cache_clear()


@pytest.fixture
async def past_reader() -> AsyncIterator[None]:
    register_as_of_t(AsOfTQuery())
    yield
    register_as_of_t(None)


async def _works(
    env: Any, seed: Seed, answers: list[int], when: str, reads: Iterable[str] = READS
) -> dict[str, dict[str, Work]]:
    """What each read gets from OpenSearch, by read and by cluster."""
    works: dict[str, dict[str, Work]] = {}
    texts: dict[str, dict[str, str]] = {}
    login, client = env
    http: httpx.AsyncClient = await login()
    user = (await http.get("/auth/me")).json()["user"]["username"]
    body = {"doc": {"capabilities": ["*"]}}
    await client.update(index="system-users", id=user, body=body, params={"refresh": "true"})
    for name, cluster in seed.clusters.items():
        for read in sorted(reads):
            path, params = READS[read]
            if when == "past" and (read in NOW_ONLY or "as_of" not in GETS[path]):
                continue
            at = {"as_of": seed.t.isoformat()} if when == "past" else {}
            size = {"size": str(PAGE)} if path in PAGED else {}
            answers.clear()
            r = await http.get(path, params={"cluster_id": cluster, **params, **at, **size})
            # a read that refuses gives a small answer of one size for each cluster
            assert r.status_code == 200, (read, r.text[:200])
            works.setdefault(read, {})[name] = Work(len(answers), sum(answers))
            texts.setdefault(read, {})[name] = r.text.replace(cluster, "")
    # and so does a read that finds nothing
    nothing = {read for read, text in texts.items() if text["small"] == text["empty"]}
    wrong = nothing ^ (set(NO_DATA) & set(works))
    assert not wrong, f"find nothing in the seed, or have data and are in NO_DATA: {wrong}"
    return works


def _faults(work: dict[str, Work]) -> dict[str, str]:
    """The rules that a read breaks, each with what it did."""
    small = work["small"]
    faults: dict[str, str] = {}
    for what, added in (("findings", ADDED_FINDINGS), ("triage", ADDED_TRIAGE)):
        if (more := (work[f"more_{what}"].size - small.size) / added) > MOST_BYTES:
            faults[f"size for {what}"] = f"{more:.0f} bytes more for each added one"
    for what in ("findings", "images", "hosts", "triage"):
        if (now := work[f"more_{what}"].requests) > small.requests:
            faults[f"requests for {what}"] = f"{now} for 4 times as many, not {small.requests}"
    return faults


def test_each_rule_finds_the_smallest_fault() -> None:
    same = Work(6, 30_000)
    work = {name: same for name in SIZES}
    assert _faults(work) == {}
    # the key of a finding has 64 characters
    for what, added in (("findings", ADDED_FINDINGS), ("triage", ADDED_TRIAGE)):
        keys = Work(6, 30_000 + 64 * added)
        assert set(_faults(work | {f"more_{what}": keys})) == {f"size for {what}"}
    for what in ("findings", "images", "hosts", "triage"):
        one_more = Work(7, 30_000)
        assert set(_faults(work | {f"more_{what}": one_more})) == {f"requests for {what}"}


def test_each_route_is_here() -> None:
    """A new route with no `cluster_id` needs a line in `OTHERS`, with the reason."""
    assert {path for path, params in GETS.items() if "cluster_id" not in params} == set(OTHERS)


@pytest.mark.parametrize("when", ["now", "past"])
async def test_the_work_of_a_read_does_not_grow(
    env: Any, past_reader: None, seed: Seed, answers: list[int], when: str
) -> None:
    works = await _works(env, seed, answers, when)
    faults = {read: _faults(work) for read, work in works.items()}
    allowed = {read: rules for read, (rules, _) in GROWS[when].items()}
    # not equal also when a read does not break its rule any more: then it leaves the list
    wrong = [
        f"{read}: {faults.get(read)}, and GROWS has {allowed.get(read, 'nothing')}"
        for read in sorted(faults.keys() | allowed.keys())
        if set(faults.get(read, {})) != allowed.get(read, set())
    ]
    assert not wrong, "\n".join(wrong)


async def test_a_read_that_refuses_a_past_time_is_on_the_list(
    env: Any, past_reader: None, seed: Seed
) -> None:
    http = await env[0]()
    for read, status in NOW_ONLY.items():
        path, params = READS[read]
        at = {"cluster_id": seed.clusters["small"], "as_of": seed.t.isoformat()}
        assert (await http.get(path, params={**params, **at})).status_code == status, read


def _documents(client: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The documents of each bulk request and of each `update_by_query` of `client`."""
    written: list[int] = []
    real_bulk, real_update = client.bulk, client.update_by_query

    async def bulk(*args: Any, **kwargs: Any) -> Any:
        response = await real_bulk(*args, **kwargs)
        written.append(len(response["items"]))
        return response

    async def update_by_query(*args: Any, **kwargs: Any) -> Any:
        response = await real_update(*args, **kwargs)
        written.append(response["updated"])
        return response

    monkeypatch.setattr(client, "bulk", bulk)
    monkeypatch.setattr(client, "update_by_query", update_by_query)
    return written


async def test_a_scan_with_no_change_writes_two_documents_for_each_finding(
    answers: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row in the scan history and an update of the current finding, by design. The other two are
    the scan and its image. A change of this number is a decision, not a detail. The records of the
    scan order and of the period rows are requests of their own, whose number does not grow."""
    client = AsyncOpenSearch(hosts=[OS_URL])
    written = _documents(client, monkeypatch)
    requests: set[int] = set()
    for findings in (30, 120):
        cluster = f"c-grow-{uuid.uuid4().hex[:8]}"
        await ingest_envelope(client, _scan(cluster, 0, 1, FIRST_SCAN, findings))
        await _refresh(client, cluster)
        answers.clear()
        written.clear()
        await ingest_envelope(client, _scan(cluster, 0, 2, LAST_SCAN, findings))
        assert sum(written) == 2 * findings + 2
        requests.add(len(answers))
    await client.close()
    assert len(requests) == 1, requests


async def test_the_scan_of_a_host_with_no_change_writes_no_row(
    answers: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two documents are the record of the scan and the state row of the host. A push with a
    change also writes the state row before its rows. The number of requests does not grow with the
    findings, also when each row changes."""
    client = AsyncOpenSearch(hosts=[OS_URL])
    written = _documents(client, monkeypatch)
    requests: dict[str, set[int]] = {"changed": set(), "unchanged": set()}
    for findings in (30, 120):
        cluster = f"c-grow-{uuid.uuid4().hex[:8]}"
        for order, scan, result in (
            (1, "a", "changed"),
            (2, "b", "changed"),
            (3, "b", "unchanged"),
        ):
            entry = {"vuln_id": "CVE-2026-1", "package_name": "p", "package_version": scan}
            entries = [
                entry | {"source_package": f"s-{n}", "severity": "LOW"} for n in range(findings)
            ]
            env = HostEnvelope.model_validate(
                {
                    "schema_version": 1,
                    "cluster_id": cluster,
                    "scanner": "trivy",
                    "host_id": "node-1",
                    "scan_run_id": f"run-{order}",
                    "scan_order": order,
                    "last_seen_at": (FIRST_SCAN + timedelta(hours=order)).isoformat(),
                    "findings": entries,
                }
            )
            answers.clear()
            written.clear()
            assert (await ingest_host(client, env)).result == result
            # a changed row: a copy of the old one, and an update of the open one
            rows = {1: findings, 2: 2 * findings, 3: 0}[order]
            assert sum(written) == rows + (3 if rows else 2)
            if order > 1:  # the first push makes the indices
                requests[result].add(len(answers))
    await client.close()
    assert {result: len(numbers) for result, numbers in requests.items()} == {
        "changed": 1,
        "unchanged": 1,
    }, requests


async def test_the_end_of_a_host_cycle_writes_one_record_for_each_host(
    answers: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """And one for the cycle. The number of requests does not grow with the hosts."""
    client = AsyncOpenSearch(hosts=[OS_URL])
    written = _documents(client, monkeypatch)
    cluster = f"c-grow-{uuid.uuid4().hex[:8]}"
    requests: list[int] = []
    for order, hosts in ((1, 1), (2, 30), (3, 120)):  # the first one makes the index
        run = HostRun.model_validate(
            {
                "schema_version": 1,
                "cluster_id": cluster,
                "scanner": "trivy",
                "scan_run_id": f"run-{order}",
                "scan_order": order,
                "last_seen_at": FIRST_SCAN.isoformat(),
                "hosts": [
                    {"host_id": f"node-{n}", "state": "scanned"}
                    if n % 2  # JAVV looks for the scan of each one
                    else {"host_id": f"node-{n}", "state": "not_scanned", "reason": "tainted"}
                    for n in range(hosts)
                ],
            }
        )
        answers.clear()
        written.clear()
        await close_host_run(client, run)
        assert sum(written) == hosts + 1
        requests.append(len(answers))
    await client.close()
    assert requests[1] == requests[2], requests


async def test_the_export_of_the_report_job_reads_the_period_rows_in_pages(
    seed: Seed, answers: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """At a past time. More findings give more pages, and each page has the same size. From the scan
    history, more images also give more requests."""
    monkeypatch.setattr(as_of_t, "_EXPORT_PAGE", PAGE)
    client = AsyncOpenSearch(hosts=[OS_URL])
    work: dict[str, Work] = {}
    for name, cluster in seed.clusters.items():
        answers.clear()
        pages = report_drain._rows_at(
            client, cluster_id=cluster, t=seed.t, filters=SearchFilters(), prefix=""
        )
        async with aclosing(pages):
            rows = [len(page) async for page in pages]
        assert sum(rows) == SIZES[name].images * (SIZES[name].findings * 3 // 4)
        assert max(rows, default=0) <= PAGE
        work[name] = Work(len(answers), sum(answers))
    await client.close()
    assert set(_faults(work)) == _FILE[0] | {"requests for findings"}, _faults(work)


async def test_the_rules_find_the_reader_that_loads_the_rows_at_a_past_time(
    env: Any, past_reader: None, history_reads: None, seed: Seed, answers: list[int]
) -> None:
    """The reads of 0.10.2: without the period rows, each one loads all rows of the cluster."""
    works = await _works(env, seed, answers, "past", OF_FINDINGS)
    rule = "size for findings"
    assert {read for read, work in works.items() if rule not in _faults(work)} == set()


async def test_the_rules_find_the_reader_that_asks_for_the_images_apart(
    env: Any, history_reads: None, seed: Seed, answers: list[int]
) -> None:
    """The reads of 0.9.14: they rebuild the history of each image."""
    register_as_of_t(RebuildReader())
    try:
        works = await _works(env, seed, answers, "past", OF_FINDINGS)
    finally:
        register_as_of_t(None)
    rule = "requests for images"
    assert {read for read, work in works.items() if rule not in _faults(work)} == set()
