"""Read-time overdue (M5d, FR-10/D21) — a pure function over findings + the policy.

The clock is the EARLIEST `first_seen_at` across the finding's `(cve_id, image_digest)` group
(D21): a package bump creates a new finding_key with a fresh `first_seen_at`, but the vuln has
been sitting on that image since the group's first sighting — the clock never resets. Handled
states (`risk_accepted`/`not_affected`/`resolved`) are never overdue: overdue is a
call-to-action, not a report on settled work. `due_at == now` is due, not past-due (strict >).
"""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

from backend.query.cpu import PAUSE_EVERY, Step, run_all
from backend.sla.policy import SlaPolicy

# shared with the DSL overdue filter (issue 363) — chip and filter must use the SAME set
HANDLED_STATES = frozenset({"risk_accepted", "not_affected", "resolved"})


# a tuple, not a dataclass: a past-time read makes one for each row of a cluster (issue 1371)
class Overdue(NamedTuple):
    overdue: bool
    due_at: str | None  # ISO; None = no SLA for this finding


_NO_SLA = Overdue(overdue=False, due_at=None)


def compute_overdue(
    findings: list[dict[str, Any]],
    *,
    policy: SlaPolicy,
    now: datetime,
    kev: Mapping[str, bool] | None = None,
    clock: Mapping[tuple[str, str], str] | None = None,
) -> dict[str, Overdue]:
    """{finding_key: Overdue} for every input finding. Pure; caller supplies the rows.

    A past-time read gives two maps in place of a copy of each row (issue 1371): `kev` holds the
    KEV value of the scan by finding_key (the row keeps `kev: null`), and `clock` the first seen
    time of each `(cve_id, image_digest)` group, gone rows included. An entry in `clock` is the
    clock of its group, also over an earlier own time of a row; a group with no entry takes the
    earliest own time of its rows."""
    return run_all(overdue_steps(findings, policy=policy, now=now, kev=kev, clock=clock))


def overdue_steps(
    findings: list[dict[str, Any]],
    *,
    policy: SlaPolicy,
    now: datetime,
    kev: Mapping[str, bool] | None = None,
    clock: Mapping[tuple[str, str], str] | None = None,
) -> Step[dict[str, Overdue]]:
    """`compute_overdue` as a step (`query/cpu.py`): a past-time read judges each row of a
    cluster (issue 1371)."""
    earliest: dict[tuple[str, str], datetime] = {}
    for i, doc in enumerate(findings):
        if not i % PAUSE_EVERY:
            yield
        key = (doc["cve_id"], doc["image_digest"])
        if clock is not None and key in clock:
            if key not in earliest:
                earliest[key] = datetime.fromisoformat(clock[key])
            continue
        seen = datetime.fromisoformat(doc["first_seen_at"])
        if key not in earliest or seen < earliest[key]:
            earliest[key] = seen

    out: dict[str, Overdue] = {}
    for i, doc in enumerate(findings):
        if not i % PAUSE_EVERY:
            yield
        is_kev = kev[doc["finding_key"]] if kev is not None else doc.get("kev")
        days = policy.days_for(severity=doc["severity"], kev=bool(is_kev))
        if days is None or doc.get("state") in HANDLED_STATES:
            out[doc["finding_key"]] = _NO_SLA
            continue
        due = earliest[(doc["cve_id"], doc["image_digest"])] + timedelta(days=days)
        out[doc["finding_key"]] = Overdue(overdue=now > due, due_at=due.isoformat())
    return out


def overdue_cutoffs(policy: SlaPolicy, *, now: datetime) -> dict[str, str]:
    """severity/kev → the `sla_clock_at` cutoff (ISO) for the DSL overdue filter (issue 363):
    `clock < cutoff ⟺ overdue`. Strict `lt` mirrors compute_overdue's strict `now > due`
    (`due == now` is due, not past-due). Derived from the LIVE policy at query-build time — the
    doc stores the clock, never the verdict, so a policy edit moves every cutoff instantly."""

    def before(days: float) -> str:
        try:
            return (now - timedelta(days=days)).isoformat()
        except OverflowError:  # a time near year 1 or a very long limit: nothing is overdue
            return datetime.min.replace(tzinfo=UTC).isoformat()

    return {
        "kev": before(policy.kev_days),
        "critical": before(policy.critical_days),
        "high": before(policy.high_days),
        "medium": before(policy.medium_days),
        "low": before(policy.low_days),
    }
