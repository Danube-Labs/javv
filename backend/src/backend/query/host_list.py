"""The list of the hosts, its filter counts and the scans of one host (issue 1461), now and at a
past time T.

A host is one row, also when two scanners know it. Each scanner has its own part in the row: its
state, its last scan and its counts. The counts come from the rows of the findings
(`query/host_findings.py`), so the list and the findings agree.

The filters, the order and the filter counts are made here, and not by OpenSearch. This is an
exception to `.claude/rules/performance.md`. A host can have two records that count, one of the
newest complete cycle and one of a later scan, and a search looks at each record alone. So it finds
a host by its old kernel too. This code compares the records of a host and takes the newest one. It
loads at most two small records for each host and scanner, the newest one and the one of the last
scan, and never a finding.
"""

import asyncio
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from opensearchpy import AsyncOpenSearch, RequestError

from backend.jobs.staleness import read_staleness_timers
from backend.query.aggs import cap_value_search
from backend.query.host_findings import (
    HostFilters,
    HostFindings,
    host_counts,
    of_scanners,
    only_hosts,
)
from backend.query.hosts import HostRecords
from backend.query.ingest_failures import decode_cursor, page_of
from backend.query.search import ASCII_LOWER, exclude_pairs
from backend.snapshots.periods import time_of

LIST_SORTS = ("severity", "host_id", "host_group", "last_scan_at")
_LISTS = ("host_id", "host_group", "os", "kernel", "state")
_BOOLS = ("stale", "restart_needed")
_Q_FIELDS = ("host_id", "host_group", "os", "kernel")
# the filter counts of a list with no fixed values leave out their own filter, as on the findings
LIST_SEARCHABLE_FACETS = ("host_group", "os", "kernel")
LIST_FACET_FIELDS = (*LIST_SEARCHABLE_FACETS, "state", "scanner", *_BOOLS)
# the part of a row that belongs to one scanner
_OF_SCANNER = ("state", "stale")

SCAN_FIELDS = (
    "@timestamp",
    "scanner",
    "scan_order",
    "state",
    "reason",
    "host_group",
    "os",
    "kernel",
    "restart_needed",
    "scanner_version",
    "scanner_db_built",
    "crit",
    "high",
    "med",
    "low",
    "negligible",
    "unknown",
    "total",
    "fixable",
    "report_entries",
    "applied",
)
# the two records of a host in a cycle with a rollover can differ in the last one only
_SCAN_SORT = [
    {"@timestamp": "desc"},
    {"scanner": "asc"},
    {"scan_order": "desc"},
    {"ingested_at": "desc"},
]


@dataclass(frozen=True)
class HostListFilters:
    """`None` or an empty list is no filter. `state` and `stale` keep a host when one of its
    scanners has the value."""

    host_id: list[str] | None = None
    host_group: list[str] | None = None
    os: list[str] | None = None
    kernel: list[str] | None = None
    state: list[str] | None = None
    scanner: str | None = None
    stale: bool | None = None
    restart_needed: bool | None = None
    q: str | None = None
    exclude_host_id: list[str] | None = None
    exclude_host_group: list[str] | None = None
    exclude_os: list[str] | None = None
    exclude_kernel: list[str] | None = None
    exclude_state: list[str] | None = None
    exclude_scanner: str | None = None


LIST_FILTER_PAIRS = tuple(exclude_pairs(HostListFilters))


def _values(host: Mapping[str, Any], field: str) -> dict[str, set[Any]]:
    """scanner -> the values that the host has for `field`. An empty value is no value."""
    each = {
        scanner: scanner if field == "scanner" else (of if field in _OF_SCANNER else host)[field]
        for scanner, of in host["by_scanner"].items()
    }
    return {scanner: set() if value is None else {value} for scanner, value in each.items()}


def _keeps(filters: HostListFilters, host: Mapping[str, Any]) -> bool:
    """All filters but the scanner: the read takes the hosts of the chosen scanners only."""

    def has(field: str, values: Iterable[Any]) -> bool:
        return not set().union(*_values(host, field).values()).isdisjoint(values)

    for field in _LISTS:
        if (values := getattr(filters, field)) and not has(field, values):
            return False
        if (values := getattr(filters, f"exclude_{field}")) and has(field, values):
            return False
    for field in _BOOLS:
        if (value := getattr(filters, field)) is not None and not has(field, [value]):
            return False
    if filters.q is None:
        return True
    text = filters.q.translate(ASCII_LOWER)
    return any(text in (host[field] or "").translate(ASCII_LOWER) for field in _Q_FIELDS)


def _in_order(hosts: list[dict[str, Any]], sort: str, order: str) -> list[dict[str, Any]]:
    """By one field. A host with no value comes last, and hosts with the same value by name."""
    by_name = sorted(hosts, key=lambda host: host["host_id"])
    known = [host for host in by_name if host[sort] is not None]
    value = time_of if sort == "last_scan_at" else str
    known.sort(key=lambda host: value(host[sort]), reverse=order == "desc")
    return [*known, *(host for host in by_name if host[sort] is None)]


class _Records(NamedTuple):
    """What JAVV knows of one host from one scanner."""

    newest: dict[str, Any]
    last: dict[str, Any] | None  # the last scan whose findings count


class HostList(HostFindings):
    """The reads of the list, for one request. The counts use the searches of `HostFindings`."""

    def __init__(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        filters: HostListFilters,
        t: datetime | None = None,
        *,
        prefix: str = "",
    ) -> None:
        scanners = HostFilters(scanner=filters.scanner, exclude_scanner=filters.exclude_scanner)
        super().__init__(client, cluster_id, scanners, t, prefix=prefix)
        self.of_list = filters
        self.records = HostRecords(client, cluster_id, t, prefix=prefix)

    def _after(self, record: Mapping[str, Any]) -> bool:
        """A second scan in the newest cycle replaces the record of the first one. For a time
        between the two, the host was in the cluster, but this scan did not exist."""
        return self.t is not None and time_of(record["@timestamp"]) > self.t

    def _has_its_scan(self, record: Mapping[str, Any]) -> bool:
        """False for a late scan too: a newer one came before it, so it changed no finding."""
        scanned = record["state"] == "scanned" and record.get("applied") is not False
        return scanned and not self._after(record)

    async def _each(self) -> tuple[dict[str, list[str]], list[dict[str, Any]]]:
        """The names by scanner, and each host in the cluster with no counts. Of the filters, only
        the one on the scanner applies here. It changes the parts of a host and not its kernel, so
        this reads the records of all scanners."""
        with self.steps.step("hosts"):
            timers = read_staleness_timers(
                self.client, cluster_id=self.cluster_id, prefix=self.prefix
            )
            everybody, stale_after = await asyncio.gather(self.records.names(), timers)
        with self.steps.step("records"):
            newest = await self.records.newest(everybody)
            # most hosts have their last scan in the newest record
            earlier = {
                scanner: [name for name, record in mine.items() if not self._has_its_scan(record)]
                for scanner, mine in newest.items()
            }
            scans = await self.records.last_scans(earlier)
        limit = (self.t or self.now) - timedelta(days=stale_after.freshness_days)
        by_host: dict[str, dict[str, _Records]] = defaultdict(dict)
        for scanner, mine in newest.items():
            for name, record in mine.items():
                last = record if self._has_its_scan(record) else scans[scanner].get(name)
                by_host[name][scanner] = _Records(record, last)
        hosts = of_scanners(everybody, self.filters)
        chosen = {name for names in hosts.values() for name in names}
        return hosts, [
            self._row(name, by_host[name], hosts, limit) for name in sorted(chosen & by_host.keys())
        ]

    def _row(
        self,
        name: str,
        scanners: Mapping[str, _Records],
        chosen: Collection[str],
        limit: datetime,
    ) -> dict[str, Any]:
        """One host, with a part for each scanner in `chosen`."""
        records = self._newest_first(scanners.values())

        def newest(field: str) -> Any:
            return next((value for r in records if (value := r.get(field))), None)

        # a host that started again has a new kernel, and an older mark is about the old one. The
        # end of a cycle names a kernel with no mark, so it must not hide the mark of a scan
        kernel = newest("kernel")
        marks = (r.get("restart_needed") for r in records if (r.get("kernel") or None) == kernel)
        by_scanner = {}
        for scanner, mine in sorted(scanners.items()):
            if scanner not in chosen:
                continue
            last = None if mine.last is None else mine.last["@timestamp"]
            by_scanner[scanner] = {
                "state": mine.newest["state"],
                "reason": mine.newest.get("reason"),
                "last_scan_at": last,
                "stale": None if last is None else time_of(last) < limit,
            }
        times = [of["last_scan_at"] for of in by_scanner.values() if of["last_scan_at"]]
        return {
            "host_id": name,
            "host_group": newest("host_group"),
            "os": newest("os"),
            "kernel": kernel,
            "restart_needed": next((mark for mark in marks if mark is not None), None),
            "last_scan_at": max(times, key=time_of, default=None),
            "by_scanner": by_scanner,
        }

    def _newest_first(self, scanners: Iterable[_Records]) -> list[dict[str, Any]]:
        """In one scanner, the `scan_order` decides, because its clock can go back. The orders of
        two scanners do not compare, so their times decide. A record after T comes last."""
        each = []
        for newest, last in scanners:
            records = [newest] if last is None else [newest, last]
            times = [time_of(record["@timestamp"]) for record in records]
            for n, record in enumerate(records):
                each.append((not self._after(record), max(times[n:]), record))
        each.sort(key=lambda one: one[:2], reverse=True)  # the order of two equal ones stays
        return [record for _, _, record in each]

    async def list_page(self, *, size: int, offset: int, sort: str, order: str) -> dict[str, Any]:
        """`{hosts, total}`. `total` is the number of hosts that the filters keep."""
        if sort not in LIST_SORTS:
            raise ValueError(f"sort must be one of {LIST_SORTS}")
        if order not in ("asc", "desc"):
            raise ValueError("order must be asc or desc")
        hosts, each = await self._each()
        kept = {host["host_id"]: host for host in each if _keeps(self.of_list, host)}
        if sort != "severity":
            page = [host["host_id"] for host in _in_order(list(kept.values()), sort, order)]
            page = page[offset : offset + size]
            async with self._view(mine := only_hosts(hosts, page)) as pit_id:
                counts = await self._counts(mine, pit_id)
        else:
            async with self._view(mine := only_hosts(hosts, kept), searches=2) as pit_id:
                ranked = await self._ranked(mine, pit_id, order=order)
                no_finding = sorted(kept.keys() - set(ranked))
                names = ranked + no_finding if order == "desc" else no_finding + ranked
                page = names[offset : offset + size]
                counts = await self._counts(only_hosts(mine, page), pit_id)
        rows = [self._with_counts(kept[name], counts.get(name, {})) for name in page]
        self._log("list", hosts, rows=len(kept))
        return {"hosts": rows, "total": len(kept)}

    def _with_counts(
        self, host: dict[str, Any], counts: Mapping[str, dict[str, int]]
    ) -> dict[str, Any]:
        """0 findings is the result of a scan. When JAVV knows no scan of the host, it has no
        counts. But its findings stay when the retention deletes the record of the last scan."""
        by_scanner = {}
        for scanner, of in host["by_scanner"].items():
            nothing = None if of["last_scan_at"] is None else host_counts({}, 0, 0)
            by_scanner[scanner] = of | {"counts": counts.get(scanner, nothing)}
        return host | {"by_scanner": by_scanner}

    async def list_facets(
        self, *, fields: list[str] | None = None, contains: str | None = None
    ) -> dict[str, Any]:
        """`{facets}`, and `more` for a value search. `count` is a number of hosts, and `by_scanner`
        the hosts of each scanner. Most hosts have two scanners, so `count` is not their sum."""
        # each field one time: this loop holds the event loop
        chosen = list(LIST_FACET_FIELDS) if fields is None else list(dict.fromkeys(fields))
        if bad := [f for f in chosen if f not in LIST_FACET_FIELDS]:
            raise ValueError(f"not facetable (whitelist {LIST_FACET_FIELDS}): {bad}")
        if contains is not None and (len(chosen) != 1 or chosen[0] not in LIST_SEARCHABLE_FACETS):
            raise ValueError(f"contains needs exactly one field of {LIST_SEARCHABLE_FACETS}")
        hosts, each = await self._each()
        facets, more = {}, False
        for field in chosen:
            under = self.of_list
            if field in LIST_SEARCHABLE_FACETS:
                under = replace(under, **{field: None, f"exclude_{field}": None})
            values = _count([host for host in each if _keeps(under, host)], field)
            if contains is not None:
                values = [v for v in values if contains.lower() in v["key"].lower()]
            facets[field], more = cap_value_search(values)
        self._log("list_facets", hosts, values=sum(map(len, facets.values())))
        return {"facets": facets} | ({} if contains is None else {"more": more})

    async def scans(
        self, host_id: str, *, scanner: str | None, size: int, cursor: str | None
    ) -> dict[str, Any]:
        """`{data, next_cursor, total}`: the scans of one host, from the newest to the oldest, also
        the cycles with no scan of it. A new cycle comes before the cursor, so the walk has no PIT.
        But a push that arrives after the end of its cycle replaces a record, and the walk can show
        that cycle two times. A host that left the cluster keeps its scans."""
        of_host = [{"term": {"kind": "host"}}, {"term": {"host_id": host_id}}]
        of_host += [] if scanner is None else [{"term": {"scanner": scanner}}]
        body: dict[str, Any] = {
            "size": size + 1,
            "track_total_hits": True,
            "query": {"bool": {"filter": [*of_host, *self.records.until]}},
            "sort": _SCAN_SORT,
            "_source": list(SCAN_FIELDS),
        }
        if cursor is not None:
            body["search_after"] = decode_cursor(cursor, (int, str, int, int))
        with self.steps.step("search"):
            try:
                found = await self.records.search(body)
            except RequestError as exc:  # somebody changed the values in the cursor
                if cursor is None:
                    raise
                raise ValueError("invalid cursor") from exc
        page = page_of(found, size)
        page["data"] = [{field: row.get(field) for field in SCAN_FIELDS} for row in page["data"]]
        self._log("scans", {"": [host_id]}, rows=page["total"]["value"])
        return page


def _count(hosts: list[dict[str, Any]], field: str) -> list[dict[str, Any]]:
    """The values of one field with their hosts, from the most hosts to the fewest."""
    counts: dict[str, dict[str, Any]] = {}
    for host in hosts:
        by_value: dict[str, list[str]] = defaultdict(list)
        for scanner, values in _values(host, field).items():
            for value in values:
                by_value[str(value).lower() if isinstance(value, bool) else value].append(scanner)
        for key, scanners in by_value.items():
            row = counts.setdefault(key, {"key": key, "count": 0, "by_scanner": defaultdict(int)})
            row["count"] += 1
            for scanner in scanners:
                row["by_scanner"][scanner] += 1
    return sorted(counts.values(), key=lambda row: (-row["count"], row["key"]))
