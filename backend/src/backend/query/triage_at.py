"""The triage of a cluster at a past time, as clauses for a search on the period rows (issue 1429).

The period rows hold what the scanners report, not the triage. A filter on a state, an owner or
"overdue" depends on the triage of the whole cluster at T. This module reads it from the audit log
and from the decisions in force at T. Then it gives clauses that name the findings by their key.

It reads only the newest state and the newest assignee of each finding. The notes, the
justification and the decision of a row come from `query/human_at.py`, for the rows of one page.
The rules are the same: `human_at.py` has the rule for the newest change, and
`decisions/projection.py` has the rule for the winning decision.
"""

import asyncio
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from opensearchpy import AsyncOpenSearch

from backend.decisions.projection import is_active_at, ranked
from backend.query.cpu import Step, run_cpu
from backend.query.human_at import bulk_rows, decisions_active_at
from backend.query.search import ASCII_LOWER, SearchFilters, overdue_clause
from backend.sla.overdue import HANDLED_STATES, overdue_cutoffs
from backend.sla.policy import SlaPolicy, read_sla_policy
from backend.triage.state_machine import STATES

_FIELDS = ("state", "assignee")
_PAGE = 10_000
# the audit log is one shard, so the parts of one read run side by side. An event id is random,
# so the parts have about the same size. An id that is not hexadecimal goes in a part too
_PARTS = (None, "4", "8", "c", None)
BY_SCANNER = {"by_scanner": {"terms": {"field": "scanner", "size": 4}}}
# OpenSearch refuses a query with more than 1,024 clauses. A read uses the clauses of the
# decisions two times at most: in the filter on the state, and in the one on "overdue"
MAX_DECISION_CLAUSES = 450

type _Order = tuple[int, str, str]  # revision, time, event id
type _Newest = dict[str, tuple[_Order, Any]]  # finding_key -> the newest change of one field


class TooMuchTriage(Exception):
    """The triage at T is too large for the clauses of a search."""


def _keys(finding_keys: Iterable[str]) -> dict[str, Any]:
    return {"terms": {"finding_key": list(finding_keys)}}


def _one_of(clauses: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    return {"bool": {"should": clauses, "minimum_should_match": 1, **more}}


def _not(clause: dict[str, Any]) -> dict[str, Any]:
    return {"bool": {"must_not": [clause]}}


@dataclass(frozen=True)
class TriageAt:
    """The triage of one cluster at T."""

    # state -> the findings that a person put in it. A finding that a person put back to "open"
    # is not here: a decision can own it, as an untouched one
    by_state: dict[str, list[str]]
    by_owner: dict[str, list[str]]  # "" is a cleared owner: the finding has none
    by_decision: dict[str, list[dict[str, Any]]]  # state -> the clauses of the decisions
    cutoffs: dict[str, str]
    touched: int

    def _closed(self, states: Collection[str]) -> dict[str, Any]:
        """The findings in one of `states`, which does not hold "open"."""
        own = _keys(k for s in states for k in self.by_state.get(s, []))
        decided = [c for s in states for c in self.by_decision.get(s, [])]
        if not decided:
            return own
        # the triage of a person wins over a decision
        other = _keys(k for s, keys in self.by_state.items() if s not in states for k in keys)
        return _one_of([own, _one_of(decided, must_not=[other])])

    def in_states(self, states: Collection[str]) -> dict[str, Any]:
        if "open" in states:  # each finding that is in no other state
            return _not(self._closed(STATES - set(states)))
        return self._closed(states)

    def state_counts(self) -> dict[str, Any]:
        """The aggregation of the closed states, for `state_buckets`. Each list of keys is in it
        one time: with `in_states` for each state, 50,000 keys go to OpenSearch several times."""
        closed = sorted(STATES - {"open"})
        by_person = {s: _keys(self.by_state.get(s, [])) for s in closed}
        by_decision = {s: _one_of(clauses) for s, clauses in self.by_decision.items()}
        touched = _keys(k for keys in self.by_state.values() for k in keys)
        return {
            "filter": {"match_all": {}},
            "aggs": {
                "person": {"filters": {"filters": by_person}, "aggs": BY_SCANNER},
                "untouched": {
                    "filter": _not(touched),
                    # `filters` refuses an empty list
                    "aggs": {"decision": {"filters": {"filters": by_decision}, "aggs": BY_SCANNER}}
                    if by_decision
                    else {},
                },
            },
        }

    def owned_by(self, owners: Collection[str]) -> dict[str, Any]:
        return _keys(k for owner in owners for k in self.by_owner.get(owner, []))

    def has_owner(self) -> dict[str, Any]:
        return self.owned_by([owner for owner in self.by_owner if owner])

    def owner_contains(self, text: str) -> dict[str, Any]:
        """As the live search field: a contains match, in any case of the ASCII letters."""
        needle = text.translate(ASCII_LOWER)
        return self.owned_by([o for o in self.by_owner if needle in o.translate(ASCII_LOWER)])

    def overdue(self) -> dict[str, Any]:
        clause = overdue_clause(self.cutoffs)
        clause["bool"]["must_not"] = [self._closed(HANDLED_STATES)]
        return clause

    def clauses(self, f: SearchFilters) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The `filter` and the `must_not` clauses of the filters on the triage. The text
        search `q` is not here: its match on an owner is one of several fields."""
        yes: list[dict[str, Any]] = []
        no: list[dict[str, Any]] = []
        if f.state:
            yes.append(self.in_states(f.state))
        if f.exclude_state:
            no.append(self.in_states(f.exclude_state))
        if f.assignee:
            yes.append(self.owned_by(f.assignee))
        if f.exclude_assignee:
            no.append(self.owned_by(f.exclude_assignee))
        if f.unassigned is not None:
            (no if f.unassigned else yes).append(self.has_owner())
        if f.overdue is not None:
            (yes if f.overdue else no).append(self.overdue())
        return yes, no


def _count_leaves(clause: Any) -> int:
    if isinstance(clause, list):
        return sum(_count_leaves(c) for c in clause)
    if "bool" in clause:
        return sum(_count_leaves(c) for c in clause["bool"].values() if isinstance(c, list))
    return 1


def _scope(d: dict[str, Any]) -> tuple[str | None, tuple[str, ...], tuple[str, ...]]:
    scanner = None if d["apply_both_scanners"] else d["scanner"]
    images, namespaces = (d["scope"].get(k) or [] for k in ("images", "namespaces"))
    return scanner, tuple(sorted(images)), tuple(sorted(namespaces))


def _matches(
    cves: list[str], scope: tuple[str | None, tuple[str, ...], tuple[str, ...]]
) -> dict[str, Any]:
    """`projection.matches` as a clause, for all decisions with one scope."""
    scanner, images, namespaces = scope
    clauses: list[dict[str, Any]] = [{"terms": {"cve_id": cves}}]
    if scanner is not None:
        clauses.append({"term": {"scanner": scanner}})
    if images:
        clauses.append({"terms": {"image_digest": list(images)}})
    if namespaces:
        clauses.append({"terms": {"namespaces": list(namespaces)}})
    return {"bool": {"filter": clauses}}


def decision_clauses(decisions: list[dict[str, Any]], at: str) -> dict[str, list[dict[str, Any]]]:
    """state -> the clauses of the findings that a decision puts in it at `at`, before the triage
    of a person. Raises `TooMuchTriage` when a search cannot hold them."""
    by_cve: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for d in decisions:
        if is_active_at(d, at):
            by_cve[d["cve_id"]].append(d)

    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    # the decisions with one scope share a clause: a cluster can have hundreds of decisions
    together: dict[tuple[str, Any], list[str]] = defaultdict(list)
    for cve, own in by_cve.items():
        states = ["not_affected" if d["type"] == "not_affected" else "risk_accepted" for d in own]
        if len(set(states)) == 1:  # each of them gives the same state, so their rank does not count
            for scope in {_scope(d) for d in own}:
                together[states[0], scope].append(cve)
            continue
        above: list[tuple[str, dict[str, Any]]] = []
        for d in ranked(own):
            state = "not_affected" if d["type"] == "not_affected" else "risk_accepted"
            match = _matches([cve], _scope(d))
            # it counts only where no decision with a higher rank gives the other state
            other = [m for s, m in above if s != state]
            out[state].append({"bool": {**match["bool"], "must_not": other}} if other else match)
            above.append((state, match))
    for (state, scope), cves in together.items():
        out[state].append(_matches(sorted(cves), scope))

    if sum(_count_leaves(c) for c in out.values()) > MAX_DECISION_CLAUSES:
        raise TooMuchTriage("decisions")
    return dict(out)


def _add_bulk(
    newest: dict[str, _Newest], bulk: list[dict[str, Any]], touched: set[str], limit: int
) -> Step[None]:
    """Between a change of one finding and a bulk change, the later one wins: they are two entities,
    so their revisions say nothing (`human_at._expand`)."""
    for row in bulk:
        yield
        payload = row.get("new_value_json") or {}
        patch = payload.get("patch") or {}
        for field in _FIELDS:
            if field not in patch:
                continue
            of_field, order = newest[field], (0, row["@timestamp"], row["event_id"])
            for key in payload.get("target_ids") or []:
                if key not in of_field or order[1:] > of_field[key][0][1:]:
                    of_field[key] = (order, patch[field])
                touched.add(key)
        if len(touched) > limit:
            raise TooMuchTriage("findings")


async def _direct_changes(
    client: AsyncOpenSearch, cluster_id: str, t: datetime, prefix: str, limit: int
) -> tuple[dict[str, _Newest], set[str]]:
    """The newest change of each field of each finding, from the changes of one finding."""
    newest: dict[str, _Newest] = {field: {} for field in _FIELDS}
    touched: set[str] = set()

    async def _part(start: str | None, end: str | None) -> None:
        ids = {k: v for k, v in (("gte", start), ("lt", end)) if v is not None}
        body: dict[str, Any] = {
            "size": _PAGE,
            "track_total_hits": False,
            "_source": ["finding_key", "field", "new_value", "revision", "@timestamp", "event_id"],
            "sort": [{"event_id": "asc"}],
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"cluster_id": cluster_id}},
                        {"term": {"entity_type": "finding"}},
                        {"terms": {"field": list(_FIELDS)}},
                        {"range": {"@timestamp": {"lte": t.isoformat()}}},
                        {"range": {"event_id": ids}},
                    ]
                }
            },
        }
        while True:
            resp = await client.search(
                index=f"{prefix}system-audit-log-*",
                body=body,
                # a shard that does not answer gives an error, not a triage with a part missing
                params={
                    "ignore_unavailable": "true",
                    "allow_partial_search_results": "false",
                    # the reply has up to 50,000 rows: without the rest of each hit, it is smaller
                    "filter_path": "hits.hits._source,hits.hits.sort",
                },
            )
            hits = resp.get("hits", {}).get("hits", [])  # with no hit, the reply is empty
            for hit in hits:
                row = hit["_source"]
                key, of_field = row["finding_key"], newest[row["field"]]
                order = (int(row.get("revision") or 0), row["@timestamp"], row["event_id"])
                if key not in of_field or order > of_field[key][0]:
                    of_field[key] = (order, row.get("new_value"))
                touched.add(key)
            if len(touched) > limit:
                raise TooMuchTriage("findings")
            if len(hits) < _PAGE:
                return
            body = {**body, "search_after": hits[-1]["sort"]}

    await asyncio.gather(*(_part(a, b) for a, b in zip(_PARTS, _PARTS[1:], strict=False)))
    return newest, touched


def _next_ms(t: datetime) -> datetime:
    """An SLA clock has no microseconds and `lt` drops those of a limit. So a limit with
    microseconds must go up to the next millisecond. If not, a clock in its millisecond is lost."""
    rest = t.microsecond % 1000
    return t + timedelta(microseconds=1000 - rest) if rest else t


async def _read(
    client: AsyncOpenSearch, cluster_id: str, t: datetime, prefix: str, limit: int
) -> TriageAt:
    direct, bulk, decisions, policy = await asyncio.gather(
        _direct_changes(client, cluster_id, t, prefix, limit),
        bulk_rows(client, cluster_id, t, prefix),
        decisions_active_at(client, cluster_id, t, prefix=prefix),
        read_sla_policy(client, prefix=prefix),
    )
    newest, touched = direct
    await run_cpu(_add_bulk(newest, bulk, touched, limit))
    return triage_of(newest, decisions, policy, t, touched=len(touched))


def triage_of(
    newest: dict[str, _Newest],
    decisions: list[dict[str, Any]],
    policy: SlaPolicy,
    t: datetime,
    *,
    touched: int,
) -> TriageAt:
    by_state: dict[str, list[str]] = defaultdict(list)
    by_owner: dict[str, list[str]] = defaultdict(list)
    for key, (_, state) in newest["state"].items():
        if state != "open":
            by_state[state].append(key)
    for key, (_, owner) in newest["assignee"].items():
        if owner is not None:
            by_owner[owner].append(key)
    return TriageAt(
        by_state=dict(by_state),
        by_owner=dict(by_owner),
        by_decision=decision_clauses(decisions, t.isoformat()),
        cutoffs=overdue_cutoffs(policy, now=_next_ms(t)),
        touched=touched,
    )


# the reads that run now. One screen sends several reads at one T, and each one uses this triage
_running: dict[tuple[Any, ...], "asyncio.Task[TriageAt]"] = {}


async def read_triage(
    client: AsyncOpenSearch, cluster_id: str, t: datetime, *, limit: int, prefix: str = ""
) -> TriageAt:
    """The triage of the cluster at T. Raises `TooMuchTriage` with more than `limit` touched
    findings. The reads with the same inputs share one read while it runs. It is a task of its own,
    so a read whose client goes away does not stop it for the others."""
    # the text of T, as for the reads in `as_of_t.py`: a decision compares its times as text
    key = (asyncio.get_running_loop(), client, cluster_id, t.isoformat(), limit, prefix)
    task = _running.get(key)
    if task is None:
        task = _running[key] = asyncio.create_task(_read(client, cluster_id, t, prefix, limit))

        def _forget(done: "asyncio.Task[TriageAt]") -> None:
            del _running[key]
            if not done.cancelled():
                done.exception()  # read it: an error that no read waits for logs no warning

        task.add_done_callback(_forget)
    return await asyncio.shield(task)
