"""The present rows of a cluster at a past T, without the rebuild of its history (issue 1318).

A scan writes the full list of its image, so the present rows at T are the rows of the latest
committed run of each image at T (R-CATALOG, D39): one `terms` filter on their commit keys. The
rebuild of `query/as_of_t.py` reads the whole history for each finding instead, so its time grows
with the history; the time here grows with the present rows.

The SLA verdict needs the first seen time of each CVE in each image over all rows at T, gone rows
too (`sla/overdue.py`). One composite read gives it from the rows of the committed runs at or
before T, without the rows themselves.
"""

from datetime import datetime
from typing import Any

from opensearchpy import AsyncOpenSearch, NotFoundError

from backend.query.paging import search_to_exhaustion
from backend.query.pit import _ROW_PAGE, _TERMS_CHUNK, _lte

# the first seen read walks a composite once for each batch of commit keys, so it takes big
# batches: the default `index.max_terms_count` of OpenSearch, and pages below the default
# `search.max_buckets` (65,535)
_FIRST_SEEN_TERMS = 65_536
_FIRST_SEEN_PAGE = 10_000


async def present_raws(
    client: AsyncOpenSearch,
    cluster_id: str,
    runs: list[dict[str, Any]],
    *,
    prefix: str = "",
) -> list[dict[str, Any]]:
    """The rows of `runs` (the latest committed run of each image at T), in the shape of the
    rebuild's rows. Each row is present. A retry after a rollover can write one row into two
    backing indices with the same `_id`: the read keeps one."""
    by_key = {r["commit_key"]: r for r in runs}
    keys = sorted(by_key)
    raws: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i in range(0, len(keys), _TERMS_CHUNK):
        hits = await search_to_exhaustion(
            client,
            index=f"{prefix}javv-finding-occurrences-{cluster_id}-*",
            body={
                "query": {"terms": {"commit_key": keys[i : i + _TERMS_CHUNK]}},
                # up to 64 paths for each finding: no read of the counts shows them
                "_source": {"excludes": ["locations"]},
                "size": _ROW_PAGE,
                # one latest run per image, so a finding_key is unique, except for the copy in a
                # second backing index, which has the same sort value
                "sort": [{"finding_key": "asc"}],
            },
            params={"ignore_unavailable": "true"},
        )
        for occ in hits:
            if occ["finding_key"] in seen:
                continue
            seen.add(occ["finding_key"])
            run = by_key[occ["commit_key"]]
            raws.append(
                {
                    "occurrence": occ,
                    "present": True,
                    "resolved_at": None,
                    # the first seen time of each finding is not read here: the counts do not
                    # show it, and the SLA verdict uses the clock of its CVE and image
                    "first_seen_at": None,
                    # a present row's last appearance is the latest run (issue 1294)
                    "image_repo": run.get("image_repo"),
                    "tag": run.get("tag"),
                }
            )
    return raws


async def first_seen_by_cve_image(
    client: AsyncOpenSearch,
    cluster_id: str,
    t: datetime,
    *,
    prefix: str = "",
) -> dict[tuple[str, str], str]:
    """(cve_id, image_digest) → the earliest time of a row of a committed run at or before T,
    for each scanner and each finding, gone ones too. This is the clock of the SLA verdict
    (`compute_overdue`), the same value as the earliest first seen time of the group in the
    rebuild. The commit keys pin the committed runs: a row of a run with no commit never counts."""
    try:
        runs = await search_to_exhaustion(
            client,
            index=f"{prefix}javv-scan-events-{cluster_id}-*",
            body={
                "query": {"bool": {"filter": [{"term": {"cluster_id": cluster_id}}, _lte(t)]}},
                "_source": ["commit_key"],
                "size": _ROW_PAGE,
                "sort": [{"commit_key": "asc"}],
            },
        )
    except NotFoundError:
        return {}
    keys = sorted({r["commit_key"] for r in runs})
    clock: dict[tuple[str, str], str] = {}
    for i in range(0, len(keys), _FIRST_SEEN_TERMS):
        after: dict[str, Any] | None = None
        while True:
            composite: dict[str, Any] = {
                "size": _FIRST_SEEN_PAGE,
                "sources": [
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
            for b in agg["buckets"]:
                group = (b["key"]["cve"], b["key"]["digest"])
                seen = b["first"]["value_as_string"]
                # the groups of two batches can overlap: keep the earlier time
                if group not in clock or datetime.fromisoformat(seen) < datetime.fromisoformat(
                    clock[group]
                ):
                    clock[group] = seen
            after = agg.get("after_key")
            if after is None or not agg["buckets"]:
                break
    return clock
