"""The work of a read does not grow with the findings of a cluster (issue 1457).

A read that loads all rows of a cluster gives the correct answer, so the other tests pass, and on a
large cluster it takes a minute. This test sends each read to three clusters and measures what the
backend gets from OpenSearch:

- 4 times the findings: the same number of requests, and answers of the same size.
- The same findings on 4 times the images: the same number of requests.

It measures no time, so a slow machine does not change the result. The routes with the filters of
the Findings screen come from the app, so a new one is in the test with no change here. A read that
must grow goes in `GROWS` with its reason. The last two tests show that this test finds the readers
of 0.9.14 and 0.10.2, which loaded all rows. Real OpenSearch.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

import httpx
import pytest
from opensearchpy import AIOHttpConnection, AsyncOpenSearch

from backend.jobs import periods_sync
from backend.models.envelope import IngestEnvelope
from backend.query.as_of import register_as_of_t
from backend.query.as_of_t import AsOfTQuery
from backend.services.ingest import ingest_envelope
from backend.snapshots.period_build import build_image
from os_env import OS_URL, requires_opensearch
from test_as_of_t_parity import GOLDEN, RebuildReader, _counts
from test_findings_filters_on_each_route import NEEDS, ROUTES
from test_findings_route import env as env  # the fixture
from test_images_route import _manifest, _refresh
from test_periods_sync import _f

pytestmark = requires_opensearch

NOW = datetime.now(UTC)
FIRST_SCAN, LAST_SCAN = NOW - timedelta(days=20), NOW - timedelta(hours=2)
T = NOW - timedelta(hours=1)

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
}
# the reads that refuse a past time, with their answer
NOW_ONLY = {
    "findings/top-components": 422,
    "findings/top-values": 422,
    "findings/export.csv": 501,  # at a past time, a job makes the export
    "findings/export.vex": 501,
}
GROWS: dict[str, dict[str, str]] = {
    "now": {
        "findings/export.csv": "the file has a row for each finding",
        "findings/export.vex": "the file has a statement for each finding",
    },
    "past": {
        "findings, gone, sort last_scan_at": "the one page that stays on the scan history (R6 of "
        "issue 1429)",
    },
}


class Work(NamedTuple):
    requests: int
    size: int


class Clusters(NamedTuple):
    small: str
    more_findings: str
    more_images: str
    empty: str  # no scan: what a read answers when it finds nothing


# images, findings of the first scan of each image. The last scan has 3 of 4 findings, so one of 4
# is gone. The lists of top values give 100 at most, and the small cluster must fill them: if not,
# a longer list looks like a read that grows
SIZES = {"small": (1, 160), "more_findings": (1, 640), "more_images": (4, 40)}
_ADDED = 640 - 160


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
    # the job looked at the cluster, so the reads at a past time take the period rows
    waiting, _ = await periods_sync._check(client, cluster, "", all_images=False)
    for digest in waiting:
        assert await build_image(client, cluster, digest, prefix="")
    await _refresh(client, cluster)


@pytest.fixture(scope="module")
def clusters() -> Clusters:
    """One seed for the file: it takes most of the time."""
    names = Clusters(*(f"c-grow-{uuid.uuid4().hex[:8]}" for _ in Clusters._fields))

    async def run() -> None:
        client = AsyncOpenSearch(hosts=[OS_URL])
        for name, size in SIZES.items():
            await _seed(client, getattr(names, name), *size)
        await client.close()

    asyncio.run(run())
    return names


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The size of each answer that a client of this process gets from OpenSearch, as it comes from
    the network."""
    sizes: list[int] = []
    real = AIOHttpConnection.perform_request

    async def perform_request(self: AIOHttpConnection, *args: Any, **kwargs: Any) -> Any:
        status, headers, data = await real(self, *args, **kwargs)
        sizes.append(len(data))
        return status, headers, data

    monkeypatch.setattr(AIOHttpConnection, "perform_request", perform_request)
    return sizes


@pytest.fixture
async def past_reader() -> AsyncIterator[None]:
    register_as_of_t(AsOfTQuery())
    yield
    register_as_of_t(None)


async def _works(
    login: Any, clusters: Clusters, answers: list[int], when: str
) -> dict[str, dict[str, Work]]:
    """What each read gets from OpenSearch, by read and by cluster."""
    works: dict[str, dict[str, Work]] = {}
    texts: dict[str, dict[str, str]] = {}
    for name, cluster in clusters._asdict().items():
        http: httpx.AsyncClient = await login()  # a user can have 10 pages open at one time
        for read, (path, params) in READS.items():
            if when == "past" and read in NOW_ONLY:
                continue
            at = {"as_of": T.isoformat()} if when == "past" else {}
            size = {"size": "25"} if path in (FINDINGS, f"{FINDINGS}/groups") else {}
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


def _more_bytes(work: dict[str, Work]) -> float:
    """The bytes that the backend gets for each added finding."""
    return (work["more_findings"].size - work["small"].size) / _ADDED


def _fault(work: dict[str, Work]) -> str | None:
    small, findings, images = (work[c] for c in ("small", "more_findings", "more_images"))
    if (more := _more_bytes(work)) > MOST_BYTES_PER_FINDING:
        return f"gets {more:.0f} bytes more for each added finding"
    if findings.requests > small.requests:
        return f"{findings.requests} requests for 4 times the findings, not {small.requests}"
    if images.requests > small.requests:
        return f"{images.requests} requests for 4 times the images, not {small.requests}"
    return None


@pytest.mark.parametrize("when", ["now", "past"])
async def test_the_work_of_a_read_does_not_grow(
    env: Any, past_reader: None, clusters: Clusters, answers: list[int], when: str
) -> None:
    works = await _works(env[0], clusters, answers, when)
    faults = {read: fault for read, work in works.items() if (fault := _fault(work))}
    assert {r: f for r, f in faults.items() if r not in GROWS[when]} == {}
    # an exception that does not grow any more leaves the list
    assert set(GROWS[when]) <= set(faults)


async def test_a_read_that_refuses_a_past_time_is_on_the_list(
    env: Any, past_reader: None, clusters: Clusters
) -> None:
    http = await env[0]()
    for read, status in NOW_ONLY.items():
        path, params = READS[read]
        at = {"cluster_id": clusters.small, "as_of": T.isoformat()}
        assert (await http.get(path, params={**params, **at})).status_code == status, read


async def test_the_test_finds_the_reader_that_loads_the_rows_at_a_past_time(
    env: Any, past_reader: None, history_reads: None, clusters: Clusters, answers: list[int]
) -> None:
    """The reads of 0.10.2: without the period rows, each one loads all rows of the cluster."""
    works = await _works(env[0], clusters, answers, "past")
    assert {read for read, work in works.items() if _more_bytes(work) < 500} == set()


async def test_the_test_finds_the_reader_that_asks_once_for_each_image(
    env: Any, history_reads: None, clusters: Clusters, answers: list[int]
) -> None:
    """The reads of 0.9.14: they rebuild the history of each image."""
    register_as_of_t(RebuildReader())
    try:
        works = await _works(env[0], clusters, answers, "past")
    finally:
        register_as_of_t(None)
    more = {r for r, w in works.items() if w["more_images"].requests > w["small"].requests}
    assert more == set(works)
