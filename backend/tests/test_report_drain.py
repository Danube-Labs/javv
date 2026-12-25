"""M7 slice 3 (#32) — the drain: claim → stream → chunk → publish → bell, against real OpenSearch.

Pins: the queued CSV path produces byte-identical output to the inline export for the same lens
(the golden-parity gate); results land chunked under the winning attempt_id; `done` carries
bytes/chunk_count/expires_at; the bell rings for the requester; over-ceiling → `failed`; an
`as_of_t` job fails loud with the M8b pointer; a fenced drain publishes nothing and rings nothing.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, get_args, get_origin, get_type_hints

import pytest
from opensearchpy import AsyncOpenSearch

from backend.jobs.report_drain import _filters_from_params, run_job
from backend.query.search import SearchFilters
from backend.reports.claim import claim_next
from backend.reports.models import (
    DONE,
    FAILED,
    NOTIFICATIONS_INDEX,
    REPORT_CHUNKS_INDEX,
    REPORTS_INDEX,
    RUNNING,
    ExportParams,
)
from backend.reports.storage import stream_chunks
from os_env import OS_URL, requires_opensearch

pytestmark = requires_opensearch


@pytest.fixture
async def client():
    c = AsyncOpenSearch(hosts=[OS_URL])
    yield c
    await c.close()


def _finding(cluster_id: str, i: int) -> dict:
    now = datetime.now(UTC).isoformat()
    return {
        "finding_key": f"fk-{cluster_id}-{i}",
        "cluster_id": cluster_id,
        "scanner": "trivy",
        "cve_id": f"CVE-2026-{1000 + i}",
        "severity": "high",
        "severity_rank": 3,
        "state": "open",
        "vex_justification": None,
        "package_name": "libx",
        "installed_version": "1.0.0",
        "fixed_version": "1.0.1",
        "fixable": True,
        "kev": False,
        "epss": None,
        "cvss": 7.5,
        "image_repo": "nginx",
        "tag": "1.21",
        "image_digest": f"sha256:{i:064x}",
        "namespaces": ["default"],
        "assignee": None,
        "first_seen_at": now,
        "last_seen_at": now,
        "last_scan_at": now,
        "present": True,
        "state_decision_id": None,
        "schema_version": 2,
    }


async def _seed_findings(client, cluster_id: str, n: int) -> None:
    for i in range(n):
        doc = _finding(cluster_id, i)
        await client.index(index="findings", id=doc["finding_key"], body=doc)
    await client.indices.refresh(index="findings")


async def _enqueue(client, cluster_id: str, **over) -> str:
    report_id = uuid.uuid4().hex
    doc = {
        "report_id": report_id,
        "kind": "export",
        "status": "pending",
        "cluster_id": cluster_id,
        "requested_by": f"u-drain-{uuid.uuid4().hex[:8]}",
        "run_mode": "offpeak",
        "params": ExportParams().model_dump(),
        "scheduled_for": None,
        "as_of_t": None,
        "created_at": datetime.now(UTC).isoformat(),
        "retry_count": 0,
        "schema_version": 1,
    }
    doc.update(over)
    await client.index(index=REPORTS_INDEX, id=report_id, body=doc, params={"refresh": "true"})
    return report_id


async def _report(client, report_id: str) -> dict:
    return (await client.get(index=REPORTS_INDEX, id=report_id))["_source"]


async def test_drain_publishes_a_csv_identical_to_the_inline_export(client) -> None:
    """The golden-parity gate: queued path bytes == inline path bytes for the same lens."""
    from backend.export.csv_stream import stream_csv

    cluster_id = f"c-drain-{uuid.uuid4().hex[:8]}"
    await _seed_findings(client, cluster_id, 3)
    report_id = await _enqueue(client, cluster_id)

    job = await claim_next(client, worker="w-drain", report_id=report_id)
    assert job is not None
    assert await run_job(client, job) is True

    doc = await _report(client, report_id)
    assert doc["status"] == DONE
    assert doc["chunk_count"] == 1 and doc["bytes"] > 0
    assert datetime.fromisoformat(doc["expires_at"]) > datetime.now(UTC)

    queued = "".join([d async for d in stream_chunks(client, report_id, doc["attempt_id"])])
    inline = "".join(
        [line async for line in stream_csv(client, cluster_id=cluster_id, filters=SearchFilters())]
    )
    assert queued == inline  # byte-identical to the inline path (bolt README golden gate)
    assert queued.count("\n") == 4  # header + 3 findings

    # the bell rang for the requester
    bell = await client.search(
        index=NOTIFICATIONS_INDEX, body={"query": {"term": {"ref": report_id}}}
    )
    assert bell["hits"]["total"]["value"] == 1
    hit = bell["hits"]["hits"][0]
    note = hit["_source"]
    assert note["type"] == "report_ready" and note["user_id"] == doc["requested_by"]
    assert note["read"] is False
    # the served notification_id IS the _id — mark-read gets by it, so two values
    # would make every real bell unmarkable (audit F-03; fixtures mirror this invariant)
    assert hit["_id"] == note["notification_id"]


async def test_drain_vex_export_is_valid_json_per_scanner(client) -> None:
    import json

    cluster_id = f"c-drainvex-{uuid.uuid4().hex[:8]}"
    await _seed_findings(client, cluster_id, 2)
    report_id = await _enqueue(
        client, cluster_id, params=ExportParams(format="openvex", scanner="trivy").model_dump()
    )
    job = await claim_next(client, worker="w-drain", report_id=report_id)
    assert job is not None and await run_job(client, job) is True

    doc = await _report(client, report_id)
    body = "".join([d async for d in stream_chunks(client, report_id, doc["attempt_id"])])
    vex = json.loads(body)
    assert len(vex["statements"]) == 2  # one per finding, single scanner (sacred)


async def test_a_large_vex_export_has_more_than_one_chunk(client, monkeypatch) -> None:
    """OpenSearch refuses a document with a text of more than 50,000,000 characters. A VEX file is
    one JSON document, and the drain stored it as one text, so a large VEX export always failed."""
    import json

    import backend.jobs.report_drain as report_drain
    import backend.reports.storage as storage

    for module in (report_drain, storage):
        monkeypatch.setattr(module, "CHUNK_BYTES", 1_000)
    cluster_id = f"c-drainvex-{uuid.uuid4().hex[:8]}"
    await _seed_findings(client, cluster_id, 20)
    report_id = await _enqueue(
        client, cluster_id, params=ExportParams(format="cyclonedx", scanner="trivy").model_dump()
    )
    job = await claim_next(client, worker="w-drain", report_id=report_id)
    assert job is not None and await run_job(client, job) is True

    doc = await _report(client, report_id)
    real, pages = client.search, []

    async def search(**kwargs: Any) -> Any:
        answer = await real(**kwargs)
        pages.append(len(answer["hits"]["hits"]))
        return answer

    monkeypatch.setattr(client, "search", search)
    chunks = [d async for d in stream_chunks(client, report_id, doc["attempt_id"])]
    # a download holds one page of parts in the backend, never the whole file
    assert max(pages) == 4 < doc["chunk_count"] == len(chunks) == sum(pages)
    assert {len(c) for c in chunks[:-1]} == {1_000} and len(chunks[-1]) <= 1_000
    assert len(json.loads("".join(chunks))["vulnerabilities"]) == 20


async def test_the_drain_pauses_after_each_500_rows(monkeypatch) -> None:
    import backend.jobs.report_drain as report_drain

    pauses: list[float] = []

    async def sleep(seconds: float) -> None:
        pauses.append(seconds)

    async def rows():
        for i in range(1_250):
            yield str(i)

    monkeypatch.setattr(report_drain.asyncio, "sleep", sleep)
    for sleep_ms, want in ((200, [0.2, 0.2]), (0, [])):
        pauses.clear()
        assert len([p async for p in report_drain._throttled(rows(), sleep_ms)]) == 1_250
        assert pauses == want


async def test_over_the_byte_ceiling_fails_the_job(client, monkeypatch) -> None:
    from backend.core.settings import get_settings

    cluster_id = f"c-drainbig-{uuid.uuid4().hex[:8]}"
    await _seed_findings(client, cluster_id, 5)
    report_id = await _enqueue(client, cluster_id)
    settings = get_settings()
    monkeypatch.setattr(settings, "export_max_bytes", 64)  # absurdly small ceiling

    job = await claim_next(client, worker="w-drain", report_id=report_id)
    assert job is not None
    assert await run_job(client, job) is False
    doc = await _report(client, report_id)
    assert doc["status"] == FAILED and "exceeds" in doc["error"]


async def test_as_of_t_export_reconstructs_history(client) -> None:
    """UNPARKED by M8b slice 4 (#34): an as_of_t export drains to DONE with rows reconstructed
    from the append logs at T — not the parked FAILED of the M7 era."""
    import json as _json
    from pathlib import Path

    from backend.models.envelope import IngestEnvelope
    from backend.services.ingest import ingest_envelope

    golden = _json.loads(
        (Path(__file__).parent / "fixtures/envelope-trivy-golden.json").read_text()
    )
    cluster_id = f"c-drainasof-{uuid.uuid4().hex[:8]}"
    golden["cluster_id"] = cluster_id
    await ingest_envelope(client, IngestEnvelope.model_validate(golden))
    for index in (f"javv-scan-events-{cluster_id}-*", "javv-finding-occurrences-*"):
        await client.indices.refresh(index=index, params={"ignore_unavailable": "true"})

    report_id = await _enqueue(client, cluster_id, as_of_t=datetime.now(UTC).isoformat())
    job = await claim_next(client, worker="w-drain", report_id=report_id)
    assert job is not None
    assert await run_job(client, job) is True
    doc = await _report(client, report_id)
    assert doc["status"] == DONE and doc["chunk_count"] >= 1

    await client.indices.refresh(index="system-report-chunks")
    chunks = await client.search(
        index="system-report-chunks",
        body={
            "query": {"term": {"report_id": report_id}},
            "sort": [{"seq": "asc"}],
            "size": 10,
        },
    )
    csv_text = "".join(h["_source"]["data"] for h in chunks["hits"]["hits"])
    lines = [ln for ln in csv_text.splitlines() if ln]
    assert len(lines) == 1 + golden["counts"]["total"]  # header + one line per as-of-T row
    assert "CVE-2005-2541" in csv_text  # a golden CVE made it through the reconstruction


async def test_the_step_line_of_a_past_time_export_names_its_report(client, monkeypatch) -> None:
    """Issue 1318: the reader writes `past-time read` through its own logger. The drain binds the
    report, so the line names it, and the binding ends with the job. An export reads the present
    rows of the latest runs and then the paths of its rows: no rebuild (issue 1318, slice 6)."""
    import json as _json
    from pathlib import Path

    import structlog

    import backend.query.as_of_t as as_of_t
    from backend.models.envelope import IngestEnvelope
    from backend.services.ingest import ingest_envelope

    golden = _json.loads(
        (Path(__file__).parent / "fixtures/envelope-trivy-golden.json").read_text()
    )
    cluster_id = f"c-drainline-{uuid.uuid4().hex[:8]}"
    golden["cluster_id"] = cluster_id
    await ingest_envelope(client, IngestEnvelope.model_validate(golden))
    for index in (f"javv-scan-events-{cluster_id}-*", "javv-finding-occurrences-*"):
        await client.indices.refresh(index=index, params={"ignore_unavailable": "true"})
    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(
        as_of_t,
        "log",
        structlog.wrap_logger(None, processors=[structlog.contextvars.merge_contextvars, capture]),
    )

    report_id = await _enqueue(client, cluster_id, as_of_t=datetime.now(UTC).isoformat())
    job = await claim_next(client, worker="w-drain", report_id=report_id)
    assert job is not None
    assert await run_job(client, job) is True
    (line,) = [e for e in capture.entries if e["event"] == "past-time read"]
    assert (line["read"], line["report_id"]) == ("findings_snapshot", report_id)
    assert {"first_seen_ms", "paths_ms"} <= set(line), line
    assert line["rows"] == len(golden["findings"])  # the present rows, not the history
    assert "report_id" not in structlog.contextvars.get_contextvars()


async def _drained_csv(client, report_id: str) -> list[list[str]]:
    import csv as _csv
    import io as _io

    job = await claim_next(client, worker="w-drain", report_id=report_id)
    assert job is not None
    assert await run_job(client, job) is True
    doc = await _report(client, report_id)
    assert doc["status"] == DONE
    text = "".join([d async for d in stream_chunks(client, report_id, doc["attempt_id"])])
    return list(_csv.reader(_io.StringIO(text)))


async def test_a_scheduled_export_has_the_paths_of_a_finding_now_and_at_a_past_time(client) -> None:
    """Issue 1245: both exports read the paths. The live sweep reads the stored finding, and the
    past reader returns the paths only on request, so the drain asks for them."""
    import json as _json
    from pathlib import Path

    from backend.models.envelope import IngestEnvelope
    from backend.services.ingest import ingest_envelope

    paths = ["usr/local/go/bin/go", "/opt/app;v2/bin/go"]
    golden = _json.loads(
        (Path(__file__).parent / "fixtures/envelope-trivy-golden.json").read_text()
    )
    cluster_id = f"c-drainpaths-{uuid.uuid4().hex[:8]}"
    golden |= {
        "cluster_id": cluster_id,
        "schema_version": 5,
        "findings": [
            dict(f, locations=paths) if i == 0 else f for i, f in enumerate(golden["findings"])
        ],
    }
    await ingest_envelope(client, IngestEnvelope.model_validate(golden))
    for index in (f"javv-scan-events-{cluster_id}-*", "javv-finding-occurrences-*", "findings"):
        await client.indices.refresh(index=index, params={"ignore_unavailable": "true"})

    for as_of_t in (None, datetime.now(UTC).isoformat()):
        rows = await _drained_csv(client, await _enqueue(client, cluster_id, as_of_t=as_of_t))
        header, body = rows[0], rows[1:]
        cells = [dict(zip(header, r, strict=True)) for r in body]
        with_paths = [c for c in cells if c["locations"]]
        assert len(with_paths) == 1, as_of_t
        assert sorted(with_paths[0]["locations"].split("\n")) == sorted(paths), as_of_t
        assert with_paths[0]["locations_total"] == "2", as_of_t
        # in a schema 5 report, an entry with no path stores [] and 0: no path found
        assert all(
            c["locations"] == "" and c["locations_total"] == "0"
            for c in cells
            if c not in with_paths
        )


@pytest.fixture
async def past(client, monkeypatch):
    """A cluster whose period rows the job checked, exports in pages of 5 rows,
    and the number of views of the store that are open (issue 1429)."""
    import json as _json
    from pathlib import Path

    import backend.query.as_of_t as as_of_t
    from backend.jobs import periods_sync
    from backend.models.envelope import IngestEnvelope
    from backend.services.ingest import ingest_envelope
    from backend.snapshots.period_build import build_image

    golden = _json.loads(
        (Path(__file__).parent / "fixtures/envelope-trivy-golden.json").read_text()
    )
    golden["cluster_id"] = cluster_id = f"c-drainpages-{uuid.uuid4().hex[:8]}"
    golden["schema_version"] = 5
    golden["findings"] = [
        dict(f, locations=[f"usr/lib/{i}.so"]) for i, f in enumerate(golden["findings"])
    ]
    await ingest_envelope(client, IngestEnvelope.model_validate(golden))
    waiting, _ = await periods_sync._check(client, cluster_id, "", all_images=False)
    for digest in waiting:
        assert await build_image(client, cluster_id, digest)
    series = ("javv-scan-events", "javv-finding-occurrences", "javv-finding-periods")
    for name in series:
        await client.indices.refresh(index=f"{name}-{cluster_id}*")
    monkeypatch.setattr(as_of_t, "_EXPORT_PAGE", 5)

    transport, views = client.transport, {"opened": 0, "open": 0}
    real = transport.perform_request

    async def request(method: str, url: str, *args: Any, **kwargs: Any) -> Any:
        if "point_in_time" in url:
            views["open"] += 1 if method == "POST" else -1
            views["opened"] += method == "POST"
        return await real(method, url, *args, **kwargs)

    monkeypatch.setattr(transport, "perform_request", request)
    return cluster_id, views


@pytest.mark.parametrize("fmt", ["csv", "openvex", "cyclonedx"])
async def test_an_export_from_the_period_rows_has_the_bytes_of_the_history(
    client, past, monkeypatch, fmt: Any
) -> None:
    import structlog

    import backend.jobs.report_drain as report_drain
    import backend.query.as_of_t as as_of_t
    from backend.core.settings import get_settings

    cluster_id, views = past
    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(as_of_t, "log", structlog.wrap_logger(None, processors=[capture]))

    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 1, tzinfo=tz)  # a VEX file holds the time when JAVV made it

    monkeypatch.setattr(report_drain, "datetime", _Clock)
    t = datetime.now(UTC).isoformat()
    params = ExportParams(format=fmt, scanner="trivy").model_dump()
    files = []
    for on in (True, False):
        monkeypatch.setattr(get_settings(), "past_time_periods", on)
        report_id = await _enqueue(client, cluster_id, as_of_t=t, params=params)
        job = await claim_next(client, worker="w-drain", report_id=report_id)
        assert job is not None and await run_job(client, job) is True
        doc = await _report(client, report_id)
        files.append(
            "".join([d async for d in stream_chunks(client, report_id, doc["attempt_id"])])
        )
    assert files[0] == files[1]
    assert "usr/lib/3.so" in files[0] or fmt == "openvex"
    ends = [e for e in capture.entries if e["event"] == "past-time read"]
    assert [e["path"] for e in ends] == ["periods", "present_rows"]
    assert ends[0]["rows"] == ends[1]["rows"] > 5
    assert views == {"opened": 1, "open": 0}


@pytest.mark.parametrize("stop", ["too large", "lease lost", "store fault"])
async def test_an_export_that_stops_early_closes_its_view_of_the_period_rows(
    client, past, monkeypatch, stop: str
) -> None:
    import backend.jobs.report_drain as report_drain
    import backend.reports.storage as storage
    from backend.core.settings import get_settings

    cluster_id, views = past
    at_the_stop: list[int] = []
    if stop == "too large":
        monkeypatch.setattr(get_settings(), "export_max_bytes", 1_000)
    else:
        monkeypatch.setattr(storage, "CHUNK_BYTES", 1_000)

        async def lost(*_: Any, **__: Any) -> bool:
            at_the_stop.append(views["open"])
            if stop == "store fault":
                raise RuntimeError("a fault of the store")
            return False

        monkeypatch.setattr(report_drain, "heartbeat", lost)
    real = report_drain.finalize

    async def finalize(*args: Any, **kwargs: Any) -> Any:
        # the view closes before the job gets its end state, not when Python deletes the reader
        assert views["open"] == 0
        return await real(*args, **kwargs)

    monkeypatch.setattr(report_drain, "finalize", finalize)
    report_id = await _enqueue(client, cluster_id, as_of_t=datetime.now(UTC).isoformat())
    job = await claim_next(client, worker="w-drain", report_id=report_id)
    assert job is not None and await run_job(client, job) is False
    assert views == {"opened": 1, "open": 0}
    assert at_the_stop == ([] if stop == "too large" else [1])  # the rows did not end before it
    assert (await _report(client, report_id))["status"] == (
        RUNNING if stop == "lease lost" else FAILED
    )


async def test_as_of_t_export_with_an_unanswerable_filter_fails_loud(client) -> None:
    # kev is not recorded in per-scan history — the reader raises, the job fails with the reason
    cluster_id = f"c-drainasofkev-{uuid.uuid4().hex[:8]}"
    report_id = await _enqueue(
        client,
        cluster_id,
        as_of_t=(datetime.now(UTC) - timedelta(days=7)).isoformat(),
        params={**ExportParams().model_dump(), "kev": True},
    )
    job = await claim_next(client, worker="w-drain", report_id=report_id)
    assert job is not None
    assert await run_job(client, job) is False
    doc = await _report(client, report_id)
    assert doc["status"] == FAILED and "kev" in doc["error"]


async def test_the_end_line_of_an_export_gives_its_time(client, monkeypatch) -> None:
    """The logging rule: a slow job writes one line with the time of its work when it ends
    (issue 1318, slice 6). Each exit of an export gives `total_ms`, and the time holds the
    work: each write here takes 50 ms more, so a clock that starts after the work, or a
    constant, fails."""
    import structlog

    import backend.jobs.report_drain as report_drain
    from backend.core.settings import get_settings
    from backend.reports.models import DONE
    from backend.reports.storage import FencedOut

    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(report_drain, "log", structlog.wrap_logger(None, processors=[capture]))
    real_write, real_finalize = report_drain.write_chunks, report_drain.finalize

    async def slow_write(*args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(0.05)
        return await real_write(*args, **kwargs)

    async def lost_write(*args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(0.05)
        raise FencedOut

    async def fenced_finalize(*args: Any, status: str, **kwargs: Any) -> Any:
        if status == DONE:
            return False
        return await real_finalize(*args, status=status, **kwargs)

    cluster_id = f"c-draintime-{uuid.uuid4().hex[:8]}"
    await _seed_findings(client, cluster_id, 5)
    past = (datetime.now(UTC) - timedelta(days=7)).isoformat()
    kev = {**ExportParams().model_dump(), "kev": True}
    settings = get_settings()
    cases: list[tuple[str, dict[str, Any], int, Any, Any]] = [
        ("report drain: published", {}, settings.export_max_bytes, slow_write, real_finalize),
        (
            "report drain: job failed",
            {"as_of_t": past, "params": kev},
            settings.export_max_bytes,
            slow_write,
            real_finalize,
        ),
        ("report drain: result over the byte ceiling", {}, 64, slow_write, real_finalize),
        (
            "report drain: lease lost mid-stream — standing down, chunks orphaned",
            {},
            settings.export_max_bytes,
            lost_write,
            real_finalize,
        ),
        (
            "report drain: publish fenced out — a reclaimer won, no bell",
            {},
            settings.export_max_bytes,
            slow_write,
            fenced_finalize,
        ),
    ]
    for want, enqueue, ceiling, write, fin in cases:
        monkeypatch.setattr(settings, "export_max_bytes", ceiling)
        monkeypatch.setattr(report_drain, "write_chunks", write)
        monkeypatch.setattr(report_drain, "finalize", fin)
        report_id = await _enqueue(client, cluster_id, **enqueue)
        job = await claim_next(client, worker="w-drain", report_id=report_id)
        assert job is not None
        capture.entries.clear()
        await run_job(client, job)
        (line,) = [e for e in capture.entries if e["event"] == want]
        assert line["report_id"] == report_id
        assert line["total_ms"] >= 50, want

    # an unknown format ends before any write: the line still gives the time
    monkeypatch.setattr(report_drain, "finalize", real_finalize)
    report_id = await _enqueue(client, cluster_id)
    job = await claim_next(client, worker="w-drain", report_id=report_id)
    assert job is not None
    job.doc["params"] = {**(job.doc.get("params") or {}), "format": "xml"}
    capture.entries.clear()
    await run_job(client, job)
    (line,) = [e for e in capture.entries if e["event"] == "report drain: unknown export format"]
    assert line["format"] == "xml"
    assert line["total_ms"] >= 0


async def test_fenced_drain_publishes_nothing_and_rings_nothing(client) -> None:
    """A reclaimed job's original worker finishes its stream — but its publish is rejected and
    no bell rings (the M7-r2 rule carried through the whole pipeline)."""
    cluster_id = f"c-drainfence-{uuid.uuid4().hex[:8]}"
    await _seed_findings(client, cluster_id, 1)
    report_id = await _enqueue(client, cluster_id)

    job_a = await claim_next(client, worker="wA", report_id=report_id)
    assert job_a is not None
    # A stalls; its lease is force-expired and B reclaims
    stale = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
    await client.update(
        index=REPORTS_INDEX,
        id=report_id,
        body={"doc": {"lease_expires_at": stale, "heartbeat_at": stale}},
        params={"refresh": "true"},
    )
    job_b = await claim_next(client, worker="wB", report_id=report_id)
    assert job_b is not None

    # A wakes and runs its (stale) job to the end — publish must be fenced, no bell
    assert await run_job(client, job_a) is False
    doc = await _report(client, report_id)
    assert doc["status"] == RUNNING and doc["attempt_id"] == job_b.attempt_id
    bell = await client.search(
        index=NOTIFICATIONS_INDEX, body={"query": {"term": {"ref": report_id}}}
    )
    assert bell["hits"]["total"]["value"] == 0

    # B runs and publishes normally; only B's chunks are canonical
    assert await run_job(client, job_b) is True
    doc = await _report(client, report_id)
    assert doc["status"] == DONE and doc["attempt_id"] == job_b.attempt_id
    orphans = await client.count(
        index=REPORT_CHUNKS_INDEX,
        body={
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"report_id": report_id}},
                        {"term": {"attempt_id": job_a.attempt_id}},
                    ]
                }
            }
        },
    )
    assert orphans["count"] >= 1  # A's orphans exist — slice 4's sweep deletes them


def test_export_params_mirror_search_filters_one_to_one() -> None:
    """The stored params blob must keep mapping onto the M6 lens — drift here silently drops
    filters from queued exports (a tenant-scoping hazard)."""
    param_fields = set(ExportParams.model_fields) - {"format"}
    filter_fields = {f for f in SearchFilters.__dataclass_fields__}
    assert param_fields == filter_fields
    # and the same SHAPE (issue 949): a field that holds one string here but a list in
    # SearchFilters would queue an export the query cannot read
    filter_types = get_type_hints(SearchFilters)
    for name in filter_fields:
        param_type = ExportParams.model_fields[name].annotation
        assert _takes_a_list(param_type) == _takes_a_list(filter_types[name]), name


def _takes_a_list(annotation: Any) -> bool:
    return any(get_origin(a) is list for a in (get_args(annotation) or (annotation,)))


def test_a_stored_string_reaches_the_query_as_a_list() -> None:
    # issue 949: a job queued before the filters took lists stored one string
    filters = _filters_from_params(
        {"format": "csv", "namespace": "payments", "exclude_ptype": "os", "severity": ["low"]}
    )
    assert filters.namespace == ["payments"] and filters.exclude_ptype == ["os"]
    assert filters.severity == ["low"]


# issue 962: the four filters the schedule did not carry. Rows 1 and 2 have openssl, row 1 and
# row 3 share a CVE, and only row 1 has an owner.
_FOUR_FILTER_ROWS = {
    0: {"package_name": "libx", "cve_id": "CVE-2026-0100", "assignee": None},
    1: {"package_name": "openssl", "cve_id": "CVE-2026-0200", "assignee": "ana"},
    2: {"package_name": "openssl", "cve_id": "CVE-2026-0300", "assignee": None},
    3: {"package_name": "zlib", "cve_id": "CVE-2026-0200", "assignee": None},
}


@pytest.mark.parametrize(
    ("params", "kept"),
    [
        ({"package_name": ["openssl"]}, {1, 2}),
        ({"exclude_package_name": ["openssl"]}, {0, 3}),
        ({"exclude_cve_id": ["CVE-2026-0200"]}, {0, 2}),
        ({"unassigned": True}, {0, 2, 3}),
    ],
)
async def test_a_scheduled_export_keeps_the_rows_of_the_screen(client, params, kept) -> None:
    """The schedule dialog sends these four filters once issue 962 lets it. The job must give
    the rows the inline export gives for the same filter, and only those."""
    from backend.export.csv_stream import stream_csv

    cluster_id = f"c-drain-{uuid.uuid4().hex[:8]}"
    for i, fields in _FOUR_FILTER_ROWS.items():
        doc = {**_finding(cluster_id, i), **fields}
        await client.index(index="findings", id=doc["finding_key"], body=doc)
    await client.indices.refresh(index="findings")
    report_id = await _enqueue(
        client, cluster_id, params=ExportParams.model_validate(params).model_dump()
    )

    job = await claim_next(client, worker="w-drain", report_id=report_id)
    assert job is not None
    assert await run_job(client, job) is True
    doc = await _report(client, report_id)
    assert doc["status"] == DONE

    queued = "".join([d async for d in stream_chunks(client, report_id, doc["attempt_id"])])
    inline = "".join(
        [
            line
            async for line in stream_csv(
                client, cluster_id=cluster_id, filters=SearchFilters(**params)
            )
        ]
    )
    assert queued == inline
    keys = {line.split(",")[0] for line in queued.splitlines()[1:]}
    assert keys == {f"fk-{cluster_id}-{i}" for i in kept}
