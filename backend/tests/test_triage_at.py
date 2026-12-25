"""The triage at a past time as clauses (issue 1429). The oracle is the code that a read of today
uses for each row: `finding_states_at` for the triage of a person, `project` for the decisions and
`compute_overdue` for the SLA. The clauses run on a real store."""

import asyncio
import random
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from opensearchpy import AsyncOpenSearch

import backend.query.triage_at as triage_at
from backend.audit.writer import append_field_change
from backend.decisions.projection import project
from backend.query.as_of_periods import _count, _facet_counts
from backend.query.human_at import finding_states_at
from backend.query.search import SearchFilters
from backend.query.triage_at import (
    MAX_DECISION_CLAUSES,
    TooMuchTriage,
    TriageAt,
    decision_clauses,
    read_triage,
    triage_of,
)
from backend.sla.overdue import compute_overdue
from backend.sla.policy import SlaPolicy
from backend.triage.bulk import apply_bulk_triage
from backend.triage.state_machine import STATES
from os_env import requires_opensearch
from test_decision_projection import decision

CLUSTER = "cluster-triage-at"
_ALL = {"filter": {"match_all": {}}, "aggs": triage_at.BY_SCANNER}
T = datetime(2026, 7, 9, 12, 0, 0, 400, tzinfo=UTC)  # 400 microseconds: see the overdue cases
POLICY = SlaPolicy()


def _finding(i: int, **over: Any) -> dict[str, Any]:
    severity = over.get("severity_canonical", "high")
    return {
        "finding_key": f"fk-{i}",
        "cluster_id": "c-projection",  # of `decision()`
        "scanner": "trivy",
        "image_digest": "sha256:a",
        "cve_id": "CVE-1",
        "namespaces": ["prod"],
        "severity": severity,
        "severity_canonical": severity,
        "kev": False,
        "sla_clock_at": "2026-07-01T00:00:00.000Z",
        "first_seen_at": "2026-07-01T00:00:00.000Z",
        **over,
    }


async def _found(
    client: AsyncOpenSearch, prefix: str, triage: TriageAt, filters: SearchFilters
) -> set[str]:
    yes, no = triage.clauses(filters)
    resp = await client.search(
        index=f"{prefix}javv-finding-periods-x",
        body={"size": 10_000, "query": {"bool": {"filter": yes, "must_not": no}}},
    )
    return {h["_source"]["finding_key"] for h in resp["hits"]["hits"]}


async def _seed(client: AsyncOpenSearch, prefix: str, findings: list[dict[str, Any]]) -> None:
    lines = [x for f in findings for x in ({"index": {"_id": f["finding_key"]}}, f)]
    resp = await client.bulk(
        index=f"{prefix}javv-finding-periods-x", body=lines, params={"refresh": "true"}
    )
    assert not resp["errors"]


def _judged(row: dict[str, Any], t: datetime = T) -> dict[str, Any]:
    clock = {(row["cve_id"], row["image_digest"]): row["sla_clock_at"]}
    kev = {row["finding_key"]: row["kev"]}
    verdict = compute_overdue([row], policy=POLICY, now=t, kev=kev, clock=clock)
    return {**row, "overdue": verdict[row["finding_key"]].overdue}


def _newest(changes: dict[str, dict[str, Any]]) -> dict[str, Any]:
    order = (1, "2026-07-02T00:00:00+00:00", "e")
    return {field: {k: (order, v) for k, v in of.items()} for field, of in changes.items()}


# --- the clauses against the rules of today ------------------------------------------------------


@requires_opensearch
@pytest.mark.parametrize("seed", range(4))
async def test_the_clauses_find_the_findings_that_the_rules_of_today_find(
    real_os: tuple[AsyncOpenSearch, str], seed: int
) -> None:
    client, prefix = real_os
    rng = random.Random(seed)
    cves, images = [f"CVE-{i}" for i in range(6)], ["sha256:a", "sha256:b", "sha256:c"]
    namespaces, scanners = ["prod", "dev", "ops"], ["trivy", "grype"]
    findings = [
        _finding(
            i,
            cve_id=rng.choice(cves),
            image_digest=rng.choice(images),
            scanner=rng.choice(scanners),
            namespaces=rng.sample(namespaces, rng.randint(0, 2)),
            severity_canonical=rng.choice(["critical", "high", "medium", "low", "negligible"]),
            kev=rng.random() < 0.2,
            sla_clock_at=f"2026-0{rng.randint(1, 7)}-05T00:00:00.000Z",
        )
        for i in range(300)
    ]
    decisions = [
        decision(
            type=rng.choice(["risk_accepted", "not_affected", "ignore_rule"]),
            cve_id=rng.choice(cves),
            apply_both_scanners=(both := rng.random() < 0.5),
            scanner=None if both else rng.choice(scanners),
            scope={
                "images": rng.sample(images, rng.randint(0, 2)),
                "namespaces": rng.sample(namespaces, rng.randint(0, 2)),
            },
            effective_at=f"2026-07-0{rng.randint(1, 3)}T00:00:00+00:00",
            expiry=rng.choice([None, None, "2026-07-08T00:00:00+00:00"]),
        )
        for _ in range(14)
    ]
    keys = [f["finding_key"] for f in findings]
    states = {k: rng.choice(sorted(STATES - {"stale"})) for k in rng.sample(keys, 120)}
    owners = {k: rng.choice(["Alice", "bob", "", None]) for k in rng.sample(keys, 120)}
    await _seed(client, prefix, findings)
    triage = triage_of(
        _newest({"state": states, "assignee": owners}), decisions, POLICY, T, touched=0
    )

    rows = []
    for f in findings:
        state = states.get(f["finding_key"], "open")
        if state == "open" and (won := project(f, decisions, at=T.isoformat())):
            state = won.state
        rows.append(_judged({**f, "state": state, "owner": owners.get(f["finding_key"])}))

    async def same(filters: SearchFilters, want: Any) -> None:
        got = await _found(client, prefix, triage, filters)
        assert got == {r["finding_key"] for r in rows if want(r)}, filters

    for state in STATES:
        await same(SearchFilters(state=[state]), lambda r, s=state: r["state"] == s)
        await same(SearchFilters(exclude_state=[state]), lambda r, s=state: r["state"] != s)
    for pair in (["open", "risk_accepted"], ["not_affected", "acknowledged"]):
        await same(SearchFilters(state=pair), lambda r, p=pair: r["state"] in p)
    await same(SearchFilters(assignee=["Alice"]), lambda r: r["owner"] == "Alice")
    await same(SearchFilters(exclude_assignee=["bob"]), lambda r: r["owner"] != "bob")
    await same(SearchFilters(unassigned=True), lambda r: not r["owner"])
    await same(SearchFilters(unassigned=False), lambda r: bool(r["owner"]))
    await same(SearchFilters(overdue=True), lambda r: r["overdue"])
    await same(SearchFilters(overdue=False), lambda r: not r["overdue"])
    await same(
        SearchFilters(overdue=True, state=["open"], unassigned=True),
        lambda r: r["overdue"] and r["state"] == "open" and not r["owner"],
    )
    resp = await client.search(
        index=f"{prefix}javv-finding-periods-x",
        body={"size": 0, "aggs": {"state": triage.state_counts(), "all": _ALL}},
    )
    found = resp["aggregations"]
    counts = _facet_counts("state", found["state"], _count(found["all"]))
    want = Counter((r["state"], r["scanner"]) for r in rows)
    got = {(s, scanner): n for s, (_, per) in counts.items() for scanner, n in per.items()}
    assert got == want
    assert {s: n for s, (n, _) in counts.items() if n} == Counter(r["state"] for r in rows)
    # the test must see each kind of row, or it proves nothing
    assert any(
        states.get(k, "open") != "open" and project(f, decisions, at=T.isoformat())
        for f in findings
        if (k := f["finding_key"])
    )
    assert {r["state"] for r in rows} == STATES - {"stale"}
    assert {r["overdue"] for r in rows} == {True, False}


@requires_opensearch
async def test_a_time_with_microseconds_gives_the_verdict_of_today(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    client, prefix = real_os
    due = T - timedelta(days=POLICY.high_days)
    clocks = [due.replace(microsecond=0) + timedelta(milliseconds=ms) for ms in (-1, 0, 1)]
    rows = [
        _finding(i, sla_clock_at=c.strftime("%Y-%m-%dT%H:%M:%S.") + f"{c.microsecond // 1000:03}Z")
        for i, c in enumerate(clocks)
    ]
    await _seed(client, prefix, rows)
    for t in (T, T.replace(microsecond=0)):
        triage = triage_of(_newest({"state": {}, "assignee": {}}), [], POLICY, t, touched=0)
        want = {r["finding_key"] for r in rows if _judged({**r, "state": "open"}, t)["overdue"]}
        assert await _found(client, prefix, triage, SearchFilters(overdue=True)) == want
        assert len(want) == (2 if t == T else 1)


def test_an_owner_matches_a_text_in_any_case_of_the_ascii_letters() -> None:
    owners = {"a": "Alice", "b": "Bob", "c": "", "d": "\u00c4rger"}
    triage = triage_of(_newest({"state": {}, "assignee": owners}), [], POLICY, T, touched=0)
    assert triage.owner_contains("LIC") == {"terms": {"finding_key": ["a"]}}
    assert triage.owner_contains("\u00e4rger") == {"terms": {"finding_key": []}}


# --- the number of clauses -----------------------------------------------------------------------


def test_the_decisions_with_one_scope_share_one_clause() -> None:
    scope = {"images": ["sha256:b", "sha256:a"], "namespaces": []}
    one = decision(scope=scope)
    many = [{**one, "cve_id": f"CVE-{i}"} for i in range(2_000)]
    clauses = decision_clauses(many, T.isoformat())
    assert list(clauses) == ["risk_accepted"]
    ((cves, images),) = (c["bool"]["filter"] for c in clauses["risk_accepted"])
    assert len(cves["terms"]["cve_id"]) == 2_000
    assert images == {"terms": {"image_digest": ["sha256:a", "sha256:b"]}}


def _each_with_its_scope(n: int) -> list[dict[str, Any]]:
    one = decision()
    return [
        {**one, "cve_id": f"CVE-{i}", "scope": {"images": [f"sha256:{i}"], "namespaces": []}}
        for i in range(n)
    ]


def test_too_many_decision_clauses_give_an_error() -> None:
    fits = MAX_DECISION_CLAUSES // 2  # a CVE and an image for each decision
    decision_clauses(_each_with_its_scope(fits), T.isoformat())
    with pytest.raises(TooMuchTriage):
        decision_clauses(_each_with_its_scope(fits + 1), T.isoformat())


@requires_opensearch
async def test_opensearch_takes_the_most_clauses_that_a_read_can_send(
    real_os: tuple[AsyncOpenSearch, str],
) -> None:
    client, prefix = real_os
    await _seed(client, prefix, [_finding(1, cve_id="CVE-1", image_digest="sha256:1")])
    decisions = _each_with_its_scope(MAX_DECISION_CLAUSES // 2)
    triage = triage_of(_newest({"state": {}, "assignee": {}}), decisions, POLICY, T, touched=0)
    filters = SearchFilters(state=["risk_accepted"], overdue=False, unassigned=True)
    assert await _found(client, prefix, triage, filters) == {"fk-1"}


# --- the read ------------------------------------------------------------------------------------


async def _change(
    client: AsyncOpenSearch, prefix: str, key: str, field: str, value: str, revision: int
) -> None:
    await append_field_change(
        client,
        actor="alice",
        action="triage",
        entity_type="finding",
        entity_id=key,
        finding_key=key,
        field=field,
        old_value=None,
        new_value=value,
        revision=revision,
        cluster_id=CLUSTER,
        prefix=prefix,
    )


async def _live_findings(client: AsyncOpenSearch, prefix: str, keys: list[str]) -> None:
    """A bulk change also updates the live findings, so they must exist."""
    for key in keys:
        doc = {"finding_key": key, "cluster_id": CLUSTER, "state": "open"}
        await client.index(index=f"{prefix}findings", id=key, body=doc)


async def _read(
    client: AsyncOpenSearch, prefix: str, t: datetime, limit: int = 1_000
) -> dict[str, dict[str, Any]]:
    """finding -> its state and its owner, without the findings that are open with no owner."""
    await client.indices.refresh(index=f"{prefix}system-audit-log-*")
    triage = await read_triage(client, CLUSTER, t, limit=limit, prefix=prefix)
    out: dict[str, dict[str, Any]] = {}
    for name, by in (("state", triage.by_state), ("assignee", triage.by_owner)):
        for value, keys in by.items():
            for key in keys:
                out.setdefault(key, {"state": "open", "assignee": None})[name] = value
    return out


async def _now() -> datetime:
    t = datetime.now(UTC)
    await asyncio.sleep(0.002)  # as in `test_human_at.py`: the store compares milliseconds
    return t


@requires_opensearch
async def test_the_read_gives_the_triage_of_the_replay_at_each_time(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(triage_at, "_PAGE", 3)  # so that each part of the read has several pages
    client, prefix = real_os
    rng = random.Random(7)
    keys = [f"fk-{i}" for i in range(8)]
    await _live_findings(client, prefix, keys)
    await append_field_change(  # the same finding key in another cluster
        client,
        actor="a",
        action="triage",
        entity_type="finding",
        entity_id="fk-0",
        finding_key="fk-0",
        field="state",
        old_value=None,
        new_value="not_affected",
        revision=99,
        cluster_id="another-cluster",
        prefix=prefix,
    )
    times = [await _now()]
    for step in range(40):
        if step % 5 == 4:
            patch = rng.choice([{"state": "resolved"}, {"assignee": "eve"}, {"notes": "n"}])
            some = rng.sample(keys, 4)
            await apply_bulk_triage(
                client, cluster_id=CLUSTER, target_ids=some, patch=patch, actor="a", prefix=prefix
            )
        else:
            field = rng.choice(["state", "assignee", "notes"])
            values = {
                "state": ["open", "acknowledged", "risk_accepted"],
                "assignee": ["alice", "bob", ""],
                "notes": ["x"],
            }
            # the revisions are not in the order of time: a retry can write an older one later
            revision = rng.randint(1, 60)
            await _change(
                client, prefix, rng.choice(keys), field, rng.choice(values[field]), revision
            )
        times.append(await _now())

    seen = set()
    for t in times:
        got = await _read(client, prefix, t)
        replay = await finding_states_at(client, CLUSTER, t, finding_keys=keys, prefix=prefix)
        for key in keys:
            want = {name: replay[key][name] for name in ("state", "assignee")}
            assert got.get(key, {"state": "open", "assignee": None}) == want, (t, key)
            seen.add(want["state"])
    assert seen == {"open", "acknowledged", "risk_accepted", "resolved"}


@requires_opensearch
@pytest.mark.parametrize("bulk", [False, True])
async def test_more_touched_findings_than_the_limit_give_an_error(
    real_os: tuple[AsyncOpenSearch, str], bulk: bool
) -> None:
    client, prefix = real_os
    keys = [f"fk-{i}" for i in range(4)]
    if bulk:
        await _live_findings(client, prefix, keys)
        await apply_bulk_triage(
            client,
            cluster_id=CLUSTER,
            target_ids=keys,
            patch={"state": "resolved"},
            actor="a",
            prefix=prefix,
        )
    else:
        for key in keys:
            await _change(client, prefix, key, "state", "resolved", 1)
    t = await _now()
    assert len(await _read(client, prefix, t, limit=4)) == 4
    with pytest.raises(TooMuchTriage):
        await _read(client, prefix, t, limit=3)


@requires_opensearch
async def test_the_reads_of_one_screen_share_one_read(
    real_os: tuple[AsyncOpenSearch, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, prefix = real_os
    calls: list[datetime] = []
    real = triage_at._read

    async def counted(*args: Any) -> TriageAt:
        calls.append(args[2])
        return await real(*args)

    monkeypatch.setattr(triage_at, "_read", counted)
    t = datetime.now(UTC)
    earlier = t - timedelta(hours=1)

    def read(at: datetime) -> asyncio.Task[TriageAt]:
        return asyncio.create_task(read_triage(client, CLUSTER, at, limit=9, prefix=prefix))

    first, second, other = read(t), read(t), read(earlier)
    await asyncio.sleep(0)
    first.cancel()  # its client went away: the second read still gets the answer
    one = await second
    await other
    with pytest.raises(asyncio.CancelledError):
        await first
    assert sorted(calls) == [earlier, t]
    assert await read(t) is not one  # nothing stays after the read
    assert len(calls) == 3
    assert not triage_at._running
