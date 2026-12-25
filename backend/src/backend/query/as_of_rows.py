"""The present rows of a cluster at a past T, without the rebuild of its history (issue 1318).

A scan writes the full list of its image, so the present rows at T are the rows of the latest
committed run of each image at T (R-CATALOG, D39): one `terms` filter on their commit keys. The
rebuild of `query/as_of_t.py` reads the rows of the whole history instead. Here the rows that come
into memory are the present rows only, without their paths: a page reads the paths of its own rows
(`page_paths`).

The first seen time of a finding is its earliest row in a committed run at or before T. The SLA
verdict also needs the earliest time of each CVE in each image over all rows at T, gone rows too
(`sla/overdue.py`). One composite read of each finding gives the two, without the rows themselves.
That read still visits the committed history: one pass for each page of findings and each batch of
commit keys (issue 1318, review of PR 1348).
"""

from datetime import datetime
from typing import Any

from opensearchpy import AsyncOpenSearch, NotFoundError

from backend.query.cpu import PAUSE_EVERY, Step, run_all, run_cpu
from backend.query.paging import search_to_exhaustion
from backend.query.pit import _ROW_PAGE, _TERMS_CHUNK, _lte
from backend.snapshots.occurrences import occurrence_id

# each page of the first seen composite visits every row of its batch of commit keys again, so
# the read takes big batches and big pages: the default `index.max_terms_count` of OpenSearch, and
# pages below its default `search.max_buckets` (65,535). On the dev store, pages of 50,000 made one
# pass in place of five, with equal answers (issue 1318, review of PR 1348)
_FIRST_SEEN_TERMS = 65_536
_FIRST_SEEN_PAGE = 50_000


async def present_raws(
    client: AsyncOpenSearch,
    cluster_id: str,
    runs: list[dict[str, Any]],
    *,
    prefix: str = "",
) -> list[dict[str, Any]]:
    """The rows of `runs` (the latest committed run of each image at T), in the shape of the
    rebuild's rows, without their paths. Each row is present. A retry after a rollover can write
    one row into two backing indices with the same `_id`: the read keeps one. The first seen time
    is not set here (see `first_seen_by_finding`)."""
    by_key = {r["commit_key"]: r for r in runs}
    keys = sorted(by_key)
    raws: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i in range(0, len(keys), _TERMS_CHUNK):
        body: dict[str, Any] = {
            "query": {"terms": {"commit_key": keys[i : i + _TERMS_CHUNK]}},
            "size": _ROW_PAGE,
            # one latest run per image, so a finding_key is unique, except for the copy in a
            # second backing index, which has the same sort value
            "sort": [{"finding_key": "asc"}],
            # up to 64 paths for each finding: the reads of one screen share these rows, and a
            # page reads the paths of its own rows only (`page_paths`)
            "_source": {"excludes": ["locations"]},
        }
        hits = await search_to_exhaustion(
            client,
            index=f"{prefix}javv-finding-occurrences-{cluster_id}-*",
            body=body,
            params={"ignore_unavailable": "true"},
        )
        # a batch can hold the rows of a whole cluster: the step gives the event loop turns, so
        # the backend answers other requests in the meantime (issue 1371)
        raws += await run_cpu(rows_of_hits(hits, by_key, seen))
    return raws


def runs_in_parts(runs: list[dict[str, Any]], parts: int) -> list[list[dict[str, Any]]]:
    """`runs` in at most `parts` parts, with no empty part, for searches that run at one time.
    Each run goes, the largest first, into the part with the fewest findings (`total` of its
    scan record): on a cluster with few runs, one large image can otherwise make one part much
    longer than the others. Between parts with equal findings, the part with fewer runs wins, so
    runs with no findings (a clean scan) spread too. A run stays whole, so the two copies of its
    rows after a rollover are in one part (issue 1371)."""
    out: list[list[dict[str, Any]]] = [[] for _ in range(min(parts, len(runs)))]
    findings = [0] * len(out)
    for run in sorted(runs, key=lambda r: (-(r.get("total") or 0), r["commit_key"])):
        i = min(range(len(out)), key=lambda j: (findings[j], len(out[j])))
        out[i].append(run)
        findings[i] += run.get("total") or 0
    return out


def rows_of_hits(
    hits: list[dict[str, Any]], by_key: dict[str, dict[str, Any]], seen: set[str]
) -> Step[list[dict[str, Any]]]:
    """The rows of one batch of `present_raws`. `seen` holds the finding keys of the batches
    before it: the copy of a row in a second backing index is left out."""
    raws: list[dict[str, Any]] = []
    for i, occ in enumerate(hits):
        if not i % PAUSE_EVERY:
            yield
        if occ["finding_key"] in seen:
            continue
        seen.add(occ["finding_key"])
        run = by_key[occ["commit_key"]]
        raws.append(
            {
                "occurrence": occ,
                "present": True,
                "resolved_at": None,
                "first_seen_at": None,
                # a present row's last appearance is the latest run (issue 1294)
                "image_repo": run.get("image_repo"),
                "tag": run.get("tag"),
            }
        )
    return raws


async def first_seen_by_finding(
    client: AsyncOpenSearch,
    cluster_id: str,
    t: datetime,
    *,
    prefix: str = "",
    image_digest: str | None = None,
) -> dict[str, tuple[str, str, str]]:
    """finding_key → (cve_id, image_digest, the earliest time of its rows in the committed runs
    at or before T), for each finding at T, gone ones too: the first seen time of the rebuild.
    The commit keys pin the committed runs: a row of a run with no commit never counts. An
    `image_digest` reads that image only."""
    filters: list[dict[str, Any]] = [{"term": {"cluster_id": cluster_id}}, _lte(t)]
    if image_digest is not None:
        filters.append({"term": {"image_digest": image_digest}})
    try:
        runs = await search_to_exhaustion(
            client,
            index=f"{prefix}javv-scan-events-{cluster_id}-*",
            body={
                "query": {"bool": {"filter": filters}},
                "_source": ["commit_key"],
                "size": _ROW_PAGE,
                "sort": [{"commit_key": "asc"}],
            },
        )
    except NotFoundError:
        return {}
    keys = sorted({r["commit_key"] for r in runs})
    out: dict[str, tuple[str, str, str]] = {}
    for i in range(0, len(keys), _FIRST_SEEN_TERMS):
        after: dict[str, Any] | None = None
        while True:
            composite: dict[str, Any] = {
                "size": _FIRST_SEEN_PAGE,
                "sources": [
                    {"key": {"terms": {"field": "finding_key"}}},
                    {"cve": {"terms": {"field": "vuln_id"}}},
                    {"digest": {"terms": {"field": "image_digest"}}},
                ],
            }
            if after is not None:
                composite["after"] = after
            resp = await client.search(
                index=f"{prefix}javv-finding-occurrences-{cluster_id}-*",
                body={
                    "size": 0,
                    "query": {"terms": {"commit_key": keys[i : i + _FIRST_SEEN_TERMS]}},
                    "aggs": {
                        "k": {
                            "composite": composite,
                            "aggs": {
                                # dates are epoch-ms (< 2^53): a min agg is exact here, as in
                                # the rebuild's own first seen read
                                "first": {
                                    "min": {
                                        "field": "@timestamp",
                                        "format": "strict_date_optional_time",
                                    }
                                }
                            },
                        }
                    },
                },
                params={"ignore_unavailable": "true"},
            )
            agg = (resp.get("aggregations") or {}).get("k")
            if agg is None:
                break
            # up to 50,000 buckets: a step, as the rows (issue 1371)
            await run_cpu(merge_first_seen(out, agg["buckets"]))
            after = agg.get("after_key")
            if after is None or not agg["buckets"]:
                break
    return out


def merge_first_seen(
    out: dict[str, tuple[str, str, str]], buckets: list[dict[str, Any]]
) -> Step[None]:
    """Adds one page of the composite read of `first_seen_by_finding` to `out`."""
    for i, b in enumerate(buckets):
        if not i % PAUSE_EVERY:
            yield
        key = b["key"]["key"]
        seen = b["first"]["value_as_string"]
        # the findings of two batches can overlap: keep the earlier time
        if key not in out or datetime.fromisoformat(seen) < datetime.fromisoformat(out[key][2]):
            out[key] = (b["key"]["cve"], b["key"]["digest"], seen)


async def page_paths(
    client: AsyncOpenSearch,
    cluster_id: str,
    page: list[dict[str, Any]],
    *,
    prefix: str = "",
) -> list[dict[str, Any]]:
    """The rows of a page or of an export with their paths (`locations`), from the row of each
    finding in its latest run. The read takes the rows in batches of `_TERMS_CHUNK`, so an export
    of all present rows fits too. The rows are new dicts: the rows that the reads of a screen
    share stay as they are.

    Only a row with `locations_total` above 0 has paths in the store. A row with 0 has `[]`, and
    a row of a scan that did not report paths has null (INDEX-MAP), so the read leaves the two
    out and gives them the value of the store (issue 1318, review of slice 6). A gone finding
    whose last scan the retention dropped has no run, so the read finds no paths (issue 1429)."""
    paths: dict[tuple[str, str], Any] = {}
    need = [r for r in page if r.get("locations_total") and r["last_scan_run_id"]]
    for i in range(0, len(need), _TERMS_CHUNK):
        # the exact history rows by their `_id`. All images of a scan cycle share one run id, so
        # the finding keys and run ids of a batch also match rows of other scans, and OpenSearch
        # loads each row that matches (issue 1429)
        ids = [
            occurrence_id(r["last_scan_run_id"], r["finding_key"])
            for r in need[i : i + _TERMS_CHUNK]
        ]
        hits = await search_to_exhaustion(
            client,
            index=f"{prefix}javv-finding-occurrences-{cluster_id}-*",
            body={
                "query": {
                    "bool": {
                        "filter": [
                            {"term": {"cluster_id": cluster_id}},
                            {"ids": {"values": ids}},
                        ]
                    }
                },
                "_source": ["finding_key", "scan_run_id", "locations"],
                "size": _ROW_PAGE,
                "sort": [{"finding_key": "asc"}],
            },
            params={"ignore_unavailable": "true"},
        )
        paths |= {(h["finding_key"], h["scan_run_id"]): h.get("locations") for h in hits}

    def _of(r: dict[str, Any]) -> Any:
        total = r.get("locations_total")
        if not total:
            return None if total is None else []
        return paths.get((r["finding_key"], r["last_scan_run_id"]))

    return [dict(r, locations=_of(r)) for r in page]


def group_clock(first: dict[str, tuple[str, str, str]]) -> dict[tuple[str, str], str]:
    """(cve_id, image_digest) → the earliest first seen time of the group, gone findings too:
    the clock of the SLA verdict (`compute_overdue`)."""
    return run_all(group_clock_steps(first))


def group_clock_steps(first: dict[str, tuple[str, str, str]]) -> Step[dict[tuple[str, str], str]]:
    """`group_clock` as a step (`query/cpu.py`)."""
    clock: dict[tuple[str, str], str] = {}
    for i, (cve, digest, seen) in enumerate(first.values()):
        if not i % PAUSE_EVERY:
            yield
        group = (cve, digest)
        if group not in clock or datetime.fromisoformat(seen) < datetime.fromisoformat(
            clock[group]
        ):
            clock[group] = seen
    return clock


def set_first_seen(
    raws: list[dict[str, Any]], first: dict[str, tuple[str, str, str]]
) -> Step[dict[tuple[str, str], str]]:
    """Sets the first seen time of each row from `first_seen_by_finding`, and gives the clock of
    the SLA verdict (`group_clock`). A retention sweep can drop an index between the two reads:
    a row with no entry then keeps its own time, as its earliest row that is still in the
    store."""
    for i, raw in enumerate(raws):
        if not i % PAUSE_EVERY:
            yield
        occ = raw["occurrence"]
        seen = first.get(occ["finding_key"])
        raw["first_seen_at"] = seen[2] if seen else occ["@timestamp"]
    return (yield from group_clock_steps(first))
