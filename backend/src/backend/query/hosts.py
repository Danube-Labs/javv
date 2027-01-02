"""The hosts in a cluster (issue 1461).

A host that left the cluster keeps its rows with `present: true`, and no job writes them. So each
read of the hosts first gets the names of the hosts in the cluster, and then takes their rows only.
When the host comes back, its findings and their triage are there again.

Each scanner has its own list: the hosts of its newest complete scan cycle, and each host with a
later scan. A host of that cycle that nobody scanned is in the cluster too, with its last scan. The
scan records hold this (`javv-host-scans`, docs/engineering/INDEX-MAP.md).

At a past time T, the newest complete cycle is the newest one that ended up to T, and a later scan
counts from its own time. The records have the time of the scan, as the rows do.

A host can have two records that count, one of that cycle and one of a later scan. `newest` gives
one of them: the values of a host now.
"""

import asyncio
from collections.abc import Mapping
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
_PAGE = 10_000  # the most documents that OpenSearch gives in one answer
_SCANNED = {"term": {"state": "scanned"}}
# of two records in one cycle (docs/engineering/INDEX-MAP.md), a scan counts more than no scan, and
# `scanned` is the last state in the order of the words
_NEWEST = [{"scan_order": "desc"}, {"state": "desc"}, {"ingested_at": "desc"}]
_RECORD = ["@timestamp", "host_id", "state", "reason", "applied"]
_RECORD += ["host_group", "os", "kernel", "restart_needed"]
# a late scan changed no finding, because a newer one came before it
_LATE = {"term": {"applied": False}}


async def hosts_in_cluster(
    client: AsyncOpenSearch, cluster_id: str, t: datetime | None = None, *, prefix: str = ""
) -> dict[str, list[str]]:
    """The `host_id` of each host, for each scanner: now, or at the past time `t`. A scanner with
    no host is not a key."""
    return await HostRecords(client, cluster_id, t, prefix=prefix).names()


class HostRecords:
    """The scan records of one cluster, for one request: now, or up to the past time `t`."""

    def __init__(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime | None = None,
        *,
        prefix: str = "",
    ) -> None:
        self.client = client
        self.cluster_id = cluster_id
        self.index = f"{prefix}{HOST_SCANS_SERIES}-{cluster_id}-*"
        self.until = [] if t is None else [{"range": {"@timestamp": {"lte": t.isoformat()}}}]
        # the records that put a host into the cluster, after `names`
        self.here: dict[str, Any] = {"match_none": {}}

    async def search(self, body: dict[str, Any], **params: str) -> dict[str, Any]:
        # with a shard missing, the answer looks like hosts that left
        return await tenant_search(
            self.client,
            index=self.index,
            cluster_id=self.cluster_id,
            body=body,
            params=ALL_SHARDS | params,
        )

    async def _by_scanner(
        self, query: dict[str, Any], name: str, agg: dict[str, Any]
    ) -> dict[str, Any]:
        scanners = {"terms": {"field": "scanner", "size": _SCANNERS}, "aggs": {name: agg}}
        found = await self.search({"size": 0, "query": query, "aggs": {"scanners": scanners}})
        # a cluster with no scan of a host has no index, and the answer no aggregation
        buckets = found.get("aggregations", {}).get("scanners", {"buckets": []})["buckets"]
        return {bucket["key"]: bucket[name] for bucket in buckets}

    async def names(self) -> dict[str, list[str]]:
        """Each host in the cluster, by scanner. It comes before `newest`."""
        # `top_hits` gives the exact number. A `max` gives a float64, and a `scan_order` can be
        # larger
        newest = {"size": 1, "sort": [{"scan_order": "desc"}], "_source": ["scan_order"]}
        ended = {"bool": {"filter": [{"term": {"kind": "run"}}, *self.until]}}
        cycles = {
            scanner: hit["hits"]["hits"][0]["_source"]["scan_order"]
            for scanner, hit in (await self._by_scanner(ended, "run", {"top_hits": newest})).items()
        }

        def of(scanner: str, scan_order: dict[str, Any]) -> dict[str, Any]:
            return {"bool": {"filter": [{"term": {"scanner": scanner}}, scan_order]}}

        # no time limit here. A second scan of a host in this cycle replaces its record, so the
        # record has the later time. The host was in the cluster before that scan
        newest_cycle = [of(s, {"term": {"scan_order": order}}) for s, order in cycles.items()]
        older = [of(s, {"range": {"scan_order": {"lt": order}}}) for s, order in cycles.items()]
        # before the end of the first cycle of a scanner, its scans are all that JAVV knows
        later_scan = {"bool": {"filter": [_SCANNED, *self.until], "must_not": older}}
        self.here = {
            "bool": {
                "filter": [{"term": {"kind": "host"}}],
                "should": [*newest_cycle, later_scan],
                "minimum_should_match": 1,
            }
        }
        each = {"terms": {"field": "host_id", "size": MOST_NAMES}}
        hosts = await self._by_scanner(self.here, "hosts", each)
        return {
            scanner: sorted(bucket["key"] for bucket in names["buckets"])
            for scanner, names in hosts.items()
        }

    async def newest(self, hosts: Mapping[str, list[str]]) -> dict[str, dict[str, Any]]:
        """scanner -> host -> its newest record of the ones that put it into the cluster."""
        return await self._one_for_each(hosts, [self.here])

    async def last_scans(self, hosts: Mapping[str, list[str]]) -> dict[str, dict[str, Any]]:
        """scanner -> host -> the record of its last scan whose findings count, also of an old
        cycle."""
        scans = [{"term": {"kind": "host"}}, _SCANNED, *self.until]
        return await self._one_for_each(hosts, [*scans, {"bool": {"must_not": [_LATE]}}])

    async def _one_for_each(
        self, hosts: Mapping[str, list[str]], of: list[dict[str, Any]]
    ) -> dict[str, dict[str, Any]]:
        """One search for each scanner, and for each 10,000 of its hosts. An aggregation with one
        hit for each host took 3 times as long (issue 1461)."""
        parts = [
            (scanner, names[start : start + _PAGE])
            for scanner, names in hosts.items()
            for start in range(0, len(names), _PAGE)
        ]

        async def read(scanner: str, names: list[str]) -> list[dict[str, Any]]:
            mine = [{"term": {"scanner": scanner}}, {"terms": {"host_id": names}}]
            body = {
                "size": len(names),
                "track_total_hits": False,
                "query": {"bool": {"filter": [*mine, *of]}},
                "collapse": {"field": "host_id"},
                "sort": _NEWEST,
                "_source": _RECORD,
            }
            found = await self.search(body, filter_path="hits.hits._source")
            return [hit["_source"] for hit in found.get("hits", {}).get("hits", [])]

        records: dict[str, dict[str, Any]] = {scanner: {} for scanner in hosts}
        answers = await asyncio.gather(*(read(*part) for part in parts))
        for (scanner, _), found in zip(parts, answers, strict=True):
            records[scanner] |= {record["host_id"]: record for record in found}
        return records
