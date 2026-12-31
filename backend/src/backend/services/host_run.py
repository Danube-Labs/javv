"""The hosts of a scan cycle (issue 1458): the scanner sends each host with its state at the end of
the cycle.

A scanned host has its record from its push (`services/host_ingest.py`). Here, each other host gets
one, with its state, its reason and no counts: it must never look like a host with 0 findings. The
last write is the record of the cycle, so a cycle with that record has all its hosts.

JAVV looks for the scan of each host that the scanner reports as scanned. With no scan, the host is
`not_scanned` with the reason `push_missing`. When the push arrives later, it replaces the record.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, get_args

import structlog
from opensearchpy import AsyncOpenSearch

from backend.core.identifiers import hash_id
from backend.core.metrics import HOST_RUN_HOSTS, HOST_RUN_PUSH_MISSING
from backend.core.step_times import StepTimes
from backend.models.envelope import HostRun, HostState, RunHost
from backend.query.paging import search_to_exhaustion
from backend.repositories.bulk import bulk_write_pairs
from backend.services.aliases import ensure_write_alias
from backend.snapshots.host_rows import HOST_SCANS_SERIES, host_record_id
from backend.snapshots.period_sync import ALL_SHARDS

log = structlog.get_logger()

PUSH_MISSING = "push_missing"
_PAGE = 10_000
_NAMES_IN_LOG = 10


@dataclass(frozen=True)
class HostRunResult:
    states: dict[HostState, int]  # the number of hosts in each state, also 0
    push_missing: int  # a part of `not_scanned`


async def close_host_run(
    client: AsyncOpenSearch, run: HostRun, *, prefix: str = ""
) -> HostRunResult:
    """Write the hosts of one cycle. A second call for the cycle writes nothing, and its answer has
    the hosts as they are now. `prefix` isolates index names (tests only)."""
    steps = StepTimes()
    try:
        repeated, new, hosts = await _write_run(client, run, steps, prefix)
    except Exception as exc:
        # the last step is the one that failed. The route logs the refusal with its reason
        failed = {"scan_run_id": run.scan_run_id, "error": type(exc).__name__}
        log.warning("host run stopped", **failed, **steps.fields())
        raise
    missing = [h["host_id"] for h in new if h.get("reason") == PUSH_MISSING]
    if missing:
        HOST_RUN_PUSH_MISSING.labels(run.scanner).inc(len(missing))
        log.warning(
            "scanned hosts with no push",
            scan_run_id=run.scan_run_id,
            hosts=len(missing),
            first=missing[:_NAMES_IN_LOG],
        )
    count = Counter(h["state"] for h in hosts)
    states: dict[HostState, int] = {state: count[state] for state in get_args(HostState)}
    if not repeated:
        for state, number in states.items():
            HOST_RUN_HOSTS.labels(run.scanner, state).inc(number)
    log.info(
        "host run committed",
        scan_run_id=run.scan_run_id,
        repeated=repeated,
        **states,
        **steps.fields(),
    )
    return HostRunResult(states, sum(h.get("reason") == PUSH_MISSING for h in hosts))


async def _write_run(
    client: AsyncOpenSearch, run: HostRun, steps: StepTimes, prefix: str
) -> tuple[bool, list[dict[str, Any]], list[dict[str, Any]]]:
    """(the cycle had its record before, the new records, the records of all hosts of the cycle)"""
    alias = f"{prefix}{HOST_SCANS_SERIES}-{run.cluster_id}"
    with steps.step("read"):
        await ensure_write_alias(client, alias)
        found = await _read_run(client, alias, run)
    hosts = [record for record in found if record["kind"] == "host"]
    if len(hosts) < len(found):
        return True, [], hosts

    cycle = {
        "@timestamp": run.last_seen_at.isoformat(),
        "ingested_at": datetime.now(UTC).isoformat(),
        "cluster_id": run.cluster_id,
        "scanner": run.scanner,
        "scan_run_id": run.scan_run_id,
        "scan_order": run.scan_order,
        "schema_version": run.schema_version,
    }
    known = {record["host_id"] for record in hosts}
    new = [cycle | _of_host(host) for host in run.hosts if host.host_id not in known]
    hosts += new
    with steps.step("write"):
        # a push that arrives between the read and this write keeps its record: `create` skips it
        ids = [host_record_id(run.scan_run_id, h["host_id"], run.scanner) for h in new]
        await _create(client, alias, zip(ids, new, strict=True))
        run_id = f"run:{hash_id(run.scan_run_id, run.scanner)}"
        await _create(client, alias, [(run_id, cycle | {"kind": "run", "hosts": len(hosts)})])
    return False, new, hosts


async def _read_run(client: AsyncOpenSearch, alias: str, run: HostRun) -> list[dict[str, Any]]:
    """The records of the cycle. The refresh shows the pushes of a moment ago. With a shard missing,
    a scanned host looks like one with no push, so the search refuses that answer."""
    of_run = [
        {"term": {"cluster_id": run.cluster_id}},
        {"term": {"scanner": run.scanner}},
        {"term": {"scan_run_id": run.scan_run_id}},
    ]
    body = {
        "size": _PAGE,
        # the record of the cycle comes first: it has no `host_id`, and a page must not end on it
        "sort": [{"kind": "desc"}, {"host_id": "asc"}],
        "query": {"bool": {"filter": of_run}},
        "_source": ["kind", "host_id", "state", "reason"],
    }
    index = f"{alias}-*"
    await client.indices.refresh(index=index)
    return await search_to_exhaustion(client, index=index, body=body, params=ALL_SHARDS)


def _of_host(host: RunHost) -> dict[str, Any]:
    fields = {"kind": "host", **host.model_dump()}
    if host.state == "scanned":  # but the read found no scan
        fields |= {"state": "not_scanned", "reason": PUSH_MISSING}
    return fields


async def _create(client: AsyncOpenSearch, alias: str, records: Any) -> None:
    # after a cluster delete, a write must not make an index with the name of the alias
    lines = (
        ({"create": {"_index": alias, "_id": record_id, "require_alias": True}}, record)
        for record_id, record in records
    )
    await bulk_write_pairs(client, lines, skip_conflicts=True)
