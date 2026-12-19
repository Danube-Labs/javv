"""M5d SLA policy + read-time overdue (FR-10/D21).

Rulings pinned here:
- Policy = per-canonical-severity days (crit 2 / high 7 / med 30 / low 90, editable) + the KEV
  override (1 day). `negligible`/`unknown` carry **no SLA** (never overdue) — FR-10 names only
  the four actionable buckets, and defaulting the unknown bucket to a deadline would page people
  for unrated noise.
- **D21 clock**: overdue derives from the EARLIEST `first_seen_at` across the finding's
  `(cve_id, image_digest)` group — a package bump (new finding_key, fresh first_seen_at) never
  resets the clock.
- KEV wins over severity (a KEV `low` is due in 1 day).
- States a human/decision already handled (`risk_accepted`, `not_affected`, `resolved`) are never
  overdue — overdue is a call-to-action, not a report on settled work.
- Storage: fleet-wide `system-config` doc (`sla`), LifecycleSettings pattern, read live per request.
"""

import copy
import uuid
from datetime import UTC, datetime
from typing import cast

import httpx
import pytest
from opensearchpy import AsyncOpenSearch

from backend.auth.passwords import hash_password
from backend.main import create_app
from backend.query import as_of_t
from backend.query.as_of_t import AsOfTQuery
from backend.query.cpu import PAUSE_EVERY
from backend.sla.overdue import Overdue, compute_overdue, overdue_steps
from backend.sla.policy import SlaPolicy
from os_env import OS_URL, requires_opensearch

NOW = datetime(2026, 7, 10, tzinfo=UTC)


def f(key: str, **over):
    return {
        "finding_key": key,
        "cve_id": "CVE-1",
        "image_digest": "sha256:aaa",
        "severity": "high",  # canonical bucket (server-derived)
        "kev": False,
        "state": "open",
        "first_seen_at": "2026-07-01T00:00:00+00:00",
        **over,
    }


def test_policy_defaults_and_days_resolution() -> None:
    p = SlaPolicy()
    days = (p.critical_days, p.high_days, p.medium_days, p.low_days, p.kev_days)
    assert days == (2, 7, 30, 90, 1)
    assert p.days_for(severity="critical", kev=False) == 2
    assert p.days_for(severity="low", kev=True) == 1  # KEV override beats severity
    assert p.days_for(severity="negligible", kev=False) is None  # no SLA
    assert p.days_for(severity="unknown", kev=False) is None
    # D46/#274 regression: days_for canonicalizes VERBATIM scanner words — before the fix a
    # real ingested CRITICAL matched nothing and real findings never went overdue
    assert p.days_for(severity="CRITICAL", kev=False) == 2
    assert p.days_for(severity="Medium", kev=False) == 30
    assert p.days_for(severity="crit", kev=False) == 2  # legacy alias still folds in


def test_overdue_uses_the_group_earliest_first_seen_d21() -> None:
    # same (cve, digest): the ORIGINAL package seen 9 days ago, a bumped package seen yesterday —
    # both are judged on the 9-day-old clock (high = 7 days → BOTH overdue)
    old = f("fk-old", first_seen_at="2026-07-01T00:00:00+00:00")
    bumped = f("fk-bumped", first_seen_at="2026-07-09T00:00:00+00:00")
    got = compute_overdue([old, bumped], policy=SlaPolicy(), now=NOW)
    assert got["fk-old"].overdue and got["fk-bumped"].overdue
    assert got["fk-bumped"].due_at == got["fk-old"].due_at  # one clock per group
    # a different digest is a different group — its own clock (1 day old, not overdue)
    other = f("fk-other", image_digest="sha256:bbb", first_seen_at="2026-07-09T00:00:00+00:00")
    got = compute_overdue([other], policy=SlaPolicy(), now=NOW)
    assert not got["fk-other"].overdue


def test_kev_and_no_sla_buckets() -> None:
    kev = f("fk-kev", severity="low", kev=True, first_seen_at="2026-07-08T00:00:00+00:00")
    got = compute_overdue([kev], policy=SlaPolicy(), now=NOW)
    assert got["fk-kev"].overdue  # 2 days old vs the 1-day KEV override
    quiet = f("fk-neg", severity="negligible", first_seen_at="2020-01-01T00:00:00+00:00")
    got = compute_overdue([quiet], policy=SlaPolicy(), now=NOW)
    assert not got["fk-neg"].overdue and got["fk-neg"].due_at is None


def test_handled_states_are_never_overdue() -> None:
    for state in ("risk_accepted", "not_affected", "resolved"):
        handled = f(f"fk-{state}", state=state, first_seen_at="2020-01-01T00:00:00+00:00")
        got = compute_overdue([handled], policy=SlaPolicy(), now=NOW)
        assert not got[f"fk-{state}"].overdue
    # …but open/acknowledged/stale age normally
    for state in ("open", "acknowledged", "stale"):
        live = f(f"fk-{state}", state=state, first_seen_at="2020-01-01T00:00:00+00:00")
        got = compute_overdue([live], policy=SlaPolicy(), now=NOW)
        assert got[f"fk-{state}"].overdue


def test_boundary_exactly_at_deadline_is_not_overdue() -> None:
    # high = 7 days from 2026-07-03 → due 2026-07-10T00:00Z == NOW: due, not past-due
    edge = f("fk-edge", first_seen_at="2026-07-03T00:00:00+00:00")
    got = compute_overdue([edge], policy=SlaPolicy(), now=NOW)
    assert not got["fk-edge"].overdue
    assert got["fk-edge"].due_at == "2026-07-10T00:00:00+00:00"


# --- the two maps of a past-time read (issue 1371): no copy of each row ------------------------

# A past-time row keeps `kev: null` (issue 1000): the verdict takes the KEV value of the scan from
# `kev`. Its group clock comes from `clock`, which also holds the gone rows of the group.
PAST_ROWS = [
    # the clock wins over an earlier own time: 2 days old by the clock (high, not overdue), but
    # 9 days old by its own time (overdue)
    f("fk-clock", cve_id="CVE-A", kev=None, first_seen_at="2026-07-01T00:00:00+00:00"),
    # a group of two rows with no entry in `clock`: the earliest own time, 9 days (overdue both)
    f("fk-own-old", cve_id="CVE-B", kev=None, first_seen_at="2026-07-01T00:00:00+00:00"),
    f("fk-own-new", cve_id="CVE-B", kev=None, first_seen_at="2026-07-09T00:00:00+00:00"),
    # KEV by the map only: a low is due in 1 day, so 2 days by the clock is overdue
    f(
        "fk-kev",
        cve_id="CVE-C",
        severity="low",
        kev=None,
        first_seen_at="2026-07-09T00:00:00+00:00",
    ),
    # an own time that is not parsed: its group has an entry in `clock`
    f("fk-clock-only", cve_id="CVE-A", kev=None, first_seen_at=""),
    f("fk-handled", cve_id="CVE-D", state="resolved", kev=None),
    f("fk-negligible", cve_id="CVE-E", severity="negligible", kev=None),
    f("fk-unknown", cve_id="CVE-F", severity="unknown", kev=None),
    # the verbatim word of a scanner
    f("fk-verbatim", cve_id="CVE-G", severity="CRITICAL", kev=None),
]
PAST_KEV = {r["finding_key"]: r["finding_key"] == "fk-kev" for r in PAST_ROWS}
PAST_CLOCK = {
    ("CVE-A", "sha256:aaa"): "2026-07-08T00:00:00+00:00",
    ("CVE-C", "sha256:aaa"): "2026-07-08T00:00:00+00:00",
    ("CVE-D", "sha256:aaa"): "2020-01-01T00:00:00+00:00",
    ("CVE-E", "sha256:aaa"): "2020-01-01T00:00:00+00:00",
    ("CVE-F", "sha256:aaa"): "2020-01-01T00:00:00+00:00",
    ("CVE-G", "sha256:aaa"): "2026-07-01T00:00:00+00:00",
    ("CVE-Z", "sha256:zzz"): "not a time: a group with no row is not read",
}


def _copied(rows, *, kev, clock):
    """The rows as the past-time read gave them before issue 1371: one copy of each row."""
    return [
        dict(r, kev=kev[r["finding_key"]])
        if clock is None
        else dict(
            r,
            kev=kev[r["finding_key"]],
            first_seen_at=clock.get((r["cve_id"], r["image_digest"]), r["first_seen_at"]),
        )
        for r in rows
    ]


def test_the_two_maps_give_the_verdicts_of_copied_rows() -> None:
    got = compute_overdue(PAST_ROWS, policy=SlaPolicy(), now=NOW, kev=PAST_KEV, clock=PAST_CLOCK)
    want = compute_overdue(
        _copied(PAST_ROWS, kev=PAST_KEV, clock=PAST_CLOCK), policy=SlaPolicy(), now=NOW
    )
    assert got == want
    # the rows tell the rules apart: each of these verdicts changes when one rule breaks
    assert got["fk-clock"] == Overdue(overdue=False, due_at="2026-07-15T00:00:00+00:00")
    assert got["fk-own-old"].overdue and got["fk-own-new"].overdue
    assert got["fk-own-new"].due_at == "2026-07-08T00:00:00+00:00"
    assert got["fk-kev"] == Overdue(overdue=True, due_at="2026-07-09T00:00:00+00:00")
    assert got["fk-clock-only"] == got["fk-clock"]
    for key in ("fk-handled", "fk-negligible", "fk-unknown"):
        assert got[key] == Overdue(overdue=False, due_at=None)
    assert got["fk-verbatim"] == Overdue(overdue=True, due_at="2026-07-03T00:00:00+00:00")


def test_with_no_clock_the_rows_give_the_clock() -> None:
    # the rebuild of the history: every row of a group is in the reconstruction
    rows = [r for r in PAST_ROWS if r["first_seen_at"]]
    got = compute_overdue(rows, policy=SlaPolicy(), now=NOW, kev=PAST_KEV)
    want = compute_overdue(_copied(rows, kev=PAST_KEV, clock=None), policy=SlaPolicy(), now=NOW)
    assert got == want
    assert got["fk-clock"] == Overdue(overdue=True, due_at="2026-07-08T00:00:00+00:00")


def test_the_maps_do_not_change_the_rows() -> None:
    before = copy.deepcopy(PAST_ROWS)
    compute_overdue(PAST_ROWS, policy=SlaPolicy(), now=NOW, kev=PAST_KEV, clock=PAST_CLOCK)
    assert before == PAST_ROWS


def test_overdue_is_a_tuple_of_two_fields() -> None:
    verdict = Overdue(overdue=True, due_at="2026-07-09T00:00:00+00:00")
    assert isinstance(verdict, tuple)
    assert verdict._fields == ("overdue", "due_at")
    assert verdict == (True, "2026-07-09T00:00:00+00:00")


async def test_a_past_time_row_keeps_its_kev_and_its_own_first_seen(monkeypatch) -> None:
    async def policy(client, *, prefix=""):
        return SlaPolicy()

    monkeypatch.setattr(as_of_t, "read_sla_policy", policy)
    rows = copy.deepcopy(PAST_ROWS)
    # the policy read is replaced above, so the client is never used
    client = cast(AsyncOpenSearch, object())
    await AsOfTQuery()._decorate_overdue(
        client, rows, NOW, kev=PAST_KEV, prefix="", clock=PAST_CLOCK
    )
    want = compute_overdue(PAST_ROWS, policy=SlaPolicy(), now=NOW, kev=PAST_KEV, clock=PAST_CLOCK)
    for row, source in zip(rows, PAST_ROWS, strict=True):
        assert row["kev"] is None
        assert row["first_seen_at"] == source["first_seen_at"]
        verdict = want[row["finding_key"]]
        assert (row["overdue"], row["due_at"]) == (verdict.overdue, verdict.due_at)


# --- routes (integration): read for all, write admin-gated + journaled -----------------


@pytest.fixture
async def env():
    client = AsyncOpenSearch(hosts=[OS_URL])
    app = create_app()
    app.state.opensearch = client
    transport = httpx.ASGITransport(app=app)
    jars: list[httpx.AsyncClient] = []

    async def login_with(capabilities: list[str]) -> httpx.AsyncClient:
        username = f"u-{uuid.uuid4().hex[:12]}"
        await client.index(
            index="system-users",
            id=username,
            body={
                "username": username,
                "password_hash": hash_password("sla-route-password"),
                "role": "custom",
                "capabilities": capabilities,
                "must_change": False,
                "disabled": False,
                "auth_source": "local",
                "external_id": None,
                "created_at": "2026-07-05T00:00:00+00:00",
            },
            params={"refresh": "true"},
        )
        http = httpx.AsyncClient(transport=transport, base_url="https://t")
        jars.append(http)
        r = await http.post(
            "/auth/login", json={"username": username, "password": "sla-route-password"}
        )
        assert r.status_code == 200
        return http

    yield login_with, client
    for http in jars:
        await http.aclose()
    await client.close()


@requires_opensearch
async def test_sla_read_for_all_write_admin_gated_and_journaled(env) -> None:
    login_with, client = env
    triager = await login_with(["can_triage"])

    r = await triager.get("/api/v1/settings/sla")
    assert r.status_code == 200 and r.json()["sla"]["critical_days"] == 2  # defaults

    body = {"critical_days": 1, "high_days": 5, "medium_days": 20, "low_days": 60, "kev_days": 0.5}
    assert (await triager.put("/api/v1/settings/sla", json=body)).status_code == 403

    admin = await login_with(["can_manage_settings"])
    # the stored read is lenient (issue 640); the request body stays strict
    extra = await admin.put("/api/v1/settings/sla", json={**body, "added_later": 1})
    assert extra.status_code == 422
    r = await admin.put("/api/v1/settings/sla", json=body)
    assert r.status_code == 200
    assert (await triager.get("/api/v1/settings/sla")).json()["sla"]["critical_days"] == 1

    await client.indices.refresh(index="system-audit-log")
    rows = await client.search(
        index="system-audit-log*",
        body={
            "size": 1,
            "sort": [{"@timestamp": "desc"}],
            "query": {"term": {"action": "sla_policy_change"}},
        },
    )
    assert rows["hits"]["total"]["value"] >= 1  # the edit is journaled (D17)
    # fleet-wide config is journaled with no cluster_id, so the Audit screen shows it (issue 559)
    assert rows["hits"]["hits"][0]["_source"].get("cluster_id") is None

    # restore defaults so re-runs and other suites see the documented values
    from backend.sla.policy import SlaPolicy, write_sla_policy

    await write_sla_policy(client, SlaPolicy(), updated_by="test-restore")


def _fail_audit_once(monkeypatch) -> None:
    from backend.audit import writer

    real = writer._append
    state = {"fired": False}

    async def flaky(*args, **kwargs):
        if not state["fired"]:
            state["fired"] = True
            raise RuntimeError("audit index hiccup")
        return await real(*args, **kwargs)

    monkeypatch.setattr(writer, "_append", flaky)


@requires_opensearch
async def test_sla_put_not_left_unjournaled_on_audit_failure(env, monkeypatch) -> None:
    """A-M5: journal-first — a failed audit append must not leave the policy changed without a
    trail; the policy is unchanged on failure and a retry re-drives it."""
    login_with, client = env
    admin = await login_with(["can_manage_settings"])
    before = (await admin.get("/api/v1/settings/sla")).json()["sla"]["critical_days"]
    body = {
        "critical_days": before + 5,
        "high_days": 7,
        "medium_days": 30,
        "low_days": 90,
        "kev_days": 1,
    }
    _fail_audit_once(monkeypatch)

    with pytest.raises(Exception):  # noqa: B017 — strict audit failure fails the request (500)
        await admin.put("/api/v1/settings/sla", json=body)
    assert (await admin.get("/api/v1/settings/sla")).json()["sla"][
        "critical_days"
    ] == before  # unchanged

    assert (await admin.put("/api/v1/settings/sla", json=body)).status_code == 200
    assert (await admin.get("/api/v1/settings/sla")).json()["sla"]["critical_days"] == before + 5

    from backend.sla.policy import SlaPolicy, write_sla_policy  # restore defaults for other suites

    await write_sla_policy(client, SlaPolicy(), updated_by="test-restore")


@requires_opensearch
async def test_a_stored_policy_with_a_field_this_release_lacks_still_reads(env) -> None:
    """The rollback case (issue 640): a newer release saved the policy with a field this one
    doesn't know. The read drops it instead of 500ing every overdue query and the SLA page."""
    from backend.sla.policy import SLA_KEY, SlaPolicy, write_sla_policy

    login_with, client = env
    triager = await login_with(["can_triage"])
    await client.index(
        index="system-config",
        id=SLA_KEY,
        body={"key": SLA_KEY, "value": {**SlaPolicy().model_dump(), "added_later": 3}},
        params={"refresh": "true"},
    )
    try:
        r = await triager.get("/api/v1/settings/sla")
        assert r.status_code == 200
        assert r.json()["sla"] == SlaPolicy().model_dump()
    finally:
        await write_sla_policy(client, SlaPolicy(), updated_by="test-restore")


def test_the_step_form_pauses_in_each_pass_over_the_rows() -> None:
    """Issue 1371: a past-time read judges each row of a cluster with `overdue_steps`, which
    pauses every `PAUSE_EVERY` rows in each of its two passes, so the event loop gets turns. Its
    verdicts are those of `compute_overdue`."""
    rows = [
        f(
            f"fk-{i}",
            image_digest=f"sha256:{i % 7}",
            first_seen_at=f"2026-07-0{1 + i % 9}T00:00:00+00:00",
        )
        for i in range(2 * PAUSE_EVERY + 1)
    ]
    step = overdue_steps(rows, policy=SlaPolicy(), now=NOW)
    pauses = 0
    while True:
        try:
            next(step)
        except StopIteration as done:
            got = done.value
            break
        pauses += 1
    assert pauses == 6
    assert got == compute_overdue(rows, policy=SlaPolicy(), now=NOW)
    assert len(got) == len(rows)
