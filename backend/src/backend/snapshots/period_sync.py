"""The ingest writes the period rows of a scan (issue 1429). `periods.py` has the comparison.

The ingest only compares: it writes the rows of a scan that comes right after the newest scan of
its scanner in the rows. For each other scan it writes no rows, and the state row of the image
asks for a build. A job builds an image from its history, never the ingest: a long history takes
longer than the push of a scanner can wait.

The state row says when the rows can be wrong, so a reader never takes wrong rows for good
ones. It is in the same shard as the rows and changes before and after them, so no search sees
new rows without their mark:

1. `mark_scan`, before the commit record: the scan is in work.
2. `write_scan`, after the commit record: the rows, then the scan counts as applied and its mark
   goes. Two writers of one image: the state row changes only when nobody changed it after the
   read (compare-and-swap), and the slower writer compares again.

A stop leaves the mark. The same scan again completes its rows, and a newer scan of the scanner
asks for a build. An error here never stops the push: the history is complete without these rows.
A store that does not answer does not hold the push either: each step has a time limit.
"""

import asyncio
import random
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from itertools import batched
from typing import Any

import structlog
from opensearchpy import AsyncOpenSearch, ConflictError, TransportError

from backend.core.metrics import CAS_CONFLICTS, PERIOD_WRITE_FAILURES
from backend.query.paging import search_to_exhaustion
from backend.repositories.bulk import bulk_write
from backend.services.aliases import ensure_write_alias
from backend.snapshots.periods import (
    ALL_TIMES,
    OPEN_END,
    PERIODS_SERIES,
    PeriodChange,
    compare_scan,
    period_id,
    time_of,
)

log = structlog.get_logger()

# the scanner waits 30 s for the answer to its push (`scanner/run.py`), and one request to the store
# can take as long. The two steps leave it half of that time
MARK_LIMIT_S = 5.0
ROWS_LIMIT_S = 10.0
# the state row names the last scans that the rows hold, so that the job can find a scan that left
# no sign (`jobs/periods_sync.py`). It looks at the scans that arrived after its last run. An image
# with more scans than this in that time gets a new build
KEPT_SCANS = 30
# a mark that is older than this is from a push that stopped. The two steps of a push end after
# 15 s, and the commit record between them takes at most some tries of one request
MARK_OLD = timedelta(minutes=5)
_CAS_RETRIES = 32  # as `services/watermarks.py`: the real contention is the two scanners
_PAGE = 10_000
# with a shard that does not answer, OpenSearch gives the documents of the others and no error. A
# part of the history looks like the full one, so each search of the period code refuses it
ALL_SHARDS = {"allow_partial_search_results": "false"}
# one request must stay below the 100 MB that OpenSearch takes: a push can hold 100,000 findings
ROWS_PER_BULK = 20_000


# a scan can leave no sign in the state row: when its mark failed, or when the backend stopped in
# the middle of a push. Only the job finds it. So a reader takes the rows only after a check of the
# job that began after this time (`trusted_from`). One backend has all pushes of a store
_started = datetime.now(UTC)
_distrusted: dict[str, datetime] = {}


def distrust(cluster_id: str, wait: timedelta = timedelta(0)) -> None:
    """The rows of the cluster can now be wrong with no sign, until the job checks them. With
    `wait`, the cause can go on for that time."""
    since = datetime.now(UTC) + wait
    _distrusted[cluster_id] = max(since, _distrusted.get(cluster_id, since))


def trusted_from(cluster_id: str) -> datetime:
    return max(_started, _distrusted.get(cluster_id, _started))


def state_id(image_digest: str) -> str:
    return f"state:{image_digest}"


def periods_index(run: Mapping[str, Any], prefix: str) -> str:
    """The index of the cluster of `run`. `run` can also be the state row of an image."""
    return f"{prefix}{PERIODS_SERIES}-{run['cluster_id']}"


def wants_build(state: Mapping[str, Any]) -> bool:
    return state["in_work_from"] == ALL_TIMES


def _is_applied(state: Mapping[str, Any], run: Mapping[str, Any]) -> bool:
    """The rows hold this scan already: it came again."""
    return _applied_key(state, run) == run["commit_key"]


def _applied_key(state: Mapping[str, Any], run: Mapping[str, Any]) -> str | None:
    """The newest scan of the scanner of `run` in the rows. Its commit key names it: a sender can
    give one `scan_order` to two runs."""
    return state["applied_orders"].get(run["scanner"], {}).get("commit_key")


def build_reason(
    state: Mapping[str, Any], run: Mapping[str, Any], other: Mapping[str, Any] | None
) -> str | None:
    """Why the comparison cannot give the rows of `run`, or None when it can. `other` is the scan
    record with the highest order among the other scans of this scanner and image."""
    if wants_build(state):
        return "build_wanted"
    if run["commit_key"] not in state["scans_in_work"]:
        return "no_mark"  # a reader has no sign of this scan, so it must not see half of its rows
    if any(
        mark["scanner"] == run["scanner"] and key != run["commit_key"]
        for key, mark in state["scans_in_work"].items()
    ):
        return "scan_in_work"
    if other is not None and other["scan_order"] >= run["scan_order"]:
        return "late_scan"
    if _applied_key(state, run) != (other and other["commit_key"]):
        return "scan_missing"
    if other is not None and time_of(other["@timestamp"]) >= time_of(run["@timestamp"]):
        return "clock"
    return None


async def read_state(
    client: AsyncOpenSearch, run: Mapping[str, Any], prefix: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The state row of the image, and the condition of its next write."""
    try:
        got = await client.get(index=periods_index(run, prefix), id=state_id(run["image_digest"]))
    except TransportError as exc:
        # 503: the other scanner made the index some milliseconds ago, and its shard starts. A read
        # does not wait for that. The `create` that follows waits, and conflicts with an old row
        if exc.status_code not in (404, 503):
            raise
        state = {
            "kind": "state",
            "cluster_id": run["cluster_id"],
            "image_digest": run["image_digest"],
            "applied_orders": {},
            "scans_in_work": {},
            "in_work_from": None,
        }
        return state, {"op_type": "create"}
    cas = {"if_seq_no": got["_seq_no"], "if_primary_term": got["_primary_term"]}
    return got["_source"], cas


async def write_state(
    client: AsyncOpenSearch,
    run: Mapping[str, Any],
    state: dict[str, Any],
    cas: dict[str, Any],
    prefix: str,
    *,
    build: bool = False,
    refresh: bool = False,
) -> bool:
    """False when another writer changed the state row after the read."""
    if build or wants_build(state):
        state["in_work_from"] = ALL_TIMES
    else:
        times = [mark["at"] for mark in state["scans_in_work"].values()]
        state["in_work_from"] = min(times, key=time_of, default=None)
    try:
        await client.index(
            index=periods_index(run, prefix),
            id=state_id(run["image_digest"]),
            body=state,
            # after a cluster delete, a write must not make an index with the name of the alias
            params=cas | {"require_alias": "true", "refresh": "true" if refresh else "false"},
        )
        return True
    except ConflictError:
        CAS_CONFLICTS.labels("periods").inc()
        await asyncio.sleep(random.uniform(0, 0.02))
        return False


def _not_written(run: Mapping[str, Any], step: str, exc: Exception) -> None:
    PERIOD_WRITE_FAILURES.inc()
    # a scan with no mark is hidden from its commit record until the end of `write_scan`
    distrust(run["cluster_id"], MARK_OLD if step == "mark" else timedelta(0))
    log.warning(
        "period rows not written",
        step=step,
        cluster_id=run["cluster_id"],
        scanner=run["scanner"],
        image_digest=run["image_digest"],
        scan_order=run["scan_order"],
        error=f"{type(exc).__name__}: {exc}",
    )


async def mark_scan(client: AsyncOpenSearch, run: Mapping[str, Any], *, prefix: str = "") -> bool:
    """Call it before the commit record of `run` (its scan record). False when it did not write
    the mark. Never raises."""
    try:
        async with asyncio.timeout(MARK_LIMIT_S):
            await ensure_write_alias(client, periods_index(run, prefix))
            for _ in range(_CAS_RETRIES):
                state, cas = await read_state(client, run, prefix)
                if _is_applied(state, run):
                    return True
                before = state["scans_in_work"].get(run["commit_key"], {})
                state["scans_in_work"][run["commit_key"]] = {
                    "scanner": run["scanner"],
                    "scan_order": run["scan_order"],
                    "at": run["@timestamp"],
                    "marked_at": datetime.now(UTC).isoformat(),
                    # the same scan again: maybe its first push changed some clocks
                    **({"moves_clocks": True} if before.get("moves_clocks") else {}),
                }
                if await write_state(client, run, state, cas, prefix):
                    return True
        raise RuntimeError("period state: retries exhausted")
    except Exception as exc:  # noqa: BLE001 - see the module docstring: log, never raise
        _not_written(run, "mark", exc)
        return False


async def write_scan(
    client: AsyncOpenSearch,
    run: Mapping[str, Any],
    findings: Sequence[Mapping[str, Any]],
    *,
    marked: bool,
    prefix: str = "",
) -> None:
    """Call it after the commit record of `run`. `findings` are the history rows of the scan, and
    `marked` is the answer of `mark_scan`. Never raises."""
    try:
        async with asyncio.timeout(ROWS_LIMIT_S):
            if not marked:  # the index can be missing: the request for a build needs one
                await ensure_write_alias(client, periods_index(run, prefix))
            for _ in range(_CAS_RETRIES):
                if await _try_write(client, run, findings, prefix):
                    return
        raise RuntimeError("period state: retries exhausted")
    except Exception as exc:  # noqa: BLE001 - see the module docstring: log, never raise
        _not_written(run, "rows", exc)


async def _try_write(
    client: AsyncOpenSearch,
    run: Mapping[str, Any],
    findings: Sequence[Mapping[str, Any]],
    prefix: str,
) -> bool:
    """False when another writer changed the state row in the meantime: then try again."""
    index, key = periods_index(run, prefix), run["commit_key"]
    state, cas = await read_state(client, run, prefix)
    if _is_applied(state, run):
        return True
    waits = wants_build(state)
    other = None if waits else await _newest_other_scan(client, run, prefix)
    reason = build_reason(state, run, other)
    if reason is not None:
        state["scans_in_work"].pop(key, None)
        # also when the image waits already: a job that builds it now sees the change, and builds
        # it again with this scan
        if not await write_state(client, run, state, cas, prefix, build=True):
            return False
        if not waits:
            log.info(
                "image waits for a build of its period rows",
                reason=reason,
                image_digest=run["image_digest"],
                scan_order=run["scan_order"],
            )
        return True

    open_rows = await _open_rows(client, index, run)
    if (await read_state(client, run, prefix))[1] != cas:
        # another writer changed the image between the two reads, so the rows can be newer than the
        # state. Without this return, a slow repeat of this scan ends the rows of the next one
        return False
    change = compare_scan(run, findings, open_rows)
    if change.clocks and not state["scans_in_work"][key].get("moves_clocks"):
        # this scan changes rows of the other scanner too, so a reader cannot take the rows as
        # they were before it. The mark says so first
        state["scans_in_work"][key]["moves_clocks"] = True
        await write_state(client, run, state, cas, prefix)
        return False
    await _write_rows(client, index, run, change, open_rows)
    del state["scans_in_work"][key]
    applied = state["applied_orders"].get(run["scanner"], {})
    state["applied_orders"][run["scanner"]] = {
        "scan_order": run["scan_order"],
        "commit_key": key,
        "at": run["@timestamp"],
        "scans": [*applied.get("scans", []), key][-KEPT_SCANS:],
    }
    if not await write_state(client, run, state, cas, prefix, refresh=True):
        return False
    log.debug(
        "ingest: period rows written",
        image_digest=run["image_digest"],
        new=len(change.new),
        ended=len(change.ended),
        clocks=len(change.clocks),
    )
    return True


def of_image(run: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        {"term": {"cluster_id": run["cluster_id"]}},
        {"term": {"image_digest": run["image_digest"]}},
    ]


async def _newest_other_scan(
    client: AsyncOpenSearch, run: Mapping[str, Any], prefix: str
) -> dict[str, Any] | None:
    # no refresh here: the ingest refreshes the scan records at its start. A scan that commits after
    # that has its mark in the state row, or it changed `applied_orders`
    resp = await client.search(
        index=f"{prefix}javv-scan-events-{run['cluster_id']}",
        body={
            "size": 1,
            # as `scan_rank`: the time only decides between two runs with one order (D40)
            "sort": [{"scan_order": "desc"}, {"@timestamp": "desc"}, {"commit_key": "desc"}],
            "query": {
                "bool": {
                    "filter": [*of_image(run), {"term": {"scanner": run["scanner"]}}],
                    # a retry across a rollover stores the record of this scan two times
                    "must_not": [{"term": {"commit_key": run["commit_key"]}}],
                }
            },
            "_source": ["scan_order", "commit_key", "@timestamp"],
        },
        params=ALL_SHARDS,
    )
    hits = resp["hits"]["hits"]
    return hits[0]["_source"] if hits else None


async def _open_rows(
    client: AsyncOpenSearch, index: str, run: Mapping[str, Any]
) -> list[dict[str, Any]]:
    await client.indices.refresh(index=index)
    return await search_to_exhaustion(
        client,
        index=index,
        body={
            "size": _PAGE,
            "sort": [{"finding_key": "asc"}, {"valid_from": "asc"}],
            "query": {"bool": {"filter": [*of_image(run), {"term": {"valid_to": OPEN_END}}]}},
        },
    )


async def _ended_rows(
    client: AsyncOpenSearch, index: str, run: Mapping[str, Any], cves: Sequence[str]
) -> list[dict[str, Any]]:
    return await search_to_exhaustion(
        client,
        index=index,
        body={
            "size": _PAGE,
            "sort": [{"finding_key": "asc"}, {"valid_from": "asc"}],
            "query": {
                "bool": {
                    "filter": [*of_image(run), {"terms": {"cve_id": cves}}],
                    "must_not": [{"term": {"valid_to": OPEN_END}}],
                }
            },
            "_source": ["finding_key", "valid_from", "cve_id"],
        },
    )


async def _write_rows(
    client: AsyncOpenSearch,
    index: str,
    run: Mapping[str, Any],
    change: PeriodChange,
    open_rows: list[dict[str, Any]],
) -> None:
    """The order of the four writes is the order that `PeriodChange` asks for."""

    async def write(pairs: list[tuple[dict[str, Any], dict[str, Any]]]) -> None:
        for some in batched(pairs, ROWS_PER_BULK, strict=False):
            # a conflict of a `create`: the row is there, from a write of this scan that stopped
            await bulk_write(client, [line for p in some for line in p], collect_conflicts=True)

    def update(row_id: str, **fields: str) -> tuple[dict[str, Any], dict[str, Any]]:
        action = {"_index": index, "_id": row_id, "require_alias": True, "retry_on_conflict": 3}
        return {"update": action}, {"doc": fields}

    await write(
        [
            ({"create": {"_index": index, "_id": period_id(r), "require_alias": True}}, r)
            for r in change.new
        ]
    )
    await write([update(row_id, valid_to=end) for row_id, end in change.ended.items()])
    if change.clocks:
        ended = await _ended_rows(client, index, run, list(change.clocks))
        for rows in (ended, open_rows):
            await write(
                [
                    update(period_id(r), sla_clock_at=change.clocks[r["cve_id"]])
                    for r in rows
                    if r["cve_id"] in change.clocks
                ]
            )
