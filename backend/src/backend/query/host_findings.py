"""The findings of the hosts (issue 1461): a page, the filter counts and the groups.

One row is one vulnerability in one source package on one host, for one scanner
(`snapshots/host_rows.py`). The two scanners stay apart. `package_count` is the number of installed
packages in a row: a scanner reports one finding for each of them.

Each read gets the hosts in the cluster first (`query/hosts.py`), and then the open rows of these
hosts. OpenSearch filters, sorts and counts.
"""

import asyncio
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import structlog
from opensearchpy import AsyncOpenSearch, NotFoundError

from backend.core.settings import get_settings
from backend.core.step_times import StepTimes
from backend.query.aggs import (
    cap_value_search,
    contains_pattern,
    decode_after,
    encode_after,
    facet_aggregation,
)
from backend.query.hosts import MOST_NAMES, hosts_in_cluster
from backend.query.search import (
    contains_any,
    decode_cursor,
    encode_cursor,
    exclude_pairs,
    search_pit_page,
)
from backend.query.trends import trend_window
from backend.snapshots.host_rows import HOST_FINDINGS_SERIES
from backend.snapshots.periods import OPEN_END
from backend.tenancy.read_path import tenant_query, tenant_search

log = structlog.get_logger()

SORTS = ("severity_rank", "first_seen_at", "cvss", "epss")
GROUP_FIELDS = ("cve_id", "source_package", "host_id", "host_group")
# the fields of a row in an answer. The triage comes with issue 1463, and the times of the row
# (`valid_from`, `valid_to`) are not for a reader
ROW_FIELDS = (
    "finding_key",
    "cluster_id",
    "host_id",
    "host_group",
    "scanner",
    "cve_id",
    "source_package",
    "packages",
    "package_count",
    "severity",
    "severity_canonical",
    "severity_rank",
    "cvss",
    "epss",
    "kev",
    "fixable",
    "fixed_version",
    "present",
    "first_seen_at",
)
# a filter or a filter count -> its field
_FIELD = {"severity": "severity_canonical", "package_name": "packages.name"}
_LISTS = ("severity", "cve_id", "host_id", "host_group", "source_package", "package_name")
_Q_FIELDS = ("cve_id", "host_id", "host_group", "source_package", "packages.name")
# the filter counts of a list with no fixed values. A pick in such a list must not hide its other
# values, so its counts leave out its own filter, as on Findings
SEARCHABLE_FACETS = ("host_id", "host_group", "source_package")
FACET_FIELDS = ("severity", "scanner", "fixable", "kev", *SEARCHABLE_FACETS)
_WALK = "hosts"


@dataclass(frozen=True)
class HostFilters:
    """`None` or an empty list is no filter. A row has one of the values of each list."""

    severity: list[str] | None = None
    scanner: str | None = None
    cve_id: list[str] | None = None
    host_id: list[str] | None = None
    host_group: list[str] | None = None
    source_package: list[str] | None = None
    package_name: list[str] | None = None  # of an installed package
    kev: bool | None = None
    fixable: bool | None = None
    q: str | None = None
    present: bool = True
    new_within_days: int | None = None
    new_within_seconds: int | None = None
    exclude_severity: list[str] | None = None
    exclude_scanner: str | None = None
    exclude_cve_id: list[str] | None = None
    exclude_host_id: list[str] | None = None
    exclude_host_group: list[str] | None = None
    exclude_source_package: list[str] | None = None
    exclude_package_name: list[str] | None = None


HOST_FILTER_PAIRS = (*exclude_pairs(HostFilters), ("new_within_days", "new_within_seconds"))


def _field(name: str) -> str:
    return _FIELD.get(name, name)


def _of_scanners(hosts: Mapping[str, list[str]], filters: HostFilters) -> dict[str, list[str]]:
    """The hosts of the scanners that the filter keeps."""
    return {
        scanner: names
        for scanner, names in hosts.items()
        if filters.scanner in (None, scanner) and scanner != filters.exclude_scanner
    }


def _rows(hosts: Mapping[str, list[str]]) -> list[dict[str, Any]]:
    """The open rows of these hosts."""
    each = [
        {"bool": {"filter": [{"term": {"scanner": s}}, {"terms": {"host_id": names}}]}}
        for s, names in hosts.items()
    ]
    return [
        {"term": {"kind": "finding"}},
        {"term": {"valid_to": OPEN_END}},
        {"bool": {"should": each or [{"match_none": {}}], "minimum_should_match": 1}},
    ]


def _chosen(filters: HostFilters, now: datetime) -> dict[str, Any]:
    """The filters of the user as one query, all but the scanner (`_of_scanners`)."""
    keep: list[dict[str, Any]] = [{"term": {"present": filters.present}}]
    drop: list[dict[str, Any]] = []
    for name in _LISTS:
        if values := getattr(filters, name):
            keep.append({"terms": {_field(name): values}})
        if values := getattr(filters, f"exclude_{name}"):
            drop.append({"terms": {_field(name): values}})
    for name in ("kev", "fixable"):
        if (value := getattr(filters, name)) is not None:
            keep.append({"term": {name: value}})
    if filters.new_within_days is not None or filters.new_within_seconds is not None:
        window = trend_window(filters.new_within_days, filters.new_within_seconds, now)
        keep.append({"range": {"first_seen_at": {"gte": window.gte, "lte": window.lte}}})
    if filters.q is not None:
        keep.append(contains_any(_Q_FIELDS, filters.q))
    return {"bool": {"filter": keep, "must_not": drop}}


def _query(hosts: Mapping[str, list[str]], filters: HostFilters, now: datetime) -> dict[str, Any]:
    return {"bool": {"filter": [*_rows(hosts), _chosen(filters, now)]}}


def build_page_body(
    hosts: Mapping[str, list[str]],
    filters: HostFilters,
    *,
    size: int,
    sort: str,
    order: str,
    now: datetime,
    search_after: list[Any] | None = None,
) -> dict[str, Any]:
    if sort not in SORTS:
        raise ValueError(f"sort must be one of {SORTS}")
    if order not in ("asc", "desc"):
        raise ValueError("order must be asc or desc")
    return {
        "size": size,
        "track_total_hits": True,
        "query": _query(hosts, filters, now),
        "sort": [{sort: {"order": order}}, {"finding_key": {"order": "asc"}}],
        "_source": list(ROW_FIELDS),
        "aggs": {"package_count": {"sum": {"field": "package_count"}}},
        **({} if search_after is None else {"search_after": search_after}),
    }


def build_facets_body(
    hosts: Mapping[str, list[str]],
    filters: HostFilters,
    fields: Iterable[str],
    *,
    now: datetime,
    contains: str | None = None,
) -> dict[str, Any]:
    """The counts of one scanner: `hosts` has one key. The answer has each value and not the top 32,
    because a value can be in the top of one scanner only. `merge_facets` cuts the list. The hosts
    and the source packages of a cluster are its values, so the answer does not grow with the
    findings."""
    search = {} if contains is None else {"include": contains_pattern(contains)}
    aggs: dict[str, Any] = {
        f: {"terms": {"field": _field(f), "size": MOST_NAMES, **search}} for f in fields
    }
    own = {
        f: replace(filters, **{f: None, f"exclude_{f}": None})
        for f in aggs
        if f in SEARCHABLE_FACETS
    }
    freed = {f: under for f, under in own.items() if under != filters}
    if freed:
        loose = replace(filters, **{k: None for f in freed for k in (f, f"exclude_{f}")})
        aggs = {
            f: {"filter": _chosen(freed.get(f, filters), now), "aggs": {"values": agg}}
            for f, agg in aggs.items()
        }
        filters = loose
    return {"size": 0, "query": _query(hosts, filters, now), "aggs": aggs}


def merge_facets(
    answers: Mapping[str, Mapping[str, Any]], fields: Iterable[str]
) -> dict[str, list[dict[str, Any]]]:
    """The aggregations of each scanner -> the values of each field, from the most rows to the
    fewest. `count` adds the scanners, and `by_scanner` keeps them apart."""
    merged: dict[str, list[dict[str, Any]]] = {}
    for field in fields:
        counts: dict[str, dict[str, int]] = defaultdict(dict)
        for scanner, aggregations in answers.items():
            for bucket in facet_aggregation(aggregations[field])["buckets"]:
                value = bucket.get("key_as_string", bucket["key"])
                counts[value][scanner] = bucket["doc_count"]
        merged[field] = sorted(
            ({"key": v, "count": sum(n.values()), "by_scanner": n} for v, n in counts.items()),
            key=lambda row: (-row["count"], row["key"]),
        )
    return merged


def build_groups_body(
    hosts: Mapping[str, list[str]],
    filters: HostFilters,
    *,
    by: str,
    size: int,
    now: datetime,
    after: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if by not in GROUP_FIELDS:
        raise ValueError(f"not groupable (whitelist {GROUP_FIELDS}): {by!r}")
    composite: dict[str, Any] = {"size": size, "sources": [{"key": {"terms": {"field": by}}}]}
    if after is not None:
        composite["after"] = after
    return {
        "size": 0,
        "query": _query(hosts, filters, now),
        "aggs": {
            "groups": {
                "composite": composite,
                "aggs": {
                    "by_scanner": {"terms": {"field": "scanner", "size": 4}},
                    "hosts": {"cardinality": {"field": "host_id"}},
                },
            }
        },
    }


class HostFindings:
    """The three reads of one cluster, for one request. `prefix` isolates index names (tests
    only)."""

    def __init__(
        self, client: AsyncOpenSearch, cluster_id: str, filters: HostFilters, *, prefix: str = ""
    ) -> None:
        self.client = client
        self.cluster_id = cluster_id
        self.filters = filters
        self.prefix = prefix
        self.index = f"{prefix}{HOST_FINDINGS_SERIES}-{cluster_id}"
        self.steps = StepTimes()

    async def _hosts(self) -> dict[str, list[str]]:
        with self.steps.step("hosts"):
            found = await hosts_in_cluster(self.client, self.cluster_id, prefix=self.prefix)
        return _of_scanners(found, self.filters)

    async def _search(self, body: dict[str, Any]) -> dict[str, Any]:
        """The aggregations. `{}` for a cluster with no index (`_open`)."""
        found = await tenant_search(
            self.client, index=f"{self.index}-*", cluster_id=self.cluster_id, body=body
        )
        return found.get("aggregations", {})

    async def _open(self) -> str | None:
        """The PIT of a new walk. The first scan of a host makes the index. A cluster with cycles
        in which nobody scanned a host has names of hosts, and no index."""
        keep_alive = get_settings().search_pit_keep_alive
        with self.steps.step("open"):
            try:
                opened = await self.client.create_pit(
                    index=self.index, params={"keep_alive": keep_alive}
                )
            except NotFoundError:
                return None
        return opened["pit_id"]

    def _log(self, read: str, hosts: Mapping[str, list[str]], **size: int) -> None:
        names = {name for of_scanner in hosts.values() for name in of_scanner}
        log.info(
            "host read",
            read=read,
            cluster_id=self.cluster_id,
            hosts=len(names),
            **size,
            **self.steps.fields(),
        )

    async def page(
        self, *, size: int, sort: str, order: str, cursor: str | None, keep_open: bool
    ) -> dict[str, Any]:
        """`{data, next_cursor, total, package_count}`. The rows of a walk do not change. But a host
        that leaves the cluster during the walk also leaves its next pages."""
        pit_id, after, now = "", None, datetime.now(UTC)
        if cursor is not None:
            pit_id, after, sort, order, _, started = decode_cursor(cursor, walk=_WALK)
            now = started or now
        hosts = await self._hosts()
        # a body that is not valid must not leave a PIT open, so this comes first
        body = build_page_body(
            hosts, self.filters, size=size, sort=sort, order=order, now=now, search_after=after
        )
        if cursor is None:
            opened = await self._open() if hosts else None
            if opened is None:
                self._log("page", hosts, rows=0)
                total = {"value": 0, "relation": "eq"}
                return {"data": [], "next_cursor": None, "total": total, "package_count": 0}
            pit_id = opened
        with self.steps.step("search"):
            found, more = await search_pit_page(
                self.client,
                pit_id,
                tenant_query(self.cluster_id, body),
                read=_WALK,
                cluster_id=self.cluster_id,
                opened_here=cursor is None,
                keep_open=keep_open,
            )
        hits, total = found["hits"]["hits"], found["hits"]["total"]
        next_cursor = None
        if more:
            next_cursor = encode_cursor(
                pit_id=pit_id,
                search_after=hits[-1]["sort"],
                sort=sort,
                order=order,
                now=now,
                walk=_WALK,
            )
        self._log("page", hosts, rows=total["value"])
        return {
            "data": [hit["_source"] for hit in hits],
            "next_cursor": next_cursor,
            "total": total,
            "package_count": int(found["aggregations"]["package_count"]["value"]),
        }

    async def facets(
        self, *, fields: list[str] | None = None, contains: str | None = None
    ) -> dict[str, Any]:
        """`{facets}`, and `more` for a value search. One search for each scanner, at one time: with
        1,000 hosts, one search for the two took 4 times as long (issue 1461)."""
        chosen = list(FACET_FIELDS) if fields is None else fields
        if bad := [f for f in chosen if f not in FACET_FIELDS]:
            raise ValueError(f"not facetable (whitelist {FACET_FIELDS}): {bad}")
        if contains is not None and (len(chosen) != 1 or chosen[0] not in SEARCHABLE_FACETS):
            raise ValueError(f"contains needs exactly one field of {SEARCHABLE_FACETS}")
        now, hosts = datetime.now(UTC), await self._hosts()
        with self.steps.step("search"):
            answers = await asyncio.gather(
                *(
                    self._search(
                        build_facets_body(
                            {scanner: names}, self.filters, chosen, now=now, contains=contains
                        )
                    )
                    for scanner, names in hosts.items()
                )
            )
        found = {s: answer for s, answer in zip(hosts, answers, strict=True) if answer}
        merged = merge_facets(found, chosen)
        capped = {field: cap_value_search(values) for field, values in merged.items()}
        self._log("facets", hosts, values=sum(len(values) for values in merged.values()))
        out: dict[str, Any] = {"facets": {field: shown for field, (shown, _) in capped.items()}}
        if contains is not None:
            out["more"] = capped[chosen[0]][1]
        return out

    async def groups(self, *, by: str, size: int, cursor: str | None) -> dict[str, Any]:
        """`{data, next_cursor}`. `hosts` is the number of hosts of a group."""
        after = decode_after(cursor) if cursor else None
        hosts = await self._hosts()
        body = build_groups_body(
            hosts, self.filters, by=by, size=size, now=datetime.now(UTC), after=after
        )
        with self.steps.step("search"):
            groups = (await self._search(body)).get("groups", {"buckets": []})
        data = [
            {
                "key": bucket["key"]["key"],
                "count": bucket["doc_count"],
                "by_scanner": {s["key"]: s["doc_count"] for s in bucket["by_scanner"]["buckets"]},
                "hosts": bucket["hosts"]["value"],
            }
            for bucket in groups["buckets"]
        ]
        self._log("groups", hosts, groups=len(data))
        # a full page can have more groups after it. A short page is the end
        more = len(data) == size
        return {"data": data, "next_cursor": encode_after(groups["after_key"]) if more else None}
