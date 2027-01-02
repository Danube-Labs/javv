"""The scan of a host -> its rows (issue 1458). `snapshots/host_rows.py` has the comparison.

The order of the writes, in one push:

1. The mark `in_work_from` in the state row of the host. It names the earliest time that a copy of
   this push can end. The `scan_order` comes with it, so an older scan cannot change these rows.
2. The new rows and the copies of the old values.
3. The updates of the open rows, only after each copy is in the store. An update with no copy loses
   the old values, and nothing can build them again.
4. A refresh, so that the reads see the rows. Then the record of the scan, and the state row again,
   with no mark.

A push that stops leaves its mark, and the scanner sends the same scan again. That push, or the
next scan, reads the copies that end at or after the mark and completes the rows. It compares all
rows also when the result is the one of the last scan.

A request to OpenSearch that timed out can still land later. From the same scan, it writes the same
values into the rows. A late mark puts back the old state row, and the next push then compares all
rows. Only a request that lands after the next scan can put old values into the rows, and the time
between two scans is much longer than a request waits.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from opensearchpy import AsyncOpenSearch, NotFoundError

from backend.core.key_lock import lock_for
from backend.core.step_times import StepTimes
from backend.models.envelope import HostEnvelope
from backend.query.cpu import run_cpu
from backend.query.paging import search_to_exhaustion
from backend.repositories.bulk import ROWS_PER_SHORT_BULK, bulk_write_pairs, update_pair
from backend.services.aliases import ensure_write_alias
from backend.services.ingest import count_findings
from backend.snapshots.host_rows import (
    HOST_FINDINGS_SERIES,
    HOST_SCANS_SERIES,
    HostChange,
    compare_host_scan,
    host_record_id,
    host_rows,
    result_digest,
)
from backend.snapshots.period_sync import ALL_SHARDS
from backend.snapshots.periods import OPEN_END, period_id, time_of

log = structlog.get_logger()

_PAGE = 10_000


@dataclass(frozen=True)
class HostScanResult:
    result: str  # "changed", "unchanged", or "late": a newer scan is in the rows already
    rows: int  # the rows of the scan: one for each vulnerability in each source package
    written: int  # the rows that the push wrote: new rows, copies and updates


async def ingest_host(
    client: AsyncOpenSearch, env: HostEnvelope, *, prefix: str = ""
) -> HostScanResult:
    """Write the scan of one host. `prefix` isolates index names (tests only)."""
    steps = StepTimes()
    names = {"host_id": env.host_id, "scan_run_id": env.scan_run_id}
    # a push compares with the rows that the one before it wrote
    lock = lock_for(f"host:{prefix}{env.cluster_id}:{env.host_id}:{env.scanner}")
    with steps.step("wait"):
        await lock.acquire()
    try:
        done, change = await _write_scan(client, env, steps, prefix)
    except Exception as exc:
        # the last step is the one that failed. The route logs the refusal with its reason
        log.warning("host scan stopped", **names, error=type(exc).__name__, **steps.fields())
        raise
    finally:
        lock.release()
    log.info(
        "host scan committed",
        **names,
        result=done.result,
        entries=len(env.findings),
        rows=done.rows,
        new=len(change.new),
        ended=len(change.ended),
        updated=len(change.updates),
        **steps.fields(),
    )
    return done


async def _write_scan(
    client: AsyncOpenSearch, env: HostEnvelope, steps: StepTimes, prefix: str
) -> tuple[HostScanResult, HostChange]:
    index = f"{prefix}{HOST_FINDINGS_SERIES}-{env.cluster_id}"
    records = f"{prefix}{HOST_SCANS_SERIES}-{env.cluster_id}"
    at = env.last_seen_at.isoformat()
    host = {
        "cluster_id": env.cluster_id,
        "host_id": env.host_id,
        "host_group": env.host_group,
        "scanner": env.scanner,
    }
    system = {"os": env.os, "kernel": env.kernel, "restart_needed": env.restart_needed}
    scan = host | {"@timestamp": at}

    with steps.step("rows"):
        rows = await run_cpu(host_rows(scan, (dict(f) for f in env.findings)))
        digest = await run_cpu(result_digest(rows))
        counts = count_findings(rows.values())
    with steps.step("state"):
        await ensure_write_alias(client, index)
        await ensure_write_alias(client, records)
        state = await _read_state(client, index, env)

    change = HostChange(at=at, new=[], ended=[], updates={})
    mark = state.get("in_work_from")
    if env.scan_order < state.get("scan_order", 0):
        result = "late"
    elif mark is None and state.get("result_digest") == digest:
        result = "unchanged"
    else:
        result = "changed"
        # a push that stopped can have an earlier time: its copies must stay in the next read
        mark = at if mark is None else min(mark, at, key=time_of)
        with steps.step("mark"):
            in_work = {"scan_order": env.scan_order, "in_work_from": mark}
            await _write_state(client, index, env, {**state, **host, **in_work})
        with steps.step("read"):
            open_rows, left_over = await _read_rows(client, index, env, mark)
        with steps.step("compare"):
            change = await run_cpu(compare_host_scan(scan, rows, open_rows, left_over))
        with steps.step("write"):
            await _write_rows(client, index, change)

    record = {
        **scan,
        **system,
        **counts,
        "ingested_at": datetime.now(UTC).isoformat(),
        "kind": "host",
        "state": "scanned",
        "scan_run_id": env.scan_run_id,
        "scan_order": env.scan_order,
        "scanner_version": env.scanner_version,
        "scanner_db_version": env.scanner_db_version,
        "scanner_db_built": env.scanner_db_built.isoformat() if env.scanner_db_built else None,
        "report_entries": len(env.findings),
        "left_out": env.left_out,
        "applied": result != "late",
        "schema_version": env.schema_version,
    }
    with steps.step("record"):
        record_id = host_record_id(env.scan_run_id, env.host_id, env.scanner)
        # the same scan again replaces its record. But when it is late by now, its first record
        # stays: the rows had that scan
        if result != "late" or not await _has_scan(client, records, env, record_id):
            line = {"index": {"_index": records, "_id": record_id, "require_alias": True}}
            await bulk_write_pairs(client, [(line, record)])
        if result != "late":
            new_state = {
                **host,
                **system,
                "scan_order": env.scan_order,
                "scan_run_id": env.scan_run_id,
                "last_scan_at": at,
                "in_work_from": None,
                "result_digest": digest,
                "counts": counts,
            }
            await _write_state(client, index, env, new_state)
    written = len(change.new) + len(change.ended) + len(change.updates)
    return HostScanResult(result, len(rows), written), change


async def _has_scan(
    client: AsyncOpenSearch, records: str, env: HostEnvelope, record_id: str
) -> bool:
    """True when the host has the record of a scan in this cycle. The record can also tell that
    nobody scanned the host (`services/host_run.py`): a late scan replaces that one."""
    scan = [
        {"term": {"cluster_id": env.cluster_id}},
        {"ids": {"values": [record_id]}},
        {"term": {"state": "scanned"}},
    ]
    index = f"{records}-*"  # the index can roll over in a cycle
    await client.indices.refresh(index=index)
    body = {"size": 1, "query": {"bool": {"filter": scan}}, "_source": False}
    found = await client.search(index=index, body=body, params=ALL_SHARDS)
    return bool(found["hits"]["hits"])


def _state_id(env: HostEnvelope) -> str:
    return f"state:{env.host_id}:{env.scanner}"


async def _read_state(client: AsyncOpenSearch, index: str, env: HostEnvelope) -> dict[str, Any]:
    """The state row of the host, or an empty one before its first scan."""
    try:
        return (await client.get(index=index, id=_state_id(env)))["_source"]
    except NotFoundError:
        return {}


async def _write_state(
    client: AsyncOpenSearch, index: str, env: HostEnvelope, state: Mapping[str, Any]
) -> None:
    # after a cluster delete, a write must not make an index with the name of the alias
    line = {"index": {"_index": index, "_id": _state_id(env), "require_alias": True}}
    await bulk_write_pairs(client, [(line, {**state, "kind": "state"})])


async def _read_rows(
    client: AsyncOpenSearch, index: str, env: HostEnvelope, mark: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The open rows of the host, and the copies that end at or after `mark`. The refresh shows the
    rows of the push before this one. With a shard missing, the answer looks like fewer rows, so
    the search refuses it."""
    of_host = [
        {"term": {"cluster_id": env.cluster_id}},
        {"term": {"host_id": env.host_id}},
        {"term": {"scanner": env.scanner}},
        {"term": {"kind": "finding"}},
    ]
    is_open = {"term": {"valid_to": OPEN_END}}
    await client.indices.refresh(index=index)
    found: list[list[dict[str, Any]]] = []
    for query in (
        {"filter": [*of_host, is_open]},
        {"filter": [*of_host, {"range": {"valid_to": {"gte": mark}}}], "must_not": [is_open]},
    ):
        body = {
            "size": _PAGE,
            "sort": [{"finding_key": "asc"}, {"valid_from": "asc"}],
            "query": {"bool": query},
        }
        found.append(await search_to_exhaustion(client, index=index, body=body, params=ALL_SHARDS))
    return found[0], found[1]


async def _write_rows(client: AsyncOpenSearch, index: str, change: HostChange) -> None:
    """The order of the two writes is the order that `HostChange` asks for. A `create` that finds a
    row is an error: the row was not in the read, so the comparison was wrong."""

    def line(op: str, row_id: str) -> dict[str, Any]:
        return {op: {"_index": index, "_id": row_id, "require_alias": True}}

    rows = [(line("create", row["finding_key"]), row) for row in change.new]
    rows += [(line("index", period_id(row)), row) for row in change.ended]
    await bulk_write_pairs(client, rows, per_request=ROWS_PER_SHORT_BULK)
    updates = [update_pair(index, key, fields) for key, fields in change.updates.items()]
    await bulk_write_pairs(client, updates, per_request=ROWS_PER_SHORT_BULK)
    # the record of the scan puts a new host into the reads (`query/hosts.py`). If its rows do not
    # show by then, it looks like a host with 0 findings
    await client.indices.refresh(index=index)
