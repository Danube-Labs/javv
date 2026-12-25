"""The reads of the findings at a past time from the period rows (issue 1429).

`query/as_of_t.py` rebuilds the findings of a cluster at T in memory. The period index has one row
for each time in which a finding stays the same (`snapshots/periods.py`), so here OpenSearch
filters, sorts and counts the rows at T.

A read takes four steps:

1. It opens a point in time (PIT), so all its searches see the same rows.
2. It makes sure that the rows are right at T (`_usable`). The ingest and the job `periods_sync`
   leave signs when they are not.
3. It reads the triage of the cluster at T, when a filter or a count uses it (`triage_at.py`).
4. It searches.

When the rows cannot give the answer, the read raises `NotFromPeriods` with the reason. Then the
reader in `as_of_t.py` gives the answer from the history: slower, and always right.
"""

import asyncio
import time
from collections.abc import AsyncIterator, Callable, Collection, Iterable
from contextlib import AbstractContextManager, asynccontextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from itertools import batched
from typing import Any

from opensearchpy import AsyncOpenSearch, RequestError, TransportError

from backend.core.settings import get_settings
from backend.query.aggs import (
    TOP_IMAGES_SIZE,
    build_composite_body,
    build_facets_body,
    build_top_images_body,
    cap_value_search,
    counting_filters,
    top_images_rows,
)
from backend.query.paging import search_to_exhaustion
from backend.query.pit import latest_committed_runs
from backend.query.search import SearchFilters, build_search_body, untagged_clause
from backend.query.triage_at import BY_SCANNER, TooMuchTriage, TriageAt, read_triage
from backend.snapshots.period_sync import ALL_SHARDS, periods_index, state_id, trusted_from
from backend.snapshots.periods import ALL_TIMES, CHECK_ID, time_of
from backend.tenancy.read_path import tenant_query

SORTS = ("severity_rank", "first_seen_at", "cvss", "last_scan_at")
# how long a read waits for the end of a scan that it cannot take apart from the rows
WAIT_S = 1.0
_TRY_EACH_S = 0.1
# the record of a scan can be there before its rows. After this time, the write most likely failed
MARK_LIMIT = timedelta(seconds=60)
# each one adds clauses to the search. A cluster has some scans in work at one time, not tens
_MOST_SCANS_IN_WORK = 10
# OpenSearch searches a shard in parallel slices, and each slice keeps only its own top values. A
# top list is exact when each slice keeps all values
_EACH_VALUE = 50_000
_KEEP_ALIVE = "1m"
_PAGE = 10_000
# the scans of one scanner and image that can have one time. A sender makes that, not a scanner
_LAST_SCANS = 5

# an image and a scanner
type Pair = tuple[str, str]
# a number of findings, and the same for each scanner
type Count = tuple[int, dict[str, int]]
type Step = Callable[[str], AbstractContextManager[None]]


class NotFromPeriods(Exception):
    """The period rows cannot give this answer. `reason` is None when that is no fault: the read is
    not one of the period rows, or an operator turned them off."""

    def __init__(self, reason: str | None) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ScanInWork:
    """The rows of this image and scanner count as they were just before the scan at `at`."""

    image_digest: str
    scanner: str
    at: datetime


def _usable(
    check: dict[str, Any] | None,
    states: Iterable[dict[str, Any]],
    t: datetime,
    *,
    trusted: datetime,
    now: datetime,
) -> list[ScanInWork]:
    """The scans in work that the read must leave out, when the rows are right at T without them.
    Raises `NotFromPeriods` when they are not. `states` are the state rows with a sign at T."""
    if check is None or datetime.fromisoformat(check["checked_to"]) <= trusted:
        raise NotFromPeriods("not_checked")
    history_from = check.get("history_from")
    if history_from is not None and t < time_of(history_from):
        raise NotFromPeriods("before_history")
    out: dict[tuple[str, str], ScanInWork] = {}
    for state in states:
        if state["in_work_from"] == ALL_TIMES:
            raise NotFromPeriods("image_waits")
        for mark in state["scans_in_work"].values():
            at, pair = time_of(mark["at"]), (state["image_digest"], mark["scanner"])
            if at > t:
                continue
            if now - datetime.fromisoformat(mark["marked_at"]) > MARK_LIMIT:
                raise NotFromPeriods("old_mark")
            applied = state["applied_orders"].get(mark["scanner"])
            follows = applied is None or (
                mark["scan_order"] > applied["scan_order"]
                # a state row from before this field has no time
                and "at" in applied
                and at > time_of(applied["at"])
            )
            if not follows or mark.get("moves_clocks"):
                raise NotFromPeriods("scan_in_work")
            if pair not in out or at < out[pair].at:
                out[pair] = ScanInWork(*pair, at)
    if len(out) > _MOST_SCANS_IN_WORK:
        raise NotFromPeriods("scan_in_work")
    return list(out.values())


def _open_at(t: datetime) -> list[dict[str, Any]]:
    iso = t.isoformat()
    return [{"range": {"valid_from": {"lte": iso}}}, {"range": {"valid_to": {"gt": iso}}}]


def _rows_at(t: datetime, in_work: list[ScanInWork]) -> list[dict[str, Any]]:
    """The clauses of the rows at T. A scan in work ends rows and adds rows at its time. So 1 ms
    before it, the rows of its image and scanner are complete at each step of the scan."""
    if not in_work:
        return _open_at(t)
    pairs = [
        [{"term": {"image_digest": s.image_digest}}, {"term": {"scanner": s.scanner}}]
        for s in in_work
    ]
    others = {
        "bool": {"filter": _open_at(t), "must_not": [{"bool": {"filter": pair}} for pair in pairs]}
    }
    before = [
        {"bool": {"filter": [*pair, *_open_at(s.at - timedelta(milliseconds=1))]}}
        for s, pair in zip(in_work, pairs, strict=True)
    ]
    return [{"bool": {"should": [others, *before], "minimum_should_match": 1}}]


def _wire_time(value: str) -> str:
    """The format of the first seen time in the history reads."""
    return time_of(value).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _by_day(field: str, key: str, start: date, end: date) -> dict[str, Any]:
    """The aggregation of the rows of each day (UTC) in `field`, for each value of `key`."""
    days = {"gte": start.isoformat(), "lt": (end + timedelta(days=1)).isoformat()}
    histogram = {
        "field": field,
        "calendar_interval": "day",
        "format": "yyyy-MM-dd",
        "min_doc_count": 1,
    }
    return {
        "filter": {"range": {field: days}},
        "aggs": {
            "key": {
                "terms": {"field": key},
                "aggs": {"day": {"date_histogram": histogram}},
            }
        },
    }


def _day_counts(agg: dict[str, Any]) -> dict[str, dict[date, int]]:
    return {
        b["key"]: {
            date.fromisoformat(d["key_as_string"]): d["doc_count"] for d in b["day"]["buckets"]
        }
        for b in agg["key"]["buckets"]
    }


def _of_pairs(pairs: Iterable[Pair]) -> dict[str, Any]:
    """The rows of these images and scanners. One clause for each scanner, not for each pair:
    OpenSearch counts the clauses."""
    images: dict[str, list[str]] = {}
    for image, scanner in pairs:
        images.setdefault(scanner, []).append(image)
    clauses = [
        {"bool": {"filter": [{"term": {"scanner": s}}, {"terms": {"image_digest": own}}]}}
        for s, own in images.items()
    ]
    return {"bool": {"should": clauses, "minimum_should_match": 1}}


def whole_groups(counts: list[int], room: int) -> int:
    """How many groups from the start fit in `room` rows as a whole."""
    for n, count in enumerate(counts):
        room -= count
        if room < 0:
            return n
    return len(counts)


@dataclass
class Page:
    raws: list[dict[str, Any]]  # in the shape of the rows of `as_of_rows.py`
    clock: dict[tuple[str, str], str]
    total: int
    next_value: Any = None  # the sort value of the last row, when there is a next page


def _pair(row: dict[str, Any]) -> Pair:
    return row["image_digest"], row["scanner"]


def _at(value: str) -> dict[str, str]:
    """The range of one millisecond, which is the precision of the store."""
    at = time_of(value).isoformat(timespec="milliseconds")
    return {"gte": at, "lte": at}


def _cursor_time(value: Any) -> datetime:
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid cursor") from exc
    if at.tzinfo is None:
        raise ValueError("invalid cursor")
    return at


def _count(bucket: dict[str, Any]) -> Count:
    by_scanner = {b["key"]: b["doc_count"] for b in bucket["by_scanner"]["buckets"]}
    return bucket["doc_count"], by_scanner


def _bucket(key: str, count: Count) -> dict[str, Any]:
    return {"key": key, "count": count[0], "by_scanner": count[1]}


def _sum(a: Count, b: Count) -> Count:
    return a[0] + b[0], {s: a[1].get(s, 0) + b[1].get(s, 0) for s in a[1].keys() | b[1].keys()}


def _rest(all_rows: Count, parts: Iterable[Count]) -> Count:
    total, by_scanner = all_rows[0], dict(all_rows[1])
    for count, per in parts:
        total -= count
        for scanner, n in per.items():
            by_scanner[scanner] -= n
    return total, {s: n for s, n in by_scanner.items() if n}


@dataclass
class PeriodsAt:
    """The period rows of one cluster at T."""

    client: AsyncOpenSearch
    cluster_id: str
    t: datetime
    prefix: str
    step: Step
    pit_id: str = ""
    in_work: list[ScanInWork] = field(default_factory=list)
    _triage: TriageAt | None = None
    _scans: dict[Pair, dict[str, Any]] = field(default_factory=dict)

    async def _search(self, body: dict[str, Any]) -> dict[str, Any]:
        body = tenant_query(self.cluster_id, body)  # the only cluster filter: a PIT has no index
        body["pit"] = {"id": self.pit_id, "keep_alive": _KEEP_ALIVE}
        return await self.client.search(body=body, params=ALL_SHARDS)

    async def open(self, image_digest: str | None) -> None:
        """Opens the PIT and takes the scans in work out. A scan can end while the read waits, so
        each try has a new PIT."""
        index = periods_index({"cluster_id": self.cluster_id}, self.prefix)
        until = time.monotonic() + WAIT_S
        while True:
            opened = await self.client.create_pit(
                index=index,
                params={"keep_alive": _KEEP_ALIVE, "allow_partial_pit_creation": "false"},
            )
            self.pit_id = opened["pit_id"]
            try:
                self.in_work = await self._signs(image_digest)
                return
            except NotFromPeriods as no:
                if no.reason != "scan_in_work" or time.monotonic() >= until:
                    raise
            await self.close()
            await asyncio.sleep(_TRY_EACH_S)

    async def close(self) -> None:
        pit_id, self.pit_id = self.pit_id, ""
        if pit_id:
            with suppress(TransportError):  # it ends by itself after `_KEEP_ALIVE`
                await self.client.delete_pit(body={"pit_id": [pit_id]})

    async def _signs(self, image_digest: str | None) -> list[ScanInWork]:
        in_work: list[dict[str, Any]] = [
            {"term": {"kind": "state"}},
            {"range": {"in_work_from": {"lte": self.t.isoformat()}}},
        ]
        if image_digest is not None:
            in_work.append({"term": {"image_digest": image_digest}})
        resp = await self._search(
            {
                # the check row first, then the images that wait for a build
                "size": _MOST_SCANS_IN_WORK + 2,
                "sort": [{"in_work_from": {"order": "asc", "missing": "_first"}}],
                "query": {
                    "bool": {
                        "should": [{"term": {"kind": "check"}}, {"bool": {"filter": in_work}}],
                        "minimum_should_match": 1,
                    }
                },
            }
        )
        rows = {h["_id"]: h["_source"] for h in resp["hits"]["hits"]}
        check = rows.pop(CHECK_ID, None)
        return _usable(
            check,
            rows.values(),
            self.t,
            trusted=trusted_from(self.cluster_id),
            now=datetime.now(UTC),
        )

    async def triage(self) -> TriageAt:
        if self._triage is None:
            limit = get_settings().past_time_triage_limit
            with self.step("triage"):
                try:
                    self._triage = await read_triage(
                        self.client, self.cluster_id, self.t, limit=limit, prefix=self.prefix
                    )
                except TooMuchTriage as exc:
                    raise NotFromPeriods("too_much_triage") from exc
        return self._triage

    async def _body(self, f: SearchFilters, **page: Any) -> dict[str, Any]:
        """The search body of the live reads, with the clauses of T and of the triage."""
        plain = replace(
            f,
            state=None,
            exclude_state=None,
            assignee=None,
            exclude_assignee=None,
            unassigned=None,
            overdue=None,
        )
        body = build_search_body(plain, **page)
        query = body["query"]["bool"]
        query["filter"] += _rows_at(self.t, self.in_work)
        if plain != f:
            yes, no = (await self.triage()).clauses(f)
            query["filter"] += yes
            query["must_not"] = [*query.get("must_not", []), *no]
        if f.q is not None:
            owner = (await self.triage()).owner_contains(f.q)
            query["must"][0]["bool"]["should"].append(owner)
        return body

    async def _count_body(self, f: SearchFilters) -> dict[str, Any]:
        body = await self._body(f, size=0)
        return {"size": 0, "track_total_hits": False, "query": body["query"]}

    async def page(
        self,
        f: SearchFilters,
        *,
        sort: str,
        order: str,
        size: int,
        after: list[Any] | None,
    ) -> Page:
        try:
            if sort == "last_scan_at":
                return await self._page_by_last_scan(f, order=order, size=size, after=after)
            # one row more than the page tells if there is a next page
            body = await self._body(f, size=size + 1, sort=sort, order=order, search_after=after)
            # as the sort of the history reads: no value counts as the largest one
            body["sort"][0][sort]["missing"] = "_first" if order == "desc" else "_last"
            with self.step("search"):
                resp = await self._search(body)
        except RequestError as exc:
            if after is None:
                raise
            # as in the live search: a client changed the cursor, and OpenSearch refuses its values
            raise ValueError("invalid cursor") from exc
        hits = resp["hits"]["hits"]
        rows = [h["_source"] for h in hits[:size]]
        with self.step("last_scans"):
            if f.present:
                scans = await self._last_scans({_pair(r) for r in rows})
                own = [scans[_pair(r)] for r in rows]
            else:
                own = await self._last_scans_of_gone(rows)
        return self._page_of(
            rows,
            own,
            total=resp["hits"]["total"]["value"],
            next_value=hits[size - 1]["sort"][0] if len(hits) > size else None,
        )

    def _page_of(
        self,
        rows: list[dict[str, Any]],
        scans: list[dict[str, Any]],
        *,
        total: int,
        next_value: Any,
    ) -> Page:
        return Page(
            raws=[self._raw(row, scan) for row, scan in zip(rows, scans, strict=True)],
            clock={(r["cve_id"], r["image_digest"]): _wire_time(r["sla_clock_at"]) for r in rows},
            total=total,
            next_value=next_value,
        )

    async def walk(
        self, f: SearchFilters, *, sort: str, order: str, size: int
    ) -> AsyncIterator[Page]:
        """All rows in pages of `size`, from this one view of the rows."""
        if f.present:
            body = await self._count_body(f)
            with self.step("last_scans"):
                # all of them now: the retention can delete a scan record during the walk, and the
                # read can go to the history only before its first page
                await self._last_scans(await self._count_pairs(body))
        after = None
        while True:
            page = await self.page(f, sort=sort, order=order, size=size, after=after)
            yield page
            if page.next_value is None:
                return
            after = [page.next_value, page.raws[-1]["occurrence"]["finding_key"]]

    async def _page_by_last_scan(
        self, f: SearchFilters, *, order: str, size: int, after: list[Any] | None
    ) -> Page:
        """The rows do not hold their last scan. But at T, all present findings of one image and
        scanner have the same one. So the page takes the images and scanners in the order of
        their last scan, and reads the rows of those that it shows. For present rows only."""
        came_after = None if after is None else _cursor_time(after[0])
        body = await self._count_body(f)  # it can read the triage, which is a step of its own
        with self.step("last_scans"):
            counts = await self._count_pairs(body)
            scans = await self._last_scans(counts)
        groups: dict[datetime, list[Pair]] = {}
        for pair, scan in scans.items():
            groups.setdefault(datetime.fromisoformat(scan["@timestamp"]), []).append(pair)

        # one row more than the page tells if there is a next page
        rows: list[dict[str, Any]] = []
        descending = order == "desc"
        times = sorted(groups, reverse=descending)
        with self.step("search"):
            if after is not None and came_after is not None:
                if came_after in groups:
                    rows += await self._rows_of(f, groups[came_after], size + 1, after[1])
                times = [t for t in times if t != came_after and (t < came_after) == descending]
            sizes = [sum(counts[p] for p in groups[t]) for t in times]
            n = whole_groups(sizes, size + 1 - len(rows))
            if n:
                rank = {p: i for i, t in enumerate(times[:n]) for p in groups[t]}
                found = await self._rows_of(f, rank, size + 1 - len(rows))
                rows += sorted(found, key=lambda r: rank[_pair(r)])
            if n < len(times) and len(rows) <= size:
                rows += await self._rows_of(f, groups[times[n]], size + 1 - len(rows))
        page = rows[:size]
        own = [scans[_pair(r)] for r in page]
        return self._page_of(
            page,
            own,
            total=sum(counts.values()),
            next_value=own[-1]["@timestamp"] if len(rows) > size else None,
        )

    async def _count_pairs(self, body: dict[str, Any]) -> dict[Pair, int]:
        """The number of rows of each image and scanner."""
        sources = [{name: {"terms": {"field": name}}} for name in ("image_digest", "scanner")]
        composite: dict[str, Any] = {"size": _PAGE, "sources": sources}
        body["aggs"] = {"pairs": {"composite": composite}}
        out: dict[Pair, int] = {}
        while True:
            agg = (await self._search(body))["aggregations"]["pairs"]
            out |= {_pair(b["key"]): b["doc_count"] for b in agg["buckets"]}
            if len(agg["buckets"]) < _PAGE:
                return out
            composite["after"] = agg["after_key"]

    async def _rows_of(
        self, f: SearchFilters, pairs: Iterable[Pair], size: int, after: str | None = None
    ) -> list[dict[str, Any]]:
        """The first `size` rows of `pairs` by their key, after the key `after`."""
        body = await self._body(f, size=size)
        body["query"]["bool"]["filter"].append(_of_pairs(pairs))
        body |= {"sort": [{"finding_key": "asc"}], "track_total_hits": False}
        if after is not None:
            body["search_after"] = [after]
        return [h["_source"] for h in (await self._search(body))["hits"]["hits"]]

    @staticmethod
    def _raw(row: dict[str, Any], scan: dict[str, Any]) -> dict[str, Any]:
        same = (
            "finding_key",
            "cluster_id",
            "scanner",
            "image_digest",
            "namespaces",
            "package_name",
            "severity",
            "cvss",
            "fixable",
            "fixed_version",
            "ptype",
            "kev",
            "locations_total",
        )
        return {
            "occurrence": {
                **{name: row[name] for name in same},
                "vuln_id": row["cve_id"],
                "package_version": row["installed_version"],
                **{k: scan.get(k) for k in ("@timestamp", "scan_run_id", "scan_order")},
                "schema_version": scan.get("schema_version"),
            },
            "present": row["present"],
            # the row of a gone finding starts at the first scan that did not report it
            "resolved_at": None if row["present"] else row["valid_from"],
            "first_seen_at": _wire_time(row["first_seen_at"]),
            "image_repo": row["image_repo"],
            "tag": row["tag"],
        }

    async def _last_scans(self, pairs: Collection[Pair]) -> dict[Pair, dict[str, Any]]:
        """The scan record of the latest scan at T of each image and scanner in `pairs`."""
        new = [pair for pair in pairs if pair not in self._scans]
        if new:
            self._scans |= await self._read_last_scans(new)
        return {pair: self._scans[pair] for pair in pairs}

    async def _read_last_scans(self, pairs: Collection[Pair]) -> dict[Pair, dict[str, Any]]:
        images = sorted({image for image, _ in pairs})
        applied: dict[Pair, int] = {}
        for some in batched(images, _PAGE, strict=False):
            states = await self._search(
                {
                    "size": len(some),
                    # not the keys of the last 30 scans: the sort on the last scan reads the state
                    # row of each image of the cluster
                    "_source": ["image_digest", "applied_orders.*.scan_order"],
                    "query": {"ids": {"values": [state_id(i) for i in some]}},
                }
            )
            applied |= {
                (h["_source"]["image_digest"], scanner): scan["scan_order"]
                for h in states["hits"]["hits"]
                for scanner, scan in h["_source"]["applied_orders"].items()
            }
        runs = await latest_committed_runs(
            self.client, self.cluster_id, self.t, image_digests=images, prefix=self.prefix
        )
        latest = {_pair(r): r for r in runs}
        out: dict[Pair, dict[str, Any]] = {}
        for pair in pairs:
            run = latest.get(pair)
            # a scan can have its record and not its rows yet: then the rows are of the scan before
            if run is not None and run["scan_order"] > applied.get(pair, -1):
                run = await self._scan_up_to(pair, applied.get(pair, -1))
            if run is None:  # the retention dropped the record during the read
                raise NotFromPeriods("before_history")
            out[pair] = run
        return out

    async def _last_scans_of_gone(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The scan record of the last scan that reported each gone finding. It is empty when the
        retention dropped the record or its history rows. The rows keep such a finding, as the
        live trend does.

        A row starts at the first scan that did not report the finding, so its last scan is most
        often the one before. But two scans can have one time, and a scan that no T shows as the
        latest one can make the row itself (`ImageBuild.add_hidden`). So this takes the scans at
        that time and some before it, and the history tells which of them has the finding."""
        if not rows:
            return []
        each = list(dict.fromkeys((*_pair(row), row["valid_from"]) for row in rows))
        whens = [when for *_, start in each for when in (_at(start), {"lt": _at(start)["gte"]})]
        pairs = [(image, scanner) for image, scanner, _ in each for _ in range(2)]
        clauses = [
            {
                "bool": {
                    "filter": [
                        {"term": {"image_digest": image}},
                        {"term": {"scanner": scanner}},
                        {"range": {"@timestamp": when}},
                    ]
                }
            }
            for (image, scanner), when in zip(pairs, whens, strict=True)
        ]
        latest = [{"scan_order": "desc"}, {"@timestamp": "desc"}, {"commit_key": "desc"}]
        body = tenant_query(
            self.cluster_id,
            {
                "size": 0,
                "query": {"terms": {"image_digest": sorted({image for image, _ in pairs})}},
                "aggs": {
                    "scans": {
                        "filters": {"filters": clauses},
                        "aggs": {"last": {"top_hits": {"size": _LAST_SCANS, "sort": latest}}},
                    }
                },
            },
        )
        index = f"{self.prefix}javv-scan-events-{self.cluster_id}-*"
        resp = await self.client.search(index=index, body=body, params=ALL_SHARDS)
        if "aggregations" not in resp:  # no index is left
            return [{} for _ in rows]
        found = [b["last"]["hits"]["hits"] for b in resp["aggregations"]["scans"]["buckets"]]
        scans = {
            key: [h["_source"] for h in (*at, *before)]
            for key, at, before in zip(each, found[::2], found[1::2], strict=True)
        }
        reported = await self._reported(
            [row["finding_key"] for row in rows],
            {scan["commit_key"] for some in scans.values() for scan in some},
        )

        def last(row: dict[str, Any]) -> dict[str, Any]:
            for scan in scans[*_pair(row), row["valid_from"]]:
                if (row["finding_key"], scan["commit_key"]) in reported:
                    return scan
            return {}

        return [last(row) for row in rows]

    async def _reported(
        self, finding_keys: list[str], commit_keys: set[str]
    ) -> set[tuple[str, str]]:
        """Which of these scans reported which of these findings, from the history."""
        found = [
            {"terms": {"finding_key": finding_keys}},
            {"terms": {"commit_key": sorted(commit_keys)}},
        ]
        rows = await search_to_exhaustion(
            self.client,
            index=f"{self.prefix}javv-finding-occurrences-{self.cluster_id}-*",
            body=tenant_query(
                self.cluster_id,
                {
                    "size": _PAGE,
                    "_source": ["finding_key", "commit_key"],
                    "sort": [{"finding_key": "asc"}, {"commit_key": "asc"}],
                    "query": {"bool": {"filter": found}},
                },
            ),
            params=ALL_SHARDS,
        )
        return {(row["finding_key"], row["commit_key"]) for row in rows}

    async def _scan_up_to(self, pair: Pair, order: int) -> dict[str, Any] | None:
        image, scanner = pair
        runs = await latest_committed_runs(
            self.client,
            self.cluster_id,
            self.t,
            scanner=scanner,
            image_digest=image,
            up_to_order=order,
            prefix=self.prefix,
        )
        return runs[0] if runs else None

    async def facets(
        self, f: SearchFilters, fields: list[str], *, all_filters: bool, contains: str | None
    ) -> tuple[dict[str, list[dict[str, Any]]], bool]:
        """The counts of each field. The second value is true when a value search found more values
        than it gives."""
        # the facets with the same filters share one search
        groups: list[tuple[SearchFilters, list[str]]] = []
        for name in fields:
            own = f if all_filters else counting_filters(f, name)
            for filters, names in groups:
                if filters == own:
                    names.append(name)
                    break
            else:
                groups.append((own, [name]))
        bodies = []
        for filters, names in groups:
            aggs = {name: await self._facet(name, contains) for name in names}
            aggs["all"] = {"filter": {"match_all": {}}, "aggs": BY_SCANNER}
            bodies.append({**await self._count_body(filters), "aggs": aggs})
        with self.step("search"):
            answers = await asyncio.gather(*(self._search(body) for body in bodies))
        out: dict[str, list[dict[str, Any]]] = {}
        more = False
        for (_, names), answer in zip(groups, answers, strict=True):
            found = answer["aggregations"]
            for name in names:
                counts = _facet_counts(name, found[name], _count(found["all"]))
                buckets = [_bucket(key, count) for key, count in counts.items() if count[0]]
                buckets.sort(key=lambda b: (-b["count"], str(b["key"])))
                if name in CAPPED_FACETS or contains is not None:
                    buckets, more = cap_value_search(buckets)
                out[name] = buckets
        return {name: out[name] for name in fields}, more

    async def _facet(self, name: str, contains: str | None) -> dict[str, Any]:
        if name == "state":
            return (await self.triage()).state_counts()
        if name == "overdue":
            return {"filter": (await self.triage()).overdue(), "aggs": BY_SCANNER}
        if name == "unassigned":
            has_owner = (await self.triage()).has_owner()
            return {"filter": {"bool": {"must_not": [has_owner]}}, "aggs": BY_SCANNER}
        if name == "untagged":
            return {"filter": untagged_clause(), "aggs": BY_SCANNER}
        agg = build_facets_body(SearchFilters(), [name], contains=contains)["aggs"][name]
        agg["terms"]["shard_size"] = _EACH_VALUE
        if name not in CAPPED_FACETS and contains is None:
            agg["terms"]["size"] = 1_000  # the history reads give each value
        return agg

    async def new_by_day(
        self, f: SearchFilters, start: date, end: date
    ) -> dict[str, dict[date, int]]:
        """severity -> day -> the findings first seen on that day (UTC)."""
        body = await self._count_body(f)
        body["aggs"] = {"new": _by_day("first_seen_at", "severity_canonical", start, end)}
        with self.step("search"):
            resp = await self._search(body)
        return _day_counts(resp["aggregations"]["new"])

    async def trend(
        self, start: date, end: date
    ) -> tuple[dict[str, dict[date, int]], dict[str, dict[date, int]]]:
        """scanner -> day (UTC) -> the findings first seen, and the findings resolved, on that
        day. Present and gone findings count."""
        resolved = _by_day("valid_from", "scanner", start, end)
        gone = {"term": {"present": False}}
        resolved["filter"] = {"bool": {"filter": [resolved["filter"], gone]}}
        body = {
            "size": 0,
            "track_total_hits": False,
            "query": {"bool": {"filter": _rows_at(self.t, self.in_work)}},
            "aggs": {"new": _by_day("first_seen_at", "scanner", start, end), "resolved": resolved},
        }
        with self.step("search"):
            found = (await self._search(body))["aggregations"]
        return _day_counts(found["new"]), _day_counts(found["resolved"])

    async def groups(
        self, f: SearchFilters, *, by: str, size: int, after: str | None
    ) -> list[dict[str, Any]]:
        """The first `size` groups after the key `after`, by their key."""
        body = await self._count_body(f)
        if by == "assignee":
            return await self._owners(body, size=size, after=after)
        place = None if after is None else {"key": after}
        body["aggs"] = build_composite_body(SearchFilters(), by=by, size=size, after=place)["aggs"]
        try:
            with self.step("search"):
                resp = await self._search(body)
        except RequestError as exc:
            if after is None:
                raise
            raise ValueError("invalid cursor") from exc
        found = resp["aggregations"]["groups"]["buckets"]
        return [_bucket(b["key"]["key"], _count(b)) for b in found]

    async def _owners(
        self, body: dict[str, Any], *, size: int, after: str | None
    ) -> list[dict[str, Any]]:
        triage = await self.triage()
        owners = sorted(o for o in triage.by_owner if after is None or o > after)
        if not owners:  # `filters` refuses an empty list
            return []
        each = [triage.owned_by([owner]) for owner in owners]
        body["aggs"] = {"groups": {"filters": {"filters": each}, "aggs": BY_SCANNER}}
        with self.step("search"):
            resp = await self._search(body)
        found = resp["aggregations"]["groups"]["buckets"]
        groups = [_bucket(o, _count(b)) for o, b in zip(owners, found, strict=True)]
        return [g for g in groups if g["count"]][:size]

    async def top_images(self, f: SearchFilters, digests: list[str]) -> list[dict[str, Any]]:
        body = await self._count_body(f)
        body["query"]["bool"]["filter"].append({"terms": {"image_digest": digests}})
        body["aggs"] = build_top_images_body(SearchFilters(), digests, exact=False)["aggs"]
        body["aggs"]["images"]["terms"]["shard_size"] = max(len(digests), TOP_IMAGES_SIZE)
        with self.step("search"):
            resp = await self._search(body)
        return top_images_rows(resp["aggregations"])


CAPPED_FACETS = ("image_repo", "tag")


def _facet_counts(name: str, agg: dict[str, Any], all_rows: Count) -> dict[str, Count]:
    if name == "state":
        closed = {state: _count(bucket) for state, bucket in agg["person"]["buckets"].items()}
        for state, bucket in agg["untouched"].get("decision", {"buckets": {}})["buckets"].items():
            closed[state] = _sum(closed[state], _count(bucket))
        return {**closed, "open": _rest(all_rows, closed.values())}
    if name in ("overdue", "unassigned", "untagged"):
        yes = _count(agg)
        return {"true": yes, "false": _rest(all_rows, [yes])}
    return {b.get("key_as_string", b["key"]): _count(b) for b in agg["buckets"]}


@asynccontextmanager
async def periods_at(
    client: AsyncOpenSearch,
    cluster_id: str,
    t: datetime,
    *,
    step: Step,
    image_digest: str | None = None,
    prefix: str = "",
) -> AsyncIterator[PeriodsAt]:
    """The period rows of the cluster at T, or `NotFromPeriods`. A read of one image does not
    depend on the scans of the other images."""
    rows = PeriodsAt(client, cluster_id, t, prefix, step)
    try:
        with step("check"):
            await rows.open(image_digest)
        yield rows
    except TransportError as exc:
        # no index yet, or its shard does not answer. With 429, the store has too much work, and
        # the read of the history is more work. So that error goes to the client
        if exc.status_code not in (404, 503):
            raise
        raise NotFromPeriods("no_index") from exc
    finally:
        await rows.close()
