"""The work of a read does not grow with the findings of a cluster (issue 1457).

A read that loads all rows of a cluster gives the correct answer, so the other tests pass, and on a
large cluster it takes a minute. This test sends each read to three clusters and measures what the
backend gets from OpenSearch:

- 4 times the findings: the same number of requests, and answers of the same size.
- The same findings on 4 times the images: the same number of requests.

It measures no time, so a slow machine does not change the result. The routes with the filters of
the Findings screen come from the app, so the test measures a new one with no change here. When it
refuses a past time, it goes in `NOW_ONLY`. A read that must break a rule goes in `GROWS` with its
reason. The last two tests show that the rules find the readers of 0.9.14 and 0.10.2, which loaded
all rows. Real OpenSearch.

One growth is not here: a read at a past time loads the state and the owner of each finding that
somebody triaged, up to `JAVV_PAST_TIME_TRIAGE_LIMIT`. So each cluster has the same two of them.
"""

import asyncio
import inspect
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

import httpx
import pytest
from opensearchpy import AIOHttpConnection, AsyncOpenSearch

from backend.core.settings import get_settings
from backend.jobs import periods_sync
from backend.main import create_app
from backend.models.envelope import IngestEnvelope
from backend.query.as_of import register_as_of_t
from backend.query.as_of_t import AsOfTQuery
from backend.services.ingest import ingest_envelope
from backend.snapshots.period_build import build_image
from backend.triage.service import TriagePatch, apply_triage
from os_env import OS_URL, requires_opensearch
from test_as_of_t_parity import GOLDEN, RebuildReader, _counts
from test_findings_filters_on_each_route import NEEDS, ROUTES
from test_findings_route import env as env  # the fixture
from test_images_route import _manifest, _refresh
from test_mcp_read_tools import get_routes
from test_periods_sync import _f

pytestmark = requires_opensearch

NOW = datetime.now(UTC)
FIRST_SCAN, LAST_SCAN = NOW - timedelta(days=20), NOW - timedelta(hours=2)

# A read of a page or of counts got less than 1 byte for each added finding, and a read that loads
# the rows about 1,000 (2026-12-29). The smallest thing to load for a finding, its key, has 64
MOST_BYTES_PER_FINDING = 5

FINDINGS = "/api/v1/findings"
READS: dict[str, tuple[str, dict[str, str]]] = {
    **{path.removeprefix("/api/v1/"): (path, NEEDS.get(path, {})) for path in ROUTES},
    "trends/findings": ("/api/v1/trends/findings", {}),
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
}
# the routes with pages: the small cluster must fill a page
PAGED = {
    p for p, route in get_routes(create_app()) if "size" in inspect.signature(route).parameters
}
# the reads that refuse a past time, with their answer
NOW_ONLY = {
    "findings/top-components": 422,
    "findings/top-values": 422,
    "findings/export.csv": 501,  # at a past time, a job makes the export
    "findings/export.vex": 501,
}
# the rules that a read breaks, and why it must
GROWS: dict[str, dict[str, tuple[set[str], str]]] = {
    "now": {
        "findings/export.csv": ({"size"}, "the file has a row for each finding"),
        "findings/export.vex": ({"size"}, "the file has a statement for each finding"),
    },
    "past": {
        "findings, gone, sort last_scan_at": (
            {"size", "requests for images"},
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


# images, findings of the first scan of each image. The last scan has 3 of 4 findings, so one of 4
# is gone. The lists of top values give 100 at most, and the small cluster must fill them: if not,
# a longer list looks like a read that grows. `empty` gives the answer of a read that finds nothing
SIZES = {"small": (1, 160), "more_findings": (1, 640), "more_images": (4, 40), "empty": (0, 0)}
ADDED = SIZES["more_findings"][1] - SIZES["small"][1]
TRIAGED = 2


def _scan(cluster: str, image: int, order: int, at: datetime, findings: int) -> IngestEnvelope:
    entries = [
        _f(f"{n}-a", severity="CRITICAL", locations=[f"usr/lib/{n}"]) for n in range(findings)
    ]
    return IngestEnvelope.model_validate(
        dict(GOLDEN)
        | {
            "schema_version": 5,  # the first one with file paths
            "cluster_id": cluster,
            "image_digest": f"sha256:{image + 1:064x}",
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


async def _triage(client: AsyncOpenSearch, cluster: str) -> None:
    query = {"bool": {"filter": [{"term": {"cluster_id": cluster}}, {"term": {"present": True}}]}}
    found = await client.search(index="findings", body={"size": TRIAGED, "query": query})
    patch = TriagePatch(state="acknowledged", assignee="alice")
    for hit in found["hits"]["hits"]:
        await apply_triage(client, actor="u-grow", finding_key=hit["_id"], patch=patch)


@pytest.fixture(scope="module")
def seed() -> Seed:
    """One seed for the file: it takes most of the time."""
    clusters = {name: f"c-grow-{uuid.uuid4().hex[:8]}" for name in SIZES}

    async def run() -> None:
        client = AsyncOpenSearch(hosts=[OS_URL])
        for name, size in SIZES.items():
            await _seed(client, clusters[name], *size)
        # each write waits for the next refresh of the index, so the clusters wait together
        await asyncio.gather(*(_triage(client, cluster) for cluster in clusters.values()))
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
    login: Any, seed: Seed, answers: list[int], when: str
) -> dict[str, dict[str, Work]]:
    """What each read gets from OpenSearch, by read and by cluster."""
    works: dict[str, dict[str, Work]] = {}
    texts: dict[str, dict[str, str]] = {}
    http: httpx.AsyncClient = await login()
    for name, cluster in seed.clusters.items():
        for read, (path, params) in READS.items():
            if when == "past" and read in NOW_ONLY:
                continue
            at = {"as_of": seed.t.isoformat()} if when == "past" else {}
            size = {"size": "25"} if path in PAGED else {}
            answers.clear()
            r = await http.get(path, params={"cluster_id": cluster, **params, **at, **size})
            # a read that refuses gives a small answer of one size for each cluster
            assert r.status_code == 200, (read, r.text[:200])
            works.setdefault(read, {})[name] = Work(len(answers), sum(answers))
            texts.setdefault(read, {})[name] = r.text.replace(cluster, "")
    # and so does a read that finds nothing
    nothing = [read for read, text in texts.items() if text["small"] == text["empty"]]
    assert not nothing, f"these reads find nothing in the seed: {nothing}"
    return works


def _faults(work: dict[str, Work]) -> dict[str, str]:
    """The rules that a read breaks, each with what it did."""
    small, findings, images = (work[c] for c in ("small", "more_findings", "more_images"))
    faults: dict[str, str] = {}
    if (more := (findings.size - small.size) / ADDED) > MOST_BYTES_PER_FINDING:
        faults["size"] = f"{more:.0f} bytes more for each added finding"
    for rule, now in (("requests for findings", findings), ("requests for images", images)):
        if now.requests > small.requests:
            faults[rule] = f"{now.requests} for 4 times as many, not {small.requests}"
    return faults


def test_each_rule_finds_the_smallest_fault() -> None:
    same = Work(6, 30_000)
    work = {"small": same, "more_findings": same, "more_images": same}
    assert _faults(work) == {}
    # the key of a finding has 64 characters
    keys = Work(6, 30_000 + 64 * ADDED)
    assert set(_faults(work | {"more_findings": keys})) == {"size"}
    one_more = Work(7, 30_000)
    assert set(_faults(work | {"more_findings": one_more})) == {"requests for findings"}
    assert set(_faults(work | {"more_images": one_more})) == {"requests for images"}


@pytest.mark.parametrize("when", ["now", "past"])
async def test_the_work_of_a_read_does_not_grow(
    env: Any, past_reader: None, seed: Seed, answers: list[int], when: str
) -> None:
    works = await _works(env[0], seed, answers, when)
    faults = {read: found for read, work in works.items() if (found := _faults(work))}
    allowed = {read: rules for read, (rules, _) in GROWS[when].items()}
    # equal, so a rule that a read does not break any more leaves the list
    assert {read: set(found) for read, found in faults.items()} == allowed, faults


async def test_a_read_that_refuses_a_past_time_is_on_the_list(
    env: Any, past_reader: None, seed: Seed
) -> None:
    http = await env[0]()
    for read, status in NOW_ONLY.items():
        path, params = READS[read]
        at = {"cluster_id": seed.clusters["small"], "as_of": seed.t.isoformat()}
        assert (await http.get(path, params={**params, **at})).status_code == status, read


async def test_the_rules_find_the_reader_that_loads_the_rows_at_a_past_time(
    env: Any, past_reader: None, history_reads: None, seed: Seed, answers: list[int]
) -> None:
    """The reads of 0.10.2: without the period rows, each one loads all rows of the cluster."""
    works = await _works(env[0], seed, answers, "past")
    assert {read for read, work in works.items() if "size" not in _faults(work)} == set()


async def test_the_rules_find_the_reader_that_asks_for_the_images_apart(
    env: Any, history_reads: None, seed: Seed, answers: list[int]
) -> None:
    """The reads of 0.9.14: they rebuild the history of each image."""
    register_as_of_t(RebuildReader())
    try:
        works = await _works(env[0], seed, answers, "past")
    finally:
        register_as_of_t(None)
    rule = "requests for images"
    assert {read for read, work in works.items() if rule not in _faults(work)} == set()
