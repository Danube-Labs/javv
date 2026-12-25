"""The present rows of a past T from the rows of the latest runs (issue 1318, slice 3).

`query/as_of_rows.py` reads the present rows through a `terms` filter on the commit keys of the
latest runs, and the first seen time of each CVE in each image from the committed runs. The
facets of present rows use them. Each test compares the facets with the rebuild
(`RebuildReader` of the parity test) on an edge case of the history, and checks one fact of it.
"""

import asyncio
import dataclasses
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from opensearchpy import AsyncOpenSearch

from backend.core.settings import get_settings
from backend.query import as_of_rows, as_of_t
from backend.query.as_of_rows import (
    first_seen_by_finding,
    group_clock,
    present_raws,
    runs_in_parts,
)
from backend.query.as_of_t import AsOfTQuery, _Steps
from backend.query.pit import latest_committed_runs
from backend.query.search import SearchFilters
from backend.snapshots.occurrences import occurrence_id
from os_env import requires_opensearch
from test_as_of_t_parity import (
    CLUSTER,
    DIGEST,
    DIGEST_2,
    GOLDEN,
    RebuildReader,
    _event_times,
    _grid,
    _ingest,
    _mark,
    _refresh,
    _scan,
    _seed_humans_over_time,
    _seed_rollover_retry,
    _seed_two_scanners,
    all_rows,
)
from test_as_of_t_reader import _capture

pytestmark = [requires_opensearch, pytest.mark.usefixtures("history_reads")]

_LC = {"type": "custom", "filter": ["lowercase"]}


async def _facets(
    reader: AsOfTQuery, client: AsyncOpenSearch, prefix: str, t: datetime, **kw: Any
) -> dict[str, Any]:
    return await reader.findings_facets(
        client,
        cluster_id=CLUSTER,
        t=t,
        filters=kw.pop("filters", SearchFilters()),
        fields=kw.pop("fields", None),
        prefix=prefix,
    )


async def _same_as_the_rebuild(
    client: AsyncOpenSearch, prefix: str, t: datetime, **kw: Any
) -> dict[str, Any]:
    """The facets of the new rows at T, after a check that the rebuild gives the same."""
    got = await _facets(AsOfTQuery(), client, prefix, t, **dict(kw))
    assert got == await _facets(RebuildReader(), client, prefix, t, **dict(kw)), t.isoformat()
    return got


async def _present(client: AsyncOpenSearch, prefix: str, t: datetime) -> list[dict[str, Any]]:
    runs = await latest_committed_runs(client, CLUSTER, t, prefix=prefix)
    return await present_raws(client, CLUSTER, runs, prefix=prefix)


async def _rebuild_first_seen(
    client: AsyncOpenSearch, prefix: str, t: datetime
) -> dict[str, tuple[str, str, str]]:
    """The first seen time of each finding at T in the rebuild, gone ones too, in the shape of
    `first_seen_by_finding` (times as the store writes them)."""
    rows = await AsOfTQuery()._rebuild(
        client, CLUSTER, t, steps=_Steps("test", CLUSTER, t), prefix=prefix
    )
    first = await first_seen_by_finding(client, CLUSTER, t, prefix=prefix)
    out: dict[str, tuple[str, str, str]] = {}
    for r in rows:
        mine = first.get(r["finding_key"])
        same = mine is not None and datetime.fromisoformat(mine[2]) == datetime.fromisoformat(
            r["first_seen_at"]
        )
        out[r["finding_key"]] = (
            r["cve_id"],
            r["image_digest"],
            mine[2] if same and mine is not None else r["first_seen_at"],
        )
    return out


def _count(facets: dict[str, Any], field: str, key: Any) -> int:
    return next((b["count"] for b in facets["facets"][field] if b["key"] == key), 0)


async def test_the_reads_split_the_commit_keys_into_batches(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A `terms` filter takes a limited number of terms. With one commit key in each batch, the
    two reads walk one batch for each run and give the same answer."""
    client, prefix = real_os
    await _seed_two_scanners(client, prefix)
    await _refresh(client, prefix)
    events, _ = await _event_times(client, prefix)
    t = _grid(events)[-1]
    whole = await _facets(AsOfTQuery(), client, prefix, t)
    assert len(await latest_committed_runs(client, CLUSTER, t, prefix=prefix)) == 3
    first = await first_seen_by_finding(client, CLUSTER, t, prefix=prefix)
    assert first == await _rebuild_first_seen(client, prefix, t)
    monkeypatch.setattr(as_of_rows, "_TERMS_CHUNK", 1)
    monkeypatch.setattr(as_of_rows, "_FIRST_SEEN_TERMS", 1)

    assert len(await _present(client, prefix, t)) == 74  # Trivy 25 and Grype 20 on image 1, 29
    assert await _same_as_the_rebuild(client, prefix, t) == whole
    # a finding of image 1 has rows in two runs, so in two batches: the earlier time counts
    assert await first_seen_by_finding(client, CLUSTER, t, prefix=prefix) == first


async def test_the_first_seen_read_walks_each_page_of_findings(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first seen read pages through the findings with a composite. With pages of 5
    findings, it reads each page and gives the times of the rebuild."""
    client, prefix = real_os
    await _seed_two_scanners(client, prefix)
    await _refresh(client, prefix)
    events, _ = await _event_times(client, prefix)
    t = _grid(events)[-1]
    monkeypatch.setattr(as_of_rows, "_FIRST_SEEN_PAGE", 5)
    first = await first_seen_by_finding(client, CLUSTER, t, prefix=prefix)

    assert len(first) == 78  # image 1: Trivy 29 (4 of them gone) and Grype 20, image 2: 29
    assert first == await _rebuild_first_seen(client, prefix, t)


async def test_a_row_in_two_backing_indices_counts_once(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    """A retry after a rollover writes each row of a scan into a second backing index, with the
    same `_id`. The present rows hold each finding once."""
    client, prefix = real_os
    await _seed_rollover_retry(client, prefix)  # it checks that each row is in two indices
    await _refresh(client, prefix)
    events, scans = await _event_times(client, prefix)
    retried = min(datetime.fromisoformat(s) for s in scans) + timedelta(milliseconds=1)
    raws = await _present(client, prefix, retried)

    assert len(raws) == 29
    assert len({r["occurrence"]["finding_key"] for r in raws}) == 29
    for t in _grid(events):
        await _same_as_the_rebuild(client, prefix, t)


async def test_a_gone_row_sets_the_clock_of_its_cve_in_the_image(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    """The SLA clock of a CVE in an image is its earliest row at T, gone rows too. Scan 1, 5
    days old, holds one package with the CVE. Scan 2 holds another package with the same CVE,
    and not the first one. The present row is overdue (critical: 2 days) only by the clock of
    the gone row."""
    client, prefix = real_os
    gone, kept = GOLDEN["findings"][6], GOLDEN["findings"][7]
    assert gone["vuln_id"] == kept["vuln_id"] and gone["package_name"] != kept["package_name"]
    old = datetime.now(UTC) - timedelta(days=5)
    await _ingest(client, prefix, _scan(None, 1, findings=[gone], last_seen_at=old.isoformat()))
    fks = await _ingest(client, prefix, _scan(None, 2, findings=[kept]))
    t = await _mark()
    await _refresh(client, prefix)

    first = await first_seen_by_finding(client, CLUSTER, t, prefix=prefix)
    assert len(first) == 2  # the gone finding has its own first seen time
    clock = group_clock(first)
    assert clock == {(kept["vuln_id"], DIGEST): clock[(kept["vuln_id"], DIGEST)]}
    assert abs(datetime.fromisoformat(clock[(kept["vuln_id"], DIGEST)]) - old) < timedelta(
        seconds=1
    )
    rows = await AsOfTQuery()._present(
        client, CLUSTER, t, steps=_Steps("test", CLUSTER, t), prefix=prefix
    )
    assert [(r["finding_key"], r["overdue"]) for r in rows] == [(fks[0], True)]
    # the row keeps its own first seen time (scan 2): only the SLA clock is the gone row's
    assert rows[0]["first_seen_at"] == first[fks[0]][2] != clock[(kept["vuln_id"], DIGEST)]
    # a read of the cluster and a read of the image alone take the clock of the gone row
    for filters in (SearchFilters(), SearchFilters(image_digest=DIGEST)):
        facets = await _same_as_the_rebuild(client, prefix, t, filters=filters)
        assert _count(facets, "overdue", "true") == 1, filters.image_digest


async def test_a_grype_row_in_an_index_without_the_kev_field_keeps_its_kev(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    """A backing index made before mapping v20 does not index `kev`, but a newer row keeps the
    value in its source (issue 1344). The SLA verdict reads the source: a Low finding with KEV,
    3 days old, is overdue (KEV: 1 day; Low: 90 days)."""
    client, prefix = real_os
    findings = [dict(f, kev=(i == 0)) for i, f in enumerate(GOLDEN["findings"])]
    old = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    fks = await _ingest(client, prefix, _scan(None, 1, findings=findings, last_seen_at=old))
    t = await _mark()
    await _refresh(client, prefix)
    # move the rows into an index with the mapping of before v20: no `kev` field
    first = f"{prefix}javv-finding-occurrences-{CLUSTER}-000001"
    legacy = f"{prefix}javv-finding-occurrences-{CLUSTER}-000099"
    mapping = (await client.indices.get_mapping(index=first))[first]["mappings"]
    del mapping["properties"]["kev"]
    await client.indices.put_index_template(
        name=f"{prefix}legacy-occurrences",
        body={
            "index_patterns": [legacy],
            "priority": 1000,
            "template": {
                "settings": {"analysis": {"normalizer": {"lc": _LC}}},  # severity uses it
                "mappings": mapping,
            },
        },
    )
    await client.indices.create(index=legacy)
    await client.reindex(
        body={"source": {"index": first}, "dest": {"index": legacy}}, params={"refresh": "true"}
    )
    await client.delete_by_query(
        index=first, body={"query": {"match_all": {}}}, params={"refresh": "true"}
    )
    kev = {"query": {"term": {"kev": True}}}
    assert (await client.count(index=legacy, body=kev))["count"] == 0  # not indexed
    stored = await client.search(index=legacy, body={"query": {"term": {"finding_key": fks[0]}}})
    assert stored["hits"]["hits"][0]["_source"]["kev"] is True  # but in the source

    await _same_as_the_rebuild(client, prefix, t)
    rows = await AsOfTQuery()._present(
        client, CLUSTER, t, steps=_Steps("test", CLUSTER, t), prefix=prefix
    )
    low = {r["finding_key"]: r for r in rows}[fks[0]]
    assert (low["severity_canonical"], low["overdue"]) == ("low", True)  # by its KEV value


async def test_triage_and_decisions_move_the_rows_at_each_time(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    """A triage, a bulk triage and decisions, before and after T, one decision revoked: the
    state and the owner of each present row at each time of the history."""
    client, prefix = real_os
    await _seed_humans_over_time(client, prefix)
    await _refresh(client, prefix)
    events, _ = await _event_times(client, prefix)
    states: set[str] = set()
    for t in _grid(events):
        facets = await _same_as_the_rebuild(client, prefix, t)
        states |= {b["key"] for b in facets["facets"]["state"]}
        for name in ("state", "unassigned"):
            await _same_as_the_rebuild(client, prefix, t, fields=[name])
    assert states > {"open"}  # the seed moves rows out of open: the test sees each move


async def test_the_image_name_and_tag_come_from_the_latest_run(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    """A rescan of the same image under a new tag: the present rows take the names of the
    latest run of the image (issue 1294)."""
    client, prefix = real_os
    repo = GOLDEN["image_ref"].rsplit(":", 1)[0]
    await _ingest(client, prefix, _scan(None, 1))
    before = await _mark()
    await _ingest(client, prefix, _scan(None, 2, image_ref=f"{repo}:2.0"))
    after = await _mark()
    await _refresh(client, prefix)

    tags = (await _same_as_the_rebuild(client, prefix, after, fields=["tag"]))["facets"]["tag"]
    assert [(b["key"], b["count"]) for b in tags] == [("2.0", 29)]
    old = (await _same_as_the_rebuild(client, prefix, before, fields=["tag"]))["facets"]["tag"]
    assert [b["key"] for b in old] != ["2.0"]


async def test_the_page_of_present_rows_gives_the_paths_on_request(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    """The page reads `locations` only when it asks for them, as the rebuild does (issue 1077).
    Each sort and order gives the same page as the rebuild, with and without the paths. The
    shared present rows hold no paths: the page reads the paths of its own rows, from the run of
    each row (issue 1318, review of PR 1348). The two scans have other paths."""
    client, prefix = real_os

    def _with(paths: list[str]) -> dict[str, Any]:
        found = [dict(f, locations=paths) for f in GOLDEN["findings"]]
        return {"schema_version": 5, "findings": found}

    await _ingest(client, prefix, _scan(None, 1, **_with(["usr/bin/old"])))
    await _ingest(client, prefix, _scan(24, 2, **_with(["usr/bin/new", "usr/lib/new.so"])))
    t = await _mark()
    await _refresh(client, prefix)
    for sort in ("severity_rank", "first_seen_at", "last_scan_at", "cvss"):
        for order in ("asc", "desc"):
            for locations in (False, True):
                kw: dict[str, Any] = {
                    "cluster_id": CLUSTER,
                    "t": t,
                    "filters": SearchFilters(),
                    "sort": sort,
                    "order": order,
                    "size": 10,
                    "cursor": None,
                    "prefix": prefix,
                    "locations": locations,
                }
                got = await AsOfTQuery().findings_page(client, **kw)
                assert got == await RebuildReader().findings_page(client, **kw), (sort, order)
                assert got["total"]["value"] == 24
                assert all(("locations" in r) is locations for r in got["data"])
                if locations:
                    assert {tuple(r["locations"]) for r in got["data"]} == {
                        ("usr/bin/new", "usr/lib/new.so")
                    }


async def test_the_paths_read_takes_the_rows_in_batches(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An export reads the paths of all its rows, more than one `terms` read can take: each
    batch of findings gets the paths of its own rows, the paths of the rebuild (issue 1318,
    slice 6). Each finding has paths of its own, so a batch that reads the paths of another
    batch shows."""
    client, prefix = real_os
    found = [dict(f, locations=[f"usr/lib/{i}.so"]) for i, f in enumerate(GOLDEN["findings"])]
    await _ingest(client, prefix, _scan(None, 1, schema_version=5, findings=found))
    t = await _mark()
    await _refresh(client, prefix)
    steps = _Steps("test", CLUSTER, t)
    rows = await AsOfTQuery()._present(client, CLUSTER, t, steps=steps, prefix=prefix)
    rebuilt = await AsOfTQuery()._rebuild(
        client, CLUSTER, t, steps=_Steps("test", CLUSTER, t), prefix=prefix, locations=True
    )
    want = {r["finding_key"]: r["locations"] for r in rebuilt}
    assert len(set(map(tuple, want.values()))) == len(found) == len(rows)

    batches: list[int] = []
    real = as_of_rows.search_to_exhaustion

    async def spy(client: AsyncOpenSearch, **kw: Any) -> list[dict[str, Any]]:
        ids = [f["ids"] for f in kw["body"]["query"]["bool"]["filter"] if "ids" in f]
        batches.extend(len(i["values"]) for i in ids)
        return await real(client, **kw)

    monkeypatch.setattr(as_of_rows, "_TERMS_CHUNK", 2)
    monkeypatch.setattr(as_of_rows, "search_to_exhaustion", spy)
    got = await as_of_rows.page_paths(client, CLUSTER, rows, prefix=prefix)

    assert {r["finding_key"]: r["locations"] for r in got} == want
    assert batches == [2] * (len(rows) // 2) + [1] * (len(rows) % 2)
    assert all(r["locations"] is None for r in rows)  # the shared rows stay as they are


async def test_the_paths_read_loads_only_its_own_rows(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """All images of a scan cycle share one run id. Here the last scan of one image is of cycle
    2, and the last scan of the other image is of cycle 1. The read of the paths must not load
    the rows of the first image in cycle 1: on a large store they took most of the time of an
    export (issue 1429)."""
    client, prefix = real_os

    def _with(path: str) -> dict[str, Any]:
        found = [dict(f, locations=[path]) for f in GOLDEN["findings"]]
        return {"schema_version": 5, "findings": found}

    second = {"image_digest": DIGEST_2, "image_ref": "app:2.0"}
    await _ingest(client, prefix, _scan(None, 1, **_with("one/old")))
    await _ingest(client, prefix, _scan(None, 1, **second, **_with("two")))
    await _ingest(client, prefix, _scan(None, 2, **_with("one/new")))
    t = await _mark()
    await _refresh(client, prefix)
    rows = await AsOfTQuery()._present(
        client, CLUSTER, t, steps=_Steps("test", CLUSTER, t), prefix=prefix
    )
    loaded: list[Any] = []
    real = as_of_rows.search_to_exhaustion

    async def spy(client: AsyncOpenSearch, **kw: Any) -> list[dict[str, Any]]:
        hits = await real(client, **kw)
        loaded.extend(hits)
        return hits

    monkeypatch.setattr(as_of_rows, "search_to_exhaustion", spy)
    got = await as_of_rows.page_paths(client, CLUSTER, rows, prefix=prefix)

    assert len({r["last_scan_run_id"] for r in rows}) == 2
    assert len(loaded) == len(rows) == 2 * len(GOLDEN["findings"])
    paths = {DIGEST: ["one/new"], DIGEST_2: ["two"]}
    assert all(r["locations"] == paths[r["image_digest"]] for r in got)


async def test_the_paths_read_asks_only_for_the_rows_that_have_paths(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row with `locations_total` 0 has `[]` in the store, and a row of a scan that did not
    report paths has null: the read gives them that value and does not ask the store for them
    (issue 1318, review of slice 6). The answer equals the rebuild."""
    client, prefix = real_os
    found = [
        dict(f, locations=[f"usr/lib/{i}.so"] if i < 10 else [])
        for i, f in enumerate(GOLDEN["findings"])
    ]
    with_paths = await _ingest(client, prefix, _scan(None, 1, schema_version=5, findings=found))
    other = _scan(None, 2, image_digest=DIGEST_2, image_ref="app:2.0")  # schema 4: no paths
    await _ingest(client, prefix, other)
    t = await _mark()
    await _refresh(client, prefix)
    rows = await AsOfTQuery()._present(
        client, CLUSTER, t, steps=_Steps("test", CLUSTER, t), prefix=prefix
    )
    rebuilt = await AsOfTQuery()._rebuild(
        client, CLUSTER, t, steps=_Steps("test", CLUSTER, t), prefix=prefix, locations=True
    )
    asked: list[str] = []
    real = as_of_rows.search_to_exhaustion

    async def spy(client: AsyncOpenSearch, **kw: Any) -> list[dict[str, Any]]:
        for f in kw["body"]["query"]["bool"]["filter"]:
            asked.extend(f.get("ids", {}).get("values", []))
        return await real(client, **kw)

    monkeypatch.setattr(as_of_rows, "search_to_exhaustion", spy)
    got = await as_of_rows.page_paths(client, CLUSTER, rows, prefix=prefix)

    assert {r["finding_key"]: r["locations"] for r in got} == {
        r["finding_key"]: r["locations"] for r in rebuilt
    }
    of_scan = {r["finding_key"]: r["last_scan_run_id"] for r in rows}
    assert sorted(asked) == sorted(occurrence_id(of_scan[k], k) for k in with_paths[:10])
    by_key = {r["finding_key"]: r["locations"] for r in got}
    assert by_key[with_paths[12]] == []
    assert sum(1 for v in by_key.values() if v is None) == 29  # the image of schema 4


class WholeClusterReader(RebuildReader):
    """The reference for one image: it rebuilds the rows of the whole cluster, and only the
    filters keep those of the image. `RebuildReader` reads one image too, so it does not show an
    error that the two readers share."""

    async def _rows(
        self, client: Any, cluster_id: str, t: datetime, filters: SearchFilters, **kw: Any
    ) -> list[dict[str, Any]]:
        cluster = dataclasses.replace(filters, image_digest=None)
        return await super()._rows(client, cluster_id, t, cluster, **kw)


async def test_the_reads_of_one_image_read_that_image_only(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each read with one image takes the rows of that image only, and gives the same answer as a
    read of the whole cluster with the same filter. The gone rows come from the rebuild of the
    history of that image. The test of the gone row above covers the SLA clock of one image."""
    client, prefix = real_os
    await _seed_two_scanners(client, prefix)
    await _refresh(client, prefix)
    events, _ = await _event_times(client, prefix)
    t = _grid(events)[-1]
    # image 1: Trivy 25 and Grype 20, and 4 gone rows of Trivy. Image 2: Trivy 29
    for digest, present, kept, pairs in (
        (DIGEST, True, 45, 2),
        (DIGEST, False, 4, 2),
        (DIGEST_2, True, 29, 1),
        (DIGEST_2, False, 0, 1),
    ):
        f = SearchFilters(image_digest=digest, present=present)
        want = await _image_reads(WholeClusterReader(), client, prefix, t, f)
        capture = _capture(monkeypatch)
        got = await _image_reads(AsOfTQuery(), client, prefix, t, f)
        assert got == want, (digest, present)
        assert got[0]["total"]["value"] == len(got[2]) == kept
        # the filters drop the rows of the other image in any case: the size of the work shows
        # that the reads read this image only. A rebuild reads the present rows of its image too
        ends = [e for e in capture.entries if e["event"] == "past-time read"]
        work = kept if present else {DIGEST: 49, DIGEST_2: 29}[digest]
        assert {e["read"]: (e["rows"], e["pairs"]) for e in ends} == dict.fromkeys(
            (
                "findings_page",
                "findings_facets",
                "findings_snapshot",
                "findings_groups",
                "findings_top_images",
                "trends_new_findings",
            ),
            (work, pairs),
        ), (digest, present)


async def _image_reads(
    reader: AsOfTQuery, client: AsyncOpenSearch, prefix: str, t: datetime, f: SearchFilters
) -> list[Any]:
    """Each read of findings at a past time that takes filters, with one image."""
    base: dict[str, Any] = {"cluster_id": CLUSTER, "t": t, "filters": f, "prefix": prefix}
    order: dict[str, Any] = {"sort": "severity_rank", "order": "desc", "locations": True}
    return [
        await reader.findings_page(client, size=10, cursor=None, **order, **base),
        await reader.findings_facets(client, fields=None, **base),
        await all_rows(reader.findings_snapshot(client, **order, **base)),
        await reader.findings_groups(client, by="cve_id", size=50, cursor=None, **base),
        await reader.findings_top_images(client, digests=[f.image_digest or ""], **base),
        await reader.trends_new_findings(client, days=30, **base),
    ]


@pytest.fixture
def history_searches(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[int], None]]:
    """Sets `JAVV_MAX_CONCURRENT_PAST_TIME_HISTORY_SEARCHES` for one test."""

    def _set(limit: int) -> None:
        monkeypatch.setenv("JAVV_MAX_CONCURRENT_PAST_TIME_HISTORY_SEARCHES", str(limit))
        get_settings.cache_clear()

    yield _set
    get_settings.cache_clear()


async def _present_rows(client: AsyncOpenSearch, prefix: str, t: datetime) -> list[dict[str, Any]]:
    """The present rows at T as the reader gives them to the filters, in the order of their keys."""
    rows = await AsOfTQuery()._present(
        client, CLUSTER, t, steps=_Steps("test", CLUSTER, t), prefix=prefix
    )
    return sorted(rows, key=lambda r: r["finding_key"])


def _run(key: str, total: int | None) -> dict[str, Any]:
    return {"commit_key": key} if total is None else {"commit_key": key, "total": total}


def test_the_parts_balance_the_findings_of_the_runs() -> None:
    """Each run goes into one part, the largest first, into the part with the fewest findings.
    Runs with equal findings go in the order of their commit keys. Between parts with equal
    findings, the part with fewer runs wins. A run with no `total` counts as no findings. The read
    never makes an empty part, also when the runs have no findings."""
    runs = [_run("f", 3), _run("b", 5), _run("c", 3), _run("d", None), _run("e", 4), _run("a", 3)]
    parts = runs_in_parts(runs, 2)

    assert [[r["commit_key"] for r in part] for part in parts] == [["b", "c", "d"], ["e", "a", "f"]]
    assert sorted(r["commit_key"] for part in parts for r in part) == list("abcdef")
    assert [[r["commit_key"] for r in part] for part in runs_in_parts(runs, 1)] == [
        ["b", "e", "a", "c", "f", "d"]
    ]
    assert [len(part) for part in runs_in_parts(runs[:2], 3)] == [1, 1]
    assert runs_in_parts([], 3) == []
    clean = [_run("a", 0), _run("b", 0)]
    assert [[r["commit_key"] for r in part] for part in runs_in_parts(clean, 3)] == [["a"], ["b"]]
    unknown = [_run(key, None) for key in "abcd"]
    assert [[r["commit_key"] for r in part] for part in runs_in_parts(unknown, 3)] == [
        ["a", "d"],
        ["b"],
        ["c"],
    ]


async def test_the_rows_are_equal_with_one_search_and_with_four(
    real_os: tuple[AsyncOpenSearch, str], history_searches: Callable[[int], None]
) -> None:
    """With the limit 4, the read takes the rows of its 3 runs in 3 parts, and the first seen
    times at the same time. The rows are those of the limit 1, with all their fields."""
    client, prefix = real_os
    await _seed_two_scanners(client, prefix)
    await _refresh(client, prefix)
    events, _ = await _event_times(client, prefix)
    one: list[dict[str, Any]] = []
    for t in _grid(events):
        history_searches(1)
        one = await _present_rows(client, prefix, t)
        history_searches(4)
        assert await _present_rows(client, prefix, t) == one, t.isoformat()
    assert len(one) == 74  # the last time: Trivy 25 and Grype 20 on image 1, 29 on image 2


async def test_a_row_in_two_backing_indices_counts_once_in_parts(
    real_os: tuple[AsyncOpenSearch, str], history_searches: Callable[[int], None]
) -> None:
    """A retry after a rollover writes each row of a scan into a second backing index. Both
    copies have the commit key of the run, so they are in one part, and the read keeps one."""
    client, prefix = real_os
    await _ingest(client, prefix, _scan(None, 3, image_digest=DIGEST_2, image_ref="app:2.0"))
    await _seed_rollover_retry(client, prefix)
    await _refresh(client, prefix)
    _, scans = await _event_times(client, prefix)
    retried = sorted(datetime.fromisoformat(s) for s in scans)[1] + timedelta(milliseconds=1)
    history_searches(4)
    assert len(await latest_committed_runs(client, CLUSTER, retried, prefix=prefix)) == 2
    rows = await _present_rows(client, prefix, retried)

    assert len(rows) == 58  # 29 on each image
    assert len({r["finding_key"] for r in rows}) == 58
    history_searches(1)
    assert await _present_rows(client, prefix, retried) == rows


@pytest.mark.parametrize(("limit", "parts", "both"), [(1, 1, False), (2, 1, True), (4, 3, True)])
async def test_the_first_seen_read_runs_while_the_rows_are_read(
    real_os: tuple[AsyncOpenSearch, str],
    history_searches: Callable[[int], None],
    monkeypatch: pytest.MonkeyPatch,
    limit: int,
    parts: int,
    both: bool,
) -> None:
    """The read of `first_seen` takes one place of the limit, and the parts of the rows take the
    others. With the limit 1, it starts after the last part ends, as before."""
    client, prefix = real_os
    await _seed_two_scanners(client, prefix)
    await _refresh(client, prefix)
    events, _ = await _event_times(client, prefix)
    t = _grid(events)[-1]
    spans: dict[str, list[tuple[float, float]]] = {"rows": [], "first_seen": []}
    given: list[str] = []

    def _timed(name: str, fn: Any) -> Any:
        async def wrapper(*a: Any, **kw: Any) -> Any:
            start = time.perf_counter()
            await asyncio.sleep(0.1)
            out = await fn(*a, **kw)
            spans[name].append((start, time.perf_counter()))
            return out

        return wrapper

    real_rows = as_of_t.present_raws

    async def _rows(client: Any, cluster_id: str, runs: list[dict[str, Any]], **kw: Any) -> Any:
        given.extend(r["commit_key"] for r in runs)
        return await real_rows(client, cluster_id, runs, **kw)

    monkeypatch.setattr(as_of_t, "present_raws", _timed("rows", _rows))
    monkeypatch.setattr(
        as_of_t, "first_seen_by_finding", _timed("first_seen", as_of_t.first_seen_by_finding)
    )
    history_searches(limit)
    rows = await _present_rows(client, prefix, t)

    assert len(rows) == 74
    runs = await latest_committed_runs(client, CLUSTER, t, prefix=prefix)
    assert sorted(given) == sorted(r["commit_key"] for r in runs)  # each run in one part
    assert len(spans["rows"]) == parts
    (first,) = spans["first_seen"]
    rows_end = max(end for _, end in spans["rows"])
    assert (first[0] < rows_end) is both
