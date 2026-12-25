"""M7 slice 3 (#32) — the throttled report drain: claim → stream the export → chunk → publish.

Broker-free queue worker, run by the backend's scheduler (`jobs/scheduler.py`, issue 691) or by
hand: `uv run python -m backend.jobs.report_drain`. Each cycle drains due jobs one at a time:

  claim (OCC, fresh fencing `attempt_id`) → stream via M6's constant-memory export engine,
  sleeping `JAVV_REPORT_DRAIN_SLEEP_MS` per page so a big run never starves ingest (the PLAN
  gate) → write ~5 MiB chunks, heartbeating on every flush (a lost lease aborts mid-stream —
  the reclaimer owns the job now, our chunks are orphans for the sweep) → CAS-finalize `done`
  on our attempt_id (M7-r2: a fenced publish is rejected) → ring the bell (`report_ready`).

Failures finalize `failed` with the reason — over the byte ceiling, an unknown format, or a
filter history cannot answer. An `as_of_t` export is UNPARKED (M8b slice 4, #34): the drain
reads the rows at T through the AsOfTReader (throttled like any export), in pages from the period
rows. When these cannot give the answer, all rows come from the scan history (issue 1429). It
serializes them through the same CSV/VEX pipeline — results labelled as-scanned by construction
(occurrence-era fields; `kev` and `epss` are null at a past T, and the image names come from the
scan records, issue 1294).
"""

import asyncio
import json
import socket
import sys
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing, nullcontext
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from opensearchpy import AsyncOpenSearch
from pydantic import ValidationError

from backend.admin.report_ttl import read_report_ttl_hours
from backend.core.opensearch_client import build_client
from backend.core.settings import get_settings
from backend.export.csv_stream import stream_csv
from backend.export.sweep import sweep_findings
from backend.export.vex import to_cyclonedx, to_openvex
from backend.query.search import LIST_FILTER_FIELDS, SearchFilters, one_value_as_list
from backend.reports.claim import ClaimedJob, claim_next
from backend.reports.lease import finalize, heartbeat
from backend.reports.models import DONE, FAILED, NOTIFICATIONS_INDEX
from backend.reports.storage import CHUNK_BYTES, ExportTooLarge, FencedOut, write_chunks
from backend.triage.bulk import (
    apply_bulk_triage,
    count_risk_accepted,
    risk_accept_refusal,
    validate_bulk_patch,
)
from backend.triage.bulk_routes import BulkPatch

log = structlog.get_logger()

_THROTTLE_EVERY_ROWS = 500  # matches the sweep's internal page size — one sleep per page


def _filters_from_params(params: dict[str, Any]) -> SearchFilters:
    """The stored `params` blob → the M6 lens. Fields mirror 1:1 (asserted by test)."""
    known = {f for f in SearchFilters.__dataclass_fields__}
    return SearchFilters(
        **{
            k: one_value_as_list(v) if k in LIST_FILTER_FIELDS else v
            for k, v in params.items()
            if k in known
        }
    )


def _checked_patch(patch: dict[str, Any]) -> dict[str, Any]:
    """The enqueue route's checks, again: a job queued before the route checked its patch
    (issue 854) can hold any field, and `apply_bulk_triage` copies every key onto each finding.
    The reason names the field, never its value, because the job's `error` is shown to the user."""
    try:
        BulkPatch.model_validate(patch)
    except ValidationError as exc:
        reasons = ", ".join(
            f"{'.'.join(str(part) for part in error['loc'])} {error['type']}"
            for error in exc.errors(include_input=False, include_url=False)
        )
        raise ValueError(f"patch not valid: {reasons}") from None
    validate_bulk_patch(patch)
    return patch


async def _throttled(pieces: AsyncIterator[str], sleep_ms: int) -> AsyncIterator[str]:
    rows = 0
    async for piece in pieces:
        yield piece
        rows += 1
        if sleep_ms and rows % _THROTTLE_EVERY_ROWS == 0:
            await asyncio.sleep(sleep_ms / 1000)


def _rows_at(
    client: AsyncOpenSearch, *, cluster_id: str, t: datetime, filters: SearchFilters, prefix: str
) -> AsyncGenerator[list[dict[str, Any]]]:
    """The as-of-T export sweep: the pages of rows at T from the reader — the reader re-validates
    the filters (a `kev` filter at past T raises → the job fails loud)."""
    from backend.query.as_of_t import AsOfTQuery

    reader = AsOfTQuery()  # the drain is its own process — no app lifespan/registry here
    return reader.findings_snapshot(
        client,
        cluster_id=cluster_id,
        t=t,
        filters=filters,
        sort="severity_rank",
        order="desc",
        prefix=prefix,
        # an export holds the paths of each row, as the live export reads them (issue 1245)
        locations=True,
    )


async def _csv_pieces_at(pages: AsyncIterator[list[dict[str, Any]]]) -> AsyncIterator[str]:
    from backend.export.csv_stream import CSV_COLUMNS, csv_line, csv_row

    yield csv_line(CSV_COLUMNS)
    async for rows in pages:
        for row in rows:
            yield csv_row(row)


async def _vex_pieces(
    client: AsyncOpenSearch,
    *,
    cluster_id: str,
    filters: SearchFilters,
    fmt: str,
    pages: AsyncIterator[list[dict[str, Any]]] | None = None,
) -> AsyncIterator[str]:
    # a VEX document is one JSON object — built in memory (statements are small), then chunked.
    # The byte ceiling still bounds the OUTPUT; CSV is the huge-export path.
    if (
        filters.scanner is None
    ):  # enqueue validates this (per-scanner is sacred) — hand-written docs
        raise ValueError("VEX export requires a scanner filter (per-scanner is sacred)")
    if pages is not None:  # as-of-T: the reconstructed rows feed the same serializers (M8b)
        findings = [row async for rows in pages for row in rows]
    else:
        findings = [
            doc async for doc in sweep_findings(client, cluster_id=cluster_id, filters=filters)
        ]
    serialize = to_openvex if fmt == "openvex" else to_cyclonedx
    text = json.dumps(
        serialize(
            findings,
            cluster_id=cluster_id,
            scanner=filters.scanner,
            generated_at=datetime.now(UTC),
        )
    )
    # in parts: OpenSearch refuses a document with a text of more than 50,000,000 characters
    for start in range(0, len(text), CHUNK_BYTES):
        yield text[start : start + CHUNK_BYTES]


async def _ring_bell(client: AsyncOpenSearch, job: ClaimedJob, *, prefix: str = "") -> None:
    doc = job.doc
    # ONE id for both _id and notification_id — the list serves notification_id, mark-read
    # gets by _id; two values would make every real notification unmarkable (404)
    notification_id = uuid.uuid4().hex
    await client.index(
        index=f"{prefix}{NOTIFICATIONS_INDEX}",
        id=notification_id,
        body={
            "notification_id": notification_id,
            "user_id": doc["requested_by"],
            "type": "report_ready",
            "ref": job.report_id,
            "cluster_id": doc["cluster_id"],
            "created_at": datetime.now(UTC).isoformat(),
            "read": False,
        },
        params={"refresh": "true"},
    )


async def run_job(client: AsyncOpenSearch, job: ClaimedJob, *, prefix: str = "") -> bool:
    """Execute one claimed job to a terminal state. Returns True when OUR publish landed."""
    # the reader logs its `past-time read` line through its own logger: bound here, that line
    # names the report too, and the binding ends with the job (issue 1318)
    with structlog.contextvars.bound_contextvars(report_id=job.report_id):
        return await _run_job(client, job, prefix=prefix)


async def _run_job(client: AsyncOpenSearch, job: ClaimedJob, *, prefix: str) -> bool:
    settings = get_settings()
    started = time.perf_counter()

    def total_ms() -> float:
        # the time of the whole export; a past-time read logs the time of each of its steps
        return round((time.perf_counter() - started) * 1000, 1)

    doc = job.doc
    boundlog = log.bind(report_id=job.report_id, kind=doc.get("kind"))

    as_of_t = datetime.fromisoformat(doc["as_of_t"]) if doc.get("as_of_t") else None
    params = doc.get("params") or {}
    cluster_id = doc["cluster_id"]

    if doc.get("kind") == "bulk_triage":
        # slice 5 (A-Mc): apply the ENQUEUE-frozen set — never a live selector at drain time.
        # apply_bulk_triage journals first (one row, frozen ids + result_hash); the partial-doc
        # patch is idempotent, so a reclaimed retry re-applies safely (a second audit row with
        # the same result_hash is replay-tolerated — an orphan CHANGE is what's forbidden).
        try:
            target_ids = params.get("target_ids") or []
            patch = _checked_patch(params.get("patch") or {})
            # issue 892 ruling 6: a finding risk-accepted after the enqueue fails the job before
            # any write. A job queued before the key existed is checked too (the safe default).
            if "state" in patch and not params.get("may_undo_risk_accept", False):
                held = await count_risk_accepted(client, target_ids, prefix=prefix)
                if held:
                    raise PermissionError(risk_accept_refusal(held, len(target_ids)))
            updated = await apply_bulk_triage(
                client,
                actor=doc["requested_by"],
                cluster_id=cluster_id,
                target_ids=target_ids,
                patch=patch,
                prefix=prefix,
            )
        except Exception as exc:
            await finalize(
                client,
                job.report_id,
                job.attempt_id,
                status=FAILED,
                error=f"{type(exc).__name__}: {exc}",
                prefix=prefix,
            )
            boundlog.error("report drain: bulk_triage job failed", error=str(exc))
            return False
        expires_at = (
            datetime.now(UTC) + timedelta(hours=await read_report_ttl_hours(client, prefix=prefix))
        ).isoformat()
        published = await finalize(
            client,
            job.report_id,
            job.attempt_id,
            status=DONE,
            bytes_=None,
            chunk_count=updated,  # for bulk jobs the count IS the result (no chunks)
            expires_at=expires_at,
            prefix=prefix,
        )
        if not published:
            boundlog.warning("report drain: bulk publish fenced out — a reclaimer won, no bell")
            return False
        await _ring_bell(client, job, prefix=prefix)
        boundlog.info("report drain: bulk_triage applied", updated=updated)
        return True

    fmt = params.get("format", "csv")
    filters = _filters_from_params(params)
    # as-of-T (M8b, #34): the reconstructed sweep; current-state: the M6 engine
    pages = (
        _rows_at(client, cluster_id=cluster_id, t=as_of_t, filters=filters, prefix=prefix)
        if as_of_t is not None
        else None
    )
    if fmt == "csv":
        pieces = (
            _csv_pieces_at(pages)
            if pages is not None
            else stream_csv(client, cluster_id=cluster_id, filters=filters)
        )
    elif fmt in ("openvex", "cyclonedx"):
        pieces = _vex_pieces(client, cluster_id=cluster_id, filters=filters, fmt=fmt, pages=pages)
    else:  # enqueue validates the Literal — belt and braces for hand-written docs
        await finalize(
            client,
            job.report_id,
            job.attempt_id,
            status=FAILED,
            error=f"unknown export format {fmt!r}",
            prefix=prefix,
        )
        boundlog.error("report drain: unknown export format", format=fmt, total_ms=total_ms())
        return False

    async def _on_flush() -> bool:
        return await heartbeat(client, job.report_id, job.attempt_id, prefix=prefix)

    try:
        # a read at a past time holds a view of the store open: it ends with the export, also
        # when the writer stops early (too large, lease lost)
        async with aclosing(pages) if pages is not None else nullcontext():
            total_bytes, chunk_count = await write_chunks(
                client,
                job.report_id,
                job.attempt_id,
                _throttled(pieces, settings.report_drain_sleep_ms),
                max_bytes=settings.export_max_bytes,
                on_flush=_on_flush,
                prefix=prefix,
            )
    except ExportTooLarge as exc:
        await finalize(
            client, job.report_id, job.attempt_id, status=FAILED, error=str(exc), prefix=prefix
        )
        boundlog.warning(
            "report drain: result over the byte ceiling", error=str(exc), total_ms=total_ms()
        )
        return False
    except FencedOut:
        boundlog.warning(
            "report drain: lease lost mid-stream — standing down, chunks orphaned",
            total_ms=total_ms(),
        )
        return False  # the reclaimer owns the job; do NOT finalize
    except Exception as exc:  # a failed job must land as failed, not vanish as pending forever
        await finalize(
            client,
            job.report_id,
            job.attempt_id,
            status=FAILED,
            error=f"{type(exc).__name__}: {exc}",
            prefix=prefix,
        )
        boundlog.error("report drain: job failed", error=str(exc), total_ms=total_ms())
        return False

    expires_at = (
        datetime.now(UTC) + timedelta(hours=await read_report_ttl_hours(client, prefix=prefix))
    ).isoformat()
    published = await finalize(
        client,
        job.report_id,
        job.attempt_id,
        status=DONE,
        bytes_=total_bytes,
        chunk_count=chunk_count,
        expires_at=expires_at,
        prefix=prefix,
    )
    if not published:
        boundlog.warning(
            "report drain: publish fenced out — a reclaimer won, no bell", total_ms=total_ms()
        )
        return False
    await _ring_bell(client, job, prefix=prefix)
    boundlog.info(
        "report drain: published", bytes=total_bytes, chunks=chunk_count, total_ms=total_ms()
    )
    return True


async def drain(client: AsyncOpenSearch, *, worker: str | None = None, prefix: str = "") -> int:
    """One drain cycle: claim + run jobs until the queue has nothing due. Returns jobs touched."""
    worker = worker or f"{socket.gethostname()}:{uuid.uuid4().hex[:8]}"
    handled = 0
    while True:
        job = await claim_next(client, worker=worker, prefix=prefix)
        if job is None:
            return handled
        handled += 1
        await run_job(client, job, prefix=prefix)


async def _main() -> int:
    settings = get_settings()
    client = build_client(settings)
    try:
        from backend.jobs.registry import run_job

        result = await run_job(client, "report_drain")
        if result is not None:
            log.info("report drain: cycle complete", jobs=result["jobs"])
        return 0
    finally:
        await client.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
