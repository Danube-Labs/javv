"""The hosts in a cluster (issue 1461).

A host that left the cluster keeps its rows with `present: true`, and no job writes them. So each
read of the hosts first gets the names of the hosts in the cluster, and then takes their rows only.
When the host comes back, its findings and their triage are there again.

Each scanner has its own list: the hosts of its newest complete scan cycle, and each host with a
later scan. A host of that cycle that nobody scanned is in the cluster too, with its last scan. The
scan records hold this (`javv-host-scans`, docs/engineering/INDEX-MAP.md).

At a past time T, the newest complete cycle is the newest one that ended up to T, and a later scan
counts from its own time. The records have the time of the scan, as the rows do.
"""

from datetime import datetime
from typing import Any

from opensearchpy import AsyncOpenSearch

from backend.snapshots.host_rows import HOST_SCANS_SERIES
from backend.snapshots.period_sync import ALL_SHARDS
from backend.tenancy.read_path import tenant_search

# The most values that OpenSearch takes in one `terms` filter. The hosts of all scanners together
# must be fewer (`search.max_buckets`): else OpenSearch refuses the read, and no host is missing in
# silence
MOST_NAMES = 65_536
_SCANNERS = 4


async def hosts_in_cluster(
    client: AsyncOpenSearch, cluster_id: str, t: datetime | None = None, *, prefix: str = ""
) -> dict[str, list[str]]:
    """The `host_id` of each host, for each scanner: now, or at the past time `t`. A scanner with
    no host is not a key."""
    until = [] if t is None else [{"range": {"@timestamp": {"lte": t.isoformat()}}}]

    async def by_scanner(query: dict[str, Any], name: str, agg: dict[str, Any]) -> dict[str, Any]:
        found = await tenant_search(
            client,
            index=f"{prefix}{HOST_SCANS_SERIES}-{cluster_id}-*",
            cluster_id=cluster_id,
            body={
                "size": 0,
                "query": {"bool": query},
                "aggs": {
                    "scanners": {
                        "terms": {"field": "scanner", "size": _SCANNERS},
                        "aggs": {name: agg},
                    }
                },
            },
            # with a shard missing, the answer looks like hosts that left
            params=ALL_SHARDS,
        )
        # a cluster with no scan of a host has no index, and the answer no aggregation
        scanners = found.get("aggregations", {}).get("scanners", {"buckets": []})
        return {bucket["key"]: bucket[name] for bucket in scanners["buckets"]}

    # `top_hits` gives the exact number. A `max` gives a float64, and a `scan_order` can be larger
    newest = {"size": 1, "sort": [{"scan_order": "desc"}], "_source": ["scan_order"]}
    cycles = {
        scanner: hit["hits"]["hits"][0]["_source"]["scan_order"]
        for scanner, hit in (
            await by_scanner(
                {"filter": [{"term": {"kind": "run"}}, *until]}, "run", {"top_hits": newest}
            )
        ).items()
    }

    def of(scanner: str, scan_order: dict[str, Any]) -> dict[str, Any]:
        return {"bool": {"filter": [{"term": {"scanner": scanner}}, scan_order]}}

    # no time limit here. A second scan of a host in this cycle replaces its record, so the record
    # has the later time. The host was in the cluster before that scan
    newest_cycle = [of(s, {"term": {"scan_order": order}}) for s, order in cycles.items()]
    older = [of(s, {"range": {"scan_order": {"lt": order}}}) for s, order in cycles.items()]
    # before the end of the first cycle of a scanner, its scans are all that JAVV knows
    later_scan = {"bool": {"filter": [{"term": {"state": "scanned"}}, *until], "must_not": older}}
    here = [*newest_cycle, later_scan]
    hosts = await by_scanner(
        {"filter": [{"term": {"kind": "host"}}], "should": here, "minimum_should_match": 1},
        "hosts",
        {"terms": {"field": "host_id", "size": MOST_NAMES}},
    )
    return {
        scanner: sorted(bucket["key"] for bucket in names["buckets"])
        for scanner, names in hosts.items()
    }
