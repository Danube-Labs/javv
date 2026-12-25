"""The reads of present findings at a past time from the period rows (issue 1429).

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
import math
import time
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import AbstractContextManager, asynccontextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

from opensearchpy import AsyncOpenSearch, TransportError

from backend.core.settings import get_settings
from backend.query.aggs import (
    TOP_IMAGES_SIZE,
    build_facets_body,
    build_top_images_body,
    cap_value_search,
    counting_filters,
    top_images_rows,
)
from backend.query.pit import latest_committed_runs
from backend.query.search import SearchFilters, build_search_body, untagged_clause
from backend.query.triage_at import TooMuchTriage, TriageAt, read_triage
from backend.snapshots.period_sync import ALL_SHARDS, periods_index, state_id, trusted_from
from backend.snapshots.periods import ALL_TIMES, CHECK_ID, time_of
from backend.tenancy.read_path import tenant_query
from backend.triage.state_machine import STATES

# the last scan of a finding is not in the rows, so they cannot sort on it
SORTS = ("severity_rank", "first_seen_at", "cvss")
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


def check_sort_value(sort: str, value: Any) -> None:
    """The value comes from the cursor of a client. OpenSearch refuses a wrong one with a 400, and
    the read then fails as a fault of the server."""
    if sort == "cvss":
        # a row with no value has an infinite one in the sort (`missing`)
        ok = value in ("Infinity", "-Infinity") or (
            isinstance(value, int | float)
            and not isinstance(value, bool)
            and math.isfinite(value)
            and abs(value) < 1e30
        )
    else:
        most = 2**7 if sort == "severity_rank" else 2**53
        ok = isinstance(value, int) and not isinstance(value, bool) and abs(value) < most
    if not ok:
        raise ValueError("invalid cursor")


def _wire_time(value: str) -> str:
    """The format of the first seen time in the history reads."""
    return time_of(value).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


@dataclass
class Page:
    raws: list[dict[str, Any]]  # in the shape of the rows of `as_of_rows.py`
    clock: dict[tuple[str, str], str]
    total: int
    next_value: Any = None  # the sort value of the last row, when there is a next page


def _count(bucket: dict[str, Any]) -> tuple[int, dict[str, int]]:
    by_scanner = {b["key"]: b["doc_count"] for b in bucket["by_scanner"]["buckets"]}
    return bucket["doc_count"], by_scanner


def _rest(
    all_rows: tuple[int, dict[str, int]], parts: Iterable[tuple[int, dict[str, int]]]
) -> tuple[int, dict[str, int]]:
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
        # one row more than the page tells if there is a next page
        body = await self._body(f, size=size + 1, sort=sort, order=order, search_after=after)
        # as the sort of the history reads: no value counts as the largest one
        body["sort"][0][sort]["missing"] = "_first" if order == "desc" else "_last"
        with self.step("search"):
            resp = await self._search(body)
        hits = resp["hits"]["hits"]
        rows = [h["_source"] for h in hits[:size]]
        with self.step("last_scans"):
            scans = await self._last_scans(rows) if rows else {}
        return Page(
            raws=[self._raw(row, scans[row["image_digest"], row["scanner"]]) for row in rows],
            clock={(r["cve_id"], r["image_digest"]): _wire_time(r["sla_clock_at"]) for r in rows},
            total=resp["hits"]["total"]["value"],
            next_value=hits[size - 1]["sort"][0] if len(hits) > size else None,
        )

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
            "present": True,
            "resolved_at": None,
            "first_seen_at": _wire_time(row["first_seen_at"]),
            "image_repo": row["image_repo"],
            "tag": row["tag"],
        }

    async def _last_scans(self, rows: list[dict[str, Any]]) -> dict[tuple[str, str], Any]:
        """The scan record of the latest scan at T of each image and scanner in `rows`."""
        pairs = {(r["image_digest"], r["scanner"]) for r in rows}
        images = sorted({image for image, _ in pairs})
        states = await self._search(
            {"size": len(images), "query": {"ids": {"values": [state_id(i) for i in images]}}}
        )
        applied = {
            (h["_source"]["image_digest"], scanner): scan["scan_order"]
            for h in states["hits"]["hits"]
            for scanner, scan in h["_source"]["applied_orders"].items()
        }
        runs = await latest_committed_runs(
            self.client, self.cluster_id, self.t, image_digests=images, prefix=self.prefix
        )
        latest: dict[tuple[str, str], dict[str, Any] | None] = {
            (r["image_digest"], r["scanner"]): r for r in runs
        }
        for pair in pairs:
            run = latest.get(pair)
            # a scan can have its record and not its rows yet: then the rows are of the scan before
            if run is not None and run["scan_order"] > applied.get(pair, -1):
                latest[pair] = await self._scan_up_to(pair, applied.get(pair, -1))
            if latest.get(pair) is None:  # the retention dropped the record during the read
                raise NotFromPeriods("before_history")
        return latest

    async def _scan_up_to(self, pair: tuple[str, str], order: int) -> dict[str, Any] | None:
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
            aggs["all"] = {"filter": {"match_all": {}}, "aggs": _BY_SCANNER}
            bodies.append({**await self._count_body(filters), "aggs": aggs})
        with self.step("search"):
            answers = await asyncio.gather(*(self._search(body) for body in bodies))
        out: dict[str, list[dict[str, Any]]] = {}
        more = False
        for (_, names), answer in zip(groups, answers, strict=True):
            found = answer["aggregations"]
            for name in names:
                counts = _facet_counts(name, found[name], _count(found["all"]))
                buckets = [
                    {"key": key, "count": count, "by_scanner": by_scanner}
                    for key, (count, by_scanner) in counts.items()
                    if count
                ]
                buckets.sort(key=lambda b: (-b["count"], str(b["key"])))
                if name in CAPPED_FACETS or contains is not None:
                    buckets, more = cap_value_search(buckets)
                out[name] = buckets
        return {name: out[name] for name in fields}, more

    async def _facet(self, name: str, contains: str | None) -> dict[str, Any]:
        if name == "state":
            triage = await self.triage()
            closed = sorted(STATES - {"open"})
            filters = {s: triage.in_states([s]) for s in closed}
            return {"filters": {"filters": filters}, "aggs": _BY_SCANNER}
        if name == "overdue":
            return {"filter": (await self.triage()).overdue(), "aggs": _BY_SCANNER}
        if name == "unassigned":
            has_owner = (await self.triage()).has_owner()
            return {"filter": {"bool": {"must_not": [has_owner]}}, "aggs": _BY_SCANNER}
        if name == "untagged":
            return {"filter": untagged_clause(), "aggs": _BY_SCANNER}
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
        days = {"gte": start.isoformat(), "lt": (end + timedelta(days=1)).isoformat()}
        body["query"]["bool"]["filter"].append({"range": {"first_seen_at": days}})
        histogram = {
            "field": "first_seen_at",
            "calendar_interval": "day",
            "format": "yyyy-MM-dd",
            "min_doc_count": 1,
        }
        body["aggs"] = {
            "severity": {
                "terms": {"field": "severity_canonical"},
                "aggs": {"day": {"date_histogram": histogram}},
            }
        }
        with self.step("search"):
            resp = await self._search(body)
        return {
            s["key"]: {
                date.fromisoformat(d["key_as_string"]): d["doc_count"] for d in s["day"]["buckets"]
            }
            for s in resp["aggregations"]["severity"]["buckets"]
        }

    async def top_images(self, f: SearchFilters, digests: list[str]) -> list[dict[str, Any]]:
        body = await self._count_body(f)
        body["query"]["bool"]["filter"].append({"terms": {"image_digest": digests}})
        body["aggs"] = build_top_images_body(SearchFilters(), digests, exact=False)["aggs"]
        body["aggs"]["images"]["terms"]["shard_size"] = max(len(digests), TOP_IMAGES_SIZE)
        with self.step("search"):
            resp = await self._search(body)
        return top_images_rows(resp["aggregations"])


CAPPED_FACETS = ("image_repo", "tag")
_BY_SCANNER = {"by_scanner": {"terms": {"field": "scanner", "size": 4}}}


def _facet_counts(
    name: str, agg: dict[str, Any], all_rows: tuple[int, dict[str, int]]
) -> dict[str, tuple[int, dict[str, int]]]:
    if name == "state":
        closed = {state: _count(bucket) for state, bucket in agg["buckets"].items()}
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
