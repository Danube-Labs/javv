"""M8b slice 3 (#34): the AsOfTReader findings surfaces. The centerpiece is the **I11
consistency keystone**: after real ingests + real triage + a real decision, the reconstruction
at T=just-now must agree with the MATERIALIZED current-state read on every field history can
answer — the two read paths (cache vs replay) may never tell different stories. Around it: the
timeline walk through the same surfaces, the re-validation contract (raw delegated inputs →
ValueError), tombstone parity, and stateless paging."""

import asyncio
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
import structlog
from opensearchpy import AsyncOpenSearch

from backend.decisions.lifecycle import DecisionPayload, DecisionScope, create_decision
from backend.models.envelope import IngestEnvelope, canonical_severity
from backend.query.as_of_t import AsOfTQuery, _finding_row
from backend.query.search import SearchFilters, run_search
from backend.services.ingest import build_docs, ingest_envelope
from backend.sla.overdue import compute_overdue
from backend.sla.policy import read_sla_policy
from backend.snapshots.occurrences import occurrence_id
from backend.triage.bulk import apply_bulk_triage
from os_env import requires_opensearch
from test_as_of_t_parity import all_rows

GOLDEN = json.loads((Path(__file__).parent / "fixtures/envelope-trivy-golden.json").read_text())
CLUSTER = GOLDEN["cluster_id"]
DIGEST = GOLDEN["image_digest"]
ORDER = GOLDEN["scan_order"]

# every findings-doc field the per-scan history records — the I11 comparison surface
RECONSTRUCTABLE = (
    "finding_key",
    "cluster_id",
    "scanner",
    "image_digest",
    "cve_id",
    "package_name",
    "installed_version",
    "severity",
    "severity_rank",
    "cvss",
    "fixable",
    "fixed_version",
    "ptype",  # M8d/B-1 — recorded on occurrences, reconstructable like the other scanner facts
    "present",
    "state",
    "assignee",
    "notes",
    "vex_justification",
    "last_scan_run_id",
    "last_scan_order",
    "locations_total",  # issue 1077 — the paths themselves come only on request (D5)
    # issue 1294: from the scan record of the row's own last appearance, as the cache keeps them
    "image_repo",
    "tag",
)

pytestmark = pytest.mark.usefixtures("history_reads")


def _envelope(keep: int, scan_order: int, run_id: str, seen_at: str) -> IngestEnvelope:
    e = dict(GOLDEN)
    findings = GOLDEN["findings"][:keep]
    counts: dict[str, int] = dict.fromkeys(
        ("crit", "high", "med", "low", "negligible", "unknown"), 0
    )
    for f in findings:
        # D46/#274: canonical is full-word; count COLUMN names stay short (Option A)
        bucket = canonical_severity(f["severity"])
        counts[{"critical": "crit", "medium": "med"}.get(bucket, bucket)] += 1
    e |= {
        "findings": findings,
        "counts": {
            **counts,
            "total": len(findings),
            "fixable": sum(1 for f in findings if f.get("fixable")),
        },
        "scan_order": scan_order,
        "scan_run_id": run_id,
        "last_seen_at": seen_at,
    }
    return IngestEnvelope.model_validate(e)


async def _now(client: AsyncOpenSearch, prefix: str) -> datetime:
    """A padded instant (ms truncation — see test_human_at) with the read indices refreshed."""
    for index in (
        f"{prefix}findings",
        f"{prefix}javv-scan-events-*",
        f"{prefix}javv-finding-occurrences-*",
        f"{prefix}system-audit-log-*",
    ):
        await client.indices.refresh(index=index, params={"ignore_unavailable": "true"})
    t = datetime.now(UTC)
    await asyncio.sleep(0.002)
    return t


READER = AsOfTQuery()


def _rows_from(monkeypatch: pytest.MonkeyPatch, rows: Any) -> None:
    """Give each read at a past T the rows of `rows`: the rebuild, and the present rows that the
    facets read from the latest runs (issue 1318, slice 3)."""
    monkeypatch.setattr(AsOfTQuery, "_reconstruct", rows)
    monkeypatch.setattr(AsOfTQuery, "_present", rows)


async def _seed(client: AsyncOpenSearch, prefix: str) -> dict[str, Any]:
    """Real history: full scan → triage (direct + bulk) + a decision → rescan resolving 5."""
    run1 = IngestEnvelope.model_validate(GOLDEN)
    await ingest_envelope(client, run1, prefix=prefix)
    fks = [f["finding_key"] for f in build_docs(run1)["findings"]]

    # direct triage on one finding + a bulk risk-accept on two others (real writers)
    from backend.triage.service import TriagePatch, apply_triage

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
    # a cluster-wide decision on a CVE nobody touched directly (projection territory)
    decided_cve = GOLDEN["findings"][5]["vuln_id"]
    await create_decision(
        client,
        actor="carol",
        payload=DecisionPayload(
            type="risk_accepted",
            cve_id=decided_cve,
            scope=DecisionScope(),
            apply_both_scanners=True,
            justification="accepted for the demo window",
            cluster_id=CLUSTER,
        ),
        prefix=prefix,
    )
    t_triaged = await _now(client, prefix)

    # run 2's scan time must sit BETWEEN t1 and t2 on the WALL clock — the ≤ T cut compares
    # @timestamp, so a fixed logical date here would leak the rescan into t1's view
    run2 = _envelope(24, ORDER + 1, "goldenrun0002", datetime.now(UTC).isoformat())
    await ingest_envelope(client, run2, prefix=prefix)
    t_final = await _now(client, prefix)
    return {"fks": fks, "decided_cve": decided_cve, "t1": t_triaged, "t2": t_final}


@requires_opensearch
async def test_i11_keystone_replay_to_now_matches_materialized_state(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    client, prefix = real_os
    seeded = await _seed(client, prefix)

    # materialized current state (the cache path, exactly what the route serves)
    current = await run_search(
        client,
        cluster_id=CLUSTER,
        filters=SearchFilters(present=True),
        size=500,
        prefix=prefix,
    )
    materialized = {d["finding_key"]: d for d in current["data"]}

    # reconstructed at T=just-now (the replay path)
    page = await READER.findings_page(
        client,
        cluster_id=CLUSTER,
        t=seeded["t2"],
        filters=SearchFilters(present=True),
        sort="severity_rank",
        order="desc",
        size=500,
        cursor=None,
        prefix=prefix,
    )
    reconstructed = {d["finding_key"]: d for d in page["data"]}

    assert set(reconstructed) == set(materialized)  # identical membership — no ghosts, no loss
    for fk, cache_doc in materialized.items():
        replay_doc = reconstructed[fk]
        for field in RECONSTRUCTABLE:
            assert replay_doc[field] == cache_doc.get(field), (
                f"I11 divergence on {field} for {fk}: "
                f"replay={replay_doc[field]!r} cache={cache_doc.get(field)!r}"
            )


@requires_opensearch
async def test_the_past_read_gives_the_paths_of_the_live_read_and_only_on_request(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    """Issue 1077: the history row records the paths of a finding, so a read at T=just-now has
    the paths of the cache. As in the live read, a row has them only with `locations`."""
    client, prefix = real_os
    # the raw forms of the two scanners: Trivy without the first slash, Grype with it
    paths = ["usr/local/go/bin/go", "/usr/local/go/bin/go"]
    env = dict(GOLDEN) | {
        "schema_version": 5,
        "findings": [
            dict(f, locations=paths) if i < 2 else f for i, f in enumerate(GOLDEN["findings"])
        ],
    }
    run = IngestEnvelope.model_validate(env)
    await ingest_envelope(client, run, prefix=prefix)
    t = await _now(client, prefix)

    live = await run_search(
        client,
        cluster_id=CLUSTER,
        filters=SearchFilters(present=True),
        size=500,
        prefix=prefix,
        locations=True,
    )
    cache = {d["finding_key"]: d for d in live["data"]}
    past = await READER.findings_page(
        client,
        cluster_id=CLUSTER,
        t=t,
        filters=SearchFilters(present=True),
        sort="severity_rank",
        order="desc",
        size=500,
        cursor=None,
        prefix=prefix,
        locations=True,
    )
    replay = {d["finding_key"]: d for d in past["data"]}
    assert set(replay) == set(cache)
    with_paths = [fk for fk, d in cache.items() if d["locations"]]
    assert with_paths  # the seed reached the cache, so the comparison below means something
    for fk, doc in cache.items():
        assert replay[fk]["locations"] == doc["locations"]
        assert replay[fk]["locations_total"] == doc["locations_total"]
    assert all(cache[fk]["locations"] == sorted(paths) for fk in with_paths)

    plain = await _past_rows(client, prefix, t)
    assert all("locations" not in d for d in plain.values())
    assert {fk: d["locations_total"] for fk, d in plain.items()} == {
        fk: d["locations_total"] for fk, d in cache.items()
    }


@requires_opensearch
async def test_the_past_read_asks_the_store_for_the_paths_only_on_request(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue 1077: the history rows of a whole cluster come into memory for one past read. A
    read that does not send the paths must not load up to 64 of them for each finding."""
    client, prefix = real_os
    env = dict(GOLDEN) | {
        "schema_version": 5,
        "findings": [dict(f, locations=["usr/bin/a"]) for f in GOLDEN["findings"]],
    }
    await ingest_envelope(client, IngestEnvelope.model_validate(env), prefix=prefix)
    t = await _now(client, prefix)

    bodies: list[dict[str, Any]] = []
    search = client.search

    async def spy(*args: Any, **kwargs: Any) -> Any:
        bodies.append(kwargs.get("body") or {})
        return await search(*args, **kwargs)

    monkeypatch.setattr(client, "search", spy)

    def last_rows() -> list[dict[str, Any]]:
        found = [
            b["aggs"]["k"]["aggs"]["last"]["top_hits"] for b in bodies if "k" in b.get("aggs", {})
        ]
        bodies.clear()
        assert found  # the reconstruction ran its history query
        return found

    def present_rows(keep: bool = False) -> list[dict[str, Any]]:
        # the read of the present rows of the latest runs (issue 1318, slice 4)
        found = [b for b in bodies if "commit_key" in b.get("query", {}).get("terms", {})]
        found = [b for b in found if b.get("size")]  # the rows, not the first seen counts
        if not keep:
            bodies.clear()
        assert found
        return found

    def paths_reads() -> list[dict[str, Any]]:
        # the read of the paths of the rows of one page
        found = [
            b for b in bodies if b.get("_source") == ["finding_key", "scan_run_id", "locations"]
        ]
        bodies.clear()
        return found

    def asked(body: dict[str, Any]) -> list[str]:
        [ids] = [f["ids"]["values"] for f in body["query"]["bool"]["filter"] if "ids" in f]
        return sorted(ids)

    def ids_of(rows: list[dict[str, Any]]) -> list[str]:
        return sorted(occurrence_id(r["last_scan_run_id"], r["finding_key"]) for r in rows)

    # the rebuild: a snapshot of the gone rows (ruling Q5)
    snapshot: dict[str, Any] = {
        "cluster_id": CLUSTER,
        "t": t,
        "sort": "severity_rank",
        "order": "desc",
        "prefix": prefix,
    }
    gone = SearchFilters(present=False)
    await all_rows(READER.findings_snapshot(client, filters=gone, **snapshot))
    assert all(h.get("_source") == {"excludes": ["locations"]} for h in last_rows())
    await all_rows(READER.findings_snapshot(client, filters=gone, locations=True, **snapshot))
    assert all("_source" not in h for h in last_rows())

    # the snapshot of an export reads the present rows without the paths, then the paths of
    # its rows (issue 1318, slice 6)
    present = SearchFilters(present=True)
    plain = await all_rows(READER.findings_snapshot(client, filters=present, **snapshot))
    assert all(b.get("_source") == {"excludes": ["locations"]} for b in present_rows(keep=True))
    assert not paths_reads()
    assert all(d["locations_total"] == 1 and d["locations"] is None for d in plain)
    full = await all_rows(
        READER.findings_snapshot(client, filters=present, locations=True, **snapshot)
    )
    assert all(b.get("_source") == {"excludes": ["locations"]} for b in present_rows(keep=True))
    [paths] = paths_reads()
    assert asked(paths) == ids_of(full)
    assert all(d["locations"] == ["usr/bin/a"] for d in full)

    # the page reads the present rows of the latest runs (issue 1318, slice 4)
    page_kw: dict[str, Any] = {
        "cluster_id": CLUSTER,
        "t": t,
        "filters": SearchFilters(present=True),
        "sort": "severity_rank",
        "order": "desc",
        "size": 500,
        "cursor": None,
        "prefix": prefix,
    }
    no_paths = await READER.findings_page(client, **page_kw)
    assert all(b.get("_source") == {"excludes": ["locations"]} for b in present_rows(keep=True))
    assert not paths_reads()
    assert all(d["locations_total"] == 1 and "locations" not in d for d in no_paths["data"])
    # the reads of one screen share the present rows, so these never hold the paths. The page
    # reads the paths of its own rows (issue 1318, review of PR 1348)
    page = await READER.findings_page(client, locations=True, **page_kw)
    assert all(b.get("_source") == {"excludes": ["locations"]} for b in present_rows(keep=True))
    [paths] = paths_reads()
    assert asked(paths) == ids_of(page["data"])
    assert all(d["locations"] == ["usr/bin/a"] for d in page["data"])


def test_a_history_row_before_the_paths_has_null_paths() -> None:
    """A history row written before mapping v23 has no path fields: the row says null, not an
    empty list, since the history did not record them (as `ptype` on the rows before M8d)."""
    occ = {
        "finding_key": "fk-old",
        "cluster_id": CLUSTER,
        "scanner": "trivy",
        "image_digest": DIGEST,
        "vuln_id": "CVE-2024-0001",
        "package_name": "openssl",
        "package_version": "3.0.1",
        "severity": "HIGH",
        "@timestamp": "2026-01-01T00:00:00+00:00",
        "scan_run_id": "run-old",
        "scan_order": 1,
    }
    raw = {
        "occurrence": occ,
        "first_seen_at": None,
        "present": True,
        "resolved_at": None,
        "image_repo": "app",
        "tag": "1.0",
    }
    human = {"state": "open", "vex_justification": None, "assignee": None, "notes": None}
    row = _finding_row(raw, human)
    assert row["locations"] is None
    assert row["locations_total"] is None


async def _seed_kev(client: AsyncOpenSearch, prefix: str) -> tuple[str, datetime, datetime]:
    """One scan 3 days ago whose first finding (severity Low, 90 days) is KEV (1 day): KEV makes
    it overdue now, its severity alone would not. Returns (its finding_key, seen_at, T)."""
    seen = (datetime.now(UTC) - timedelta(days=3)).replace(microsecond=0)
    env = dict(GOLDEN) | {
        "findings": [dict(f, kev=(i == 0)) for i, f in enumerate(GOLDEN["findings"])],
        "last_seen_at": seen.isoformat(),
    }
    run = IngestEnvelope.model_validate(env)
    await ingest_envelope(client, run, prefix=prefix)
    kev_fk = build_docs(run)["findings"][0]["finding_key"]
    return kev_fk, seen, await _now(client, prefix)


async def _past_rows(client: AsyncOpenSearch, prefix: str, t: datetime) -> dict[str, Any]:
    page = await READER.findings_page(
        client,
        cluster_id=CLUSTER,
        t=t,
        filters=SearchFilters(present=True),
        sort="severity_rank",
        order="desc",
        size=500,
        cursor=None,
        prefix=prefix,
    )
    return {d["finding_key"]: d for d in page["data"]}


@requires_opensearch
async def test_at_t_just_now_each_row_has_the_live_sla_deadline(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    """Issue 1000: the I11 keystone for the SLA verdict. A read at T just now gives each row the
    same `overdue` and `due_at` as the live read, also a KEV finding whose severity deadline is
    not over yet (before the history kept KEV, that row was not overdue at T)."""
    client, prefix = real_os
    kev_fk, seen, t = await _seed_kev(client, prefix)

    current = await run_search(
        client, cluster_id=CLUSTER, filters=SearchFilters(present=True), size=500, prefix=prefix
    )
    live = compute_overdue(
        current["data"], policy=await read_sla_policy(client, prefix=prefix), now=t
    )
    past = await _past_rows(client, prefix, t)

    assert set(past) == set(live)
    assert live[kev_fk].overdue  # the case under test: overdue only because of KEV
    kev_due = live[kev_fk].due_at
    assert kev_due is not None
    assert datetime.fromisoformat(kev_due) == seen + timedelta(days=1)
    for fk, verdict in live.items():
        row = past[fk]
        assert row["overdue"] == verdict.overdue, fk
        if verdict.due_at is None:
            assert row["due_at"] is None, fk
        else:
            assert datetime.fromisoformat(row["due_at"]) == datetime.fromisoformat(verdict.due_at)


@requires_opensearch
async def test_a_history_row_without_kev_gets_the_deadline_of_its_severity(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    """A history row written before mapping v20 has no `kev`: the past-time read treats the
    finding as not KEV, so it gets the deadline of its severity (Low: 90 days)."""
    client, prefix = real_os
    kev_fk, seen, _ = await _seed_kev(client, prefix)
    await client.update_by_query(
        index=f"{prefix}javv-finding-occurrences-*",
        body={"script": {"source": "ctx._source.remove('kev')"}},
        params={"refresh": "true", "conflicts": "proceed"},
    )
    t = await _now(client, prefix)

    row = (await _past_rows(client, prefix, t))[kev_fk]
    assert row["overdue"] is False
    assert datetime.fromisoformat(row["due_at"]) == seen + timedelta(days=90)
    assert row["kev"] is None  # the row keeps no KEV value at a past time (issue 1000, D2)


@requires_opensearch
async def test_the_timeline_walks_through_the_page_surface(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    client, prefix = real_os
    seeded = await _seed(client, prefix)
    fks = seeded["fks"]

    at1 = await READER.findings_page(
        client,
        cluster_id=CLUSTER,
        t=seeded["t1"],
        filters=SearchFilters(present=True),
        sort="severity_rank",
        order="desc",
        size=500,
        cursor=None,
        prefix=prefix,
    )
    assert at1["total"] == {"value": 29, "relation": "eq"}  # before the resolving rescan
    by_key = {d["finding_key"]: d for d in at1["data"]}
    assert by_key[fks[0]]["state"] == "acknowledged"  # direct triage visible at T1
    assert by_key[fks[1]]["state"] == "risk_accepted"  # bulk visible at T1
    decided = [d for d in at1["data"] if d["cve_id"] == seeded["decided_cve"]]
    assert decided and all(d["state"] == "risk_accepted" for d in decided)  # projection at T1
    assert all(d["state_decision_id"] for d in decided)

    at2 = await READER.findings_page(
        client,
        cluster_id=CLUSTER,
        t=seeded["t2"],
        filters=SearchFilters(present=True),
        sort="severity_rank",
        order="desc",
        size=500,
        cursor=None,
        prefix=prefix,
    )
    assert at2["total"]["value"] == 24  # the rescan resolved 5 — as-scanned at T2

    # tombstone parity: the 5 resolved findings are the present=false view at T2
    gone = await READER.findings_page(
        client,
        cluster_id=CLUSTER,
        t=seeded["t2"],
        filters=SearchFilters(present=False),
        sort="last_scan_at",
        order="desc",
        size=500,
        cursor=None,
        prefix=prefix,
    )
    assert gone["total"]["value"] == 5
    assert all(d["resolved_at"] is not None for d in gone["data"])


@requires_opensearch
async def test_the_rebuild_takes_the_latest_run_past_one_page_of_runs(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue 1349: the rebuild read one page of the runs of an image, oldest first, and took
    the last run of that page as the latest. With more runs than a page holds, the gone rows
    came from an old run."""
    import backend.query.as_of_t as as_of_t

    client, prefix = real_os
    monkeypatch.setattr(as_of_t, "_PAGE", 2)  # 5 runs fill three pages
    seen: list[datetime] = []
    for n, keep in enumerate((29, 29, 29, 26, 24)):
        seen.append(datetime.now(UTC))
        run = _envelope(keep, ORDER + n, f"pagerun{n:04d}", seen[-1].isoformat())
        await ingest_envelope(client, run, prefix=prefix)
    fks = [f["finding_key"] for f in build_docs(IngestEnvelope.model_validate(GOLDEN))["findings"]]
    t = await _now(client, prefix)
    capture = _capture(monkeypatch)

    def _gone() -> Any:
        return READER.findings_page(
            client,
            cluster_id=CLUSTER,
            t=t,
            filters=SearchFilters(present=False),
            sort="last_scan_at",
            order="desc",
            size=500,
            cursor=None,
            prefix=prefix,
        )

    gone, again = await asyncio.gather(_gone(), _gone())  # the second read shares the rebuild
    assert gone == again
    resolved = {d["finding_key"]: datetime.fromisoformat(d["resolved_at"]) for d in gone["data"]}
    # run 4 dropped the last 3 findings, and run 5 dropped 2 more
    assert resolved == {fk: seen[3] for fk in fks[26:29]} | {fk: seen[4] for fk in fks[24:26]}
    # the end line of each read counts the 5 runs that the rebuild read
    ends = [e for e in capture.entries if e["event"] == "past-time read"]
    assert sorted(e["shared"] for e in ends) == [False, True]
    assert [e["runs"] for e in ends] == [5, 5]


@requires_opensearch
@pytest.mark.parametrize(("page", "searches"), [(10, 3), (29, 2)])
async def test_the_history_read_of_a_pair_stops_at_a_short_page(
    real_os: tuple[AsyncOpenSearch, str],
    monkeypatch: pytest.MonkeyPatch,
    page: int,
    searches: int,
) -> None:
    """Issue 1363: a page with fewer buckets than the page size is the last page, so the read
    of the pair stops there. A full last page still needs one more search, which comes back
    empty. The pair has 29 findings: pages of 10 take 3 searches, and a page of 29 takes 2."""
    import backend.query.as_of_t as as_of_t
    from backend.query.as_of_t import _Steps

    client, prefix = real_os
    seeded = await _seed(client, prefix)
    t = seeded["t2"]

    async def _raws() -> list[dict[str, Any]]:
        return await READER._raws(
            client, CLUSTER, t, steps=_Steps("test", CLUSTER, t), prefix=prefix
        )

    want = await _raws()  # this read uses the default page of 1,000
    real = client.search
    history: list[str] = []

    async def _spy(*a: Any, **kw: Any) -> Any:
        if "finding-occurrences" in kw.get("index", ""):
            history.append(kw["index"])
        return await real(*a, **kw)

    monkeypatch.setattr(client, "search", _spy)
    monkeypatch.setattr(as_of_t, "_PAGE", page)
    assert await _raws() == want
    assert len(history) == searches


async def test_the_limited_works_keep_their_order_and_their_limit() -> None:
    """Issue 1363: at most `limit` works run at one time. The results keep the order of the
    works, also when a later work ends first."""
    from backend.query.as_of_t import _each_limited

    running = most = 0

    def _work(n: int) -> Any:
        async def _run() -> int:
            nonlocal running, most
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.01 * (5 - n))  # the later works end first
            running -= 1
            return n

        return _run

    for limit in (1, 2, 5):
        most = 0
        assert await _each_limited([_work(n) for n in range(5)], limit) == [0, 1, 2, 3, 4]
        assert most == limit


async def test_a_failed_work_stops_the_others_and_keeps_its_own_error() -> None:
    """Issue 1363: the app maps an error of the store by its type. A 429 of the store stays a
    429. So the error of a work comes out as it is, not inside an `ExceptionGroup`. The other
    works stop, and none of them ends. A work can take the free place of the failed work before
    the stop reaches it. So the test does not hold which works started."""
    from opensearchpy import TransportError

    from backend.query.as_of_t import _each_limited

    started: list[int] = []
    ended: list[int] = []

    def _work(n: int) -> Any:
        async def _run() -> int:
            started.append(n)
            if n == 0:
                raise TransportError(429, "busy")
            await asyncio.sleep(0.05)
            ended.append(n)
            return n

        return _run

    with pytest.raises(TransportError) as failed:
        await _each_limited([_work(n) for n in range(5)], 2)
    assert failed.value.status_code == 429
    assert ended == []
    assert len(started) < 5


@requires_opensearch
async def test_the_rebuild_reads_its_pairs_at_most_n_at_a_time(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch, guard: Any
) -> None:
    """Issue 1363: the rebuild reads the runs and the history of its pairs side by side, with
    at most `JAVV_MAX_CONCURRENT_PAST_TIME_HISTORY_SEARCHES` pairs at one time. The rows are the
    rows of a read with one pair at a time, in the same order."""
    from backend.query.as_of_t import _Steps

    client, prefix = real_os
    for n in range(5):  # 5 images give 5 pairs of trivy and an image
        e = dict(GOLDEN) | {
            "image_digest": f"sha256:{n:064x}",
            "scan_order": ORDER + n,
            "scan_run_id": f"pairrun{n:04d}",
        }
        await ingest_envelope(client, IngestEnvelope.model_validate(e), prefix=prefix)
    t = await _now(client, prefix)
    real = client.search
    running = most = 0

    async def _spy(*a: Any, **kw: Any) -> Any:
        nonlocal running, most
        running += 1
        most = max(most, running)
        try:
            await asyncio.sleep(0.02)  # the wait lets the searches of other pairs start
            return await real(*a, **kw)
        finally:
            running -= 1

    monkeypatch.setattr(client, "search", _spy)

    async def _raws(limit: int) -> tuple[list[dict[str, Any]], dict[str, int]]:
        nonlocal most
        monkeypatch.setenv("JAVV_MAX_CONCURRENT_PAST_TIME_HISTORY_SEARCHES", str(limit))
        guard()
        most = 0
        steps = _Steps("test", CLUSTER, t)
        rows = await READER._raws(client, CLUSTER, t, steps=steps, prefix=prefix)
        return rows, {"pairs": steps.pairs, "most": most}

    one, at_one = await _raws(1)
    two, at_two = await _raws(2)
    assert at_one == {"pairs": 5, "most": 1}
    assert at_two == {"pairs": 5, "most": 2}
    assert len(one) == 5 * len(GOLDEN["findings"])
    assert two == one  # the rows and their order are the same


@requires_opensearch
async def test_facets_and_groups_reconstruct_with_scanner_split(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    client, prefix = real_os
    seeded = await _seed(client, prefix)
    facets = await READER.findings_facets(
        client,
        cluster_id=CLUSTER,
        t=seeded["t1"],
        filters=SearchFilters(present=True),
        fields=None,
        prefix=prefix,
    )
    states = {b["key"]: b["count"] for b in facets["facets"]["state"]}
    assert states["acknowledged"] == 1 and states["risk_accepted"] >= 3  # 2 bulk + projection
    assert sum(states.values()) == 29
    for b in facets["facets"]["state"]:
        assert b["by_scanner"] == {"trivy": b["count"]}  # per-scanner is sacred
    assert facets["facets"]["kev"] == []  # whitelisted but unrecorded at T — explicit empty
    # issue 363: the overdue facet at T counts the reconstruction's OWN at-T verdict — pin it
    # against the page surface's row verdicts (facet ≡ rows), never a constant: the golden
    # corpus is dated, so the breached share grows with the wall clock
    overdue = {b["key"]: b["count"] for b in facets["facets"]["overdue"]}
    page = await READER.findings_page(
        client,
        cluster_id=CLUSTER,
        t=seeded["t1"],
        filters=SearchFilters(present=True),
        sort="severity_rank",
        order="desc",
        size=500,
        cursor=None,
        prefix=prefix,
    )
    rows_true = sum(1 for r in page["data"] if r["overdue"])
    assert sum(overdue.values()) == 29
    assert overdue.get("true", 0) == rows_true and rows_true > 0  # dated corpus: some breached
    # issue 349 §1: same contract as overdue — the unassigned facet counts the reader's own
    # expression (non-empty assignee), pinned against the page surface's rows, never a constant
    unassigned = {b["key"]: b["count"] for b in facets["facets"]["unassigned"]}
    rows_unowned = sum(1 for r in page["data"] if not r.get("assignee"))
    assert sum(unassigned.values()) == 29
    assert unassigned.get("true", 0) == rows_unowned

    groups = await READER.findings_groups(
        client,
        cluster_id=CLUSTER,
        t=seeded["t1"],
        filters=SearchFilters(present=True),
        by="cve_id",
        size=10,
        cursor=None,
        prefix=prefix,
    )
    assert len(groups["data"]) == 10 and groups["next_cursor"] is not None
    # walk the rest — every bucket reachable, none silently capped
    seen = [b["key"] for b in groups["data"]]
    cursor = groups["next_cursor"]
    while cursor:
        nxt = await READER.findings_groups(
            client,
            cluster_id=CLUSTER,
            t=seeded["t1"],
            filters=SearchFilters(present=True),
            by="cve_id",
            size=10,
            cursor=cursor,
            prefix=prefix,
        )
        seen += [b["key"] for b in nxt["data"]]
        cursor = nxt["next_cursor"]
    assert len(seen) == len(set(seen)) == len({f["vuln_id"] for f in GOLDEN["findings"]})


@requires_opensearch
async def test_delegated_inputs_are_revalidated(real_os: tuple[AsyncOpenSearch, str]) -> None:
    # the raw-forwarding contract: every non-answerable input is a ValueError (→ the route's
    # 422), never an unchecked pass-through
    client, prefix = real_os
    t = datetime.now(UTC)
    base: dict[str, Any] = dict(cluster_id=CLUSTER, t=t, prefix=prefix)
    with pytest.raises(ValueError, match="sort"):
        await READER.findings_page(
            client,
            **base,
            filters=SearchFilters(),
            sort="epss",
            order="desc",
            size=10,
            cursor=None,
        )
    with pytest.raises(ValueError, match="kev"):
        await READER.findings_page(
            client,
            **base,
            filters=SearchFilters(kev=True),
            sort="cvss",
            order="desc",
            size=10,
            cursor=None,
        )
    with pytest.raises(ValueError, match="not facetable"):
        await READER.findings_facets(client, **base, filters=SearchFilters(), fields=["nope; DROP"])
    with pytest.raises(ValueError, match="not groupable"):
        await READER.findings_groups(
            client, **base, filters=SearchFilters(), by="app", size=10, cursor=None
        )
    with pytest.raises(ValueError, match="cursor"):
        await READER.findings_page(
            client,
            **base,
            filters=SearchFilters(),
            sort="cvss",
            order="desc",
            size=10,
            cursor="garbage!!",
        )


@requires_opensearch
async def test_page_walk_is_stateless_and_complete(real_os: tuple[AsyncOpenSearch, str]) -> None:
    client, prefix = real_os
    seeded = await _seed(client, prefix)
    seen: list[str] = []
    cursor = None
    while True:
        page = await READER.findings_page(
            client,
            cluster_id=CLUSTER,
            t=seeded["t1"],
            filters=SearchFilters(present=True),
            sort="severity_rank",
            order="desc",
            size=7,
            cursor=cursor,
            prefix=prefix,
        )
        seen += [d["finding_key"] for d in page["data"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == 29 and len(set(seen)) == 29  # every row exactly once


async def test_snapshot_matches_the_page_walk_from_one_reconstruction(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch
) -> None:
    """The export path's source (audit F-09): `findings_snapshot` returns the page walk's
    exact row order — but reads the rows of the cluster ONCE, where the old per-page drain paid
    a full reconstruction per 500 rows. The rows are the present rows (issue 1318, slice 6)."""
    client, prefix = real_os
    seeded = await _seed(client, prefix)

    calls = 0
    real_present = AsOfTQuery._present

    async def _counted(self, *a, **kw):
        nonlocal calls
        calls += 1
        return await real_present(self, *a, **kw)

    monkeypatch.setattr(AsOfTQuery, "_present", _counted)

    snapshot = await all_rows(
        READER.findings_snapshot(
            client,
            cluster_id=CLUSTER,
            t=seeded["t1"],
            filters=SearchFilters(present=True),
            sort="severity_rank",
            order="desc",
            prefix=prefix,
        )
    )
    assert calls == 1  # one read of the rows for the whole sweep

    walked: list[str] = []
    cursor = None
    while True:
        page = await READER.findings_page(
            client,
            cluster_id=CLUSTER,
            t=seeded["t1"],
            filters=SearchFilters(present=True),
            sort="severity_rank",
            order="desc",
            size=7,
            cursor=cursor,
            prefix=prefix,
        )
        walked += [d["finding_key"] for d in page["data"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert [r["finding_key"] for r in snapshot] == walked  # byte-for-byte the same walk


def test_every_search_filter_is_handled_or_rejected_at_past_t() -> None:
    """The parity guard the q gap proved missing (M9b slice 4): a NEW SearchFilters field must
    be either applied by `_apply_filters` or explicitly rejected — silently ignoring one returns
    unfiltered rows at a past T with no error. Each field is probed one at a time: acceptable
    outcomes are 'filters rows' (empty in = empty out) or an explicit unrecorded-ValueError;
    anything else means the reader never saw the field."""
    from dataclasses import fields as dc_fields

    from backend.query.as_of_t import AsOfTQuery
    from backend.query.search import SearchFilters

    probe_values: dict[str, Any] = {
        "severity": ["critical"],
        "state": ["open"],
        "scanner": "trivy",
        "assignee": ["someone"],
        "kev": True,
        "fixable": True,
        "disagree": True,
        "cve_id": ["CVE-0000-0000"],
        "image_digest": "sha256:x",
        "image_repo": ["memcached"],
        "namespace": ["ns"],
        "ptype": ["os"],
        "package_name": ["zlib"],
        "tag": ["1.4.2"],  # issue 1294 — the image names come from the scan records
        "q": "krb5",  # issue 1294 — searchable at T now that the names are reconstructed
        "present": False,
        "new_within_days": 30,
        "new_within_seconds": 3600,
        "overdue": True,  # issue 363 — filters the reconstruction's own at-T verdict
        # issue 349 §1 — the row is unowned, so asking for an OWNER must drop it
        "unassigned": False,
        "untagged": True,  # the row has a tag, so "No tag" drops it
        # issue 349 excludes: each probe MATCHES the row below so a handled exclude drops it
        "exclude_severity": ["high"],
        "exclude_state": ["resolved"],
        "exclude_scanner": "grype",
        "exclude_assignee": [
            "someone"
        ],  # row has assignee=None — pure-must_not KEEPS it; see below
        "exclude_image_repo": ["nginx"],
        "exclude_namespace": ["default"],
        "exclude_ptype": ["os"],  # row has ptype=None — same missing-field carve-out
        "exclude_cve_id": ["CVE-1"],  # issue 492 — matches the row, so it drops
        "exclude_package_name": ["zlib"],  # row has package_name=None — carve-out again
        "exclude_tag": ["1.4.1"],
    }
    missing = set(probe_values) ^ {f.name for f in dc_fields(SearchFilters)}
    assert not missing, f"probe map drifted from SearchFilters: {missing}"

    # deliberately mismatches every probe value — a handled filter must EXCLUDE this row
    row = {
        "present": True,
        "severity_canonical": "high",
        "state": "resolved",
        "scanner": "grype",
        "assignee": None,
        "fixable": False,
        "cve_id": "CVE-1",
        "image_digest": "sha256:y",
        "image_repo": "nginx",
        "tag": "1.4.1",
        "ptype": None,
        "package_name": None,
        "namespaces": ["default"],
        "overdue": False,  # the row's at-T verdict (stamped by _decorate_overdue at now=t)
    }
    # the issue-349 semantic pin: pure must_not — a row MISSING the excluded field survives
    # the exclusion, so these probes legitimately keep the row instead of dropping it
    missing_field_excludes = {"exclude_assignee", "exclude_ptype", "exclude_package_name"}
    for name, value in probe_values.items():
        f = SearchFilters(**{name: value})
        try:
            out = AsOfTQuery._apply_filters([dict(row)], f)
        except ValueError:
            continue  # explicit unrecorded rejection
        if name in missing_field_excludes:
            assert len(out) == 1, f"exclude semantics drifted: {name} must keep a field-less row"
            continue
        assert out == [], f"SearchFilters.{name} was silently ignored by the as_of reader"


def test_several_values_at_past_t_are_membership_not_equality() -> None:
    """Issue 949: the six list filters at a past T. The guard above cannot see this bug: an
    equality check against a list drops EVERY row, which still reads as "filtered". So each
    case here lists two values where exactly one matches the row, and the include must KEEP
    the row while the exclude must DROP it. The live query does the same with `terms`."""
    from backend.query.as_of_t import AsOfTQuery
    from backend.query.search import SearchFilters

    row = {
        "present": True,
        "severity_canonical": "high",
        "state": "open",
        "scanner": "trivy",
        "assignee": "ana",
        "fixable": False,
        "cve_id": "CVE-1",
        "image_digest": "sha256:y",
        "image_repo": "registry.local/app",
        "tag": "1.4.2",
        "ptype": "deb",
        "package_name": "zlib",
        "namespaces": ["default", "prod"],
        "overdue": False,
    }
    hits: dict[str, Any] = {
        "assignee": ["bob", "ana"],
        "cve_id": ["CVE-9", "CVE-1"],
        "ptype": ["npm", "deb"],
        "package_name": ["openssl", "zlib"],
        "namespace": ["staging", "prod"],  # any overlap with the row's namespaces
        "image_repo": ["nginx", "registry.local/app"],  # issue 1294
        "tag": ["1.4.1", "1.4.2"],
    }
    for name, values in hits.items():
        keep = AsOfTQuery._apply_filters([dict(row)], SearchFilters(**{name: values}))
        assert len(keep) == 1, f"{name}={values} must keep a row that holds one of the values"
        drop = AsOfTQuery._apply_filters([dict(row)], SearchFilters(**{f"exclude_{name}": values}))
        assert drop == [], f"exclude_{name}={values} must drop a row that holds one value"
        miss = AsOfTQuery._apply_filters(
            [dict(row)], SearchFilters(**dict[str, Any]({name: ["x", "y"]}))
        )
        assert miss == [], f"{name}=['x', 'y'] must drop a row that holds neither value"
    # an empty list is no filter, as in the live query
    for empty in ("namespace", "image_repo", "exclude_image_repo", "tag", "exclude_tag"):
        f = SearchFilters(**dict[str, Any]({empty: []}))
        assert len(AsOfTQuery._apply_filters([dict(row)], f)) == 1, empty


def _q_row(**over: Any) -> dict[str, Any]:
    return {
        "present": True,
        "severity_canonical": "high",
        "state": "open",
        "scanner": "trivy",
        "assignee": None,
        "fixable": False,
        "cve_id": "CVE-2024-0001",
        "image_digest": "sha256:y",
        "image_repo": "registry.local/team/app",
        "tag": "1.4.2",
        "ptype": "deb",
        "package_name": None,
        "namespaces": ["default", "Payments"],
        "overdue": False,
        **over,
    }


@pytest.mark.parametrize(
    ("q", "over", "kept"),
    [
        ("team/APP", {}, True),  # image_repo, in any case
        ("2024-00", {}, True),  # cve_id
        ("payMENTS", {}, True),  # any one of the namespaces
        ("ana", {"assignee": "Anabel"}, True),
        ("ssl", {"package_name": "openssl"}, True),
        ("1.4.2", {}, False),  # the live search does not look in the tag either
        ("krb5", {}, False),
        ("a*p", {"image_repo": "a*p"}, True),  # a star is the character, never a pattern
        ("a*p", {}, False),
        # the live wildcard folds ASCII letters only: other letters must match in their own case
        ("Jürgen", {"assignee": "Jürgen"}, True),
        ("jÜrgen", {"assignee": "Jürgen"}, False),
        ("RÉSUMÉ", {"package_name": "Résumé"}, False),
    ],
)
def test_past_t_q_matches_the_live_search_rule(q: str, over: dict[str, Any], kept: bool) -> None:
    """Issue 1294: the live `q` is a contains match, in any case, on cve_id, image_repo,
    namespaces, assignee and package_name, with `*` and `?` escaped. At a past T the reader
    holds the names now, so it applies the same rule to the reconstructed rows."""
    from backend.query.as_of_t import AsOfTQuery

    out = AsOfTQuery._apply_filters([_q_row(**over)], SearchFilters(q=q))
    assert (len(out) == 1) is kept


def test_past_t_untagged_matches_the_live_clause() -> None:
    """An empty tag and no tag both count as no tag, as `has_tag_clause` reads the store."""
    from backend.query.as_of_t import AsOfTQuery

    rows = [_q_row(tag="1.4.2"), _q_row(tag=""), _q_row(tag=None)]
    no_tag = AsOfTQuery._apply_filters([dict(r) for r in rows], SearchFilters(untagged=True))
    assert [r["tag"] for r in no_tag] == ["", None]
    tagged = AsOfTQuery._apply_filters([dict(r) for r in rows], SearchFilters(untagged=False))
    assert [r["tag"] for r in tagged] == ["1.4.2"]
    # pure must_not: "tag is not 1.4.2" keeps the rows with no tag
    kept = AsOfTQuery._apply_filters([dict(r) for r in rows], SearchFilters(exclude_tag=["1.4.2"]))
    assert [r["tag"] for r in kept] == ["", None]


async def test_past_t_package_type_facet_leaves_out_its_own_filter(monkeypatch) -> None:
    """Issue 949, ruling 2, at a past T: the same rule as the live facet. After a pick of
    `deb`, the Package type facet still counts `npm`; severity still counts under the pick."""
    from backend.query.as_of_t import AsOfTQuery
    from backend.query.search import SearchFilters

    def _row(ptype: str, sev: str) -> dict[str, Any]:
        return {
            "present": True,
            "severity_canonical": sev,
            "state": "open",
            "scanner": "trivy",
            "assignee": None,
            "fixable": False,
            "cve_id": "CVE-1",
            "image_digest": "sha256:y",
            "ptype": ptype,
            "package_name": None,
            "namespaces": ["default"],
            "overdue": False,
        }

    rows = [_row("deb", "high"), _row("deb", "high"), _row("npm", "low")]

    async def _fake(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in rows]

    _rows_from(monkeypatch, _fake)
    out = await AsOfTQuery().findings_facets(
        cast(Any, None),
        cluster_id="c",
        t=datetime(2026, 1, 1, tzinfo=UTC),
        filters=SearchFilters(ptype=["deb"]),
        fields=["ptype", "severity"],
    )
    counts = {k: {b["key"]: b["count"] for b in v} for k, v in out["facets"].items()}
    assert counts["ptype"] == {"deb": 2, "npm": 1}
    assert counts["severity"] == {"high": 2}


async def test_past_t_all_filters_counts_the_package_type_under_its_own_filter(
    monkeypatch,
) -> None:
    """Issue 999, decision 4, at a past T: with `all_filters`, the Package type facet counts
    under its own pick too, the same rule as the live facet."""
    from backend.query.as_of_t import AsOfTQuery
    from backend.query.search import SearchFilters

    def _row(ptype: str) -> dict[str, Any]:
        return {
            "present": True,
            "severity_canonical": "high",
            "state": "open",
            "scanner": "trivy",
            "assignee": None,
            "fixable": False,
            "cve_id": "CVE-1",
            "image_digest": "sha256:y",
            "ptype": ptype,
            "package_name": None,
            "namespaces": ["default"],
            "overdue": False,
        }

    rows = [_row("deb"), _row("deb"), _row("npm")]

    async def _fake(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in rows]

    _rows_from(monkeypatch, _fake)
    out = await AsOfTQuery().findings_facets(
        cast(Any, None),
        cluster_id="c",
        t=datetime(2026, 1, 1, tzinfo=UTC),
        filters=SearchFilters(exclude_ptype=["npm"]),
        fields=["ptype"],
        all_filters=True,
    )
    assert {b["key"]: b["count"] for b in out["facets"]["ptype"]} == {"deb": 2}


async def test_past_t_unassigned_count_leaves_out_assignee_is(monkeypatch) -> None:
    """Issue 979 at a past T: the same rule as the live facet. With Assignee "is lead", the
    Unassigned count is the rows with no owner (what a click on Unassigned shows), and the
    other facets still count only the rows of `lead`."""
    from backend.query.as_of_t import AsOfTQuery
    from backend.query.search import SearchFilters

    def _row(assignee: str | None, sev: str) -> dict[str, Any]:
        return {
            "present": True,
            "severity_canonical": sev,
            "state": "open",
            "scanner": "trivy",
            "assignee": assignee,
            "fixable": False,
            "cve_id": "CVE-1",
            "image_digest": "sha256:y",
            "ptype": "deb",
            "package_name": None,
            "namespaces": ["default"],
            "overdue": False,
        }

    rows = [_row("lead", "critical"), _row("lead", "critical"), _row(None, "low")]
    rows += [_row(None, "high"), _row("", "high"), _row("bob", "low")]

    async def _fake(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in rows]

    _rows_from(monkeypatch, _fake)
    out = await AsOfTQuery().findings_facets(
        cast(Any, None),
        cluster_id="c",
        t=datetime(2026, 1, 1, tzinfo=UTC),
        filters=SearchFilters(assignee=["lead"]),
        fields=["unassigned", "severity"],
    )
    counts = {k: {b["key"]: b["count"] for b in v} for k, v in out["facets"].items()}
    assert counts["unassigned"] == {"true": 3, "false": 3}  # None and "" have no owner
    assert counts["severity"] == {"critical": 2}


async def test_past_t_untagged_count_leaves_out_tag_is(monkeypatch) -> None:
    """Issue 1294, the rule of the live facet at a past T: with Tag "is 1.4.2", the "No tag"
    count is the rows with no tag (what its click shows), and severity counts only 1.4.2."""
    from backend.query.as_of_t import AsOfTQuery

    rows = [_q_row(tag="1.4.2", severity_canonical="critical") for _ in range(2)]
    rows += [_q_row(tag="", severity_canonical="low"), _q_row(tag=None, severity_canonical="low")]
    rows += [_q_row(tag="1.4.1", severity_canonical="low")]

    async def _fake(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in rows]

    _rows_from(monkeypatch, _fake)
    out = await AsOfTQuery().findings_facets(
        cast(Any, None),
        cluster_id="c",
        t=datetime(2026, 1, 1, tzinfo=UTC),
        filters=SearchFilters(tag=["1.4.2"]),
        fields=["untagged", "severity"],
    )
    counts = {k: {b["key"]: b["count"] for b in v} for k, v in out["facets"].items()}
    assert counts["untagged"] == {"true": 2, "false": 3}
    assert counts["severity"] == {"critical": 2}


async def test_past_t_groups_by_image(monkeypatch) -> None:
    """Issue 1294: the group by image works at a past T, in the composite order of the live
    groups (key ascending), with each scanner apart."""
    from backend.query.as_of_t import AsOfTQuery

    rows = [_q_row(image_repo="b/app"), _q_row(image_repo="a/db", scanner="grype")]
    rows += [_q_row(image_repo="b/app", scanner="grype")]

    async def _fake(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in rows]

    _rows_from(monkeypatch, _fake)
    out = await AsOfTQuery().findings_groups(
        cast(Any, None),
        cluster_id="c",
        t=datetime(2026, 1, 1, tzinfo=UTC),
        filters=SearchFilters(),
        by="image_repo",
        size=10,
        cursor=None,
    )
    assert out == {
        "data": [
            {"key": "a/db", "count": 1, "by_scanner": {"grype": 1}},
            {"key": "b/app", "count": 2, "by_scanner": {"trivy": 1, "grype": 1}},
        ],
        "next_cursor": None,
    }


async def test_past_t_facets_filter_again_only_for_a_field_with_its_own_filter(
    monkeypatch,
) -> None:
    """The second pass over the rows is only needed when the ptype facet has a filter of its
    own to leave out; without one it would count the same rows again (as build_facets_body)."""
    from backend.query.as_of_t import AsOfTQuery
    from backend.query.search import SearchFilters

    async def _fake(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        return []

    passes: list[SearchFilters] = []
    real = AsOfTQuery._apply_filters

    def _counting(rows: list[dict[str, Any]], f: SearchFilters) -> list[dict[str, Any]]:
        passes.append(f)
        return real(rows, f)

    _rows_from(monkeypatch, _fake)
    monkeypatch.setattr(AsOfTQuery, "_apply_filters", staticmethod(_counting))
    for filters, expected in (
        (SearchFilters(severity=["high"]), 1),
        (SearchFilters(namespace=["prod"]), 1),  # not the ptype facet's own field
        (SearchFilters(ptype=["deb"]), 2),
        (SearchFilters(exclude_ptype=["npm"]), 2),
    ):
        passes.clear()
        await AsOfTQuery().findings_facets(
            cast(Any, None),
            cluster_id="c",
            t=datetime(2026, 1, 1, tzinfo=UTC),
            filters=filters,
            fields=["ptype", "severity"],  # ptype is the one freed facet recorded at T
        )
        assert len(passes) == expected, filters


async def test_past_t_value_search_matches_the_live_rule(monkeypatch) -> None:
    """Issue 1064 at a past T: the same text match in any case, the same cap of 32 and the same
    `more` signal as the live route. The history has no namespaces or assignee facet, so a
    search there is refused like the facet itself."""
    from backend.query.as_of_t import AsOfTQuery
    from backend.query.search import SearchFilters

    def _row(ptype: str) -> dict[str, Any]:
        return {
            "present": True,
            "severity_canonical": "high",
            "state": "open",
            "scanner": "trivy",
            "assignee": None,
            "fixable": False,
            "cve_id": "CVE-1",
            "image_digest": "sha256:y",
            "ptype": ptype,
            "package_name": None,
            "namespaces": ["default"],
            "overdue": False,
        }

    rows = [_row(f"Lang-{i:02d}") for i in range(34)] + [_row("deb"), _row("deb")]

    async def _fake(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in rows]

    _rows_from(monkeypatch, _fake)

    async def search(text: str, fields: list[str] | None = None) -> dict[str, Any]:
        return await AsOfTQuery().findings_facets(
            cast(Any, None),
            cluster_id="c",
            t=datetime(2026, 1, 1, tzinfo=UTC),
            filters=SearchFilters(),
            fields=fields if fields is not None else ["ptype"],
            contains=text,
        )

    many = await search("lANG")
    assert len(many["facets"]["ptype"]) == 32 and many["more"] is True
    assert all(b["key"].startswith("Lang-") for b in many["facets"]["ptype"])
    one = await search("eb")
    assert one == {
        "facets": {"ptype": [{"key": "deb", "count": 2, "by_scanner": {"trivy": 2}}]},
        "more": False,
    }
    assert (await search("l.*"))["facets"]["ptype"] == []  # a text, never a pattern
    for fields in (["namespaces"], ["assignee"], ["severity"], ["ptype", "severity"]):
        with pytest.raises(ValueError):
            await search("pay", fields)


def _image_row(digest: str, scanner: str, sev: str, **over: Any) -> dict[str, Any]:
    return {
        "present": True,
        "severity_canonical": sev,
        "state": "open",
        "scanner": scanner,
        "assignee": None,
        "fixable": False,
        "cve_id": "CVE-1",
        "image_digest": digest,
        "ptype": "deb",
        "package_name": "openssl",
        "namespaces": ["default"],
        "overdue": False,
        **over,
    }


async def _top_images_at_t(
    monkeypatch, rows: list[dict[str, Any]], digests: list[str], filters: SearchFilters
) -> list[dict[str, Any]]:
    async def _fake(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in rows]

    _rows_from(monkeypatch, _fake)
    out = await AsOfTQuery().findings_top_images(
        cast(Any, None),
        cluster_id="c",
        t=datetime(2026, 1, 1, tzinfo=UTC),
        filters=filters,
        digests=digests,
    )
    return out["images"]


async def test_past_t_top_images_rank_the_running_images_like_the_live_read(monkeypatch) -> None:
    """Issue 1063 at a past T: critical first, then high, medium and low, the scanners' counts
    added for the rank only; a digest that does not run at T, or that has none of the four,
    is not a row; the filters apply."""
    rows = [
        _image_row("sha256:a", "trivy", "high"),
        _image_row("sha256:a", "grype", "high"),
        _image_row("sha256:b", "trivy", "critical"),
        _image_row("sha256:b", "trivy", "low", fixable=True),
        _image_row("sha256:c", "grype", "negligible"),  # none of the four
        _image_row("sha256:gone", "trivy", "critical"),  # not running at T
        _image_row("sha256:d", "trivy", "high", present=False),  # gone from the image
    ]
    digests = ["sha256:a", "sha256:b", "sha256:c", "sha256:d"]
    images = await _top_images_at_t(monkeypatch, rows, digests, SearchFilters())
    assert [i["image_digest"] for i in images] == ["sha256:b", "sha256:a"]
    zero = dict.fromkeys(("crit", "high", "med", "low", "negligible", "unknown"), 0)
    assert images[1]["severity_by_scanner"] == {
        "trivy": {**zero, "high": 1},
        "grype": {**zero, "high": 1},
    }
    fixable = await _top_images_at_t(monkeypatch, rows, digests, SearchFilters(fixable=True))
    assert fixable == [
        {"image_digest": "sha256:b", "severity_by_scanner": {"trivy": {**zero, "low": 1}}}
    ]


async def test_past_t_top_images_keep_the_cap_and_a_stable_order_on_a_tie(monkeypatch) -> None:
    import backend.query.as_of_t as as_of_t

    monkeypatch.setattr(as_of_t, "TOP_IMAGES_SIZE", 2)
    rows = [_image_row(d, "trivy", "high") for d in ("sha256:c", "sha256:a", "sha256:b")]
    images = await _top_images_at_t(
        monkeypatch, rows, ["sha256:a", "sha256:b", "sha256:c"], SearchFilters()
    )
    assert [i["image_digest"] for i in images] == ["sha256:a", "sha256:b"]


async def test_past_t_top_images_refuse_an_unrecorded_filter_before_any_work(monkeypatch) -> None:
    async def _never(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        raise AssertionError("reconstructed before the filter check")

    _rows_from(monkeypatch, _never)
    base: dict[str, Any] = {"cluster_id": "c", "t": datetime(2026, 1, 1, tzinfo=UTC)}
    for digests in ([], ["sha256:a"]):
        with pytest.raises(ValueError, match="kev"):
            await AsOfTQuery().findings_top_images(
                cast(Any, None), filters=SearchFilters(kev=True), digests=digests, **base
            )
    # no running image at T: no reconstruction at all
    out = await AsOfTQuery().findings_top_images(
        cast(Any, None), filters=SearchFilters(), digests=[], **base
    )
    assert out == {"images": []}


@requires_opensearch
async def test_past_t_top_images_equal_the_live_read_at_t_just_now(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    """Issue 1063: after real ingests and triage, the reconstruction at T=just-now ranks and
    counts the image exactly as the live store query does, with and without a filter."""
    from backend.query.aggs import build_top_images_body, top_images_rows

    client, prefix = real_os
    seeded = await _seed(client, prefix)
    for filters in (SearchFilters(), SearchFilters(state=["open"]), SearchFilters(fixable=True)):
        body = build_top_images_body(filters, [DIGEST])
        body["query"]["bool"]["filter"].append({"term": {"cluster_id": CLUSTER}})
        live = top_images_rows(
            (await client.search(index=f"{prefix}findings", body=body))["aggregations"]
        )
        past = await READER.findings_top_images(
            client,
            cluster_id=CLUSTER,
            t=seeded["t2"],
            filters=filters,
            digests=[DIGEST],
            prefix=prefix,
        )
        assert past["images"] == live, filters
        assert live and live[0]["image_digest"] == DIGEST


# --- the image names at a past T (issue 1294) -------------------------------------------------

UNTAGGED_DIGEST = "sha256:" + "b" * 64


async def _seed_names(client: AsyncOpenSearch, prefix: str) -> dict[str, datetime]:
    """The image `app` scanned as `app:1.0`, then as `app:1.1` with 5 findings gone, and a
    second image `tool` pushed by digest only (no tag). The gone findings keep the names of
    their last scan in the live cache: a scan refreshes the names only on what it reports."""
    first = _envelope(29, ORDER, "namesrun0001", datetime.now(UTC).isoformat())
    await ingest_envelope(
        client, first.model_copy(update={"image_ref": f"app:1.0@{DIGEST}"}), prefix=prefix
    )
    t1 = await _now(client, prefix)
    second = _envelope(24, ORDER + 1, "namesrun0002", datetime.now(UTC).isoformat())
    await ingest_envelope(client, second.model_copy(update={"image_ref": "app:1.1"}), prefix=prefix)
    tool = _envelope(3, ORDER, "namesrun0003", datetime.now(UTC).isoformat())
    tool = tool.model_copy(
        update={"image_digest": UNTAGGED_DIGEST, "image_ref": f"tool@{UNTAGGED_DIGEST}"}
    )
    await ingest_envelope(client, tool, prefix=prefix)
    t2 = await _now(client, prefix)
    return {"t1": t1, "t2": t2}


async def _keys_and_names(
    client: AsyncOpenSearch, prefix: str, filters: SearchFilters, t: datetime | None
) -> dict[str, tuple[str, str]]:
    if t is None:
        page = await run_search(
            client, cluster_id=CLUSTER, filters=filters, size=500, prefix=prefix
        )
    else:
        page = await READER.findings_page(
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
    return {d["finding_key"]: (d["image_repo"], d["tag"]) for d in page["data"]}


@requires_opensearch
async def test_a_past_read_names_each_row_from_the_scan_of_its_last_appearance(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    """Q1 of issue 1294, ruled A. At T=just-now each row, present or gone, has the name that
    the live cache shows. Before the rescan, every row of the image has the first name."""
    client, prefix = real_os
    seeded = await _seed_names(client, prefix)
    for present in (True, False):
        f = SearchFilters(present=present)
        live = await _keys_and_names(client, prefix, f, None)
        past = await _keys_and_names(client, prefix, f, seeded["t2"])
        assert past == live and live, present
    gone = await _keys_and_names(client, prefix, SearchFilters(present=False), seeded["t2"])
    assert set(gone.values()) == {("app", "1.0")} and len(gone) == 5
    now = await _keys_and_names(client, prefix, SearchFilters(), seeded["t2"])
    assert set(now.values()) == {("app", "1.1"), ("tool", "")}
    before = await _keys_and_names(client, prefix, SearchFilters(), seeded["t1"])
    assert set(before.values()) == {("app", "1.0")} and len(before) == 29


@requires_opensearch
@pytest.mark.parametrize(
    "filters",
    [
        SearchFilters(tag=["1.1"]),
        SearchFilters(tag=["1.0"], present=False),
        SearchFilters(exclude_tag=["1.1"]),
        SearchFilters(untagged=True),
        SearchFilters(untagged=False),
        SearchFilters(image_repo=["app"]),
        SearchFilters(exclude_image_repo=["app"]),
        SearchFilters(q="TOOL"),
        SearchFilters(q="cve-2"),
        SearchFilters(q="team-b"),
    ],
    ids=lambda f: ",".join(
        f"{k}={v}" for k, v in vars(f).items() if v is not None and (k, v) != ("present", True)
    ),
)
async def test_the_name_filters_at_t_just_now_equal_the_live_read(
    real_os: tuple[AsyncOpenSearch, str], filters: SearchFilters
) -> None:
    """The parity of the live and the past reads for each filter that the names allow at a
    past T: the same rows, with the same names."""
    client, prefix = real_os
    seeded = await _seed_names(client, prefix)
    live = await _keys_and_names(client, prefix, filters, None)
    past = await _keys_and_names(client, prefix, filters, seeded["t2"])
    assert past == live


def test_new_in_range_is_refused_at_past_t() -> None:
    """`first_seen_at` is the clock of the findings cache: the scan history does not record it,
    so "new in range" at a past time is a 422, the exact range of issue 1291 too."""
    from backend.query.as_of_t import AsOfTQuery
    from backend.query.search import SearchFilters

    with pytest.raises(ValueError, match="new_within_days"):
        AsOfTQuery._apply_filters([], SearchFilters(new_within_days=7))
    with pytest.raises(ValueError, match="new_within_seconds"):
        AsOfTQuery._apply_filters([], SearchFilters(new_within_seconds=3600))


# --- the Image and Tag lists at a past T (issue 1317) ------------------------------------


async def _past_facets(monkeypatch, rows: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    from backend.query.as_of_t import AsOfTQuery

    async def _fake(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in rows]

    _rows_from(monkeypatch, _fake)
    return await AsOfTQuery().findings_facets(
        cast(Any, None), cluster_id="c", t=datetime(2026, 1, 1, tzinfo=UTC), **kw
    )


async def test_past_t_image_and_tag_lists_leave_out_their_own_filter(monkeypatch) -> None:
    """The rule of the live lists (issue 949) at a past T: after a pick of tag 1.4.2, the Tag
    list still counts 1.4.1, the Image list counts only the picked tag, and a row with no tag
    gives no Tag bucket (No tag counts it). The ingest writes no tag as "", as the live list."""
    rows = [_q_row(image_repo="r/app", tag="1.4.2") for _ in range(2)]
    rows += [
        _q_row(image_repo="r/db", tag="1.4.1", scanner="grype"),
        _q_row(tag=""),
        _q_row(tag=None),
    ]
    out = await _past_facets(
        monkeypatch, rows, filters=SearchFilters(tag=["1.4.2"]), fields=["image_repo", "tag"]
    )
    counts = {k: {b["key"]: b["count"] for b in v} for k, v in out["facets"].items()}
    assert counts["tag"] == {"1.4.2": 2, "1.4.1": 1}
    assert counts["image_repo"] == {"r/app": 2}
    by_tag = {b["key"]: b["by_scanner"] for b in out["facets"]["tag"]}
    assert by_tag["1.4.1"] == {"grype": 1}
    untagged = await _past_facets(
        monkeypatch, rows, filters=SearchFilters(untagged=True), fields=["tag"]
    )
    assert untagged["facets"]["tag"] == []  # a blank row would clear No tag on a click


async def test_past_t_image_and_tag_lists_stop_at_the_live_cap(monkeypatch) -> None:
    """The live terms count gives the top 32; the past-time lists give the same top 32, by count
    first. The Package type list keeps every value, as before."""
    rows = [_q_row(tag=f"t{i:02d}", ptype=f"p{i:02d}") for i in range(40)]
    rows += [_q_row(tag="t39", ptype="p39") for _ in range(3)]
    out = await _past_facets(
        monkeypatch, rows, filters=SearchFilters(), fields=["tag", "image_repo", "ptype"]
    )
    tags = [b["key"] for b in out["facets"]["tag"]]
    assert len(tags) == 32 and tags[0] == "t39" and tags[1:] == [f"t{i:02d}" for i in range(31)]
    assert len(out["facets"]["image_repo"]) == 1
    assert len(out["facets"]["ptype"]) == 40


async def test_past_t_value_search_reaches_a_tag_past_the_cap(monkeypatch) -> None:
    """Issue 1064 at a past T: the Tag search finds a value that the top 32 leave out."""
    rows = [_q_row(tag=f"t{i:02d}") for i in range(40)] + [_q_row(tag="t05")]
    out = await _past_facets(
        monkeypatch, rows, filters=SearchFilters(), fields=["tag"], contains="T3"
    )
    assert [b["key"] for b in out["facets"]["tag"]] == [f"t3{i}" for i in range(10)]
    assert out["more"] is False


# issue 1318: the steps of a read that rebuilds the rows, and of the trend that reads only history
_REBUILD_STEPS = {
    "runs_ms",
    "history_ms",
    "replay_ms",
    "decisions_ms",
    "build_ms",
    "sla_ms",
    "filter_ms",
}
_HISTORY_STEPS = {"runs_ms", "history_ms", "filter_ms"}
# the facets of present rows read the rows of the latest runs, and the first seen time of each
# CVE in each image (issue 1318, slice 3). They do not read the history, so their step of the
# rows has a name of its own (issue 1371)
_PRESENT_STEPS = (_REBUILD_STEPS - {"history_ms"}) | {"rows_ms", "first_seen_ms"}
# the reads of present rows that read the rows of the latest runs (issue 1318, slices 3 to 6)
_PRESENT_READS = {
    "findings_page",
    "findings_snapshot",
    "findings_facets",
    "findings_groups",
    "findings_top_images",
    "trends_new_findings",
}
_LINE_FIELDS = {
    "event",
    "log_level",
    "read",
    "cluster_id",
    "as_of",
    "rows",
    "pairs",
    "total_ms",
    "shared",
    "kept",
    "path",
    "loop_block_max_ms",
    "rss_start_mib",
    "rss_end_mib",
}
_START_FIELDS = {"event", "log_level", "read", "cluster_id", "as_of"}


def _capture(monkeypatch: pytest.MonkeyPatch) -> structlog.testing.LogCapture:
    import backend.query.as_of_t as as_of_t

    capture = structlog.testing.LogCapture()
    monkeypatch.setattr(as_of_t, "log", structlog.wrap_logger(None, processors=[capture]))
    return capture


@requires_opensearch
async def test_each_past_read_logs_a_start_line_and_an_end_line_with_its_steps(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue 1318: each read at a past T writes one `past-time read` line at info. The line
    names the read, and gives the rows, the pairs and the time of each step that ran. The
    steps fit in the total. Issue 1341: a `past-time read started` line comes first, and the
    end line tells that the read ran its own rebuild, its wait for a place and the memory."""
    client, prefix = real_os
    seeded = await _seed(client, prefix)
    t = seeded["t2"]
    capture = _capture(monkeypatch)
    base: dict[str, Any] = {"cluster_id": CLUSTER, "t": t, "prefix": prefix}
    f = SearchFilters()
    reads: dict[str, Any] = {
        "findings_page": lambda: READER.findings_page(
            client, filters=f, sort="severity_rank", order="desc", size=5, cursor=None, **base
        ),
        "findings_snapshot": lambda: all_rows(
            READER.findings_snapshot(client, filters=f, sort="severity_rank", order="desc", **base)
        ),
        "findings_facets": lambda: READER.findings_facets(client, filters=f, fields=None, **base),
        "findings_groups": lambda: READER.findings_groups(
            client, filters=f, by="cve_id", size=5, cursor=None, **base
        ),
        "findings_top_images": lambda: READER.findings_top_images(
            client, filters=f, digests=[DIGEST], **base
        ),
        "trends_new_findings": lambda: READER.trends_new_findings(
            client, days=30, filters=f, **base
        ),
        "trends_findings": lambda: READER.trends_findings(client, days=30, **base),
    }
    for read, call in reads.items():
        capture.entries.clear()
        await call()
        assert len(capture.entries) == 2, read
        started, line = capture.entries
        assert set(started) == _START_FIELDS, read
        assert started["event"] == "past-time read started"
        assert started["log_level"] == "info"
        assert (started["read"], started["cluster_id"]) == (read, CLUSTER)
        assert started["as_of"] == t.isoformat()
        steps = (
            _PRESENT_STEPS
            if read in _PRESENT_READS
            else _HISTORY_STEPS
            if read == "trends_findings"
            else _REBUILD_STEPS
        )
        # issue 1349: only a rebuild of the history gives the count of the runs that it read
        rebuilt = {"runs"} if read == "trends_findings" else set()
        # the caller of an export takes its rows during the read (issue 1429)
        written = {"write_ms"} if read == "findings_snapshot" else set()
        assert set(line) == _LINE_FIELDS | {"wait_ms"} | steps | rebuilt | written, read
        if rebuilt:
            assert line["runs"] == 2  # the two runs of the one scanner and image
        assert line["shared"] is False
        assert line["path"] == ("present_rows" if read in _PRESENT_READS else "full_rebuild"), read
        assert line["loop_block_max_ms"] >= 0
        assert line["wait_ms"] >= 0
        assert line["rss_start_mib"] > 0 and line["rss_end_mib"] > 0  # Linux: /proc exists
        assert line["event"] == "past-time read"
        assert line["log_level"] == "info"
        assert line["read"] == read
        assert line["cluster_id"] == CLUSTER
        assert line["as_of"] == t.isoformat()
        # the rescan dropped some findings: the rows of the rebuild are the present ones and the
        # tombstones, and the facets read only the present ones (the 24 rows of the rescan)
        want = 24 if read in _PRESENT_READS else len(set(seeded["fks"]))
        assert line["rows"] == want, read
        assert line["pairs"] == 1  # one scanner and one image
        assert all(0 <= line[s] <= line["total_ms"] + 0.1 for s in steps), read
        assert _serial_ms(line, steps) <= line["total_ms"] + 0.1 * len(steps), read


async def test_a_refused_past_read_logs_no_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """Issue 1318: an input that the reader refuses before any work writes no line."""
    capture = _capture(monkeypatch)

    async def _never(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        raise AssertionError("rebuilt before the input check")

    _rows_from(monkeypatch, _never)
    base: dict[str, Any] = {"cluster_id": "c", "t": datetime(2026, 1, 1, tzinfo=UTC)}
    with pytest.raises(ValueError, match="sort"):
        await AsOfTQuery().findings_page(
            cast(Any, None),
            filters=SearchFilters(),
            sort="epss",
            order="desc",
            size=5,
            cursor=None,
            **base,
        )
    with pytest.raises(ValueError, match="not facetable"):
        await AsOfTQuery().findings_facets(
            cast(Any, None), filters=SearchFilters(), fields=["epss"], **base
        )
    assert capture.entries == []


def _serial_ms(line: Mapping[str, Any], steps: set[str]) -> float:
    """The sum of the step times, less the shorter of `rows_ms` and `first_seen_ms`: a read of
    present rows reads its rows and its first seen times at one time (issue 1371), and the overlap
    of the two steps is at most the shorter one."""
    total = sum(line[s] for s in steps)
    if {"rows_ms", "first_seen_ms"} <= steps:
        total -= min(line["rows_ms"], line["first_seen_ms"])
    return total


@requires_opensearch
@pytest.mark.parametrize("present", [True, False])
async def test_each_step_time_holds_the_work_of_its_step(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch, present: bool
) -> None:
    """Issue 1318: a delay in the work of each step shows in the field of that step, so a timer
    around the wrong code fails. The steps still fit in the total, so a timer that is too wide
    fails too: the rows and the first seen times of present rows overlap (issue 1371), so that
    sum leaves out the shorter of the two. A timer around those two reads is the case of
    `test_the_two_overlapping_steps_time_their_own_reads`. The page read times its own paging as
    well as the filters of the snapshot, so its `filter_ms` holds two delays. A page of present
    rows reads the rows of the latest runs; a page of gone rows reads the rebuild (slice 4)."""
    import time

    import backend.query.as_of_t as as_of_t

    client, prefix = real_os
    seeded = await _seed(client, prefix)
    capture = _capture(monkeypatch)
    delay = 0.05
    once = {"build": True}

    def _slow(fn: Any) -> Any:
        async def wrapper(*a: Any, **kw: Any) -> Any:
            await asyncio.sleep(delay)
            return await fn(*a, **kw)

        return wrapper

    def _slow_row(raw: dict[str, Any], human: dict[str, Any]) -> dict[str, Any]:
        if once["build"]:
            once["build"] = False
            time.sleep(delay)
        return _finding_row(raw, human)

    real_filters = AsOfTQuery._apply_filters
    real_encode = as_of_t._encode

    def _slow_filters(rows: list[dict[str, Any]], f: SearchFilters) -> list[dict[str, Any]]:
        if rows:  # the input check before the work passes no rows
            time.sleep(delay)
        return real_filters(rows, f)

    def _slow_encode(payload: dict[str, Any]) -> str:
        time.sleep(delay)
        return real_encode(payload)

    monkeypatch.setattr(AsOfTQuery, "_committed_asc", _slow(AsOfTQuery._committed_asc))
    monkeypatch.setattr(as_of_t, "_last_rows_per_key", _slow(as_of_t._last_rows_per_key))
    monkeypatch.setattr(as_of_t, "latest_committed_runs", _slow(as_of_t.latest_committed_runs))
    monkeypatch.setattr(as_of_t, "present_raws", _slow(as_of_t.present_raws))
    monkeypatch.setattr(as_of_t, "first_seen_by_finding", _slow(as_of_t.first_seen_by_finding))
    monkeypatch.setattr(as_of_t, "finding_states_at", _slow(as_of_t.finding_states_at))
    monkeypatch.setattr(as_of_t, "decisions_active_at", _slow(as_of_t.decisions_active_at))
    monkeypatch.setattr(AsOfTQuery, "_decorate_overdue", _slow(AsOfTQuery._decorate_overdue))
    monkeypatch.setattr(as_of_t, "_finding_row", _slow_row)
    monkeypatch.setattr(AsOfTQuery, "_apply_filters", staticmethod(_slow_filters))
    monkeypatch.setattr(as_of_t, "_encode", _slow_encode)

    page = await READER.findings_page(
        client,
        cluster_id=CLUSTER,
        t=seeded["t2"],
        filters=SearchFilters(present=present),
        sort="severity_rank",
        order="desc",
        size=2,  # the rescan left 5 gone rows: two pages at least on each path
        cursor=None,
        prefix=prefix,
    )
    assert page["next_cursor"] is not None  # the paging step ran its encode
    line = capture.entries[-1]
    assert line["event"] == "past-time read"
    floor = delay * 1000 * 0.9  # a sleep can wake a little early on a coarse clock
    names = _PRESENT_STEPS if present else _REBUILD_STEPS
    # issue 1349: only a rebuild of the history gives the count of the runs that it read
    assert set(line) == _LINE_FIELDS | {"wait_ms"} | names | (set() if present else {"runs"})
    assert line["path"] == ("present_rows" if present else "full_rebuild")
    for step in names - {"filter_ms"}:
        assert line[step] >= floor, step
    assert line["filter_ms"] >= 2 * floor
    assert all(line[s] <= line["total_ms"] + 0.1 for s in names)
    assert _serial_ms(line, names) <= line["total_ms"] + 0.1 * len(names)


@requires_opensearch
@pytest.mark.parametrize("slow", ["rows", "first_seen"])
async def test_the_two_overlapping_steps_time_their_own_reads(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch, slow: str
) -> None:
    """Issue 1371: a read of present rows reads its rows and its first seen times at one time.
    Each of the two steps times its own read. With one read slow and the other fast, the step of
    the fast read stays short, so a timer of that step around the two reads fails."""
    import backend.query.as_of_t as as_of_t

    client, prefix = real_os
    seeded = await _seed(client, prefix)
    capture = _capture(monkeypatch)
    slow_s, fast_s = 0.3, 0.05
    fast = "first_seen" if slow == "rows" else "rows"

    def _delayed(fn: Any, name: str) -> Any:
        async def wrapper(*a: Any, **kw: Any) -> Any:
            await asyncio.sleep(slow_s if name == slow else fast_s)
            return await fn(*a, **kw)

        return wrapper

    monkeypatch.setattr(as_of_t, "present_raws", _delayed(as_of_t.present_raws, "rows"))
    monkeypatch.setattr(
        as_of_t, "first_seen_by_finding", _delayed(as_of_t.first_seen_by_finding, "first_seen")
    )
    await READER.findings_facets(
        client,
        cluster_id=CLUSTER,
        t=seeded["t2"],
        filters=SearchFilters(),
        fields=None,
        prefix=prefix,
    )
    line = capture.entries[-1]
    assert line["event"] == "past-time read"
    assert line["path"] == "present_rows"
    assert line[f"{slow}_ms"] >= slow_s * 1000 * 0.9  # a sleep can wake a little early
    # a timer around the two reads holds the slow read too
    assert line[f"{fast}_ms"] < (slow_s - 0.1) * 1000, line


@requires_opensearch
async def test_a_past_read_of_a_cluster_with_no_scan_has_no_rows_step(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue 1318: a cluster with no scan at T has no pair, so the rows step does not run."""
    client, prefix = real_os
    capture = _capture(monkeypatch)
    cluster = f"c-empty-{datetime.now(UTC).timestamp():.0f}"
    await READER.findings_page(
        client,
        cluster_id=cluster,
        t=datetime.now(UTC),
        filters=SearchFilters(),
        sort="severity_rank",
        order="desc",
        size=5,
        cursor=None,
        prefix=prefix,
    )
    _, line = capture.entries
    # the page reads the present rows (slice 4): with no run, the first seen step does not run
    assert set(line) == _LINE_FIELDS | {"wait_ms"} | (_PRESENT_STEPS - {"rows_ms", "first_seen_ms"})
    assert line["path"] == "present_rows"
    assert (line["rows"], line["pairs"]) == (0, 0)


async def test_past_t_groups_refuse_a_bad_cursor_before_any_work(monkeypatch) -> None:
    """Issue 1318: a groups cursor that does not decode, or that has no string key, is a 422
    before the rebuild. A cursor with no key was compared with the keys: a TypeError, so a 500."""
    from backend.query.as_of_t import _encode

    async def _never(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        raise AssertionError("rebuilt before the cursor check")

    _rows_from(monkeypatch, _never)
    base: dict[str, Any] = {"cluster_id": "c", "t": datetime(2026, 1, 1, tzinfo=UTC)}
    for cursor in ("not-a-cursor!", _encode({}), _encode({"a": 1}), _encode({"a": None})):
        with pytest.raises(ValueError, match="invalid cursor"):
            await AsOfTQuery().findings_groups(
                cast(Any, None), filters=SearchFilters(), by="cve_id", size=5, cursor=cursor, **base
            )


async def test_past_t_groups_page_on_after_a_good_cursor(monkeypatch) -> None:
    """Issue 1318: a cursor with a string key still pages on after that key."""
    from backend.query.as_of_t import _encode

    rows = [
        {**_image_row("sha256:a", "trivy", "high"), "cve_id": cve}
        for cve in ("CVE-1", "CVE-2", "CVE-3")
    ]

    async def _fake(self: Any, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
        return [dict(r) for r in rows]

    _rows_from(monkeypatch, _fake)
    out = await AsOfTQuery().findings_groups(
        cast(Any, None),
        cluster_id="c",
        t=datetime(2026, 1, 1, tzinfo=UTC),
        filters=SearchFilters(),
        by="cve_id",
        size=5,
        cursor=_encode({"a": "CVE-1"}),
    )
    assert [b["key"] for b in out["data"]] == ["CVE-2", "CVE-3"]


# --- issue 1341: one rebuild for the same inputs, and a limit for the rebuilds at one time ---


def _guard_rows() -> list[dict[str, Any]]:
    return [
        {
            "finding_key": f"fk-{i}",
            "present": True,
            "severity": "High",
            "severity_canonical": "high",
            "severity_rank": 4,
            "state": "open",
            "scanner": "trivy",
            "assignee": None,
            "fixable": False,
            "cve_id": f"CVE-{i}",
            "image_digest": "sha256:y",
            "ptype": "deb",
            "package_name": "p",
            "namespaces": ["default"],
            "overdue": False,
            "first_seen_at": "2025-12-30T00:00:00+00:00",
        }
        for i in range(3)
    ]


class _SlowRebuild:
    """A rebuild that takes some time. It counts the rebuilds, and the most that ran at once.
    The read of the present rows of the facets (issue 1318, slice 3) counts as one too."""

    def __init__(self, delay: float = 0.05, error: Exception | None = None) -> None:
        self.rows = _guard_rows()
        self.delay = delay
        self.error = error
        self.calls = 0
        self.images: list[str | None] = []  # the image of each rebuild, None for the cluster
        self.now = 0
        self.most = 0

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import backend.query.as_of_t as as_of_t

        rebuild = self

        async def _fake(self: Any, *_a: Any, steps: Any, **kw: Any) -> list[dict[str, Any]]:
            rebuild.calls += 1
            rebuild.images.append(kw["image_digest"])
            rebuild.now += 1
            rebuild.most = max(rebuild.most, rebuild.now)
            try:
                await asyncio.sleep(rebuild.delay)
                if rebuild.error is not None:
                    raise rebuild.error
                steps.rows, steps.pairs = len(rebuild.rows), 1
                return rebuild.rows
            finally:
                rebuild.now -= 1

        async def _paths(
            _client: Any, _cluster_id: str, page: list[dict[str, Any]], **_kw: Any
        ) -> list[dict[str, Any]]:
            return [dict(r, locations=["usr/bin/a"]) for r in page]

        monkeypatch.setattr(AsOfTQuery, "_rebuild", _fake)
        monkeypatch.setattr(AsOfTQuery, "_read_present", _fake)
        monkeypatch.setattr(as_of_t, "page_paths", _paths)


@pytest.fixture
def guard(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Starts the guard again with a limit from the environment, for one test."""
    import backend.query.as_of_t as as_of_t
    from backend.core.settings import get_settings

    def _start(limit: int | None = None) -> None:
        if limit is not None:
            monkeypatch.setenv("JAVV_MAX_CONCURRENT_PAST_TIME_REBUILDS", str(limit))
        get_settings.cache_clear()
        monkeypatch.setattr(as_of_t, "_guard_state", None)

    yield _start
    get_settings.cache_clear()


def _screen(t: datetime, f: SearchFilters | None = None) -> list[Any]:
    """The three reads that the Findings screen sends at one T, each as a call to make. The
    Paths column shows by default, so the page asks for the paths (`FindingsView.vue`). The
    Image page sends the same three reads, with its image and its scanner in the filters."""
    base: dict[str, Any] = {"cluster_id": "c", "t": t}
    f = f or SearchFilters()
    return [
        lambda: READER.findings_page(
            cast(Any, None),
            filters=f,
            sort="severity_rank",
            order="desc",
            size=2,
            cursor=None,
            locations=True,
            **base,
        ),
        lambda: READER.findings_facets(cast(Any, None), filters=f, fields=["severity"], **base),
        lambda: READER.trends_new_findings(cast(Any, None), days=30, filters=f, **base),
    ]


async def test_the_reads_of_one_screen_share_one_rebuild(
    monkeypatch: pytest.MonkeyPatch, guard: Any
) -> None:
    """Issue 1341: the three reads of the Findings screen at one T share one read of the present
    rows, and no read rebuilds the history (issue 1318, slices 3 to 5). The answers are the same
    as the answers of three reads one after the other. One end line tells that its read ran the
    work; the two other lines tell that their reads shared it."""
    guard()
    rebuild = _SlowRebuild()
    rebuild.install(monkeypatch)
    capture = _capture(monkeypatch)
    t = datetime(2026, 1, 1, tzinfo=UTC)
    together = await asyncio.gather(*(read() for read in _screen(t)))
    assert rebuild.calls == 1
    ends = [e for e in capture.entries if e["event"] == "past-time read"]
    starts = [e for e in capture.entries if e["event"] == "past-time read started"]
    assert len(starts) == 3 and len(ends) == 3
    # the page starts first, so it reads the present rows, and the two others share them
    assert {e["read"]: e["shared"] for e in ends} == {
        "findings_page": False,
        "findings_facets": True,
        "trends_new_findings": True,
    }
    assert all(("wait_ms" in e) is (not e["shared"]) for e in ends)
    assert all((e["rows"], e["pairs"]) == (3, 1) for e in ends)
    assert all(e["path"] == "present_rows" for e in ends)  # a read that shares them gives it too
    alone = [await read() for read in _screen(t)]
    assert rebuild.calls == 4
    assert together == alone


@pytest.mark.parametrize("present", [True, False])
async def test_the_reads_of_one_image_page_share_one_read_of_that_image(
    monkeypatch: pytest.MonkeyPatch, guard: Any, present: bool
) -> None:
    """Issue 1371: the page, the facets and the new findings of one Image page share one read.
    The read of a whole cluster at the same T is another read, because its rows are not the
    rows of one image. The gone rows follow the same rule, but their page asks the rebuild for
    the paths, and the facets do not: these are two rebuilds."""
    guard()
    rebuild = _SlowRebuild()
    rebuild.install(monkeypatch)
    t = datetime(2026, 1, 1, tzinfo=UTC)
    image = SearchFilters(image_digest="sha256:y", scanner="trivy", present=present)
    cluster = SearchFilters(present=present)
    await asyncio.gather(*(read() for read in _screen(t, image)))
    works = 1 if present else 2
    assert rebuild.images == ["sha256:y"] * works
    rebuild.images.clear()
    await asyncio.gather(*(read() for read in (*_screen(t, image), *_screen(t, cluster))))
    assert rebuild.images == ["sha256:y"] * works + [None] * works


# --- issue 1371: the longest stop of the event loop during a read ---

_BLOCK_S = 0.3
_BLOCK_FLOOR_MS = 250  # the loop is checked each 50 ms, so the value can miss up to 50 ms


def _block(monkeypatch: pytest.MonkeyPatch, seconds: float = _BLOCK_S) -> None:
    """Stops the event loop one time in a read, in the shared work."""
    import time

    real_read = AsOfTQuery._read_present

    async def _read(self: Any, *a: Any, **kw: Any) -> list[dict[str, Any]]:
        time.sleep(seconds)
        return await real_read(self, *a, **kw)

    monkeypatch.setattr(AsOfTQuery, "_read_present", _read)


async def test_the_end_line_gives_the_longest_stop_of_the_event_loop(
    monkeypatch: pytest.MonkeyPatch, guard: Any
) -> None:
    """Issue 1371: work that keeps the event loop busy stops each other answer of the backend,
    also `/healthz`. The end line gives the longest stop."""
    guard()
    _SlowRebuild().install(monkeypatch)
    _block(monkeypatch)
    capture = _capture(monkeypatch)
    await _screen(datetime(2026, 1, 1, tzinfo=UTC))[1]()
    assert capture.entries[-1]["loop_block_max_ms"] >= _BLOCK_FLOOR_MS


async def test_the_end_line_holds_a_stop_just_before_the_end_of_the_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue 1371: work with no `await` just before the end of a read stops the loop, and no
    check of the loop runs after it. The end line still holds that stop. The filter step was such
    work before it moved to a worker thread."""
    import time

    import backend.query.as_of_t as as_of_t

    capture = _capture(monkeypatch)
    with as_of_t._Steps("findings_facets", "c", datetime(2026, 1, 1, tzinfo=UTC)):
        time.sleep(_BLOCK_S)
    assert capture.entries[-1]["loop_block_max_ms"] >= _BLOCK_FLOOR_MS


async def test_a_slow_read_that_leaves_the_loop_free_gives_no_stop(
    monkeypatch: pytest.MonkeyPatch, guard: Any
) -> None:
    """Issue 1371: a read that waits for the store takes time, but the loop can answer. The
    value is the stop of the loop, not the time of the read. The read takes 1 s, so a slow CI
    machine can pause for up to 0.5 s in it."""
    guard()
    _SlowRebuild(delay=1.0).install(monkeypatch)
    capture = _capture(monkeypatch)
    await _screen(datetime(2026, 1, 1, tzinfo=UTC))[1]()
    line = capture.entries[-1]
    assert line["total_ms"] >= 900
    assert line["loop_block_max_ms"] < line["total_ms"] / 2


async def test_each_read_gives_its_own_stop_of_the_loop(
    monkeypatch: pytest.MonkeyPatch, guard: Any
) -> None:
    """Issue 1371: a read that shares the rows of another read gives the stops during its own
    time. Here it starts after the stop. The stop takes 1 s, so a slow CI machine can pause for up
    to 0.5 s in the second read."""
    guard()
    _SlowRebuild(delay=0.2).install(monkeypatch)
    _block(monkeypatch, seconds=1.0)
    capture = _capture(monkeypatch)
    _, facets, new_findings = _screen(datetime(2026, 1, 1, tzinfo=UTC))
    first = asyncio.create_task(facets())
    await asyncio.sleep(0.05)  # the work of the first read stops the loop inside this wait
    await asyncio.gather(first, new_findings())
    ends = {e["read"]: e for e in capture.entries if e["event"] == "past-time read"}
    assert ends["trends_new_findings"]["shared"] is True
    assert ends["findings_facets"]["loop_block_max_ms"] >= 950
    assert ends["trends_new_findings"]["loop_block_max_ms"] < 500


@pytest.mark.parametrize("end", ["success", "error", "client gone"])
async def test_the_check_of_the_loop_stops_with_its_read(
    monkeypatch: pytest.MonkeyPatch, guard: Any, end: str
) -> None:
    """Issue 1371: the check of the loop ends with its read, also when the read fails or its
    client goes away. A check that goes on would stay for the life of the backend. A read that
    does not end with an answer writes no end line, as before."""
    import time

    import backend.query.as_of_t as as_of_t

    guard()
    _SlowRebuild(error=RuntimeError("store") if end == "error" else None).install(monkeypatch)
    capture = _capture(monkeypatch)
    made: list[Any] = []

    class _Seen(as_of_t._Steps):
        def __init__(self, *a: Any) -> None:
            super().__init__(*a)
            made.append(self)

    monkeypatch.setattr(as_of_t, "_Steps", _Seen)
    read = asyncio.create_task(_screen(datetime(2026, 1, 1, tzinfo=UTC))[1]())
    await asyncio.sleep(0.01)
    if end == "client gone":
        read.cancel()
    await asyncio.gather(read, return_exceptions=True)
    (steps,) = made
    before = steps.loop_block_max_ms
    time.sleep(_BLOCK_S)
    await asyncio.sleep(0.12)  # two turns of a check that still runs
    assert steps.loop_block_max_ms == before
    ends = [e for e in capture.entries if e["event"] == "past-time read"]
    assert len(ends) == (1 if end == "success" else 0)


async def test_reads_at_two_times_make_two_rebuilds(
    monkeypatch: pytest.MonkeyPatch, guard: Any
) -> None:
    """Issue 1341: a rebuild is shared only by reads with the same inputs."""
    guard()
    rebuild = _SlowRebuild()
    rebuild.install(monkeypatch)
    t = datetime(2026, 1, 1, tzinfo=UTC)
    await asyncio.gather(*(read() for at in (t, t + timedelta(seconds=1)) for read in _screen(at)))
    assert rebuild.calls == 2  # one read of the present rows at each time


@pytest.mark.parametrize("limit", [1, 3])
async def test_no_more_rebuilds_than_the_limit_run_at_one_time(
    monkeypatch: pytest.MonkeyPatch, guard: Any, limit: int
) -> None:
    """Issue 1341: `JAVV_MAX_CONCURRENT_PAST_TIME_REBUILDS` caps the rebuilds that run at one
    time. A read over the limit waits for a free place, and its line gives the wait."""
    guard(limit)
    rebuild = _SlowRebuild()
    rebuild.install(monkeypatch)
    capture = _capture(monkeypatch)
    t = datetime(2026, 1, 1, tzinfo=UTC)
    times = [t + timedelta(seconds=i) for i in range(4)]
    await asyncio.gather(*(_screen(at)[1]() for at in times))
    assert rebuild.calls == 4
    assert rebuild.most == limit
    waits = sorted(e["wait_ms"] for e in capture.entries if e["event"] == "past-time read")
    floor = rebuild.delay * 1000 * 0.9  # a sleep can wake a little early on a coarse clock
    if limit == 1:
        assert waits[-1] >= 3 * floor  # the fourth read waited for the three before it
    else:
        assert waits[-1] >= floor  # the fourth read waited for one place
        assert waits[0] < floor


async def test_the_reads_do_not_change_the_shared_rows(
    monkeypatch: pytest.MonkeyPatch, guard: Any
) -> None:
    """Issue 1341: reads with the same inputs use one list of rows, so no read may change it."""
    import copy

    guard()
    rebuild = _SlowRebuild()
    rebuild.install(monkeypatch)
    before = copy.deepcopy(rebuild.rows)
    base: dict[str, Any] = {"cluster_id": "c", "t": datetime(2026, 1, 1, tzinfo=UTC)}
    f = SearchFilters()
    await asyncio.gather(
        *(read() for read in _screen(base["t"])),
        all_rows(
            READER.findings_snapshot(
                cast(Any, None), filters=f, sort="severity_rank", order="asc", **base
            )
        ),
        READER.findings_groups(
            cast(Any, None), filters=f, by="cve_id", size=2, cursor=None, **base
        ),
    )
    assert rebuild.calls == 1  # one read of the present rows, the snapshot too (slice 6)
    assert rebuild.rows == before


async def test_a_read_whose_client_goes_away_does_not_stop_the_shared_rebuild(
    monkeypatch: pytest.MonkeyPatch, guard: Any
) -> None:
    """Issue 1341: the rebuild runs as a task of its own, so the other reads still get it."""
    guard()
    rebuild = _SlowRebuild()
    rebuild.install(monkeypatch)
    t = datetime(2026, 1, 1, tzinfo=UTC)
    page, facets, _ = _screen(t)
    first = asyncio.ensure_future(page())
    await asyncio.sleep(0.01)  # the first read starts the read of the present rows
    second = asyncio.ensure_future(facets())
    await asyncio.sleep(0.01)
    first.cancel()
    out = await second
    assert rebuild.calls == 1
    assert out == await _screen(t)[1]()
    with pytest.raises(asyncio.CancelledError):
        await first


async def test_a_failed_rebuild_fails_each_read_that_shares_it_and_leaves_no_entry(
    monkeypatch: pytest.MonkeyPatch, guard: Any
) -> None:
    """Issue 1341: each read that shares a failed rebuild gets its error. The next read starts a
    new rebuild, so a failure does not stay."""
    guard()
    rebuild = _SlowRebuild(error=RuntimeError("store down"))
    rebuild.install(monkeypatch)
    t = datetime(2026, 1, 1, tzinfo=UTC)
    out = await asyncio.gather(*(read() for read in _screen(t)), return_exceptions=True)
    assert [type(o) for o in out] == [RuntimeError] * 3
    assert rebuild.calls == 1  # the one read of the present rows of the screen
    rebuild.error = None
    await asyncio.gather(*(read() for read in _screen(t)))
    assert rebuild.calls == 2
