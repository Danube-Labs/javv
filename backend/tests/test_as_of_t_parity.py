"""The parity test of the past-time reader (issue 1318, slice 2).

A reference reader and a candidate reader answer the same cases, and the SHA-256 of the
canonical JSON of each answer must be equal. The reference is the rebuild for each read
(`RebuildReader`). The candidate is `AsOfTQuery`: from slice 3 on, its reads of present rows
come from the rows of the latest runs. With the period rows (issue 1429), each read comes from
them, and the test compares these too (`PeriodsReader`).
The planted-error tests prove that the compare finds a difference.

Each seed is an edge case of the scan history, written by the real writers into a store of its
own. The time grid comes from that store: each scan, triage and decision time, 1 ms before and
after it, a time before the first event and a time after the last one. The core reads run at
each time; the full set (all sorts and orders, each facet, each group, each filter alone with
"is" and "is not") runs at the time after the last event and at the middle event time.
"""

import asyncio
import dataclasses
import difflib
import hashlib
import json
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from opensearchpy import AsyncOpenSearch

from backend.decisions.lifecycle import (
    DecisionPayload,
    DecisionScope,
    create_decision,
    revoke_decision,
)
from backend.jobs import periods_sync
from backend.models.envelope import IngestEnvelope
from backend.query import as_of_t
from backend.query.aggs import SEARCHABLE_FACETS
from backend.query.as_of_periods import NotFromPeriods
from backend.query.as_of_t import (
    _FACET_FIELDS,
    _GROUP_FIELDS,
    _SORT_FIELDS,
    AsOfTQuery,
)
from backend.query.search import SearchFilters
from backend.services.ingest import build_docs, ingest_envelope
from backend.triage.bulk import apply_bulk_triage
from backend.triage.service import TriagePatch, apply_triage
from os_env import requires_opensearch

GOLDEN = json.loads((Path(__file__).parent / "fixtures/envelope-trivy-golden.json").read_text())
CLUSTER = GOLDEN["cluster_id"]
DIGEST = GOLDEN["image_digest"]
ORDER = GOLDEN["scan_order"]
# the second image of the two-scanner seed: another digest, scanned in another cycle
DIGEST_2 = "sha256:" + "bb22" * 16
# the read windows of the trends: wide enough for each seed, which writes its scans now
DAYS = 30
# small pages, so that each walk has several pages on a seed of 29 findings
PAGE = 7


async def all_rows(pages: AsyncIterator[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """The rows of an export (`findings_snapshot`) as one list."""
    return [row async for rows in pages for row in rows]


class RebuildReader(AsOfTQuery):
    """The reference: each read on the rebuild of the history, as before slice 3. A read of
    present rows takes the rows of the rebuild, and its filters leave out the gone ones. The
    rebuild gives the paths of each row, so a page of the reference does not read them again."""

    async def _present(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        *,
        steps: Any,
        prefix: str = "",
        image_digest: str | None = None,
    ) -> list[dict[str, Any]]:
        return await self._reconstruct(
            client,
            cluster_id,
            t,
            steps=steps,
            prefix=prefix,
            locations=True,
            image_digest=image_digest,
        )

    async def _from_periods(self, *_: Any, **__: Any) -> None:
        return None

    async def _page_paths(
        self, client: AsyncOpenSearch, cluster_id: str, page: list[dict[str, Any]], *, prefix: str
    ) -> list[dict[str, Any]]:
        return page

    async def _pages_from_periods(self, *_: Any, **__: Any) -> AsyncGenerator[Any]:
        raise NotFromPeriods(None)
        yield

    async def findings_snapshot(
        self, client: AsyncOpenSearch, *, locations: bool = False, **kw: Any
    ) -> AsyncGenerator[list[dict[str, Any]]]:
        async for rows in super().findings_snapshot(client, locations=locations, **kw):
            # the rebuild above always holds the paths; the rebuild before slice 3 read them only
            # on request, so a snapshot without them gave null
            yield rows if locations else [dict(r, locations=None) for r in rows]


class PeriodsReader(AsOfTQuery):
    """The candidate, and which of its answers came from the period rows (issue 1429)."""

    def __init__(self) -> None:
        self.asked: list[tuple[datetime, bool]] = []

    async def _from_periods(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        filters: SearchFilters,
        read: Any,
        **kw: Any,
    ) -> Any:
        answer = await super()._from_periods(client, cluster_id, t, filters, read, **kw)
        self.asked.append((t, answer is not None))
        return answer

    async def _pages_from_periods(
        self, client: AsyncOpenSearch, cluster_id: str, t: datetime, *a: Any, **kw: Any
    ) -> AsyncGenerator[Any]:
        pages = 0
        try:
            async for rows in super()._pages_from_periods(client, cluster_id, t, *a, **kw):
                pages += 1
                yield rows
        finally:
            self.asked.append((t, pages > 0))


# --- the seeds ----------------------------------------------------------------------------


def _scan(keep: int | None, n: int, **over: Any) -> IngestEnvelope:
    """Scan `n` of the golden image at the wall clock: the T cut compares the scan record's
    `@timestamp`, so a seed's scans and its human writes must keep their real order."""
    findings = over.pop("findings", GOLDEN["findings"])
    findings = findings if keep is None else findings[:keep]
    env = dict(GOLDEN) | {
        "findings": findings,
        "counts": _counts(findings),
        "scan_order": ORDER + n,
        "scan_run_id": f"paritrun{n:04d}",
        "last_seen_at": datetime.now(UTC).isoformat(),
    }
    return IngestEnvelope.model_validate(env | over)


def _counts(findings: list[dict[str, Any]]) -> dict[str, int]:
    from backend.models.envelope import canonical_severity

    counts: dict[str, int] = dict.fromkeys(
        ("crit", "high", "med", "low", "negligible", "unknown"), 0
    )
    for f in findings:
        bucket = canonical_severity(f["severity"])
        counts[{"critical": "crit", "medium": "med"}.get(bucket, bucket)] += 1
    fixable = sum(1 for f in findings if f.get("fixable"))
    return {**counts, "total": len(findings), "fixable": fixable}


async def _tick() -> None:
    # each event gets its own millisecond, so "1 ms before" and "1 ms after" are other times
    await asyncio.sleep(0.01)


async def _ingest(client: AsyncOpenSearch, prefix: str, env: IngestEnvelope) -> list[str]:
    await ingest_envelope(client, env, prefix=prefix)
    await _tick()
    return [f["finding_key"] for f in build_docs(env)["findings"]]


async def _mark() -> datetime:
    """A time after the last write and before the next one: a fact of the seed is read there."""
    at = datetime.now(UTC)
    await _tick()
    return at


async def _decide(client: AsyncOpenSearch, prefix: str, cve: str) -> dict[str, Any]:
    doc = await create_decision(
        client,
        actor="carol",
        payload=DecisionPayload(
            type="risk_accepted",
            cve_id=cve,
            scope=DecisionScope(),
            apply_both_scanners=True,
            justification="accepted for the test window",
            cluster_id=CLUSTER,
        ),
        prefix=prefix,
    )
    await _tick()
    return doc


@dataclass(frozen=True)
class Fact:
    """What the rebuild must answer at `t` for the edge case of the seed: the number of present
    rows (no `finding_key`), or one field of one row."""

    t: datetime
    want: Any
    finding_key: str | None = None
    field: str | None = None


async def _seed_i11(client: AsyncOpenSearch, prefix: str) -> list[Fact]:
    """The seed of the I11 keystone: a scan, a direct and a bulk triage, a decision, and a
    rescan that drops 5 findings."""
    fks = await _ingest(client, prefix, _scan(None, 1))
    await apply_triage(
        client,
        finding_key=fks[0],
        patch=TriagePatch(state="acknowledged"),
        actor="alice",
        prefix=prefix,
    )
    await apply_bulk_triage(
        client,
        actor="bob",
        cluster_id=CLUSTER,
        target_ids=[fks[1], fks[2]],
        patch={"state": "risk_accepted"},
        prefix=prefix,
    )
    await _tick()
    await _decide(client, prefix, GOLDEN["findings"][5]["vuln_id"])
    triaged = await _mark()
    await _ingest(client, prefix, _scan(24, 2))
    rescanned = await _mark()
    return [
        Fact(triaged, 29),
        Fact(triaged, "acknowledged", fks[0], "state"),
        Fact(triaged, "risk_accepted", fks[1], "state"),
        Fact(triaged, "risk_accepted", fks[5], "state"),  # by the decision
        Fact(rescanned, 24),
    ]


async def _seed_rollover_retry(client: AsyncOpenSearch, prefix: str) -> list[Fact]:
    """A retry across a rollover: the same scan lands in two backing indices."""
    first = _scan(None, 1)
    await _ingest(client, prefix, first)
    for series in ("javv-scan-events", "javv-images", "javv-finding-occurrences"):
        await client.indices.rollover(alias=f"{prefix}{series}-{CLUSTER}")
    await _ingest(client, prefix, first)  # the retry, after the rollover
    retried = await _mark()
    await _ingest(client, prefix, _scan(20, 2))
    rescanned = await _mark()
    await _refresh(client, prefix)
    for series in ("javv-scan-events", "javv-finding-occurrences", "javv-images"):
        resp = await client.search(
            index=f"{prefix}{series}-{CLUSTER}-*",
            body={
                "size": 0,
                "query": {"term": {"scan_run_id": first.scan_run_id}},
                "aggs": {"indices": {"terms": {"field": "_index"}}},
            },
        )
        assert len(resp["aggregations"]["indices"]["buckets"]) == 2, f"no duplicate in {series}"
    return [Fact(retried, 29), Fact(rescanned, 20)]  # one row for each finding, not two


async def _seed_clean_and_back(client: AsyncOpenSearch, prefix: str) -> list[Fact]:
    """A clean rescan (no rows), then the findings come back; 5 of them go and come back again."""
    facts = []
    for n, keep, present in ((1, None, 29), (2, 0, 0), (3, None, 29), (4, 24, 24), (5, None, 29)):
        await _ingest(client, prefix, _scan(keep, n))
        facts.append(Fact(await _mark(), present))
    return facts


async def _seed_before_kev(client: AsyncOpenSearch, prefix: str) -> list[Fact]:
    """History rows from before mapping v20 (no KEV value), then a scan that records the first
    finding as KEV: its deadline at T moves from the one of its severity to the one of KEV."""
    # scan 1 is 3 days old, so the deadline of KEV (1 day) has passed at the second time, and
    # the deadline of the severity of the first finding (Low: 90 days) has not
    old = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    fks = await _ingest(client, prefix, _scan(None, 1, last_seen_at=old))
    # the wire model gives each row a KEV value, so a row of before v20 is made as the reader
    # test makes it: the field goes from the stored rows of scan 1, once a search can see them
    await _refresh(client, prefix)
    await client.update_by_query(
        index=f"{prefix}javv-finding-occurrences-*",
        body={"script": {"source": "ctx._source.remove('kev')"}},
        params={"refresh": "true", "conflicts": "proceed"},
    )
    before = await _mark()
    findings = [dict(f, kev=(i == 0)) for i, f in enumerate(GOLDEN["findings"])]
    await _ingest(client, prefix, _scan(None, 2, findings=findings))
    after = await _mark()
    await _refresh(client, prefix)
    unrecorded = await client.count(
        index=f"{prefix}javv-finding-occurrences-{CLUSTER}-*",
        body={"query": {"bool": {"must_not": {"exists": {"field": "kev"}}}}},
    )
    assert unrecorded["count"] == 29  # the rows of scan 1 hold no KEV value
    return [
        Fact(before, False, fks[0], "overdue"),
        Fact(before, 29),
        Fact(after, 29),
        Fact(after, True, fks[0], "overdue"),  # KEV: 1 day, and the first scan is past it
    ]


async def _seed_humans_over_time(client: AsyncOpenSearch, prefix: str) -> list[Fact]:
    """Triage and decisions at different times, between scans, and one decision revoked."""
    fks = await _ingest(client, prefix, _scan(None, 1))
    await apply_triage(
        client,
        finding_key=fks[0],
        patch=TriagePatch(state="acknowledged"),
        actor="alice",
        prefix=prefix,
    )
    await _tick()
    early = await _decide(client, prefix, GOLDEN["findings"][3]["vuln_id"])
    decided = await _mark()
    await _ingest(client, prefix, _scan(26, 2))
    await apply_triage(
        client,
        finding_key=fks[1],
        patch=TriagePatch(assignee="dave"),
        actor="alice",
        prefix=prefix,
    )
    await _tick()
    assigned = await _mark()
    await revoke_decision(client, actor="carol", decision_id=early["decision_id"], prefix=prefix)
    await _tick()
    revoked = await _mark()
    await _decide(client, prefix, GOLDEN["findings"][7]["vuln_id"])
    await apply_triage(
        client,
        finding_key=fks[0],
        patch=TriagePatch(state="open", assignee=""),
        actor="bob",
        prefix=prefix,
    )
    await _tick()
    reset = await _mark()
    await _ingest(client, prefix, _scan(None, 3))
    return [
        Fact(decided, "acknowledged", fks[0], "state"),
        Fact(decided, "risk_accepted", fks[3], "state"),
        Fact(assigned, "dave", fks[1], "assignee"),
        Fact(assigned, 26),
        Fact(revoked, "open", fks[3], "state"),
        Fact(reset, "open", fks[0], "state"),
        Fact(reset, "", fks[0], "assignee"),
        Fact(reset, "risk_accepted", fks[7], "state"),
    ]


async def _seed_retention_drop(client: AsyncOpenSearch, prefix: str) -> list[Fact]:
    """A retention drop: the oldest backing indices of the history go, as the lifecycle sweep
    deletes them; a time before the drop then reads what is left."""
    await _ingest(client, prefix, _scan(None, 1))
    dropped = await _mark()
    for series in ("javv-scan-events", "javv-images", "javv-finding-occurrences"):
        await client.indices.rollover(alias=f"{prefix}{series}-{CLUSTER}")
    await _ingest(client, prefix, _scan(22, 2))
    kept = await _mark()
    for series in ("javv-scan-events", "javv-images", "javv-finding-occurrences"):
        await client.indices.delete(index=f"{prefix}{series}-{CLUSTER}-000001")
    await _ingest(client, prefix, _scan(None, 3))
    return [Fact(dropped, 0), Fact(kept, 22), Fact(await _mark(), 29)]


def _grype(env: IngestEnvelope) -> IngestEnvelope:
    """The same scan as Grype sends it: its scanner name, its tuning and its severity words."""
    raw = env.model_dump()
    findings = [dict(f, severity=f["severity"].capitalize()) for f in raw["findings"]]
    tuning = {"only_fixed": False, "scope": None, "scan_timeout": 300}
    config = dict(raw["effective_config"], tuning=tuning)
    return IngestEnvelope.model_validate(
        raw | {"scanner": "grype", "findings": findings, "effective_config": config}
    )


async def _seed_two_scanners(client: AsyncOpenSearch, prefix: str) -> list[Fact]:
    """Two scanners on one image, and a second image that a later cycle scans first. A reader
    that merges the two scanners, or that takes the latest run of the cluster in place of the
    latest run of each image and scanner, gives other rows."""
    trivy = await _ingest(client, prefix, _scan(None, 1))
    grype = await _ingest(client, prefix, _grype(_scan(20, 2)))
    both = await _mark()
    second = _scan(None, 3, image_digest=DIGEST_2, image_ref="app:2.0")
    other = await _ingest(client, prefix, second)
    two_images = await _mark()
    await _ingest(client, prefix, _scan(25, 4))
    rescanned = await _mark()
    return [
        Fact(both, 49),  # 29 of Trivy and 20 of Grype: each scanner keeps its own rows
        Fact(both, "grype", grype[0], "scanner"),
        Fact(both, "trivy", trivy[0], "scanner"),
        Fact(two_images, 78),
        Fact(two_images, "app", other[0], "image_repo"),
        Fact(two_images, "2.0", other[0], "tag"),
        Fact(rescanned, 74),  # the rescan of the first image by Trivy: 25, Grype 20, image 2 29
        Fact(rescanned, "trivy", trivy[0], "scanner"),
    ]


def _with_paths(of: Callable[[int], list[str]]) -> list[dict[str, Any]]:
    return [dict(f, locations=of(i)) for i, f in enumerate(GOLDEN["findings"])]


async def _seed_paths(client: AsyncOpenSearch, prefix: str) -> list[Fact]:
    """Paths that change from scan to scan, on two images: paths, no path (`[]`), and a scan
    that does not report paths (schema 4, null). A paths read that takes the paths of another
    run, of one batch only, or of no row, gives other export rows (issue 1318, review of
    slice 6)."""
    old, new = ["usr/bin/old"], ["usr/bin/new", "usr/lib/new.so"]
    one = await _ingest(
        client, prefix, _scan(None, 1, schema_version=5, findings=_with_paths(lambda i: old))
    )
    first = await _mark()
    second_image = _scan(
        None,
        2,
        schema_version=5,
        image_digest=DIGEST_2,
        image_ref="app:2.0",
        findings=_with_paths(lambda i: [f"opt/app/{i}"] if i < 10 else []),
    )
    two = await _ingest(client, prefix, second_image)
    second = await _mark()
    await _ingest(
        client, prefix, _scan(24, 3, schema_version=5, findings=_with_paths(lambda i: new))
    )
    third = await _mark()
    await _ingest(client, prefix, _scan(22, 4))  # schema 4: the scan does not report paths
    fourth = await _mark()
    return [
        Fact(first, 29),
        Fact(first, old, one[0], "locations"),
        Fact(second, 58),
        Fact(second, ["opt/app/0"], two[0], "locations"),
        Fact(second, [], two[12], "locations"),  # the scan sent no path for it
        Fact(third, 53),
        Fact(third, new, one[0], "locations"),  # the paths of the latest run, not of the first
        Fact(fourth, 51),
        Fact(fourth, None, one[0], "locations"),
        Fact(fourth, ["opt/app/0"], two[0], "locations"),
    ]


async def _seed_clock_ahead(client: AsyncOpenSearch, prefix: str) -> list[Fact]:
    """The clock of the scanner was ahead for the scan 1, so the scan 2 has an earlier time. No
    time shows the scan 1 as the latest one. But the history knows its findings, so a finding that
    only it reported has its first seen time when the scan 3 reports it again."""
    hours = timedelta(hours=1)
    start = datetime.now(UTC).replace(microsecond=0) - 50 * hours
    only = GOLDEN["findings"][-1]
    ahead = start + 6 * hours
    fks = await _ingest(client, prefix, _scan(None, 1, last_seen_at=ahead.isoformat()))
    behind = (start + 5 * hours).isoformat()
    await _ingest(
        client, prefix, _scan(None, 2, last_seen_at=behind, findings=GOLDEN["findings"][:20])
    )
    back = start + 30 * hours
    await _ingest(
        client,
        prefix,
        _scan(None, 3, last_seen_at=back.isoformat(), findings=[*GOLDEN["findings"][:5], only]),
    )
    at = back + hours
    first = ahead.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return [Fact(ahead + hours, 20), Fact(at, 6), Fact(at, first, fks[-1], "first_seen_at")]


SEEDS: dict[str, Callable[[AsyncOpenSearch, str], Awaitable[list[Fact]]]] = {
    "i11": _seed_i11,
    "rollover_retry": _seed_rollover_retry,
    "clean_and_back": _seed_clean_and_back,
    "before_kev": _seed_before_kev,
    "humans_over_time": _seed_humans_over_time,
    "retention_drop": _seed_retention_drop,
    "two_scanners": _seed_two_scanners,
    "paths": _seed_paths,
    "clock_ahead": _seed_clock_ahead,
}


# --- the time grid ------------------------------------------------------------------------


async def _refresh(client: AsyncOpenSearch, prefix: str) -> None:
    for index in (
        f"{prefix}findings",
        f"{prefix}javv-scan-events-*",
        f"{prefix}javv-finding-occurrences-*",
        f"{prefix}javv-images-*",
        f"{prefix}system-audit-log-*",
        f"{prefix}system-decisions",
    ):
        await client.indices.refresh(index=index, params={"ignore_unavailable": "true"})


async def _event_times(client: AsyncOpenSearch, prefix: str) -> tuple[list[datetime], set[str]]:
    """Each time at which the history of the seed changes, from the store itself: the scan
    records, the audit log and the decisions. Also the scan times alone, for the T-cut proof."""

    async def _values(index: str, fields: list[str]) -> list[str]:
        resp = await client.search(
            index=index,
            body={"size": 1000, "_source": fields, "query": {"match_all": {}}},
            params={"ignore_unavailable": "true"},
        )
        return [
            h["_source"][f] for h in resp["hits"]["hits"] for f in fields if h["_source"].get(f)
        ]

    scans = await _values(f"{prefix}javv-scan-events-*", ["@timestamp"])
    humans = await _values(f"{prefix}system-audit-log-*", ["@timestamp"])
    decisions = await _values(f"{prefix}system-decisions", ["effective_at", "revoked_at"])
    events = sorted({_parse(v) for v in (*scans, *humans, *decisions)})
    return events, {_parse(v).isoformat() for v in scans}


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _grid(events: list[datetime]) -> list[datetime]:
    ms = timedelta(milliseconds=1)
    times = {events[0] - timedelta(hours=1), events[-1] + timedelta(seconds=1)}
    for e in events:
        times |= {e - ms, e, e + ms}
    return sorted(times)


# --- the cases ----------------------------------------------------------------------------

Read = Callable[[AsyncOpenSearch, AsOfTQuery, datetime, str], Awaitable[Any]]


@dataclass(frozen=True)
class Case:
    t: datetime
    read: str  # the read and its inputs, as one readable name
    run: Read


async def _answer(case: Case, client: AsyncOpenSearch, reader: AsOfTQuery, prefix: str) -> Any:
    """The answer of one read, or the refusal: two readers must refuse the same input too."""
    try:
        return await case.run(client, reader, case.t, prefix)
    except ValueError as e:
        return {"refused": str(e)}


def _hash(canonical: str) -> str:
    return hashlib.sha256(canonical.encode()).hexdigest()


def _opaque(page: dict[str, Any]) -> dict[str, Any]:
    """A page without the bytes of its cursor: the rows, the total and whether a next page
    exists. The cursor is opaque, so a new reader can encode it in another way."""
    return dict(page, next_cursor=page.get("next_cursor") is not None)


def _walk(sort: str, order: str, filters: SearchFilters) -> Read:
    async def run(client: AsyncOpenSearch, reader: AsOfTQuery, t: datetime, prefix: str) -> Any:
        pages, cursor = [], None
        while True:
            page = await reader.findings_page(
                client,
                cluster_id=CLUSTER,
                t=t,
                filters=filters,
                sort=sort,
                order=order,
                size=PAGE,
                cursor=cursor,
                prefix=prefix,
            )
            pages.append(_opaque(page))
            cursor = page["next_cursor"]
            if cursor is None:
                return pages

    return run


def _page(filters: SearchFilters) -> Read:
    async def run(client: AsyncOpenSearch, reader: AsOfTQuery, t: datetime, prefix: str) -> Any:
        return _opaque(
            await reader.findings_page(
                client,
                cluster_id=CLUSTER,
                t=t,
                filters=filters,
                sort="severity_rank",
                order="desc",
                size=500,
                cursor=None,
                prefix=prefix,
            )
        )

    return run


def _snapshot(sort: str, order: str, *, locations: bool = False, present: bool = True) -> Read:
    async def run(client: AsyncOpenSearch, reader: AsOfTQuery, t: datetime, prefix: str) -> Any:
        return await all_rows(
            reader.findings_snapshot(
                client,
                cluster_id=CLUSTER,
                t=t,
                filters=SearchFilters(present=present),
                sort=sort,
                order=order,
                prefix=prefix,
                locations=locations,
            )
        )

    return run


def _facets(
    filters: SearchFilters,
    fields: list[str] | None = None,
    *,
    all_filters: bool = False,
    contains: str | None = None,
) -> Read:
    async def run(client: AsyncOpenSearch, reader: AsOfTQuery, t: datetime, prefix: str) -> Any:
        return await reader.findings_facets(
            client,
            cluster_id=CLUSTER,
            t=t,
            filters=filters,
            fields=fields,
            prefix=prefix,
            all_filters=all_filters,
            contains=contains,
        )

    return run


def _groups(by: str, filters: SearchFilters) -> Read:
    async def run(client: AsyncOpenSearch, reader: AsOfTQuery, t: datetime, prefix: str) -> Any:
        pages, cursor = [], None
        while True:
            page = await reader.findings_groups(
                client,
                cluster_id=CLUSTER,
                t=t,
                filters=filters,
                by=by,
                size=PAGE,
                cursor=cursor,
                prefix=prefix,
            )
            pages.append(_opaque(page))
            cursor = page["next_cursor"]
            if cursor is None:
                return pages

    return run


def _top_images(filters: SearchFilters) -> Read:
    async def run(client: AsyncOpenSearch, reader: AsOfTQuery, t: datetime, prefix: str) -> Any:
        return await reader.findings_top_images(
            client,
            cluster_id=CLUSTER,
            t=t,
            filters=filters,
            digests=[DIGEST, DIGEST_2],
            prefix=prefix,
        )

    return run


def _new_findings(filters: SearchFilters) -> Read:
    async def run(client: AsyncOpenSearch, reader: AsOfTQuery, t: datetime, prefix: str) -> Any:
        return await reader.trends_new_findings(
            client, cluster_id=CLUSTER, t=t, days=DAYS, filters=filters, prefix=prefix
        )

    return run


async def _findings_trend(
    client: AsyncOpenSearch, reader: AsOfTQuery, t: datetime, prefix: str
) -> Any:
    return await reader.trends_findings(client, cluster_id=CLUSTER, t=t, days=DAYS, prefix=prefix)


def core_cases(t: datetime) -> list[Case]:
    """The reads at each time: the ones that the Findings screen sends on a move in time."""
    now = SearchFilters()
    return [
        Case(t, "page walk severity_rank desc", _walk("severity_rank", "desc", now)),
        Case(t, "page walk gone", _walk("severity_rank", "desc", SearchFilters(present=False))),
        Case(t, "facets", _facets(now)),
        Case(t, "groups image_repo", _groups("image_repo", now)),
        Case(t, "top images", _top_images(now)),
        Case(t, "new findings", _new_findings(now)),
        Case(t, "findings trend", _findings_trend),
        # the rows of a background export, with the paths of each row (issue 1318, slice 6)
        Case(t, "export rows", _snapshot("severity_rank", "desc", locations=True)),
        Case(t, "export gone", _snapshot("severity_rank", "desc", locations=True, present=False)),
    ]


# each SearchFilters field, with how the full set gives it a value: "list" and "one" take a
# value of the rows at T, "bool" takes both values. The guard test below keeps this complete.
FILTERS: dict[str, str] = {
    "severity": "list",
    "state": "list",
    "scanner": "one",
    "assignee": "list",
    "kev": "bool",
    "fixable": "bool",
    "disagree": "bool",
    "cve_id": "list",
    "image_digest": "one",
    "image_repo": "list",
    "namespace": "list",
    "ptype": "list",
    "package_name": "list",
    "tag": "list",
    "q": "text",
    "present": "bool",
    "new_within_days": "days",
    "new_within_seconds": "days",
    "overdue": "bool",
    "unassigned": "bool",
    "untagged": "bool",
    "exclude_severity": "list",
    "exclude_state": "list",
    "exclude_scanner": "one",
    "exclude_assignee": "list",
    "exclude_image_repo": "list",
    "exclude_namespace": "list",
    "exclude_ptype": "list",
    "exclude_cve_id": "list",
    "exclude_package_name": "list",
    "exclude_tag": "list",
}
# the filters with no value in the rows of a seed, so with no case there (each seed lists its own)
NO_VALUE: dict[str, set[str]] = {
    seed: {"assignee", "exclude_assignee"}  # only humans_over_time gives a finding an owner
    for seed in (
        "i11",
        "rollover_retry",
        "clean_and_back",
        "before_kev",
        "retention_drop",
        "two_scanners",
        "paths",
        "clock_ahead",
    )
}
# the row field that gives the value of a filter, where the names differ
_ROW_FIELD = {"severity": "severity_canonical", "namespace": "namespaces"}


def _values(rows: list[dict[str, Any]], field: str) -> list[Any]:
    """The values of a row field at T, in a fixed order: the full set takes the first one."""
    out: set[Any] = set()
    for r in rows:
        v = r.get(field)
        for one in v if isinstance(v, list) else [v]:
            if one not in (None, ""):
                out.add(one)
    return sorted(out, key=str)


def _one(name: str, value: Any) -> SearchFilters:
    """The filters with one field set, by its name."""
    return dataclasses.replace(SearchFilters(), **{name: value})


def filter_sets(rows: list[dict[str, Any]]) -> list[tuple[str, SearchFilters]]:
    """Each filter alone, with a value that the rows at T hold: "is" and, for a list or a
    scanner, "is not" (its `exclude_` twin is in FILTERS on its own)."""
    sets: list[tuple[str, SearchFilters]] = []
    for name, kind in FILTERS.items():
        base = name.removeprefix("exclude_")
        field = _ROW_FIELD.get(base, base)
        if kind == "bool":
            sets += [(f"{name}={v}", _one(name, v)) for v in (True, False)]
        elif kind == "days":
            sets.append((f"{name}=7", _one(name, 7)))
        elif kind == "text":
            names = _values(rows, "package_name")
            if names:  # a part of a value, in other case: the live rule is a contains match
                needle = str(names[0])[1:4].upper()
                sets.append((f"q={needle}", SearchFilters(q=needle)))
        else:
            values = _values(rows, field)
            if values:
                value = values[0] if kind == "one" else [values[0]]
                sets.append((f"{name}={value}", _one(name, value)))
    return sets


async def full_cases(
    t: datetime, client: AsyncOpenSearch, reference: AsOfTQuery, prefix: str
) -> list[Case]:
    """All reads at one time: each sort and order, each facet field, each group field, and
    each filter alone over the page, the facets and the new findings."""
    now = SearchFilters()
    cases = [
        Case(t, f"page walk {sort} {order}", _walk(sort, order, now))
        for sort in _SORT_FIELDS
        for order in ("asc", "desc")
    ]
    cases += [
        Case(t, f"snapshot {sort} {order}", _snapshot(sort, order))
        for sort in _SORT_FIELDS
        for order in ("asc", "desc")
    ]
    cases += [Case(t, f"facets {f}", _facets(now, [f])) for f in _FACET_FIELDS]
    cases.append(Case(t, "facets all_filters", _facets(now, all_filters=True)))
    cases += [Case(t, f"groups {by}", _groups(by, now)) for by in _GROUP_FIELDS]
    rows = await all_rows(
        reference.findings_snapshot(
            client,
            cluster_id=CLUSTER,
            t=t,
            filters=now,
            sort="severity_rank",
            order="desc",
            prefix=prefix,
        )
    )
    for field in SEARCHABLE_FACETS:
        values = _values(rows, field)
        if values:  # a part of a value: the value search is a contains match
            needle = str(values[0])[1:4]
            cases.append(
                Case(t, f"facets {field} contains={needle}", _facets(now, [field], contains=needle))
            )
    for name, filters in filter_sets(rows):
        cases += [
            Case(t, f"page {name}", _page(filters)),
            Case(t, f"facets {name}", _facets(filters)),
            Case(t, f"new findings {name}", _new_findings(filters)),
        ]
    return cases


# --- the compare --------------------------------------------------------------------------


@dataclass(frozen=True)
class Difference:
    t: datetime
    read: str
    reference: str  # the canonical JSON of each answer
    candidate: str


def _canonical(answer: Any) -> str:
    return json.dumps(answer, sort_keys=True, indent=1, default=str)


async def _answers(
    reader: AsOfTQuery, client: AsyncOpenSearch, prefix: str, cases: list[Case]
) -> list[str]:
    return [_canonical(await _answer(case, client, reader, prefix)) for case in cases]


def _differences(cases: list[Case], want: list[str], got: list[str]) -> list[Difference]:
    return [
        Difference(case.t, case.read, w, g)
        for case, w, g in zip(cases, want, got, strict=True)
        if _hash(w) != _hash(g)
    ]


async def compare(
    reference: AsOfTQuery,
    candidate: AsOfTQuery,
    client: AsyncOpenSearch,
    prefix: str,
    cases: list[Case],
) -> list[Difference]:
    want = await _answers(reference, client, prefix, cases)
    return _differences(cases, want, await _answers(candidate, client, prefix, cases))


async def _all_cases(
    client: AsyncOpenSearch, prefix: str, reference: AsOfTQuery
) -> tuple[list[Case], set[str]]:
    events, scans = await _event_times(client, prefix)
    times = _grid(events)
    cases = [c for t in times for c in core_cases(t)]
    for t in (times[-1], events[len(events) // 2]):  # after the last event, and the middle one
        cases += await full_cases(t, client, reference, prefix)
    return cases, scans


def _report(diffs: list[Difference]) -> str:
    """Each case that differs, and the diff of the first three, 40 lines each at most."""
    out = [f"{d.t.isoformat()} {d.read}" for d in diffs]
    for d in diffs[:3]:
        lines = difflib.unified_diff(
            d.reference.splitlines(),
            d.candidate.splitlines(),
            "reference",
            "candidate",
            lineterm="",
        )
        out += [f"--- {d.t.isoformat()} {d.read}", *list(lines)[:40]]
    return "\n".join(out)


# --- the tests ----------------------------------------------------------------------------


def test_the_filter_list_names_each_search_filter() -> None:
    # a new filter field with no case would pass the parity test unchecked
    assert set(FILTERS) == {f.name for f in dataclasses.fields(SearchFilters)}


@requires_opensearch
@pytest.mark.parametrize("seed", list(SEEDS))
async def test_each_reader_answers_the_edge_case_of_each_seed(
    real_os: tuple[AsyncOpenSearch, str], seed: str
) -> None:
    # the reference must be right on each edge case, or a candidate that agrees with it is too.
    # The candidate gets the same facts, so the two do not agree on a wrong answer
    client, prefix = real_os
    facts = await SEEDS[seed](client, prefix)
    await _refresh(client, prefix)
    for reader in (RebuildReader(), AsOfTQuery()):
        name = type(reader).__name__
        for fact in facts:
            listed = await all_rows(
                reader.findings_snapshot(
                    client,
                    cluster_id=CLUSTER,
                    t=fact.t,
                    filters=SearchFilters(),
                    sort="severity_rank",
                    order="desc",
                    prefix=prefix,
                    locations=True,
                )
            )
            rows = {r["finding_key"]: r for r in listed}
            at = f"{seed} at {fact.t.isoformat()}, {name}"
            # a reader that gives a finding twice (a retry across a rollover) fails here
            assert len(rows) == len(listed), f"{at}: a finding twice"
            got = (
                len(listed)
                if fact.finding_key is None
                else rows[fact.finding_key][fact.field or ""]
            )
            assert got == fact.want, f"{at}: {fact}, got {got!r}"


@requires_opensearch
@pytest.mark.parametrize("seed", list(SEEDS))
async def test_the_candidate_reader_answers_each_case_as_the_rebuild(
    real_os: tuple[AsyncOpenSearch, str], seed: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, prefix = real_os
    facts = await SEEDS[seed](client, prefix)
    await _refresh(client, prefix)
    reference, candidate = RebuildReader(), AsOfTQuery()
    cases, _ = await _all_cases(client, prefix, reference)
    # a filter gets a case only when the rows at T hold a value for it: name the ones that do not
    with_case = {
        c.read.removeprefix("page ").split("=")[0] for c in cases if c.read.startswith("page ")
    }
    assert set(FILTERS) - with_case == NO_VALUE.get(seed, set()), seed

    want = await _answers(reference, client, prefix, cases)
    diffs = _differences(cases, want, await _answers(candidate, client, prefix, cases))
    assert not diffs, f"{len(diffs)} of {len(cases)} cases differ:\n{_report(diffs)}"

    # until here, no job checked the period rows, so the history gave each answer. Now they do
    # (issue 1429). It is one test, because the answers of the rebuild take the most time
    monkeypatch.setattr(periods_sync, "WRITERS_GONE_S", 0)
    assert (await periods_sync.run_periods_sync(client, prefix=prefix))["failed"] == 0
    monkeypatch.setattr(as_of_t, "_EXPORT_PAGE", PAGE)
    periods = PeriodsReader()
    diffs = _differences(cases, want, await _answers(periods, client, prefix, cases))
    from_history = {t for t, used in periods.asked if not used}
    if seed == "retention_drop":
        # a time before the oldest scan that is left goes to the history
        dropped, kept = facts[0].t, facts[1].t
        assert from_history and max(from_history) < kept
        assert all(t > dropped for t, used in periods.asked if used)
        # the period rows keep the first seen time of a finding after the retention dropped its
        # first scan, and the history does not (R1 of issue 1429). The SLA date comes from that
        # time, and the walk by it has another order. They also keep the gone findings of a
        # dropped scan: `test_as_of_periods.py` has these
        of_first_seen = ("first_seen_at", "due_at")
        diffs = [
            d
            for d in diffs
            if not d.read.startswith(("page walk first_seen_at", "snapshot first_seen_at"))
            and not _reads_gone(d.read)
            and _without(d.reference, *of_first_seen) != _without(d.candidate, *of_first_seen)
        ]
    else:
        assert not from_history
    if seed == "clock_ahead":
        # the history gives a finding that only this scan reported a resolved time from before the
        # scan (decision of 2026-12-25). The two times can be on two days of the trend
        of_resolved = ("resolved_at", "resolved")
        diffs = [
            d
            for d in diffs
            if not _reads_gone(d.read)
            or _without(d.reference, *of_resolved) != _without(d.candidate, *of_resolved)
        ]
    assert sum(used for _, used in periods.asked) > 100
    assert not diffs, f"{len(diffs)} of {len(cases)} cases differ:\n{_report(diffs)}"


def _reads_gone(read: str) -> bool:
    return read in ("page walk gone", "export gone", "findings trend") or read.endswith(
        "present=False"
    )


def _without(answer: str, *fields: str) -> Any:
    def _strip(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: _strip(v) for k, v in value.items() if k not in fields}
        return [_strip(v) for v in value] if isinstance(value, list) else value

    return _strip(json.loads(answer))


class _CutBeforeT(AsOfTQuery):
    """A planted error: the rows come from the runs strictly before T (`lt`, not `lte`), so a
    scan exactly at T is left out. Only a time equal to a scan time can show it. The store
    compares times to the millisecond, and a scan record keeps the microseconds of the scanner,
    so "before T" is 1 ms before it: 1 microsecond before reads the same millisecond."""

    async def _raws(
        self, client: AsyncOpenSearch, cluster_id: str, t: datetime, **kw: Any
    ) -> list[dict[str, Any]]:
        return await super()._raws(client, cluster_id, t - timedelta(milliseconds=1), **kw)


class _PresentCutBeforeT(AsOfTQuery):
    """A planted error in the new path only: the present rows come from the runs 1 ms before T.
    The reads of the gone rows keep the rebuild, so only the reads of present rows differ."""

    async def _read_present(
        self, client: AsyncOpenSearch, cluster_id: str, t: datetime, **kw: Any
    ) -> list[dict[str, Any]]:
        return await super()._read_present(client, cluster_id, t - timedelta(milliseconds=1), **kw)


class _NoExcludeTag(AsOfTQuery):
    """A planted error: the reader forgets the "is not" filter of the tag."""

    @staticmethod
    def _apply_filters(rows: list[dict[str, Any]], f: SearchFilters) -> list[dict[str, Any]]:
        return AsOfTQuery._apply_filters(rows, dataclasses.replace(f, exclude_tag=None))


class _NoPaths(AsOfTQuery):
    """A planted error in the paths read only: no row of a present read gets its paths."""

    async def _page_paths(
        self, client: AsyncOpenSearch, cluster_id: str, page: list[dict[str, Any]], *, prefix: str
    ) -> list[dict[str, Any]]:
        return [dict(r, locations=None) for r in page]


@requires_opensearch
async def test_the_compare_finds_a_planted_error_at_a_scan_time_only(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    client, prefix = real_os
    await _seed_clean_and_back(client, prefix)
    await _refresh(client, prefix)
    events, scans = await _event_times(client, prefix)
    cases = [c for t in _grid(events) for c in core_cases(t)]

    diffs = await compare(RebuildReader(), _CutBeforeT(), client, prefix, cases)

    assert diffs, "the compare found no difference for a planted error"
    # the error shows only at a time equal to a scan time: 1 ms before or after reads the same
    assert {d.t.isoformat() for d in diffs} <= scans
    assert {d.t.isoformat() for d in diffs} == scans  # and at each scan time


@requires_opensearch
async def test_the_compare_finds_a_planted_error_in_one_filter_only(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    client, prefix = real_os
    await _seed_i11(client, prefix)
    await _refresh(client, prefix)
    events, _ = await _event_times(client, prefix)
    t = _grid(events)[-1]
    cases = await full_cases(t, client, AsOfTQuery(), prefix)

    diffs = await compare(RebuildReader(), _NoExcludeTag(), client, prefix, cases)

    assert diffs, "the compare found no difference for a planted error"
    assert all("exclude_tag" in d.read for d in diffs), _report(diffs)


@requires_opensearch
async def test_the_compare_finds_a_planted_error_in_the_present_rows(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    client, prefix = real_os
    await _seed_clean_and_back(client, prefix)
    await _refresh(client, prefix)
    events, scans = await _event_times(client, prefix)
    cases = [c for t in _grid(events) for c in core_cases(t)]

    diffs = await compare(RebuildReader(), _PresentCutBeforeT(), client, prefix, cases)

    assert diffs, "the compare found no difference for a planted error"
    reads = {d.read for d in diffs}
    # the reads of the gone rows keep the rebuild, so they show no error
    assert not reads & {"page walk gone", "findings trend"}, _report(diffs)
    present = {
        "facets",
        "page walk severity_rank desc",
        "groups image_repo",
        "top images",
        "export rows",
    }
    assert present | {"new findings"} <= reads, _report(diffs)
    assert {d.t.isoformat() for d in diffs} == scans


@requires_opensearch
async def test_the_compare_finds_a_planted_error_in_the_paths(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    client, prefix = real_os
    await _seed_paths(client, prefix)
    await _refresh(client, prefix)
    events, _ = await _event_times(client, prefix)
    cases = [c for t in _grid(events) for c in core_cases(t)]

    diffs = await compare(RebuildReader(), _NoPaths(), client, prefix, cases)

    assert diffs, "the compare found no difference for a planted error"
    # only the export reads the paths of present rows among the core cases
    assert {d.read for d in diffs} == {"export rows"}, _report(diffs)
