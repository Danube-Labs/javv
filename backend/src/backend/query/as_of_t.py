"""The M8b `AsOfTReader` (D28/FR-23) — findings surfaces reconstructed at a past T.

Composition per row (the D28 recipe): the scanner facts come from the digest's occurrence
history (last committed appearance ≤ T, catalog-ordered — `query/pit.py` rules); the human
fields from the audit replay (`query/human_at.py`); decisions active at T project through
M5c's OWN precedence engine (`decisions/projection.project` — single source, never a copy).
Ownership at T mirrors `_target_for`: a direct human state ≠ open owns the finding; otherwise
the winning active decision projects.

Return shapes MATCH the current-state responses (FR-23: time-travel changes WHEN, never the
wire contract). Two deliberate deviations, both spec-rooted:
- fields the history does not record (`epss`, `disagree`, `app`) come back `null`; a FILTER or
  SORT or GROUP on them at past T is a 422 (`ValueError` at the seam) — silently mis-filtering
  would be worse; whitelisted FACETS on them return empty buckets. `kev` is recorded only from
  mapping v20 on (issue 1000): it decides the SLA deadline, and otherwise is treated like the
  fields above, because the older history has no value. `image_repo` and `tag` are not on the
  occurrence rows, but on the scan record of each run (issue 1294): a row takes them from the
  run of its own last appearance, which is the name the cache keeps for it.
- paging is stateless (an opaque `search_after`-style cursor, no PIT): history is immutable, so
  a walk is consistent by construction.

Input re-validation (the protocol's contract): the routes forward `filters`/`sort`/`order`/
`by`/facet `fields` RAW past the seam — everything is re-checked here; `ValueError` → the
route's 422, never an unchecked aggregation (a 500).

Scale note: reconstruction is per-call and cluster-wide (bounded by per-digest row caps) —
the MVP read path; measure before optimizing (#134 bench). A read with a digest filter is the
exception: it takes the rows of that image only. One rebuild holds the rows of a whole
cluster in memory, and one screen sends several reads at one T. So reads with the same inputs
share one running rebuild, and a limit caps the rebuilds that run at one time (issue 1341).
The reads of present rows (the page, the facets, the groups, the top images and the new
findings) do not rebuild: they read the rows of the latest runs (`query/as_of_rows.py`, issue
1318), and the code below turns them into rows at T. An export of present rows reads them too.
The gone rows and the findings trend need the rebuild.

But each of these reads asks the period rows first (`query/as_of_periods.py`, issue 1429). There
OpenSearch filters and counts, and only the rows of one page come into memory. When the period
rows cannot give the answer, the code here does.
"""

import asyncio
import base64
import json
import os
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator
from contextlib import aclosing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Self, cast

import structlog
from opensearchpy import AsyncOpenSearch, NotFoundError

from backend.core.metrics import PAST_TIME_COPIES_NOT_KEPT, PAST_TIME_HISTORY_READS
from backend.core.settings import get_settings
from backend.decisions.projection import project
from backend.models.envelope import SEVERITY_RANK, canonical_severity
from backend.query.aggs import (
    EMPTY_IS_NO_VALUE_FACETS,
    SEARCHABLE_FACETS,
    TOP_IMAGES_SIZE,
    cap_value_search,
    counting_filters,
    severity_buckets,
    top_images_rank,
)
from backend.query.as_of_keep import kept
from backend.query.as_of_periods import (
    SORTS,
    NotFromPeriods,
    PeriodsAt,
    periods_at,
)
from backend.query.as_of_rows import (
    first_seen_by_finding,
    page_paths,
    present_raws,
    runs_in_parts,
    set_first_seen,
)
from backend.query.cpu import PAUSE_EVERY, Step, run_cpu
from backend.query.human_at import decisions_active_at, finding_states_at
from backend.query.paging import search_to_exhaustion
from backend.query.pit import latest_committed_runs
from backend.query.search import ASCII_LOWER, SearchFilters
from backend.query.trends import ScanFilters
from backend.sla.overdue import overdue_steps
from backend.sla.policy import SlaPolicy, read_sla_policy

log = structlog.get_logger()

_PAGE = 1_000
# the rows of an export that are in memory at one time. The export pauses for each 500 rows, and
# the view of the period rows ends 1 minute after its last search
_EXPORT_PAGE = 1_000
# how often a read checks that the event loop still runs. A stop can look this much shorter than
# it was, so it stays far below the 1 s that a Kubernetes probe waits by default. The served
# backend runs on uvloop. On the plain asyncio loop (a job from the command line), two stops with
# one turn of the loop between them count as one: a due timer runs after the work that is ready
_LOOP_CHECK_S = 0.05
# whitelists at past T — the reconstructable subset of the current-state vocabularies
_SORT_FIELDS = ("severity_rank", "first_seen_at", "last_scan_at", "cvss")  # epss: not recorded
_FACET_FIELDS = (
    "severity",
    "state",
    "scanner",
    "fixable",
    "kev",
    "disagree",
    "present",
    "ptype",
    # issue 1317: each row holds the image name and tag of its own last appearance (issue 1294)
    "image_repo",
    "tag",
    "overdue",  # issue 363: counts the reconstruction's own at-T verdict (rows carry the bool)
    "unassigned",  # issue 349 §1: an expression over the row's assignee, mirrored below
    "untagged",  # issue 1294: the same shape over the row's tag
)
# the lists with no fixed size stop at the cap of the live terms agg, so the filter list shows
# the same top 32 at a past time as now (issue 1317)
_CAPPED_FACETS = ("image_repo", "tag")
# whitelisted, but no history values → empty buckets (kev: none before mapping v20, issue 1000)
_EMPTY_FACETS = ("kev", "disagree")
_GROUP_FIELDS = (
    "image_repo",
    "image_digest",
    "namespaces",
    "cve_id",
    "assignee",
    "ptype",
)  # no app
# the fields of the live `q` (query/search.py): a contains match, in any case
_Q_FIELDS = ("cve_id", "image_repo", "assignee", "package_name")


def _day_axis(
    per_key: dict[str, dict[date, int]], start: date, end: date
) -> dict[str, list[dict[str, Any]]]:
    """The continuous zero-filled day axis, matching the date_histogram wire format."""
    days_axis = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return {
        key: [
            {"date": f"{d.isoformat()}T00:00:00.000Z", "count": buckets.get(d, 0)}
            for d in days_axis
        ]
        for key, buckets in sorted(per_key.items())
    }


def _rss_mib() -> float | None:
    """The resident memory of the whole backend process, in MiB. The reads share the process, so
    this is not the memory of one read. None where `/proc` does not exist."""
    try:
        with open("/proc/self/statm") as f:  # a kernel file in memory: the read does not block
            pages = int(f.read().split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return round(pages * os.sysconf("SC_PAGE_SIZE") / 2**20, 1)


class _Steps:
    """The step times of one read at a past T, for its `past-time read` line (issue 1318). The
    request line has only the total, and a deployment's log must name the slow step. A time is
    wall time, so it also holds the wait for the event loop while other reads of the screen run.

    A read writes `past-time read started` when its work starts, and not before its input check.
    A read that an OOM kill stops then still shows in the log (issue 1341).

    A read runs inside `with _Steps(...)`. The exit writes the end line, only for a read that gave
    an answer. It also ends the check of the event loop in each case: a check that goes on after a
    failed read would stay for the life of the backend (issue 1371)."""

    def __init__(self, read: str, cluster_id: str, t: datetime) -> None:
        self.read = read
        self.cluster_id = cluster_id
        self.t = t
        self.started = time.perf_counter()
        self.ms: dict[
            str, float
        ] = {}  # only the steps that ran, so a missing field means "not run"
        self.pairs = 0
        self.rows = 0
        self.runs: int | None = None  # only a read whose rows come from a rebuild of the history
        self.shared = False  # the rows came from the rebuild of another read
        self.kept_age_s: float | None = None  # only a read that took a kept copy (issue 1404)
        self.wait_ms: float | None = None  # only a read that ran the rebuild waited for a place
        self.rss_start: float | None = None
        self.announced = False
        self.path: str | None = None  # "periods", "present_rows" or "full_rebuild"
        self.history_reason: str | None = None  # why the period rows did not give the answer
        self.loop_block_max_ms = 0.0  # other work of the backend can also cause a stop
        self._next_check = 0.0
        self._timer: asyncio.TimerHandle | None = None

    def __enter__(self) -> Self:
        self._plan_check()
        return self

    def __exit__(self, failed: type[BaseException] | None, *_: object) -> None:
        # work with no await just before the exit stops the loop, and no check ran after it
        self._record_delay()
        if self._timer is not None:
            self._timer.cancel()
        if failed is None:
            self._write_end_line()

    def _plan_check(self) -> None:
        self._next_check = time.perf_counter() + _LOOP_CHECK_S
        self._timer = asyncio.get_running_loop().call_later(_LOOP_CHECK_S, self._check)

    def _check(self) -> None:
        self._record_delay()
        self._plan_check()

    def _record_delay(self) -> None:
        late_ms = (time.perf_counter() - self._next_check) * 1000
        self.loop_block_max_ms = max(self.loop_block_max_ms, late_ms)

    def announce(self) -> None:
        if self.announced:
            return
        self.announced = True
        self.rss_start = _rss_mib()
        log.info(
            "past-time read started",
            read=self.read,
            cluster_id=self.cluster_id,
            as_of=self.t.isoformat(),
        )

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        self.announce()
        started = time.perf_counter()
        try:
            yield
        finally:
            self.ms[name] = self.ms.get(name, 0.0) + (time.perf_counter() - started) * 1000

    def _write_end_line(self) -> None:
        log.info(
            "past-time read",
            read=self.read,
            cluster_id=self.cluster_id,
            as_of=self.t.isoformat(),
            rows=self.rows,
            pairs=self.pairs,
            total_ms=round((time.perf_counter() - self.started) * 1000, 1),
            shared=self.shared,
            kept=self.kept_age_s is not None,
            path=self.path,
            **({} if self.history_reason is None else {"history_reason": self.history_reason}),
            loop_block_max_ms=round(self.loop_block_max_ms, 1),
            rss_start_mib=self.rss_start,
            rss_end_mib=_rss_mib(),
            **({} if self.wait_ms is None else {"wait_ms": round(self.wait_ms, 1)}),
            **({} if self.kept_age_s is None else {"kept_age_s": round(self.kept_age_s, 1)}),
            **({} if self.runs is None else {"runs": self.runs}),
            **{f"{name}_ms": round(ms, 1) for name, ms in self.ms.items()},
        )


@dataclass
class _Running:
    task: "asyncio.Task[Any]"
    steps: _Steps  # the read that runs the rebuild: its rows and pairs go to the other reads


class _Guard:
    """The rebuilds that run now in one event loop, and the free places for a new one."""

    def __init__(self, places: int) -> None:
        self.running: dict[tuple[Any, ...], _Running] = {}
        self.places = asyncio.Semaphore(places)


_guard_state: tuple[asyncio.AbstractEventLoop, _Guard] | None = None


def _guard() -> _Guard:
    # a semaphore belongs to one event loop: the backend has one, a test run has one per test
    global _guard_state
    loop = asyncio.get_running_loop()
    if _guard_state is None or _guard_state[0] is not loop:
        _guard_state = (loop, _Guard(get_settings().max_concurrent_past_time_rebuilds))
    return _guard_state[1]


def _copy_not_kept(steps: _Steps, rows: int, max_rows: int) -> None:
    """Says why the next read of these rows takes the full time. The limit of rows is a warning,
    because a setting can raise it. A scan that commits during the read is normal."""
    too_many = rows > max_rows
    reason = "too_many_rows" if too_many else "changed_during_read"
    PAST_TIME_COPIES_NOT_KEPT.labels(reason=reason).inc()
    (log.warning if too_many else log.info)(
        "past-time copy not kept",
        read=steps.read,
        cluster_id=steps.cluster_id,
        as_of=steps.t.isoformat(),
        reason=reason,
        rows=rows,
        max_rows=max_rows,
    )


async def _guarded[T](
    key: tuple[Any, ...],
    work: Callable[[], Awaitable[T]],
    steps: _Steps,
    *,
    keep: str | None = None,
) -> T:
    """One rebuild for reads with the same inputs, and at most the configured number of rebuilds
    at one time (issue 1341). The rebuild runs as a task of its own, so a read whose client goes
    away does not stop it for the other reads. No copy stays after the rebuild ends, except for a
    read with `keep`, the cluster of its rows: the store of `as_of_keep.py` keeps its rows for a
    later read with the same inputs (issue 1404). A read that fails keeps nothing."""
    guard = _guard()
    steps.announce()
    store = kept() if keep is not None else None
    if store is not None:
        copy = store.get(key)
        if copy is not None:
            steps.kept_age_s = store.age(copy)
            steps.rows, steps.pairs = len(copy.rows), copy.pairs
            return cast(T, copy.rows)  # only the rows of a read of present rows are kept
    running = guard.running.get(key)
    if running is None:
        since = store.drops(keep) if store is not None and keep is not None else None

        async def _lead() -> T:
            waited = time.perf_counter()
            async with guard.places:
                steps.wait_ms = (time.perf_counter() - waited) * 1000
                result = await work()
            if store is not None and keep is not None and since is not None:
                rows = cast(list[dict[str, Any]], result)
                if not store.put(key, keep, rows, pairs=steps.pairs, since=since) and store.copies:
                    _copy_not_kept(steps, len(rows), store.max_rows)
            return result

        task = asyncio.get_running_loop().create_task(_lead())
        running = guard.running[key] = _Running(task, steps)

        def _forget(done: "asyncio.Task[Any]") -> None:
            if guard.running.get(key) is running:
                del guard.running[key]
            if not done.cancelled():
                done.exception()  # read it, so a rebuild that no read waits for logs no warning

        task.add_done_callback(_forget)
    else:
        steps.shared = True
    try:
        return await asyncio.shield(running.task)
    finally:
        if running.steps is not steps:
            steps.rows, steps.pairs = running.steps.rows, running.steps.pairs
            steps.runs = running.steps.runs


async def _each_limited[T](works: list[Callable[[], Awaitable[T]]], limit: int) -> list[T]:
    """The results of `works`, in their order. At most `limit` works run at one time. When one
    work fails, the others stop. Its own error comes out, not an `ExceptionGroup`. The app maps
    an error of the store by its type (`core/errors.py`). Thus a 429 of the store stays a 429,
    and an unreachable store gives a 503."""
    places = asyncio.Semaphore(limit)

    async def _one(work: Callable[[], Awaitable[T]]) -> T:
        async with places:
            return await work()

    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(_one(work)) for work in works]
    except ExceptionGroup as failed:
        raise failed.exceptions[0] from None
    return [task.result() for task in tasks]


def _periods_sort(sort: str, filters: SearchFilters) -> bool:
    """If the period rows have this order. The gone rows of one image and scanner went away at
    different scans, so they have no order by the last scan."""
    return sort in SORTS and (filters.present or sort != "last_scan_at")


def _unrecorded(name: str) -> ValueError:
    return ValueError(
        f"{name} is not recorded in per-scan history — not available for a past as_of"
    )


def _encode(payload: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()


def _decode(cursor: str) -> dict[str, Any]:
    try:
        out = json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except Exception as exc:
        raise ValueError("invalid cursor") from exc
    if not isinstance(out, dict):
        raise ValueError("invalid cursor")
    return out


async def _last_rows_per_key(
    client: AsyncOpenSearch,
    cluster_id: str,
    scanner: str,
    digest: str,
    committed: list[dict[str, Any]],
    prefix: str,
    locations: bool = False,
) -> list[dict[str, Any]]:
    """One digest's reconstructed scanner rows at T: the LAST committed occurrence per
    finding_key (top_hits by `scan_order` — exact), plus the first-appearance clock. Present ⟺
    that last appearance IS the digest's latest run; otherwise the row is a tombstone whose
    `resolved_at` is the first committed run after it (the rebuild arm's derivation, §9)."""
    orders = [r["scan_order"] for r in committed]
    runs = {r["scan_order"]: r for r in committed}
    latest = committed[-1]
    last: dict[str, Any] = {"size": 1, "sort": [{"scan_order": "desc"}]}
    if not locations:  # up to 64 paths for each finding of the cluster: only when a page sends them
        last["_source"] = {"excludes": ["locations"]}
    rows: list[dict[str, Any]] = []
    after: dict[str, Any] | None = None
    while True:
        composite: dict[str, Any] = {
            "size": _PAGE,
            "sources": [{"key": {"terms": {"field": "finding_key"}}}],
        }
        if after is not None:
            composite["after"] = after
        try:
            resp = await client.search(
                index=f"{prefix}javv-finding-occurrences-{cluster_id}-*",
                body={
                    "size": 0,
                    "query": {
                        "bool": {
                            "filter": [
                                {"term": {"scanner": scanner}},
                                {"term": {"image_digest": digest}},
                                {"terms": {"scan_order": orders}},  # committed runs only
                            ]
                        }
                    },
                    "aggs": {
                        "k": {
                            "composite": composite,
                            "aggs": {
                                "last": {"top_hits": last},
                                # dates are epoch-ms (< 2^53) — a min agg is exact here
                                "first": {
                                    "min": {
                                        "field": "@timestamp",
                                        "format": "strict_date_optional_time",
                                    }
                                },
                            },
                        }
                    },
                },
            )
        except NotFoundError:
            return rows
        agg = resp["aggregations"]["k"]
        for b in agg["buckets"]:
            src = b["last"]["hits"]["hits"][0]["_source"]
            present = src["scan_order"] == latest["scan_order"]
            resolved_at = None
            if not present:
                resolved_at = next(
                    r["@timestamp"] for r in committed if r["scan_order"] > src["scan_order"]
                )
            # the name of the image as the scan of this appearance recorded it: a scan refreshes
            # the cached names only on the findings that it reports (issue 1294, Q1 ruled A)
            run = runs[src["scan_order"]]
            rows.append(
                {
                    "occurrence": src,
                    "present": present,
                    "resolved_at": resolved_at,
                    "first_seen_at": b["first"].get("value_as_string"),
                    "image_repo": run.get("image_repo"),
                    "tag": run.get("tag"),
                }
            )
        after = agg.get("after_key")
        # the last page also has an `after_key`. A page that is not full is the last one, so the
        # read stops there and sends no request for an empty page (issue 1363)
        if after is None or len(agg["buckets"]) < _PAGE:
            return rows


def _finding_row(raw: dict[str, Any], human: dict[str, Any]) -> dict[str, Any]:
    """One wire row in the findings-grid vocabulary. Fields the history does not record are
    explicit nulls; `kev` too, since the history before mapping v20 has none (issue 1000).
    The image names come from the scan record (issue 1294)."""
    occ = raw["occurrence"]
    return {
        "finding_key": occ["finding_key"],
        "cluster_id": occ["cluster_id"],
        "scanner": occ["scanner"],
        "image_digest": occ["image_digest"],
        "image_repo": raw["image_repo"],
        "tag": raw["tag"],
        "namespaces": occ.get("namespaces") or [],
        "app": None,
        "cve_id": occ["vuln_id"],
        "package_name": occ["package_name"],
        "installed_version": occ["package_version"],
        "severity": occ["severity"],  # verbatim, as-of-then (D16) — display
        # D46/#274: derived, not read from the row — pre-D46 occurrence rows never stored it,
        # and deriving keeps the whole history uniform (canonical_severity is deterministic)
        "severity_canonical": canonical_severity(occ["severity"] or ""),
        "severity_rank": SEVERITY_RANK[canonical_severity(occ["severity"] or "")],
        "cvss": occ.get("cvss"),
        "fixable": occ.get("fixable"),
        "fixed_version": occ.get("fixed_version"),
        "ptype": occ.get("ptype"),  # recorded from M8d on; explicit null on v3-era rows
        # recorded from mapping v23 on (issue 1077); explicit null on the rows before it
        "locations": occ.get("locations"),
        "locations_total": occ.get("locations_total"),
        "epss": None,
        "kev": None,
        "disagree": None,
        "first_seen_at": raw["first_seen_at"],
        "last_seen_at": occ["@timestamp"],
        "last_scan_run_id": occ["scan_run_id"],
        "last_scan_order": occ["scan_order"],
        "last_scan_at": occ["@timestamp"],
        "present": raw["present"],
        "resolved_at": raw["resolved_at"],
        "state": human["state"],
        "vex_justification": human["vex_justification"],
        "assignee": human["assignee"],
        "notes": human["notes"],
        "pre_stale_status": None,
        "state_decision_id": human.get("state_decision_id"),
        "schema_version": occ.get("schema_version"),
    }


def _build_rows(
    raws: list[dict[str, Any]],
    humans: dict[str, dict[str, Any]],
    decisions: list[dict[str, Any]],
    iso: str,
) -> Step[list[dict[str, Any]]]:
    """The wire rows at T (`iso`) from the scanner rows, the human fields of the replay and the
    decisions active at T."""
    rows: list[dict[str, Any]] = []
    for i, raw in enumerate(raws):
        if not i % PAUSE_EVERY:
            yield
        fk = raw["occurrence"]["finding_key"]
        human = dict(humans[fk])
        human["state_decision_id"] = None
        row = _finding_row(raw, human)
        # ownership at T mirrors reproject._target_for: a direct human state ≠ open owns the
        # finding; an un-owned one takes the winning active decision's projection
        if row["state"] == "open" and decisions:
            won = project(row, decisions, at=iso)
            if won is not None:
                row["state"] = won.state
                row["vex_justification"] = won.vex_justification
                row["state_decision_id"] = won.decision_id
        rows.append(row)
    return rows


def _kev_map(raws: list[dict[str, Any]]) -> Step[dict[str, bool]]:
    """finding_key → KEV as the scan recorded it (issue 1000). A history row written before
    mapping v20 has no value, so that finding gets the deadline of its severity."""
    kev: dict[str, bool] = {}
    for i, r in enumerate(raws):
        if not i % PAUSE_EVERY:
            yield
        kev[r["occurrence"]["finding_key"]] = bool(r["occurrence"].get("kev"))
    return kev


def _judge_rows(
    rows: list[dict[str, Any]],
    *,
    policy: SlaPolicy,
    now: datetime,
    kev: dict[str, bool],
    clock: dict[tuple[str, str], str] | None,
) -> Step[None]:
    """Sets `overdue` and `due_at` of each row. The two maps go to compute_overdue as they are:
    a copy of each row was the largest cost of this step on a large cluster (issue 1371)."""
    verdicts = yield from overdue_steps(rows, policy=policy, now=now, kev=kev, clock=clock)
    for i, row in enumerate(rows):
        if not i % PAUSE_EVERY:
            yield
        v = verdicts[row["finding_key"]]
        row["overdue"] = v.overdue
        row["due_at"] = v.due_at


class AsOfTQuery:
    """The registered reader (slice 3: findings trio; slice 4 adds trends + contributors)."""

    async def _raws(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        *,
        steps: _Steps,
        prefix: str = "",
        locations: bool = False,
        image_digest: str | None = None,
    ) -> list[dict[str, Any]]:
        """The cluster's raw scanner facts at T (occurrence + presence + first/resolved clocks)
        — shared by the findings reconstruction and the findings-trend derivation. An
        `image_digest` reads that image only: the SLA group clock is per (cve, digest), so the
        overdue verdict of its rows does not change."""
        with steps.step("runs"):
            runs = await latest_committed_runs(
                client, cluster_id, t, image_digest=image_digest, prefix=prefix
            )
        by_digest: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for r in runs:
            by_digest.setdefault((r["scanner"], r["image_digest"]), []).append(r)
        steps.pairs = len(by_digest)

        pairs = sorted(by_digest.items())
        limit = get_settings().max_concurrent_past_time_history_searches
        # the pairs do not depend on each other, so their searches run side by side (issue 1363).
        # Each phase is one step, because two pairs at one time otherwise count one time two times
        with steps.step("runs"):
            # the committed runs at or before T of each pair, oldest first: resolved_at needs the
            # run after the last appearance of a finding
            found = await _each_limited(
                [
                    lambda s=scanner, d=digest: self._committed_asc(
                        client, cluster_id, t, s, d, prefix=prefix
                    )
                    for (scanner, digest), _ in pairs
                ],
                limit,
            )
        committed = [runs or latest for runs, (_, latest) in zip(found, pairs, strict=True)]
        with steps.step("history"):
            rows = await _each_limited(
                [
                    lambda s=scanner, d=digest, c=runs: _last_rows_per_key(
                        client, cluster_id, s, d, c, prefix, locations
                    )
                    for ((scanner, digest), _), runs in zip(pairs, committed, strict=True)
                ],
                limit,
            )
        raws = [row for pair_rows in rows for row in pair_rows]  # in the order of the pairs
        steps.rows, steps.runs = len(raws), sum(len(runs) for runs in committed)
        return raws

    async def _reconstruct(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        *,
        steps: _Steps,
        prefix: str = "",
        locations: bool = False,
        image_digest: str | None = None,
    ) -> list[dict[str, Any]]:
        """Every finding row of the cluster as it stood at T (present AND tombstones) —
        filters/facets/groups are applied over this one reconstruction. An `image_digest`
        rebuilds that image only. Reads with the same inputs share one rebuild, so a reader must
        not change the rows."""
        steps.path = "full_rebuild"
        key = ("rows", id(client), cluster_id, t, prefix, locations, image_digest)
        return await _guarded(
            key,
            lambda: self._rebuild(
                client,
                cluster_id,
                t,
                steps=steps,
                prefix=prefix,
                locations=locations,
                image_digest=image_digest,
            ),
            steps,
        )

    async def _rebuild(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        *,
        steps: _Steps,
        prefix: str = "",
        locations: bool = False,
        image_digest: str | None = None,
    ) -> list[dict[str, Any]]:
        raws = await self._raws(
            client,
            cluster_id,
            t,
            steps=steps,
            prefix=prefix,
            locations=locations,
            image_digest=image_digest,
        )
        return await self._finish(client, cluster_id, t, raws, steps=steps, prefix=prefix)

    async def _present(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        *,
        steps: _Steps,
        prefix: str = "",
        image_digest: str | None = None,
    ) -> list[dict[str, Any]]:
        """The present rows of the cluster at T, from the rows of the latest runs and not from
        the history (issue 1318, ruling Q14 B): the same rows as the present rows of
        `_reconstruct`, without their paths. An `image_digest` reads that image only. Reads with
        the same inputs share one read, under the limit of the rebuilds (issue 1341). The paths
        are not an input, so the page, the facets and the new findings of one screen share one
        read, and the page reads the paths of its own rows (`page_paths`)."""
        steps.path = "present_rows"
        # the text of T, not the datetime: two equal times with other offsets compare as equal,
        # but a decision compares its times as text, so their answers can differ (issue 1404)
        key = ("present", id(client), cluster_id, t.isoformat(), prefix, image_digest)
        return await _guarded(
            key,
            lambda: self._read_present(
                client, cluster_id, t, steps=steps, prefix=prefix, image_digest=image_digest
            ),
            steps,
            # a read of one image is small and fast: a copy of it would push out the copy of the
            # cluster that the Findings screen uses, when the page of a finding opens (issue 1404)
            keep=cluster_id if image_digest is None else None,
        )

    async def _read_present(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        *,
        steps: _Steps,
        prefix: str,
        image_digest: str | None = None,
    ) -> list[dict[str, Any]]:
        with steps.step("runs"):
            runs = await latest_committed_runs(
                client, cluster_id, t, image_digest=image_digest, prefix=prefix
            )
        steps.pairs = len(runs)
        raws: list[dict[str, Any]] = []
        clock: dict[tuple[str, str], str] = {}
        if runs:  # no scan at T: no rows, so the two steps do not run, as in the rebuild
            # the two reads do not depend on each other, so they run at one time, and the rows
            # in parts: the read of the first seen times takes one place of the limit, and the
            # parts take the others. Thus a backend keeps the limit of its history searches. The
            # two step times overlap (issue 1371)
            limit = get_settings().max_concurrent_past_time_history_searches
            parts = runs_in_parts(runs, max(1, limit - 1))

            async def _rows() -> list[dict[str, Any]]:
                with steps.step("rows"):
                    found = await _each_limited(
                        [
                            lambda p=p: present_raws(client, cluster_id, p, prefix=prefix)
                            for p in parts
                        ],
                        max(1, limit - 1),
                    )
                return [row for part in found for row in part]

            async def _first() -> dict[str, tuple[str, str, str]]:
                with steps.step("first_seen"):
                    return await first_seen_by_finding(
                        client, cluster_id, t, prefix=prefix, image_digest=image_digest
                    )

            reads: list[Callable[[], Awaitable[Any]]] = [_rows, _first]
            raws, first = await _each_limited(reads, 1 if limit == 1 else 2)
            with steps.step("first_seen"):
                # the rows are not shared yet: only this read changes them (issue 1371)
                clock = await run_cpu(set_first_seen(raws, first))
                # one entry for each finding at T, gone ones too: free it before the build
                del first
        steps.rows = len(raws)
        return await self._finish(
            client, cluster_id, t, raws, steps=steps, prefix=prefix, clock=clock
        )

    async def _page_paths(
        self, client: AsyncOpenSearch, cluster_id: str, page: list[dict[str, Any]], *, prefix: str
    ) -> list[dict[str, Any]]:
        """The rows of one page with their paths (`page_paths`)."""
        return await page_paths(client, cluster_id, page, prefix=prefix)

    async def _with_paths(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        rows: list[dict[str, Any]],
        *,
        locations: bool,
        steps: _Steps,
        prefix: str,
    ) -> list[dict[str, Any]]:
        """The rows with their paths, when the read asks for them: a page that shows the Paths
        column, or an export. The shared present rows and the period rows hold no paths, so the
        read takes the paths of its own rows in the step `paths`. The rebuild holds them already.
        A read with no rows has no step `paths`."""
        if steps.path == "full_rebuild" or not (locations and rows):
            return rows
        with steps.step("paths"):
            return await self._page_paths(client, cluster_id, rows, prefix=prefix)

    async def _rows(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        filters: SearchFilters,
        *,
        steps: _Steps,
        prefix: str,
        locations: bool = False,
    ) -> list[dict[str, Any]]:
        """The rows that a read filters: the present rows of the latest runs, or the rebuild of
        the history for the gone rows (issue 1318, ruling Q5). A read with a digest filter takes
        the rows of that image only, not of the whole cluster. These rows are sufficient for the
        facets too: no facet leaves out the digest filter (`counting_filters`)."""
        if filters.present:
            return await self._present(
                client,
                cluster_id,
                t,
                steps=steps,
                prefix=prefix,
                image_digest=filters.image_digest,
            )
        return await self._reconstruct(
            client,
            cluster_id,
            t,
            steps=steps,
            prefix=prefix,
            locations=locations,
            image_digest=filters.image_digest,
        )

    async def _finish(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        raws: list[dict[str, Any]],
        *,
        steps: _Steps,
        prefix: str,
        clock: dict[tuple[str, str], str] | None = None,
    ) -> list[dict[str, Any]]:
        """The rows at T from the scanner rows: the human fields of the replay, the winning
        decision and the SLA verdict. `clock` gives the first seen time of each CVE in each
        image when the rows do not hold all rows of the image (the present rows only)."""
        keys = [r["occurrence"]["finding_key"] for r in raws]
        with steps.step("replay"):
            humans = await finding_states_at(
                client, cluster_id, t, finding_keys=keys, prefix=prefix
            )
        with steps.step("decisions"):
            decisions = await decisions_active_at(client, cluster_id, t, prefix=prefix)
        # on a large cluster each of the two steps below takes seconds: their CPU work gives the
        # event loop turns, so the backend answers other requests in the meantime (issue 1371)
        with steps.step("build"):
            rows = await run_cpu(_build_rows(raws, humans, decisions, t.isoformat()))
        with steps.step("sla"):
            kev = await run_cpu(_kev_map(raws))
            await self._decorate_overdue(client, rows, t, kev=kev, prefix=prefix, clock=clock)
        return rows

    async def _committed_asc(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        scanner: str,
        digest: str,
        *,
        prefix: str,
    ) -> list[dict[str, Any]]:
        """Every committed run of the pair at or before T, by `scan_order`. The caller takes the
        last one as the latest run, so the read never stops at one page (issue 1349)."""
        try:
            return await search_to_exhaustion(
                client,
                index=f"{prefix}javv-scan-events-{cluster_id}-*",
                body={
                    "query": {
                        "bool": {
                            "filter": [
                                {"term": {"cluster_id": cluster_id}},
                                {"term": {"scanner": scanner}},
                                {"term": {"image_digest": digest}},
                                {"range": {"@timestamp": {"lte": t.isoformat()}}},
                            ]
                        }
                    },
                    # one run per scan_order for one scanner and image: a retry that a rollover
                    # copies holds the same run, so a copy that the paging skips loses nothing
                    "sort": [{"scan_order": "asc"}],
                    "size": _PAGE,
                    "_source": [
                        "scan_run_id",
                        "scan_order",
                        "@timestamp",
                        "commit_key",
                        "image_repo",
                        "tag",
                    ],
                },
            )
        except NotFoundError:
            return []

    async def _decorate_overdue(
        self,
        client: AsyncOpenSearch,
        rows: list[dict[str, Any]],
        t: datetime,
        *,
        kev: dict[str, bool],
        prefix: str,
        clock: dict[tuple[str, str], str] | None = None,
    ) -> None:
        if not rows:
            return
        # the D21 group clock across the WHOLE reconstruction (siblings included), judged at T
        # with the recorded KEV value; the row itself keeps `kev: null` (issue 1000, D2). The
        # present rows alone do not hold the gone siblings, so their clock comes from `clock`.
        # The policy is a search, and the verdicts are a step (issue 1371)
        policy = await read_sla_policy(client, prefix=prefix)
        await run_cpu(_judge_rows(rows, policy=policy, now=t, kev=kev, clock=clock))

    async def _from_periods[T](
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        filters: SearchFilters,
        read: Callable[[PeriodsAt], Awaitable[T]],
        *,
        steps: _Steps,
        prefix: str,
    ) -> T | None:
        """The answer of the period rows (issue 1429). With None, the read takes the history."""
        if not get_settings().past_time_periods:
            return None
        self._apply_filters([], filters)  # an unrecorded filter is a 422, as in the history reads
        try:
            async with periods_at(
                client,
                cluster_id,
                t,
                step=steps.step,
                image_digest=filters.image_digest,
                prefix=prefix,
            ) as periods:
                answer = await read(periods)
        except NotFromPeriods as no:
            self._to_history(no, steps)
            return None
        steps.path = "periods"
        return answer

    @staticmethod
    def _to_history(no: NotFromPeriods, steps: _Steps) -> None:
        if no.reason is not None:
            steps.history_reason = no.reason
            PAST_TIME_HISTORY_READS.labels(reason=no.reason).inc()

    # --- the protocol surface ------------------------------------------------

    @staticmethod
    def _apply_filters(rows: list[dict[str, Any]], f: SearchFilters) -> list[dict[str, Any]]:
        if f.kev is not None:
            raise _unrecorded("kev")
        if f.disagree is not None:
            raise _unrecorded("disagree")
        if f.new_within_days is not None:
            # first_seen_at is the findings-cache D21 group clock — occurrences don't record it
            raise _unrecorded("new_within_days")
        if f.new_within_seconds is not None:
            raise _unrecorded("new_within_seconds")
        sev = set(f.severity) if f.severity else None
        # the live `q` is `*text*` with `case_insensitive`, and its `*`/`?` are escaped, so it
        # is a literal contains match, in any case of the ASCII letters
        needle = f.q.translate(ASCII_LOWER) if f.q is not None else None
        out = []
        for r in rows:
            if r["present"] != f.present:
                continue
            # overdue at T filters the reconstruction's OWN read-time verdict (judged at now=t
            # by _decorate_overdue above) — never the live cache's sla_clock_at (issue 363):
            # history has no cache, and the materialized clock describes now, not T
            if f.overdue is not None and r["overdue"] != f.overdue:
                continue
            # unassigned at T (issue 349 §1): answerable from the reconstruction, since
            # occurrences carry the assignee. Mirrors the live clause — an owner is a NON-EMPTY
            # assignee, so a cleared one ("") counts as unowned here too
            if f.unassigned is not None and bool(r.get("assignee")) == f.unassigned:
                continue
            # "No tag" mirrors has_tag_clause: an empty tag and no tag both read as no tag
            if f.untagged is not None and bool(r.get("tag")) == f.untagged:
                continue
            if needle is not None and not any(
                needle in str(v).translate(ASCII_LOWER)
                for v in (*(r.get(k) for k in _Q_FIELDS), *(r.get("namespaces") or []))
                if v is not None
            ):
                continue
            # D46/#274: compare the CANONICAL bucket, mirroring the live filter's target field
            if sev and r["severity_canonical"] not in sev:
                continue
            if f.state and r["state"] not in f.state:
                continue
            # excludes mirror the live PURE-must_not semantics (issue 349): a row MISSING the
            # field survives the exclusion, so `got == want` drops and None/absent passes
            if f.exclude_severity and r["severity_canonical"] in f.exclude_severity:
                continue
            if f.exclude_state and r["state"] in f.exclude_state:
                continue
            checks = (
                (f.scanner, r["scanner"]),
                (f.fixable, r["fixable"]),
                (f.image_digest, r["image_digest"]),
            )
            if any(want is not None and want != got for want, got in checks):
                continue
            # the list filters (issue 949) are MEMBERSHIP, mirroring the live `terms`: an
            # equality test against a list would drop every row and still look like a filter
            in_checks = (
                (f.assignee, r["assignee"]),
                (f.cve_id, r["cve_id"]),
                # ptype IS recorded on occurrences from M8d on — a filter at a past T matches
                # rows as-scanned; v3-era rows carry null and correctly drop out
                (f.ptype, r["ptype"]),
                # package_name likewise rides the occurrence row (issue 492)
                (f.package_name, r["package_name"]),
                # the image names ride the scan record (issue 1294)
                (f.image_repo, r.get("image_repo")),
                (f.tag, r.get("tag")),
            )
            if any(want and got not in want for want, got in in_checks):
                continue
            if f.namespace and not set(f.namespace) & set(r["namespaces"] or []):
                continue
            ex_checks = (
                (f.exclude_assignee, r["assignee"]),
                (f.exclude_ptype, r["ptype"]),
                (f.exclude_cve_id, r["cve_id"]),
                (f.exclude_package_name, r["package_name"]),
                (f.exclude_image_repo, r.get("image_repo")),
                (f.exclude_tag, r.get("tag")),
            )
            if f.exclude_scanner is not None and f.exclude_scanner == r["scanner"]:
                continue
            if any(want and got in want for want, got in ex_checks):
                continue
            if f.exclude_namespace and set(f.exclude_namespace) & set(r["namespaces"] or []):
                continue
            out.append(r)
        return out

    async def findings_snapshot(
        self,
        client: AsyncOpenSearch,
        *,
        cluster_id: str,
        t: datetime,
        filters: SearchFilters,
        sort: str,
        order: str,
        prefix: str = "",
        locations: bool = False,
    ) -> AsyncGenerator[list[dict[str, Any]]]:
        """Every filtered row at T in walk order, in pages: the source of an export. The period
        rows give pages of `_EXPORT_PAGE` rows from one view, so the read holds one page. The
        history gives all rows as one page, from one read (audit F-09).

        The caller closes the read (`aclosing`), also when it stops before the last page. The
        step `write` is the time that the caller uses for its pages."""
        with _Steps("findings_snapshot", cluster_id, t) as steps:
            self._check_order(sort, order)
            self._apply_filters([], filters)  # filter re-validation, before any work
            try:
                pages = self._pages_from_periods(
                    client,
                    cluster_id,
                    t,
                    filters,
                    sort=sort,
                    order=order,
                    steps=steps,
                    prefix=prefix,
                    locations=locations,
                )
                async with aclosing(pages):
                    async for rows in pages:
                        steps.path = "periods"
                        steps.rows += len(rows)
                        with steps.step("write"):
                            yield rows
                return
            except NotFromPeriods as no:
                if steps.path == "periods":  # the caller has rows, so the history is too late
                    raise no.__cause__ or no from None
                self._to_history(no, steps)
            rows = await self._sorted(
                client,
                cluster_id=cluster_id,
                t=t,
                filters=filters,
                sort=sort,
                order=order,
                prefix=prefix,
                locations=locations,
                steps=steps,
            )
            rows = await self._with_paths(
                client, cluster_id, rows, locations=locations, steps=steps, prefix=prefix
            )
            with steps.step("write"):
                yield rows

    async def _pages_from_periods(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        filters: SearchFilters,
        *,
        sort: str,
        order: str,
        steps: _Steps,
        prefix: str,
        locations: bool,
    ) -> AsyncGenerator[list[dict[str, Any]]]:
        if not (get_settings().past_time_periods and _periods_sort(sort, filters)):
            raise NotFromPeriods(None)
        async with periods_at(
            client,
            cluster_id,
            t,
            step=steps.step,
            image_digest=filters.image_digest,
            prefix=prefix,
        ) as periods:
            async for found in periods.walk(filters, sort=sort, order=order, size=_EXPORT_PAGE):
                rows = await self._finish(
                    client, cluster_id, t, found.raws, steps=steps, prefix=prefix, clock=found.clock
                )
                yield await self._with_paths(
                    client, cluster_id, rows, locations=locations, steps=steps, prefix=prefix
                )

    @staticmethod
    def _check_order(sort: str, order: str) -> None:
        if sort not in _SORT_FIELDS:
            raise ValueError(f"sort must be one of {_SORT_FIELDS} for a past as_of")
        if order not in ("asc", "desc"):
            raise ValueError("order must be asc or desc")

    async def _sorted(
        self,
        client: AsyncOpenSearch,
        *,
        cluster_id: str,
        t: datetime,
        filters: SearchFilters,
        sort: str,
        order: str,
        prefix: str,
        locations: bool,
        steps: _Steps,
    ) -> list[dict[str, Any]]:
        # re-validate EVERYTHING before reconstructing — a bad input must cost a 422, not a
        # cluster-wide reconstruction (and never reach an evaluation, per the seam contract)
        self._check_order(sort, order)
        self._apply_filters([], filters)  # filter re-validation, before any work
        reconstructed = await self._rows(
            client, cluster_id, t, filters, steps=steps, prefix=prefix, locations=locations
        )
        # the filter step of each read gives the event loop turns: on a large cluster it takes
        # seconds, and the backend answers other requests in the meantime (issue 1371)
        with steps.step("filter"):
            return await run_cpu(self._sort_rows(reconstructed, filters, sort, order))

    def _filtered(self, rows: list[dict[str, Any]], f: SearchFilters) -> Step[list[dict[str, Any]]]:
        """`_apply_filters` as a step (`query/cpu.py`), in blocks of `PAUSE_EVERY` rows. Each
        block goes through `self._apply_filters`, so a subclass that changes it changes the step."""
        if not rows:
            return self._apply_filters(rows, f)
        out: list[dict[str, Any]] = []
        for start in range(0, len(rows), PAUSE_EVERY):
            yield
            out += self._apply_filters(rows[start : start + PAUSE_EVERY], f)
        return out

    def _sort_rows(
        self, reconstructed: list[dict[str, Any]], filters: SearchFilters, sort: str, order: str
    ) -> Step[list[dict[str, Any]]]:
        rows = yield from self._filtered(reconstructed, filters)

        def _key(r: dict[str, Any]) -> Any:
            v = r.get(sort)
            return (v is None, v)  # nulls last on asc; stable + comparable

        rows.sort(key=lambda r: r["finding_key"])
        rows.sort(key=_key, reverse=order == "desc")
        return rows

    async def findings_page(
        self,
        client: AsyncOpenSearch,
        *,
        cluster_id: str,
        t: datetime,
        filters: SearchFilters,
        sort: str,
        order: str,
        size: int,
        cursor: str | None,
        prefix: str = "",
        locations: bool = False,
    ) -> dict[str, Any]:
        after = _decode(cursor) if cursor is not None else None  # before any work
        with _Steps("findings_page", cluster_id, t) as steps:
            fast = await self._page_from_periods(
                client, cluster_id, t, filters, sort, order, size, after, steps=steps, prefix=prefix
            )
            if fast is not None:
                page, next_cursor, total = fast
                page = await self._with_paths(
                    client, cluster_id, page, locations=locations, steps=steps, prefix=prefix
                )
                if not locations:  # the live rule, as in `_page_of`
                    page = [{k: v for k, v in r.items() if k != "locations"} for r in page]
                return {
                    "data": page,
                    "next_cursor": next_cursor,
                    "total": {"value": total, "relation": "eq"},
                }
            rows = await self._sorted(
                client,
                cluster_id=cluster_id,
                t=t,
                filters=filters,
                sort=sort,
                order=order,
                steps=steps,
                prefix=prefix,
                locations=locations,
            )
            with steps.step("filter"):
                page, next_cursor = await run_cpu(
                    self._page_of(rows, cursor, sort, order, size, locations)
                )
            page = await self._with_paths(
                client, cluster_id, page, locations=locations, steps=steps, prefix=prefix
            )
        return {
            "data": page,
            "next_cursor": next_cursor,
            "total": {"value": len(rows), "relation": "eq"},
        }

    async def _page_from_periods(
        self,
        client: AsyncOpenSearch,
        cluster_id: str,
        t: datetime,
        filters: SearchFilters,
        sort: str,
        order: str,
        size: int,
        after: dict[str, Any] | None,
        *,
        steps: _Steps,
        prefix: str,
    ) -> tuple[list[dict[str, Any]], str | None, int] | None:
        """The rows of the page, the next cursor and the total. The cursor holds the sort value of
        its row (`v`) for the search after it. A cursor of a history read has none, so its walk
        stays on the history. The history read finds its place by `k` in each cursor."""
        if order not in ("asc", "desc") or not _periods_sort(sort, filters):
            return None
        search_after = None
        if after is not None:
            if after.get("s") != sort or after.get("o") != order:
                raise ValueError("invalid cursor")
            if "v" not in after:
                return None
            # OpenSearch refuses other wrong values with a 400, but an empty one stops it (a 500)
            if not isinstance(after.get("k"), str) or after["v"] is None:
                raise ValueError("invalid cursor")
            search_after = [after["v"], after["k"]]
        found = await self._from_periods(
            client,
            cluster_id,
            t,
            filters,
            lambda p: p.page(filters, sort=sort, order=order, size=size, after=search_after),
            steps=steps,
            prefix=prefix,
        )
        if found is None:
            return None
        steps.rows = len(found.raws)
        rows = await self._finish(
            client, cluster_id, t, found.raws, steps=steps, prefix=prefix, clock=found.clock
        )
        next_cursor = None
        if found.next_value is not None:
            last = rows[-1]["finding_key"]
            next_cursor = _encode({"k": last, "s": sort, "o": order, "v": found.next_value})
        return rows, next_cursor, found.total

    def _page_of(
        self,
        rows: list[dict[str, Any]],
        cursor: str | None,
        sort: str,
        order: str,
        size: int,
        locations: bool,
    ) -> Step[tuple[list[dict[str, Any]], str | None]]:
        """The page after `cursor` and the cursor of the next page."""
        if cursor is not None:
            c = _decode(cursor)
            # a cursor is bound to its walk's ordering
            if c.get("s") != sort or c.get("o") != order:
                raise ValueError("invalid cursor")
            last_key = c.get("k")
            idx = None
            for i, r in enumerate(rows):
                if not i % PAUSE_EVERY:
                    yield
                if r["finding_key"] == last_key:
                    idx = i
                    break
            rows_after = rows[idx + 1 :] if idx is not None else rows
        else:
            rows_after = rows
        page = rows_after[:size]
        if not locations:  # the live rule: the paths only on request (issue 1077, D5)
            page = [{k: v for k, v in r.items() if k != "locations"} for r in page]
        next_cursor = (
            _encode({"k": page[-1]["finding_key"], "s": sort, "o": order})
            if len(rows_after) > size
            else None
        )
        return page, next_cursor

    async def findings_facets(
        self,
        client: AsyncOpenSearch,
        *,
        cluster_id: str,
        t: datetime,
        filters: SearchFilters,
        fields: list[str] | None,
        prefix: str = "",
        all_filters: bool = False,
        contains: str | None = None,
    ) -> dict[str, Any]:
        chosen: list[str] = list(fields) if fields is not None else list(_FACET_FIELDS)
        bad = [f for f in chosen if f not in _FACET_FIELDS]
        if bad:
            raise ValueError(f"not facetable (whitelist {_FACET_FIELDS}): {bad}")
        # the live rule (issue 1064). The history has no namespaces or assignee facet, so of the
        # searchable lists only the package type, the image and the tag get here.
        if contains is not None and (len(chosen) != 1 or chosen[0] not in SEARCHABLE_FACETS):
            raise ValueError(f"contains needs exactly one field of {SEARCHABLE_FACETS}")
        with _Steps("findings_facets", cluster_id, t) as steps:
            counted = [name for name in chosen if name not in _EMPTY_FACETS]
            found = await self._from_periods(
                client,
                cluster_id,
                t,
                filters,
                lambda p: p.facets(filters, counted, all_filters=all_filters, contains=contains),
                steps=steps,
                prefix=prefix,
            )
            if found is not None:
                facets, more = found
                out = {"facets": {name: facets.get(name, []) for name in chosen}}
                return out if contains is None else {**out, "more": more}
            reconstructed = await self._rows(
                client, cluster_id, t, filters, steps=steps, prefix=prefix
            )
            with steps.step("filter"):
                out = await run_cpu(
                    self._count_facets(reconstructed, filters, chosen, all_filters, contains)
                )
        return out

    def _count_facets(
        self,
        reconstructed: list[dict[str, Any]],
        filters: SearchFilters,
        chosen: list[str],
        all_filters: bool,
        contains: str | None,
    ) -> Step[dict[str, Any]]:
        rows = yield from self._filtered(reconstructed, filters)
        facets: dict[str, list[dict[str, Any]]] = {}
        for field in chosen:
            if field in _EMPTY_FACETS:  # whitelisted but unrecorded at T — explicit empty
                facets[field] = []
                continue
            # mirrors the live facet: the same filters per facet (issues 949, 979 and 999)
            own_filters = filters if all_filters else counting_filters(filters, field)
            counted = (
                rows
                if own_filters == filters
                else (yield from self._filtered(reconstructed, own_filters))
            )
            counts: dict[Any, dict[str, Any]] = {}
            for i, r in enumerate(counted):
                if not i % PAUSE_EVERY:
                    yield
                if field == "unassigned":
                    # issue 349 §1: an expression, not a stored key — an owner is a NON-EMPTY
                    # assignee (a cleared one is ""), the same reading as the live filter agg
                    # and this reader's own filter above
                    key: Any = not bool(r.get("assignee"))
                elif field == "untagged":  # issue 1294: the same reading over the tag
                    key = not bool(r.get("tag"))
                else:
                    # D46/#274: the severity facet counts the canonical bucket (mirrors the
                    # live facet's field alias — keys are critical/medium/…, never verbatim)
                    key = r["severity_canonical" if field == "severity" else field]
                if key is None:
                    if field != "ptype":
                        continue
                    key = "unknown"  # mirrors the live facet's missing-bucket (the B-1 caveat)
                if key == "" and field in EMPTY_IS_NO_VALUE_FACETS:
                    continue  # mirrors the live facet's `exclude` (issue 1317)
                key = str(key).lower() if isinstance(key, bool) else key
                b = counts.setdefault(key, {"key": key, "count": 0, "by_scanner": {}})
                b["count"] += 1
                b["by_scanner"][r["scanner"]] = b["by_scanner"].get(r["scanner"], 0) + 1
            facets[field] = sorted(counts.values(), key=lambda b: (-b["count"], str(b["key"])))
            if field in _CAPPED_FACETS and contains is None:
                facets[field] = cap_value_search(facets[field])[0]
        if contains is not None:
            # the live include pattern matches each letter in either case: lower() reads the same
            needle = contains.lower()
            (field,) = chosen
            hits = [b for b in facets[field] if needle in str(b["key"]).lower()]
            facets[field], more = cap_value_search(hits)
            return {"facets": facets, "more": more}
        return {"facets": facets}

    async def findings_groups(
        self,
        client: AsyncOpenSearch,
        *,
        cluster_id: str,
        t: datetime,
        filters: SearchFilters,
        by: str,
        size: int,
        cursor: str | None,
        prefix: str = "",
    ) -> dict[str, Any]:
        if by not in _GROUP_FIELDS:
            raise ValueError(f"not groupable at a past as_of (whitelist {_GROUP_FIELDS}): {by!r}")
        # the cursor before any work: each group key is a string, so a cursor with no string key
        # is refused (a 422), never compared with the keys (a TypeError, so a 500)
        after = _decode(cursor).get("a") if cursor is not None else None
        if cursor is not None and not isinstance(after, str):
            raise ValueError("invalid cursor")
        with _Steps("findings_groups", cluster_id, t) as steps:
            # one group more than the page tells if there is a next page
            groups = await self._from_periods(
                client,
                cluster_id,
                t,
                filters,
                lambda p: p.groups(filters, by=by, size=size + 1, after=after),
                steps=steps,
                prefix=prefix,
            )
            if groups is not None:
                page = groups[:size]
                next_cursor = _encode({"a": page[-1]["key"]}) if len(groups) > size else None
                return {"data": page, "next_cursor": next_cursor}
            reconstructed = await self._rows(
                client, cluster_id, t, filters, steps=steps, prefix=prefix
            )
            with steps.step("filter"):
                page, next_cursor = await run_cpu(
                    self._count_groups(reconstructed, filters, by, after, size)
                )
        return {"data": page, "next_cursor": next_cursor}

    def _count_groups(
        self,
        reconstructed: list[dict[str, Any]],
        filters: SearchFilters,
        by: str,
        after: str | None,
        size: int,
    ) -> Step[tuple[list[dict[str, Any]], str | None]]:
        """The page of groups after the key `after`, and the cursor of the next page."""
        buckets: dict[str, dict[str, Any]] = {}
        rows = yield from self._filtered(reconstructed, filters)
        for i, r in enumerate(rows):
            if not i % PAUSE_EVERY:
                yield
            keys = r[by] if by == "namespaces" else [r[by]]
            for key in keys or []:
                if key is None:
                    continue
                b = buckets.setdefault(key, {"key": key, "count": 0, "by_scanner": {}})
                b["count"] += 1
                b["by_scanner"][r["scanner"]] = b["by_scanner"].get(r["scanner"], 0) + 1
        # composite order: key asc
        ordered = sorted(buckets.values(), key=lambda b: b["key"])
        if after is not None:
            ordered = [b for b in ordered if b["key"] > after]
        page = ordered[:size]
        next_cursor = _encode({"a": page[-1]["key"]}) if len(ordered) > size else None
        return page, next_cursor

    async def findings_top_images(
        self,
        client: AsyncOpenSearch,
        *,
        cluster_id: str,
        t: datetime,
        filters: SearchFilters,
        digests: list[str],
        prefix: str = "",
    ) -> dict[str, Any]:
        """The live top-images read at T (issue 1063): the rows of `digests` (the running
        images at T) under the filters, ranked by critical, then high, medium and low, the
        scanners' counts added for the rank only. Same cap and same rule for an image with
        none of the four."""
        self._apply_filters([], filters)  # an unrecorded filter is a 422 before any work
        if not digests:
            return {"images": []}
        with _Steps("findings_top_images", cluster_id, t) as steps:
            images = await self._from_periods(
                client,
                cluster_id,
                t,
                filters,
                lambda p: p.top_images(filters, digests),
                steps=steps,
                prefix=prefix,
            )
            if images is not None:
                return {"images": images}
            reconstructed = await self._rows(
                client, cluster_id, t, filters, steps=steps, prefix=prefix
            )
            with steps.step("filter"):
                ranked = await run_cpu(self._rank_images(reconstructed, filters, digests))
        return {"images": ranked}

    def _rank_images(
        self, reconstructed: list[dict[str, Any]], filters: SearchFilters, digests: list[str]
    ) -> Step[list[dict[str, Any]]]:
        running = set(digests)
        counts: dict[str, dict[str, dict[str, int]]] = {}
        rows = yield from self._filtered(reconstructed, filters)
        for i, r in enumerate(rows):
            if not i % PAUSE_EVERY:
                yield
            if r["image_digest"] not in running:
                continue
            per = counts.setdefault(r["image_digest"], {}).setdefault(r["scanner"], {})
            per[r["severity_canonical"]] = per.get(r["severity_canonical"], 0) + 1
        images = [
            {
                "image_digest": digest,
                "severity_by_scanner": {s: severity_buckets(c) for s, c in by_scanner.items()},
            }
            for digest, by_scanner in counts.items()
        ]
        ranked = [i for i in images if any(top_images_rank(i["severity_by_scanner"]))]
        ranked.sort(key=lambda i: i["image_digest"])
        ranked.sort(key=lambda i: top_images_rank(i["severity_by_scanner"]), reverse=True)
        return ranked[:TOP_IMAGES_SIZE]

    # --- trends + contributors at T (slice 4) ---------------------------------
    # The scans trend and the contributors board read APPEND logs (scan-events, audit-log) —
    # immutable, so the historical answer IS the same aggregation with the window ending at T
    # (the anchored builders; single source with the current-state routes). The FINDINGS trend
    # buckets on the mutable cache in current-state — at a past T it derives from occurrences
    # instead (a reappearance clears the cache's `resolved_at`, so the cache cannot answer
    # history); same limitation class as the cache, one direction stricter.

    async def trends_scans(
        self,
        client: AsyncOpenSearch,
        *,
        cluster_id: str,
        t: datetime,
        days: int,
        filters: ScanFilters | None = None,
        prefix: str = "",
    ) -> dict[str, Any]:
        from backend.query.trends import build_scans_trend_body
        from backend.routers.trends import SCAN_METRICS, _series
        from backend.tenancy.read_path import tenant_search

        # the scan records are an append-only log: each holds the namespaces, image and tag of
        # its own time, so the filters of now apply at T as they are (issue 1293)
        body = build_scans_trend_body(days=days, anchor=t, filters=filters)  # ValueError → 422
        resp = await tenant_search(
            client,
            index=f"{prefix}javv-scan-events-{cluster_id}-*",
            cluster_id=cluster_id,
            body=body,
        )
        aggs = resp.get("aggregations")
        series = _series(aggs["by_scanner"], metrics=SCAN_METRICS) if aggs else {}
        return {"series": series, "days": days}

    async def trends_findings(
        self,
        client: AsyncOpenSearch,
        *,
        cluster_id: str,
        t: datetime,
        days: int,
        prefix: str = "",
    ) -> dict[str, Any]:
        if not 1 <= days <= 365:
            raise ValueError("days must be 1..365")
        start, end = t.date() - timedelta(days=days), t.date()
        with _Steps("trends_findings", cluster_id, t) as steps:
            counted = await self._from_periods(
                client,
                cluster_id,
                t,
                SearchFilters(),
                lambda p: p.trend(start, end),
                steps=steps,
                prefix=prefix,
            )
            if counted is None:
                steps.path = "full_rebuild"
                raws = await _guarded(
                    ("raws", id(client), cluster_id, t, prefix),
                    lambda: self._raws(client, cluster_id, t, steps=steps, prefix=prefix),
                    steps,
                )
                with steps.step("filter"):
                    counted = await run_cpu(self._count_trend(raws, start, end))
            new, resolved = counted

        return {
            "new": _day_axis(new, start, end),
            "resolved": _day_axis(resolved, start, end),
            "resolved_semantics": "scan_resolved",  # same A-m9 label as current-state
            "days": days,
        }

    def _count_trend(
        self, raws: list[dict[str, Any]], start: date, end: date
    ) -> Step[tuple[dict[str, dict[date, int]], dict[str, dict[date, int]]]]:
        """scanner → day → the findings first seen, and the findings resolved, on that day."""

        def _day(iso: str | None) -> date | None:
            if iso is None:
                return None
            return datetime.fromisoformat(iso).date()

        new: dict[str, dict[date, int]] = {}
        resolved: dict[str, dict[date, int]] = {}
        for i, raw in enumerate(raws):
            if not i % PAUSE_EVERY:
                yield
            scanner = raw["occurrence"]["scanner"]
            first = _day(raw["first_seen_at"])
            if first is not None and start <= first <= end:
                bucket = new.setdefault(scanner, {})
                bucket[first] = bucket.get(first, 0) + 1
            gone = _day(raw["resolved_at"])
            if gone is not None and start <= gone <= end:
                bucket = resolved.setdefault(scanner, {})
                bucket[gone] = bucket.get(gone, 0) + 1
        return new, resolved

    async def trends_new_findings(
        self,
        client: AsyncOpenSearch,
        *,
        cluster_id: str,
        t: datetime,
        days: int,
        filters: SearchFilters,
        prefix: str = "",
    ) -> dict[str, Any]:
        """The New findings strip at T (issue 1292): the rows as they stood at T, under the
        filters of the grid, counted by first appearance and canonical severity. Days only:
        the reconstruction has no hourly buckets (ruling 5 of issue 1291)."""
        if not 1 <= days <= 365:
            raise ValueError("days must be 1..365")
        self._apply_filters([], filters)  # filter re-validation, before any work
        start, end = t.date() - timedelta(days=days), t.date()
        with _Steps("trends_new_findings", cluster_id, t) as steps:
            per_severity = await self._from_periods(
                client,
                cluster_id,
                t,
                filters,
                lambda p: p.new_by_day(filters, start, end),
                steps=steps,
                prefix=prefix,
            )
            if per_severity is None:
                reconstructed = await self._rows(
                    client, cluster_id, t, filters, steps=steps, prefix=prefix
                )
                with steps.step("filter"):
                    per_severity = await run_cpu(
                        self._count_new(reconstructed, filters, start, end)
                    )
        return {"series": _day_axis(per_severity, start, end), "days": days, "interval": "day"}

    def _count_new(
        self, reconstructed: list[dict[str, Any]], filters: SearchFilters, start: date, end: date
    ) -> Step[dict[str, dict[date, int]]]:
        """severity → day → the filtered rows first seen on that day."""
        per_severity: dict[str, dict[date, int]] = {}
        rows = yield from self._filtered(reconstructed, filters)
        for i, row in enumerate(rows):
            if not i % PAUSE_EVERY:
                yield
            if row["first_seen_at"] is None:
                continue
            first = datetime.fromisoformat(row["first_seen_at"]).date()
            if start <= first <= end:
                bucket = per_severity.setdefault(row["severity_canonical"], {})
                bucket[first] = bucket.get(first, 0) + 1
        return per_severity

    async def contributors(
        self,
        client: AsyncOpenSearch,
        *,
        cluster_id: str,
        t: datetime,
        days: int,
        prefix: str = "",
    ) -> dict[str, Any]:
        from backend.query.contributors import (
            build_actions_body,
            compute_team_totals,
            compute_ttr_sla,
            empty_totals,
        )
        from backend.routers.contributors import _findings_for, _handling_rows
        from backend.sla.policy import read_sla_policy as _policy
        from backend.tenancy.read_path import tenant_search

        body = build_actions_body(days=days, anchor=t)  # ValueError on bad days → 422
        resp = await tenant_search(
            client, index=f"{prefix}system-audit-log-*", cluster_id=cluster_id, body=body
        )
        aggs = resp.get("aggregations")
        if not aggs:
            return {
                "days": days,
                "leaderboard": [],
                "handled_over_time": [],
                "totals": empty_totals(),
            }

        rows = await _handling_rows(client, cluster_id, days, anchor=t, prefix=prefix)
        findings = await _findings_for(
            client,
            cluster_id,
            sorted({r["finding_key"] for r in rows if r.get("finding_key")}),
            prefix=prefix,
        )
        policy = await _policy(client, prefix=prefix)
        verdicts = compute_ttr_sla(rows, findings, policy=policy)
        by_action = {a["key"]: a["doc_count"] for a in aggs["by_action"]["buckets"]}
        totals = {
            "actions": sum(by_action.values()),
            "by_action": by_action,
            **compute_team_totals(rows, findings, policy=policy),
        }
        leaderboard = []
        for bucket in aggs["by_actor"]["buckets"]:
            actor = bucket["key"]
            v = verdicts.get(actor, {})
            leaderboard.append(
                {
                    "actor": actor,
                    "actions": bucket["doc_count"],
                    "by_action": {a["key"]: a["doc_count"] for a in bucket["by_action"]["buckets"]},
                    "handled": v.get("handled", 0),
                    "median_ttr_seconds": v.get("median_ttr_seconds"),
                    "sla_hit_pct": v.get("sla_hit_pct"),
                }
            )
        timeline = [
            {"date": b["key_as_string"], "count": b["doc_count"]}
            for b in aggs["handled_over_time"]["timeline"]["buckets"]
        ]
        return {
            "days": days,
            "leaderboard": leaderboard,
            "handled_over_time": timeline,
            "totals": totals,
        }
