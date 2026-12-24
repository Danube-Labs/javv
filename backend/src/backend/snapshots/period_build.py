"""Builds the period rows of one image from its history in the store (issue 1429).

Only the job `periods_sync` calls it: the ingest writes the rows of a plain scan by itself
(`period_sync.py`). Before the first row changes, the state row of the image asks for the build
(`in_work_from` = 1970). Then no reader uses the rows, and no push writes them.

The last step writes the state row, only if nobody changed it after the first read. Each push of
the image changes it, also one that writes no rows. So a scan that arrives during the build makes
the build start again.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import batched
from typing import Any

from opensearchpy import AsyncOpenSearch, ConflictError

from backend.query.paging import search_to_exhaustion
from backend.repositories.bulk import bulk_write
from backend.snapshots.occurrences import OCCURRENCES_SERIES
from backend.snapshots.period_sync import (
    KEPT_SCANS,
    ROWS_PER_BULK,
    of_image,
    periods_index,
    read_state,
    state_id,
    wants_build,
    write_state,
)
from backend.snapshots.periods import ImageBuild, period_id, scan_rank, time_of, visible_runs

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
        await client.indices.refresh(
            index=f"{index},{events},{history}", params={"ignore_unavailable": "true"}
        )
        scans = await search_to_exhaustion(
            client,
            index=events,
            body={
                "size": _PAGE,
                # a retry across a rollover stores one scan two times: the paging can skip the copy
                "sort": [{"scan_order": "asc"}, {"commit_key": "asc"}],
                "query": {"bool": {"filter": of_image(image)}},
            },
        )
        known = await search_to_exhaustion(
            client,
            index=index,
            body={
                "size": _PAGE,
                "sort": [{"finding_key": "asc"}, {"valid_from": "asc"}],
                "query": {"bool": {"filter": [*of_image(image), {"term": {"kind": "period"}}]}},
            },
        )
        rows, read = await _rows_of(client, history, image, scans, known)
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


async def _rows_of(
    client: AsyncOpenSearch,
    history: str,
    image: Mapping[str, Any],
    scans: list[dict[str, Any]],
    known: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """The rows that the history gives, and the number of scans that it read."""
    scans = await _with_history(client, history, image, scans)
    if not scans:
        return [], 0
    scanners = {s["scanner"] for s in scans}
    build = ImageBuild(
        [r for r in known if r["scanner"] in scanners],
        start=min((s["@timestamp"] for s in scans), key=time_of),
    )
    runs = visible_runs(scans)
    for run in runs:  # one scan at a time: an image can have hundreds of scans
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
            )
        build.add(run, findings)
    return build.rows(), len(runs)


async def _with_history(
    client: AsyncOpenSearch,
    history: str,
    image: Mapping[str, Any],
    scans: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """The scans after the last one whose findings the retention dropped. The history rows and the
    scan records are in two series that roll at different times, so a record can stay longer than
    its rows. Such a scan looks clean, and a build from it ends each finding."""
    keys = [s["commit_key"] for s in scans if s["total"]]
    resp = await client.search(
        index=history,
        body={
            "size": 0,
            # only these scans: the history also holds the rows of pushes that wrote no scan record
            "query": {"bool": {"filter": [*of_image(image), {"terms": {"commit_key": keys}}]}},
            "aggs": {"scans": {"terms": {"field": "commit_key", "size": len(keys) + 1}}},
        },
        params={"ignore_unavailable": "true"},  # a cluster with clean scans only has no history
    )
    buckets = resp.get("aggregations", {}).get("scans", {}).get("buckets", [])
    held = {b["key"] for b in buckets}
    lost = [time_of(s["@timestamp"]) for s in scans if s["total"] and s["commit_key"] not in held]
    return [s for s in scans if not lost or time_of(s["@timestamp"]) > max(lost)]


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
        ({"update": {"_index": index, "_id": row_id}}, {"script": {"source": "ctx.op = 'delete'"}})
        for row_id in before.keys() - after.keys()
    ]
    for pairs in (write, delete):
        for some in batched(pairs, ROWS_PER_BULK, strict=False):
            await bulk_write(client, [line for pair in some for line in pair])
    return len(write), len(delete)
