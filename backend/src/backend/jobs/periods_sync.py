"""The job that builds the period rows of the images (issue 1429). The backend runs it each 10
minutes (`JAVV_JOB_PERIODS_SYNC_CRON`).

The ingest writes the rows of a scan only when the scan follows the newest one in the rows
(`snapshots/period_sync.py`). All other images wait for this job. After an upgrade, that is each
image. Later, it is an image with a late scan, a gap or a write that stopped.

For each cluster, a run does these steps:

1. **Find the images.** It compares the scan records that arrived after the last check with the
   state rows of their images. A record can become visible some time after its `ingested_at`, so
   the check has an overlap (`OVERLAP`). The job reads the records first, then the state rows,
   because a push writes its mark before its record. Thus a record with no sign in the state row
   is a hidden scan. With no check row, each image of the cluster gets a build.
2. **Ask for the build** in the state row, so that no reader uses the rows and no push writes them.
3. **Write the check row**: how far the job looked.
4. **Wait** until each push that started before step 2 is at its time limit (`WRITERS_GONE_S`).
   Such a push read the old state row, so it can write its rows after the end of a build.
5. **Build each image** (`snapshots/period_build.py`).

After the retention dropped history, the run also deletes the rows that ended before the oldest
scan. This is a sanctioned `delete_by_query` (R3 of issue 1429, named in the backend rules): the
index is not a time series, so there is no old index to drop. The query is always the cluster and
the end time. An image or a scanner with no scan record left gets a build, which deletes its rows.
So does one whose history rows are all gone, also when a scan record is still there.

A run starts no new image after `RUN_LIMIT_S`: the scheduler runs one job at a time, and somebody
can wait for an export. The next run goes on. One image that fails does not stop the others, but
the run counts as failed.

`uv run python -m backend.jobs.periods_sync` does one run. With `--rebuild <cluster_id>`, it builds
each image of that cluster again, with no time limit.
"""

import argparse
import asyncio
import sys
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from opensearchpy import AsyncOpenSearch, NotFoundError

from backend.query.paging import search_to_exhaustion
from backend.services.aliases import ensure_write_alias
from backend.snapshots.occurrences import OCCURRENCES_SERIES
from backend.snapshots.period_build import (
    build_image,
    is_held,
    oldest_history_index,
    scanners_with_no_history,
)
from backend.snapshots.period_sync import (
    ALL_SHARDS,
    MARK_OLD,
    ROWS_LIMIT_S,
    periods_index,
    read_state,
    state_id,
    wants_build,
    write_state,
)
from backend.snapshots.periods import CHECK_ID, OPEN_END, time_of, visible_runs

log = structlog.get_logger()

KIND = "periods_sync"
EVENTS_SERIES = "javv-scan-events"
RUN_LIMIT_S = 240.0
# the store can still end a request some seconds after its push stopped at the limit
WRITERS_GONE_S = ROWS_LIMIT_S + 20
OVERLAP = timedelta(hours=1)
_PAGE = 10_000
_CAS_RETRIES = 32


async def run_periods_sync(
    client: AsyncOpenSearch,
    *,
    rebuild: str | None = None,
    limit_s: float = RUN_LIMIT_S,
    prefix: str = "",
) -> dict[str, int]:
    """One run. `rebuild` is a cluster whose images are all built again, and no other cluster."""
    began = time.monotonic()
    counts: dict[str, int] = dict.fromkeys(
        ("clusters", "images", "built", "busy", "left", "failed", "scans", "written", "deleted"), 0
    )
    clusters = await _clusters(client, prefix)
    if rebuild is not None:
        clusters = [c for c in clusters if c == rebuild]

    waiting: list[tuple[str, str]] = []
    for cluster_id in clusters:
        try:
            images, deleted = await _check(client, cluster_id, prefix, all_images=bool(rebuild))
        except Exception:  # noqa: BLE001 - one cluster must not stop the others
            if await _is_there(client, cluster_id, prefix):
                counts["failed"] += 1
                log.exception("period rows: check of a cluster failed", cluster_id=cluster_id)
            continue
        counts["clusters"] += 1
        counts["deleted"] += deleted
        waiting += [(cluster_id, image) for image in images]
    counts["images"] = len(waiting)
    checked = time.monotonic()

    if waiting:
        await asyncio.sleep(WRITERS_GONE_S)
    waited = time.monotonic()

    for n, (cluster_id, image) in enumerate(waiting):
        if time.monotonic() - began > limit_s:
            counts["left"] = len(waiting) - n
            break
        try:
            built = await build_image(client, cluster_id, image, prefix=prefix)
        except Exception as exc:  # noqa: BLE001 - as above: the image still waits for its build
            if await _is_there(client, cluster_id, prefix):
                counts["failed"] += 1
                log.warning(
                    "period rows not built",
                    cluster_id=cluster_id,
                    image_digest=image,
                    error=f"{type(exc).__name__}: {exc}",
                )
            continue
        if built is None:
            counts["busy"] += 1
            continue
        counts["built"] += 1
        counts["scans"] += built.scans
        counts["written"] += built.written
        counts["deleted"] += built.deleted
    done = time.monotonic()
    log.info(
        "period rows: run ended",
        **counts,
        check_ms=round((checked - began) * 1000),
        wait_ms=round((waited - checked) * 1000),
        build_ms=round((done - waited) * 1000),
        total_ms=round((done - began) * 1000),
    )
    return counts


def job_result(counts: dict[str, int]) -> dict[str, Any]:
    """What the record of the job holds. A run with a failure raises, so that the record, the card
    of the app and the exit code show it. The run built the other images."""
    if counts["failed"]:
        raise RuntimeError(
            f"period rows: {counts['failed']} images or clusters failed "
            f"(built {counts['built']}); see the backend log"
        )
    # the card shows them in one line. The log line has all of them
    return {k: counts[k] for k in ("images", "built", "left", "deleted")}


async def _clusters(client: AsyncOpenSearch, prefix: str) -> list[str]:
    """The clusters with scan records: the write aliases of the series."""
    base = f"{prefix}{EVENTS_SERIES}-"
    try:
        got = await client.indices.get_alias(index=f"{base}*")
    except NotFoundError:
        return []
    return sorted(
        {
            alias.removeprefix(base)
            for index, meta in got.items()
            for alias in meta.get("aliases", {})
            if alias.startswith(base) and index.startswith(f"{alias}-")
        }
    )


async def _is_there(client: AsyncOpenSearch, cluster_id: str, prefix: str) -> bool:
    """False when somebody deleted the cluster during the run: then there is nothing to do."""
    return cluster_id in await _clusters(client, prefix)


async def _check(
    client: AsyncOpenSearch, cluster_id: str, prefix: str, *, all_images: bool
) -> tuple[list[str], int]:
    """Steps 1 to 3 for one cluster: its images that wait for a build, and the deleted rows."""
    index = periods_index({"cluster_id": cluster_id}, prefix)
    events = f"{prefix}{EVENTS_SERIES}-{cluster_id}"
    history = f"{prefix}{OCCURRENCES_SERIES}-{cluster_id}"
    now = datetime.now(UTC)
    # first: it fails for a cluster that somebody deleted. The next line makes its index again
    await client.indices.refresh(index=events)
    await ensure_write_alias(client, index)
    check: dict[str, Any] = {}
    with suppress(NotFoundError):
        check = (await client.get(index=index, id=CHECK_ID))["_source"]

    images: set[str] = set()
    since = None if all_images or not check else time_of(check["checked_to"]) - OVERLAP
    async for scans in _scans(client, events, cluster_id, since):
        found = [(s["image_digest"], s["commit_key"]) for s in scans]
        images |= await _not_held(client, index, found) if since else {image for image, _ in found}

    await client.indices.refresh(index=index)
    images |= await _in_work(client, index, cluster_id, now)
    oldest, deleted = await _oldest_scan(client, events, cluster_id), 0
    fewer_scans = oldest is None or not check or time_of(oldest) > time_of(check["oldest_scan"])
    # the retention drops whole indices, so their names tell when the history lost scans. The time
    # of the oldest scan does not: a late scan can be older than the dropped ones
    indices = sorted(await client.indices.get_alias(index=f"{events}-*,{history}-*"))
    dropped = indices != check.get("history_indices")
    if fewer_scans or dropped:
        if oldest is not None and fewer_scans:
            deleted = await _delete_old_rows(client, index, cluster_id, oldest)
        images |= await _without_scans(client, index, events, cluster_id)
    history_from = check.get("history_from")
    if fewer_scans or dropped or history_from == OPEN_END:
        history_from, lost = await _history_from(client, index, events, history, cluster_id)
        images |= lost

    for image in images:
        await _ask_for_build(client, cluster_id, image, now, prefix)
    row = {
        "kind": "check",
        "cluster_id": cluster_id,
        "checked_to": now.isoformat(),
        "oldest_scan": oldest or now.isoformat(),
        "history_indices": indices,
        "history_from": history_from,
    }
    # the refresh: the next read at a past time must see this row
    await client.index(
        index=index, id=CHECK_ID, body=row, params={"require_alias": "true", "refresh": "true"}
    )
    return sorted(images), deleted


async def _scans(
    client: AsyncOpenSearch, events: str, cluster_id: str, since: datetime | None
) -> AsyncIterator[list[dict[str, Any]]]:
    """The scan records that arrived after `since`. It gives them in pages, because the first check
    reads the records of the whole retention."""
    filters: list[dict[str, Any]] = [{"term": {"cluster_id": cluster_id}}]
    if since is not None:
        filters.append({"range": {"ingested_at": {"gte": since.isoformat()}}})
    body: dict[str, Any] = {
        "size": _PAGE,
        "sort": [{"commit_key": "asc"}],
        "query": {"bool": {"filter": filters}},
        "_source": [
            "image_digest",
            "scanner",
            "scan_order",
            "@timestamp",
            "commit_key",
            "ingested_at",
            "total",
            "report_entries",
        ],
    }
    while True:
        resp = await client.search(index=events, body=body, params=ALL_SHARDS)
        hits = resp["hits"]["hits"]
        yield [h["_source"] for h in hits]
        if len(hits) < _PAGE:
            return
        body["search_after"] = hits[-1]["sort"]


async def _not_held(client: AsyncOpenSearch, index: str, scans: list[tuple[str, str]]) -> set[str]:
    """The images with a scan of which the state row has no sign."""
    images = sorted({image for image, _ in scans})
    if not images:
        return set()
    got = await client.mget(index=index, body={"ids": [state_id(i) for i in images]})
    signs: dict[str, set[str]] = {}
    for doc in got["docs"]:
        if doc.get("found"):
            state = doc["_source"]
            held = (key for a in state["applied_orders"].values() for key in a.get("scans", ()))
            signs[state["image_digest"]] = {*held, *state["scans_in_work"]}
    return {image for image, key in scans if key not in signs.get(image, ())}


async def _in_work(client: AsyncOpenSearch, index: str, cluster_id: str, now: datetime) -> set[str]:
    """The images that wait for a build, and those with a mark of a push that stopped."""
    states = await search_to_exhaustion(
        client,
        index=index,
        body={
            "size": _PAGE,
            "sort": [{"image_digest": "asc"}],
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"cluster_id": cluster_id}},
                        {"term": {"kind": "state"}},
                        {"exists": {"field": "in_work_from"}},
                    ]
                }
            },
        },
        params=ALL_SHARDS,
    )
    return {s["image_digest"] for s in states if wants_build(s) or _old_marks(s, now)}


def _old_marks(state: dict[str, Any], now: datetime) -> list[str]:
    marks = state["scans_in_work"].items()
    return [key for key, mark in marks if now - time_of(mark["marked_at"]) > MARK_OLD]


async def _ask_for_build(
    client: AsyncOpenSearch, cluster_id: str, image_digest: str, now: datetime, prefix: str
) -> None:
    """A new mark stays: its scan can have no record yet, and then a build does not see it."""
    image = {"cluster_id": cluster_id, "image_digest": image_digest}
    for _ in range(_CAS_RETRIES):
        state, cas = await read_state(client, image, prefix)
        old = _old_marks(state, now)
        if wants_build(state) and not old:
            return
        for key in old:
            del state["scans_in_work"][key]
        if await write_state(client, image, state, cas, prefix, build=True):
            return
    raise RuntimeError("period state: retries exhausted")


async def _oldest_scan(client: AsyncOpenSearch, events: str, cluster_id: str) -> str | None:
    resp = await client.search(
        index=events,
        body={
            "size": 0,
            "query": {"term": {"cluster_id": cluster_id}},
            "aggs": {"oldest": {"min": {"field": "@timestamp"}}},
        },
        params=ALL_SHARDS,
    )
    value = resp["aggregations"]["oldest"]["value"]
    return None if value is None else datetime.fromtimestamp(value / 1000, tz=UTC).isoformat()


async def _delete_old_rows(
    client: AsyncOpenSearch, index: str, cluster_id: str, oldest: str
) -> int:
    resp = await client.delete_by_query(
        index=index,
        body={
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"cluster_id": cluster_id}},
                        {"term": {"kind": "period"}},
                        {"range": {"valid_to": {"lte": oldest}}},
                    ]
                }
            }
        },
        params={"conflicts": "proceed", "refresh": "true"},
    )
    return int(resp["deleted"])


async def _buckets(
    client: AsyncOpenSearch,
    index: str,
    filters: list[dict[str, Any]],
    fields: Sequence[str],
    aggs: dict[str, Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """One bucket for each combination of the values of `fields`."""
    composite: dict[str, Any] = {
        "size": _PAGE,
        "sources": [{field: {"terms": {"field": field}}} for field in fields],
    }
    while True:
        resp = await client.search(
            index=index,
            body={
                "size": 0,
                "query": {"bool": {"filter": filters}},
                "aggs": {"all": {"composite": composite, "aggs": aggs or {}}},
            },
            # a cluster with clean scans only has no history index
            params=ALL_SHARDS | {"ignore_unavailable": "true"},
        )
        page = resp.get("aggregations", {}).get("all", {"buckets": []})
        for bucket in page["buckets"]:
            yield bucket
        if len(page["buckets"]) < _PAGE:
            return
        composite["after"] = page["after_key"]


async def _history_from(
    client: AsyncOpenSearch, index: str, events: str, history: str, cluster_id: str
) -> tuple[str | None, set[str]]:
    """From this time on, the history holds each scan that the rows know. None: at all times. And
    the images whose rows a build must delete, because the retention dropped their history.

    The retention drops a scan, and the rows still know its findings (R1 of issue 1429). A read
    of the history at that time shows nothing. The two must give one answer, so a reader takes
    the rows only from this time on. An image can lose the history rows of its last scan before
    the scan record, and then a build deletes its rows. When it is not sure that the retention
    dropped them, this time is `OPEN_END`."""
    of_cluster = {"term": {"cluster_id": cluster_id}}
    scans: dict[str, list[dict[str, Any]]] = {}
    async for page in _scans(client, events, cluster_id, None):
        for scan in page:
            scans.setdefault(scan["image_digest"], []).append(scan)
    # after the records, as in a build: a push writes its history rows before its record
    await client.indices.refresh(index=history, params={"ignore_unavailable": "true"})
    held = {
        b["key"]["commit_key"]: b["doc_count"]
        async for b in _buckets(client, history, [of_cluster], ["commit_key"])
    }
    held_at: dict[tuple[str, str], set[datetime]] = {}
    shown: dict[tuple[str, str], list[tuple[datetime, bool]]] = {}  # in the order of time
    for image, own in scans.items():
        for scan in own:
            if is_held(scan, held):
                times = held_at.setdefault((image, scan["scanner"]), set())
                times.add(time_of(scan["@timestamp"]))
        for scan in visible_runs(own):
            at = time_of(scan["@timestamp"])
            shown.setdefault((image, scan["scanner"]), []).append((at, is_held(scan, held)))
    # a row starts at the time of a scan. So these are the times of the scans that the rows know
    known: dict[tuple[str, str], list[datetime]] = {}
    rows = [of_cluster, {"term": {"kind": "period"}}]
    async for b in _buckets(client, index, rows, ["image_digest", "scanner", "valid_from"]):
        at = datetime.fromtimestamp(b["key"]["valid_from"] / 1000, tz=UTC)
        known.setdefault((b["key"]["image_digest"], b["key"]["scanner"]), []).append(at)

    oldest_index = await oldest_history_index(client, history)
    no_history = {
        (image, scanner)
        for image, own in scans.items()
        for scanner in scanners_with_no_history(own, held, oldest_index)
    }
    edges: list[str] = []
    for pair, starts in known.items():
        if (
            pair not in shown or pair in no_history
        ):  # the image waits for a build that deletes these rows
            continue
        lost = [at for at in starts if at not in held_at.get(pair, ())]
        # the history shows the image as clean at such a time, and the rows do not
        lost += [at for at, is_there in shown[pair] if not is_there and at >= min(starts)]
        if lost:
            after = [at for at, _ in shown[pair] if at > max(lost)]
            edges.append(after[0].isoformat() if after else OPEN_END)
    images = {image for image, _ in no_history & known.keys()}
    return max(edges, key=time_of, default=None), images


async def _without_scans(
    client: AsyncOpenSearch, index: str, events: str, cluster_id: str
) -> set[str]:
    """The images with a scanner in the rows whose last scan record the retention dropped."""
    of_cluster = {"term": {"cluster_id": cluster_id}}
    left = {
        (b["key"]["image_digest"], b["key"]["scanner"])
        async for b in _buckets(client, events, [of_cluster], ["image_digest", "scanner"])
    }
    states = await search_to_exhaustion(
        client,
        index=index,
        body={
            "size": _PAGE,
            "sort": [{"image_digest": "asc"}],
            "query": {
                "bool": {
                    "filter": [{"term": {"cluster_id": cluster_id}}, {"term": {"kind": "state"}}]
                }
            },
            "_source": ["image_digest", "applied_orders"],
        },
        params=ALL_SHARDS,
    )
    return {
        s["image_digest"]
        for s in states
        if any((s["image_digest"], scanner) not in left for scanner in s["applied_orders"])
    }


async def _main(argv: Sequence[str] = ()) -> int:
    from backend.core.opensearch_client import build_client
    from backend.core.settings import get_settings
    from backend.jobs.lease import run_under_lease
    from backend.jobs.registry import run_job

    parser = argparse.ArgumentParser(description="Build the period rows of the images that wait")
    parser.add_argument("--rebuild", metavar="CLUSTER_ID", help="build each image of one cluster")
    cluster_id = parser.parse_args(list(argv)).rebuild
    client = build_client(get_settings())
    try:
        if cluster_id is None:
            await run_job(client, KIND)
            return 0
        # before the lease: a wrong id must not leave a failed run in the record of the job
        if cluster_id not in await _clusters(client, ""):
            log.error("period rows: no scans of this cluster", cluster_id=cluster_id)
            return 1

        async def rebuild(c: AsyncOpenSearch) -> dict[str, Any]:
            return job_result(await run_periods_sync(c, rebuild=cluster_id, limit_s=float("inf")))

        # None: another run holds the lease
        return 0 if await run_under_lease(client, KIND, rebuild, journal=False) else 1
    finally:
        await client.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main(sys.argv[1:])))
