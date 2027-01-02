"""The findings of the hosts (issue 1461): a page, the filter counts, the groups and the top hosts,
now and at a past time T.

One row is one vulnerability in one source package on one host, for one scanner
(`snapshots/host_rows.py`). The two scanners stay apart. `package_count` is the number of installed
packages in a row: a scanner reports one finding for each of them.

Each read gets the hosts in the cluster first (`query/hosts.py`). Then it takes the rows of these
hosts: the open rows, or the rows that count at T. OpenSearch filters, sorts and counts.

A read at T takes all its searches from one point in time (PIT). A push in work writes the copies of
the old values before it updates the open rows. Between the two, a finding has two rows at T. So the
read leaves out each open row that has such a copy. After the time of the push, the open row is the
only one, and a read can show a part of the changes. The read of now does that too.
"""

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator, Collection, Iterable, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import structlog
from opensearchpy import AsyncOpenSearch, NotFoundError, TransportError

from backend.core.metrics import HOST_PAST_TIME_REFUSED
from backend.core.settings import get_settings
from backend.core.step_times import StepTimes
from backend.query.aggs import (
    SEVERITY_BUCKETS,
    TOP_IMAGES_RANK,
    TOP_IMAGES_SIZE,
    cap_value_search,
    contains_pattern,
    decode_after,
    encode_after,
    facet_aggregation,
    severity_buckets,
)
from backend.query.hosts import MOST_NAMES, hosts_in_cluster
from backend.query.search import (
    ReadRefused,
    contains_any,
    decode_cursor,
    encode_cursor,
    exclude_pairs,
    pit_errors,
    search_pit_page,
)
from backend.query.trends import trend_window
from backend.snapshots.host_rows import HOST_FINDINGS_SERIES
from backend.snapshots.periods import OPEN_END, valid_at
from backend.tenancy.read_path import tenant_query, tenant_search

log = structlog.get_logger()

SORTS = ("severity_rank", "first_seen_at", "cvss", "epss")
# an old EPSS value is not in the rows (`snapshots/host_rows.py`)
PAST_SORTS = tuple(sort for sort in SORTS if sort != "epss")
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
# the most copies of pushes in work. At one time, a finding has one copy, so this is also the number
# of their findings. OpenSearch fails a search that gives more values (`search.max_buckets`)
MOST_COPIES = 65_535
# the same rank and the same length as the Riskiest images
TOP_HOSTS_SIZE = TOP_IMAGES_SIZE
_RANK = {
    bucket: {"term": {"severity_canonical": severity}}
    for severity, bucket in SEVERITY_BUCKETS.items()
    if bucket in TOP_IMAGES_RANK
}
_WALK = "hosts"
_IS_OPEN = {"term": {"valid_to": OPEN_END}}


class TooManyInWork(ReadRefused):
    """The pushes in work have more copies than one filter of OpenSearch takes. Without the filter,
    the read counts findings two times."""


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


def of_scanners(hosts: Mapping[str, list[str]], filters: HostFilters) -> dict[str, list[str]]:
    """The hosts of the scanners that the filter keeps."""
    return {
        scanner: names
        for scanner, names in hosts.items()
        if filters.scanner in (None, scanner) and scanner != filters.exclude_scanner
    }


def only_hosts(hosts: Mapping[str, list[str]], names: Collection[str]) -> dict[str, list[str]]:
    """`hosts` with these names only. A scanner with none of them is not a key."""
    keep = set(names)
    some = {scanner: [name for name in mine if name in keep] for scanner, mine in hosts.items()}
    return {scanner: mine for scanner, mine in some.items() if mine}


def _of_hosts(
    hosts: Mapping[str, list[str]], more: Mapping[str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    """The documents of these hosts. `more` is one more clause for each scanner."""
    each = [
        {
            "bool": {
                "filter": [
                    {"term": {"scanner": scanner}},
                    {"terms": {"host_id": names}},
                    *([] if more is None else [more[scanner]]),
                ]
            }
        }
        for scanner, names in hosts.items()
    ]
    return {"bool": {"should": each or [{"match_none": {}}], "minimum_should_match": 1}}


def _rows(
    hosts: Mapping[str, list[str]], t: datetime | None = None, copied: Collection[str] = ()
) -> list[dict[str, Any]]:
    """The clauses of the rows of these hosts: the open ones, or the ones that count at `t`.
    `copied` are the findings with a copy for `t`, so their open rows do not count."""
    rows = [
        {"term": {"kind": "finding"}},
        *([_IS_OPEN] if t is None else valid_at(t)),
        _of_hosts(hosts),
    ]
    if copied:
        two_rows = {"bool": {"filter": [_IS_OPEN, {"terms": {"finding_key": list(copied)}}]}}
        rows.append({"bool": {"must_not": [two_rows]}})
    return rows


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


def _query(rows: list[dict[str, Any]], filters: HostFilters, now: datetime) -> dict[str, Any]:
    return {"bool": {"filter": [*rows, _chosen(filters, now)]}}


def build_page_body(
    rows: list[dict[str, Any]],
    filters: HostFilters,
    *,
    size: int,
    sort: str,
    order: str,
    now: datetime,
    search_after: list[Any] | None = None,
) -> dict[str, Any]:
    return {
        "size": size,
        "track_total_hits": True,
        "query": _query(rows, filters, now),
        "sort": [{sort: {"order": order}}, {"finding_key": {"order": "asc"}}],
        "_source": list(ROW_FIELDS),
        "aggs": {"package_count": {"sum": {"field": "package_count"}}},
        **({} if search_after is None else {"search_after": search_after}),
    }


def build_facets_body(
    rows: list[dict[str, Any]],
    filters: HostFilters,
    fields: Iterable[str],
    *,
    now: datetime,
    contains: str | None = None,
) -> dict[str, Any]:
    """The counts of one scanner: `rows` are the ones of its hosts. The answer has each value and
    not the top 32, because a value can be in the top of one scanner only. `merge_facets` cuts the
    list. The hosts and the source packages of a cluster are its values, so the answer does not
    grow with the findings."""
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
    return {"size": 0, "query": _query(rows, filters, now), "aggs": aggs}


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
    rows: list[dict[str, Any]],
    filters: HostFilters,
    *,
    by: str,
    size: int,
    now: datetime,
    after: dict[str, Any] | None = None,
) -> dict[str, Any]:
    composite: dict[str, Any] = {"size": size, "sources": [{"key": {"terms": {"field": by}}}]}
    if after is not None:
        composite["after"] = after
    return {
        "size": 0,
        "query": _query(rows, filters, now),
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


def build_rank_body(
    rows: list[dict[str, Any]],
    filters: HostFilters,
    *,
    size: int,
    hosts: int,
    now: datetime,
    order: str = "desc",
) -> dict[str, Any]:
    """The names of `size` hosts by their critical, then high, medium and low findings. The findings
    of the two scanners count together for the order only. OpenSearch can divide the search into
    parts, and each part then keeps its own top hosts only. With `shard_size` for all `hosts`, no
    part leaves one out, so the order is exact. One pass over the index took 2 times as long."""
    by = [*({bucket: order} for bucket in _RANK), {"_key": "asc"}]
    return {
        "size": 0,
        "query": _query(rows, filters, now),
        "aggs": {
            "hosts": {
                "terms": {"field": "host_id", "size": size, "shard_size": hosts, "order": by},
                "aggs": {bucket: {"filter": clause} for bucket, clause in _RANK.items()},
            }
        },
    }


def build_counts_body(
    rows: list[dict[str, Any]], filters: HostFilters, *, hosts: int, now: datetime
) -> dict[str, Any]:
    """The counts of each host, for each scanner."""
    counts = {
        "severity": {"terms": {"field": "severity_canonical", "size": len(SEVERITY_BUCKETS)}},
        "fixable": {"filter": {"term": {"fixable": True}}},
        "package_count": {"sum": {"field": "package_count"}},
    }
    by_scanner = {"terms": {"field": "scanner", "size": 4}, "aggs": counts}
    return {
        "size": 0,
        "query": _query(rows, filters, now),
        "aggs": {
            "hosts": {
                "terms": {"field": "host_id", "size": hosts},
                "aggs": {"by_scanner": by_scanner},
            }
        },
    }


def host_counts(by_severity: dict[str, int], fixable: int, package_count: int) -> dict[str, int]:
    total = sum(by_severity.values())
    return {
        **severity_buckets(by_severity),
        "total": total,
        "fixable": fixable,
        "package_count": package_count,
    }


class HostFindings:
    """The reads of one cluster, for one request: now, or at the past time `t`. `prefix` isolates
    index names (tests only)."""

    def __init__(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        filters: HostFilters,
        t: datetime | None = None,
        *,
        prefix: str = "",
    ) -> None:
        new_in_range = (filters.new_within_days, filters.new_within_seconds) != (None, None)
        if t is not None and new_in_range:  # as on Findings
            raise ValueError("new in range is not available for a past as_of")
        self.client = client
        self.cluster_id = cluster_id
        self.filters = filters
        self.t = t
        self.prefix = prefix
        self.index = f"{prefix}{HOST_FINDINGS_SERIES}-{cluster_id}"
        # a cursor belongs to its time: a page at another time has other rows
        self.walk = _WALK if t is None else f"{_WALK} {t.astimezone(UTC).isoformat()}"
        self.now = datetime.now(UTC)
        self.steps = StepTimes()
        self.in_work = 0  # the hosts with a push in work
        self.copied: list[str] = []  # the findings with a copy for `t` from these pushes

    async def _hosts(self) -> dict[str, list[str]]:
        with self.steps.step("hosts"):
            found = await hosts_in_cluster(self.client, self.cluster_id, self.t, prefix=self.prefix)
        return of_scanners(found, self.filters)

    def _rows(self, hosts: Mapping[str, list[str]]) -> list[dict[str, Any]]:
        return _rows(hosts, self.t, self.copied)

    async def _search(
        self, body: dict[str, Any], pit_id: str | None, **params: str
    ) -> dict[str, Any]:
        """The aggregations. `{}` for a cluster with no index (`_open`)."""
        if pit_id is not None:
            found = await self._search_pit(body, pit_id, **params)
        else:
            found = await tenant_search(
                self.client,
                index=f"{self.index}-*",
                cluster_id=self.cluster_id,
                body=body,
                params=params,
            )
        return found.get("aggregations", {})

    async def _search_pit(self, body: dict[str, Any], pit_id: str, **params: str) -> dict[str, Any]:
        pit = {"id": pit_id, "keep_alive": get_settings().search_pit_keep_alive}
        body = tenant_query(self.cluster_id, body) | {"pit": pit}
        return await self.client.search(body=body, params=params)

    async def _ranked(
        self,
        hosts: Mapping[str, list[str]],
        pit_id: str | None,
        *,
        size: int | None = None,
        order: str = "desc",
    ) -> list[str]:
        """The names of the hosts with a finding, in their order (`build_rank_body`). With no
        `size`, all of them."""
        names = len({name for of_scanner in hosts.values() for name in of_scanner})
        if not names:
            return []
        body = build_rank_body(
            self._rows(hosts),
            self.filters,
            size=names if size is None else min(size, names),
            hosts=names,
            now=self.now,
            order=order,
        )
        only = "aggregations.hosts.buckets.key"  # with 1,000 hosts, the counts are 4 times as large
        with self.steps.step("order"):
            found = await self._search(body, pit_id, filter_path=only)
        return [bucket["key"] for bucket in found.get("hosts", {}).get("buckets", [])]

    async def _counts(
        self, hosts: Mapping[str, list[str]], pit_id: str | None
    ) -> dict[str, dict[str, dict[str, int]]]:
        """host -> scanner -> its counts. A host with no finding of a scanner has no entry."""
        names = {name for of_scanner in hosts.values() for name in of_scanner}
        if not names:
            return {}
        body = build_counts_body(self._rows(hosts), self.filters, hosts=len(names), now=self.now)
        with self.steps.step("counts"):
            found = await self._search(body, pit_id)
        return {
            host["key"]: {
                scanner["key"]: host_counts(
                    {s["key"]: s["doc_count"] for s in scanner["severity"]["buckets"]},
                    scanner["fixable"]["doc_count"],
                    int(scanner["package_count"]["value"]),
                )
                for scanner in host["by_scanner"]["buckets"]
            }
            for host in found.get("hosts", {}).get("buckets", [])
        }

    async def _open(self) -> str | None:
        """A new PIT. The first scan of a host makes the index. A cluster with cycles in which
        nobody scanned a host has names of hosts, and no index."""
        keep_alive = get_settings().search_pit_keep_alive
        with self.steps.step("open"):
            try:
                opened = await self.client.create_pit(
                    index=self.index, params={"keep_alive": keep_alive}
                )
            except NotFoundError:
                return None
        return opened["pit_id"]

    @asynccontextmanager
    async def _view(
        self, hosts: Mapping[str, list[str]], *, searches: int = 1
    ) -> AsyncIterator[str | None]:
        """The PIT of a read that is no walk. One search of now sees the rows of one moment without
        it. A read at a past time has more searches, and so has a read of now with an order and
        its counts (`searches`): a push between the two must not change the rows."""
        needed = bool(hosts) and (self.t is not None or searches > 1)
        pit_id = await self._open() if needed else None
        if pit_id is None:
            yield None
            return
        try:
            await self._find_copied(pit_id, hosts)
            yield pit_id
        finally:
            with suppress(TransportError):  # it ends by itself after its `keep_alive`
                await self.client.delete_pit(body={"pit_id": [pit_id]})

    async def _find_copied(self, pit_id: str, hosts: Mapping[str, list[str]]) -> None:
        """Sets `copied`. A push in work has a mark in the state row of its host and scanner: the
        earliest time that its copies end. When a copy counts at T, the open row is a second row of
        the finding. So one time for all marks of a scanner does no harm: it can only find more of
        these copies. The list is for all hosts of the read, also with a filter on `host_id`: the
        filter counts of the hosts leave out that filter."""
        if self.t is None:
            return
        with self.steps.step("in_work"):
            in_work = [
                {"term": {"kind": "state"}},
                {"exists": {"field": "in_work_from"}},
                _of_hosts(hosts),
            ]
            of_scanner = {
                "hosts": {"terms": {"field": "host_id", "size": MOST_NAMES}},
                "earliest": {"min": {"field": "in_work_from"}},
            }
            scanners = {"terms": {"field": "scanner", "size": len(hosts)}, "aggs": of_scanner}
            marks = {
                "size": 0,
                "query": {"bool": {"filter": in_work}},
                "aggs": {"scanners": scanners},
            }
            found = (await self._search_pit(marks, pit_id))["aggregations"]["scanners"]["buckets"]
            marked = {b["key"]: [h["key"] for h in b["hosts"]["buckets"]] for b in found}
            self.in_work = len({name for names in marked.values() for name in names})
            if not marked:
                return
            ends = {
                b["key"]: {"range": {"valid_to": {"gte": b["earliest"]["value_as_string"]}}}
                for b in found
            }
            copies = [{"term": {"kind": "finding"}}, *valid_at(self.t), _of_hosts(marked, ends)]
            # `map` takes the keys from the copies. By default, OpenSearch first makes a table of
            # all keys of the index, again after each push. Pages of hits took 6 times as long
            keys = {"field": "finding_key", "size": MOST_COPIES, "execution_hint": "map"}
            body = {
                "size": 0,
                "track_total_hits": MOST_COPIES + 1,
                "query": {"bool": {"filter": copies, "must_not": [_IS_OPEN]}},
                "aggs": {"keys": {"terms": keys}},
            }
            answer = await self._search_pit(body, pit_id)
            if answer["hits"]["total"]["value"] > MOST_COPIES:
                self._refuse()
            self.copied = [bucket["key"] for bucket in answer["aggregations"]["keys"]["buckets"]]

    def _refuse(self) -> None:
        HOST_PAST_TIME_REFUSED.inc()
        log.warning(
            "past-time read of hosts refused",
            cluster_id=self.cluster_id,
            in_work=self.in_work,
            most_copies=MOST_COPIES,
        )
        raise TooManyInWork("too many scans of hosts are in work, so do the request again later")

    def _log(self, read: str, hosts: Mapping[str, list[str]], **size: int) -> None:
        names = {name for of_scanner in hosts.values() for name in of_scanner}
        fields: dict[str, Any] = {"cluster_id": self.cluster_id, "hosts": len(names), **size}
        if self.t is None:
            log.info("host read", read=read, **fields, **self.steps.fields())
            return
        log.info(
            "past-time read",
            read=f"host_{read}",
            as_of=self.t.isoformat(),
            **fields,
            in_work=self.in_work,
            copies=len(self.copied),
            **self.steps.fields(),
        )

    async def page(
        self, *, size: int, sort: str, order: str, cursor: str | None, keep_open: bool
    ) -> dict[str, Any]:
        """`{data, next_cursor, total, package_count}`. The rows of a walk do not change. But a host
        that leaves the cluster during a walk of now also leaves its next pages."""
        pit_id, after, now = "", None, self.now
        if cursor is not None:
            pit_id, after, sort, order, _, started = decode_cursor(cursor, walk=self.walk)
            now = started or now
        sorts = SORTS if self.t is None else PAST_SORTS
        # a value that is not valid must not leave a PIT open, so this comes first
        if sort not in sorts:
            raise ValueError(f"sort must be one of {sorts}")
        if order not in ("asc", "desc"):
            raise ValueError("order must be asc or desc")
        hosts = await self._hosts()
        if cursor is None:
            opened = await self._open() if hosts else None
            if opened is None:
                self._log("page", hosts, rows=0)
                total = {"value": 0, "relation": "eq"}
                return {"data": [], "next_cursor": None, "total": total, "package_count": 0}
            pit_id = opened
        walk: dict[str, Any] = {
            "read": _WALK,
            "cluster_id": self.cluster_id,
            "opened_here": cursor is None,
        }
        async with pit_errors(self.client, pit_id, **walk, sort=sort):
            await self._find_copied(pit_id, hosts)
        body = build_page_body(
            self._rows(hosts),
            self.filters,
            size=size,
            sort=sort,
            order=order,
            now=now,
            search_after=after,
        )
        with self.steps.step("search"):
            found, more = await search_pit_page(
                self.client,
                pit_id,
                tenant_query(self.cluster_id, body),
                **walk,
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
                walk=self.walk,
            )
        self._log("page", hosts, rows=total["value"])
        # an open row holds the EPSS value of now, also for a past time
        past = {} if self.t is None else {"epss": None}
        return {
            "data": [hit["_source"] | past for hit in hits],
            "next_cursor": next_cursor,
            "total": total,
            "package_count": int(found["aggregations"]["package_count"]["value"]),
        }

    async def facets(
        self, *, fields: list[str] | None = None, contains: str | None = None
    ) -> dict[str, Any]:
        """`{facets}`, and `more` for a value search. One search for each scanner, at one time: with
        1,000 hosts, one search for the two took 4 times as long (issue 1461)."""
        chosen = list(FACET_FIELDS) if fields is None else list(dict.fromkeys(fields))
        if bad := [f for f in chosen if f not in FACET_FIELDS]:
            raise ValueError(f"not facetable (whitelist {FACET_FIELDS}): {bad}")
        if contains is not None and (len(chosen) != 1 or chosen[0] not in SEARCHABLE_FACETS):
            raise ValueError(f"contains needs exactly one field of {SEARCHABLE_FACETS}")
        hosts = await self._hosts()

        def body(of_scanner: Mapping[str, list[str]]) -> dict[str, Any]:
            rows = self._rows(of_scanner)
            return build_facets_body(rows, self.filters, chosen, now=self.now, contains=contains)

        async with self._view(hosts) as pit_id:
            with self.steps.step("search"):
                answers = await asyncio.gather(
                    *(self._search(body({s: names}), pit_id) for s, names in hosts.items())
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
        if by not in GROUP_FIELDS:
            raise ValueError(f"not groupable (whitelist {GROUP_FIELDS}): {by!r}")
        after = decode_after(cursor) if cursor else None
        hosts = await self._hosts()
        async with self._view(hosts) as pit_id:
            body = build_groups_body(
                self._rows(hosts),
                self.filters,
                by=by,
                size=size,
                now=self.now,
                after=after,
            )
            with self.steps.step("search"):
                found = await self._search(body, pit_id) if hosts else {}
                groups = found.get("groups", {"buckets": []})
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

    async def top_hosts(self) -> dict[str, Any]:
        """`{hosts}`: at most 100, from the most critical findings to the fewest, then by high,
        medium and low ones. A host with none of the four is not a row, as on Riskiest images."""
        hosts = await self._hosts()
        async with self._view(hosts, searches=2) as pit_id:
            names = await self._ranked(hosts, pit_id, size=TOP_HOSTS_SIZE)
            counts = await self._counts(only_hosts(hosts, names), pit_id)
        data = [
            {"host_id": name, "severity_by_scanner": counts[name]}
            for name in names
            if any(of[bucket] for of in counts.get(name, {}).values() for bucket in _RANK)
        ]
        self._log("top_hosts", hosts, rows=len(data))
        return {"hosts": data}
