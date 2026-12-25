"""Builds the period rows of one image from its history in the store (issue 1429).

Only the job `periods_sync` calls it: the ingest writes the rows of a plain scan by itself
(`period_sync.py`). Before the first row changes, the state row of the image asks for the build
(`in_work_from` = 1970). Then no reader uses the rows, and no push writes them.

The last step writes the state row, only if nobody changed it after the first read. Each push of
the image changes it, also one that writes no rows. So a scan that arrives during the build makes
the build start again.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import batched
from typing import Any

from opensearchpy import AsyncOpenSearch, ConflictError

from backend.query.paging import search_to_exhaustion
from backend.repositories.bulk import bulk_write
from backend.snapshots.occurrences import OCCURRENCES_SERIES
from backend.snapshots.period_sync import (
    ALL_SHARDS,
    KEPT_SCANS,
    ROWS_PER_BULK,
    of_image,
    periods_index,
    read_state,
    state_id,
    wants_build,
    write_state,
)
from backend.snapshots.periods import ImageBuild, build_order, period_id, scan_rank, time_of

_PAGE = 10_000
# after this many changes of the state row during a build, the next run of the job tries again
_TRIES = 3
# what `compare_scan` reads. The paths of a finding are the largest part of a history row
_HISTORY_FIELDS = [
    "finding_key",
    "vuln_id",
    "package_name",
    "package_version",
    "namespaces",
    "severity",
    "cvss",
    "fixable",
    "fixed_version",
    "ptype",
    "kev",
    "locations_total",
]


@dataclass(frozen=True)
class Built:
    scans: int
    written: int
    deleted: int


async def build_image(
    client: AsyncOpenSearch, cluster_id: str, image_digest: str, *, prefix: str = ""
) -> Built | None:
    """None when pushes of the image are at work: then the image still waits for its build."""
    image = {"cluster_id": cluster_id, "image_digest": image_digest}
    index = periods_index(image, prefix)
    events = f"{prefix}javv-scan-events-{cluster_id}"
    history = f"{prefix}{OCCURRENCES_SERIES}-{cluster_id}"
    for _ in range(_TRIES):
        state, cas = await read_state(client, image, prefix)
        if state["scans_in_work"]:
            return None
        if not wants_build(state):
            await write_state(client, image, state, cas, prefix, build=True)
            continue  # with the condition of the new state row
        await client.indices.refresh(index=f"{index},{events}")
        scans = await search_to_exhaustion(
            client,
            index=events,
            body={
                "size": _PAGE,
                # a retry across a rollover stores one scan two times: the paging can skip the copy
                "sort": [{"scan_order": "asc"}, {"commit_key": "asc"}],
                "query": {"bool": {"filter": of_image(image)}},
            },
            params=ALL_SHARDS,
        )
        known = await search_to_exhaustion(
            client,
            index=index,
            body={
                "size": _PAGE,
                "sort": [{"finding_key": "asc"}, {"valid_from": "asc"}],
                "query": {"bool": {"filter": [*of_image(image), {"term": {"kind": "period"}}]}},
            },
            params=ALL_SHARDS,
        )
        # after the records: a push writes its history rows before its record. So the next searches
        # see the rows of each record that the build saw
        await client.indices.refresh(index=history, params={"ignore_unavailable": "true"})
        held = await _rows_of_each_scan(client, history, image, scans)
        lost = scanners_with_no_history(scans, held, await oldest_history_index(client, history))
        kept = [s for s in scans if s["scanner"] not in lost]
        rows, read = await _build(client, history, image, kept, held, known)
        if await _rows_of_each_scan(client, history, image, scans) != held:
            continue  # the retention dropped history during the reads: some scans looked clean
        scans = kept
        written, deleted = await _replace(client, index, known, rows)
        if not scans:
            try:
                await client.delete(
                    index=index, id=state_id(image_digest), params=cas | {"refresh": "true"}
                )
                return Built(0, written, deleted)
            except ConflictError:
                continue
        state["applied_orders"] = _applied(scans)
        state["in_work_from"] = None
        if await write_state(client, image, state, cas, prefix, refresh=True):
            return Built(read, written, deleted)
    return None


async def _rows_of_each_scan(
    client: AsyncOpenSearch,
    history: str,
    image: Mapping[str, Any],
    scans: list[dict[str, Any]],
) -> dict[str, int]:
    """The number of history rows of each scan with findings, by its commit key."""
    keys = [s["commit_key"] for s in scans if s["total"]]
    resp = await client.search(
        index=history,
        body={
            "size": 0,
            # only these scans: the history also holds the rows of pushes that wrote no scan record
            "query": {"bool": {"filter": [*of_image(image), {"terms": {"commit_key": keys}}]}},
            "aggs": {"scans": {"terms": {"field": "commit_key", "size": len(keys) + 1}}},
        },
        # a cluster with clean scans only has no history index
        params=ALL_SHARDS | {"ignore_unavailable": "true"},
    )
    buckets = resp.get("aggregations", {}).get("scans", {}).get("buckets", [])
    return {b["key"]: b["doc_count"] for b in buckets}


def is_held(scan: Mapping[str, Any], held: Mapping[str, int]) -> bool:
    """False when the retention dropped the findings of the scan. The history rows and the scan
    records are in two series that roll at different times, so a record can stay longer than its
    rows. Such a scan looks clean, and a build from it ends each finding."""
    if not scan["total"]:
        return True
    # before the field `report_entries`, `total` counted the entries of the report, not the rows
    want = scan["total"] if scan.get("report_entries") is not None else 1
    return held.get(scan["commit_key"], 0) >= want


async def oldest_history_index(client: AsyncOpenSearch, history: str) -> datetime | None:
    """When OpenSearch made the oldest history index that is still there, also a closed one."""
    got = await client.indices.get_settings(
        index=f"{history}-*", name="index.creation_date", params={"expand_wildcards": "all"}
    )
    made = [int(i["settings"]["index"]["creation_date"]) for i in got.values()]
    return datetime.fromtimestamp(min(made) / 1000, tz=UTC) if made else None


def scanners_with_no_history(
    scans: Iterable[Mapping[str, Any]], held: Mapping[str, int], oldest_index: datetime | None
) -> set[str]:
    """The scanners whose findings of one image the retention dropped, from each scan. The history
    then shows no finding at any time, although a scan record is still there.

    The job deletes rows for this, so no rows of a scan is not enough: an index can be closed. A
    scan that arrived before each index that is there wrote its rows into one that is gone. A
    newer clean scan keeps the scanner here: the rows are right from that scan on, and without
    it each next scan of the image waits for a build."""
    of_scanner: dict[str, list[Mapping[str, Any]]] = {}
    for scan in scans:
        of_scanner.setdefault(scan["scanner"], []).append(scan)
    return {
        scanner
        for scanner, own in of_scanner.items()
        if oldest_index is not None
        and any(s["total"] for s in own)
        and all(
            not held.get(s["commit_key"])
            and s.get("ingested_at")
            and time_of(s["ingested_at"]) < oldest_index
            for s in own
        )
    }


async def _build(
    client: AsyncOpenSearch,
    history: str,
    image: Mapping[str, Any],
    scans: list[dict[str, Any]],
    held: Mapping[str, int],
    known: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """The rows of the image, and the number of scans that it read."""
    scanners = {s["scanner"] for s in scans}
    scans = [s for s in scans if is_held(s, held)]
    build = ImageBuild([r for r in known if r["scanner"] in scanners], scans)
    runs = build_order(scans)
    for run, shown in runs:  # one scan at a time: an image can have hundreds of scans
        findings: list[dict[str, Any]] = []
        if run["total"]:
            of_scan = [*of_image(image), {"term": {"commit_key": run["commit_key"]}}]
            findings = await search_to_exhaustion(
                client,
                index=history,
                body={
                    "size": _PAGE,
                    "sort": [{"finding_key": "asc"}],
                    "query": {"bool": {"filter": of_scan}},
                    "_source": _HISTORY_FIELDS,
                },
                params=ALL_SHARDS,
            )
        (build.add if shown else build.add_hidden)(run, findings)
    return build.rows(), len(runs)


def _applied(scans: list[dict[str, Any]]) -> dict[str, Any]:
    applied: dict[str, Any] = {}
    for scanner in {s["scanner"] for s in scans}:
        own = [s for s in scans if s["scanner"] == scanner]
        newest = max(own, key=scan_rank)
        # by arrival: the job looks for the scans that arrived after its last run
        last = sorted(own, key=lambda s: s.get("ingested_at") or "")[-KEPT_SCANS:]
        applied[scanner] = {
            "scan_order": newest["scan_order"],
            "commit_key": newest["commit_key"],
            "at": newest["@timestamp"],
            "scans": [s["commit_key"] for s in last],
        }
    return applied


async def _replace(
    client: AsyncOpenSearch, index: str, old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> tuple[int, int]:
    """Writes the rows that differ, then deletes the ones that the build does not give. In this
    order a stop loses no first seen time."""
    before = {period_id(r): r for r in old}
    after = {period_id(r): r for r in new}
    write = [
        ({"index": {"_index": index, "_id": row_id, "require_alias": True}}, row)
        for row_id, row in after.items()
        if before.get(row_id) != row
    ]
    delete = [
        (
            {"update": {"_index": index, "_id": row_id, "require_alias": True}},
            {"script": {"source": "ctx.op = 'delete'"}},
        )
        for row_id in before.keys() - after.keys()
    ]
    for pairs in (write, delete):
        for some in batched(pairs, ROWS_PER_BULK, strict=False):
            await bulk_write(client, [line for pair in some for line in pair])
    return len(write), len(delete)
