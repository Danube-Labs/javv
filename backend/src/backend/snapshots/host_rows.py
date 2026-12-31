"""The rows of the host findings (issue 1458): one row for each vulnerability in each source
package, on one host.

A scanner reports a finding for each installed package. The packages of one source share their
vulnerabilities, so `host_rows` puts them into one row. A row counts from `valid_from` until
`valid_to`. The state of a host at T is the rows with `valid_from <= T < valid_to`.

The `_id` of an open row is its `finding_key`, so its triage stays on it for its full life. When a
value changes, `compare_host_scan` gives a copy of the old values, with its end time, and an update
of the open row. A finding that a scan does not report stays as an open row with `present: false`.
JAVV does not keep the pushes, so nothing can build these rows again. No I/O.
"""

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from backend.models.envelope import SEVERITY_RANK, canonical_severity
from backend.snapshots.periods import OPEN_END, time_of

HOST_FINDINGS_SERIES = "javv-host-findings"
HOST_SCANS_SERIES = "javv-host-scans"

# A new finding starts with these. A user or a job changes them later, a scan never does
_HUMAN_DEFAULTS: dict[str, Any] = {
    "state": "open",
    "assignee": None,
    "notes": None,
    "vex_justification": None,
    "state_decision_id": None,
    "pre_stale_status": None,
}
# Only the open row has these. At a past time, the triage comes from the audit log, and JAVV shows
# no EPSS value: it changes each day, and a copy for each change makes the index much larger
_OPEN_ROW_ONLY = (*_HUMAN_DEFAULTS, "epss")
# A change of these updates the open row and makes no copy
_NO_COPY = {"epss", "host_group"}

# The signed kernel is a source package of its own, with the same code. Ubuntu names it
# `linux-signed` or `linux-signed-aws`. Debian adds the architecture: `linux-signed-amd64`
_SIGNED_KERNEL = re.compile(r"^linux-signed(-(amd64|arm64|i386)$)?")


@dataclass(frozen=True)
class RowChange:
    """A change of one open row. Send `ended` and `update` in one bulk request, `ended` first.
    An update with no copy loses the old values, and nothing can build them again."""

    finding_key: str  # the `_id` of the open row
    ended: dict[str, Any] | None  # the old values. Its `_id` is `period_id`
    update: dict[str, Any]  # a partial document: the human fields are never in it


@dataclass(frozen=True)
class HostChange:
    """What one scan changes in the rows of its host."""

    at: str  # the time from which the changes count
    new: list[dict[str, Any]]  # the `_id` of each one is its `finding_key`
    changed: list[RowChange]


def source_name(name: str) -> str:
    return _SIGNED_KERNEL.sub("linux", name)


def host_finding_key(
    cluster_id: str, host_id: str, scanner: str, cve_id: str, source_package: str
) -> str:
    parts = (cluster_id, host_id, scanner, cve_id, source_package)
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def _highest(values: Iterable[float | None]) -> float | None:
    return max((v for v in values if v is not None), default=None)


def _group_values(findings: list[Mapping[str, Any]]) -> dict[str, Any]:
    """The values of one row. The order of the findings must not count: if it does, the same
    result in another order changes the row."""
    word = min(
        (f["severity"] or "" for f in findings),
        key=lambda w: (-SEVERITY_RANK[canonical_severity(w)], w),
    )
    severity = canonical_severity(word)
    packages = sorted({(f["package_name"], f["package_version"]) for f in findings})
    return {
        "severity": word,
        "severity_canonical": severity,
        "severity_rank": SEVERITY_RANK[severity],
        "cvss": _highest(f.get("cvss") for f in findings),
        "epss": _highest(f.get("epss") for f in findings),
        "kev": any(f.get("kev") for f in findings),
        "fixable": any(f.get("fixable") for f in findings),
        "fixed_version": min((v for f in findings if (v := f.get("fixed_version"))), default=None),
        "packages": [{"name": name, "version": version} for name, version in packages],
        "package_count": len(packages),
    }


def host_rows(
    scan: Mapping[str, Any], findings: Iterable[Mapping[str, Any]]
) -> dict[str, dict[str, Any]]:
    """The rows of a scan by their `finding_key`, with the fields that come from the scanner."""
    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for finding in findings:
        group = finding["vuln_id"], source_name(finding["source_package"])
        groups.setdefault(group, []).append(finding)
    rows: dict[str, dict[str, Any]] = {}
    for (cve_id, source_package), group in groups.items():
        key = host_finding_key(
            scan["cluster_id"], scan["host_id"], scan["scanner"], cve_id, source_package
        )
        rows[key] = {
            "kind": "finding",
            "cluster_id": scan["cluster_id"],
            "host_id": scan["host_id"],
            "host_group": scan.get("host_group"),
            "scanner": scan["scanner"],
            "finding_key": key,
            "cve_id": cve_id,
            "source_package": source_package,
            **_group_values(group),
        }
    return rows


def compare_host_scan(
    scan: Mapping[str, Any],
    findings: Iterable[Mapping[str, Any]],
    open_rows: Iterable[Mapping[str, Any]],
) -> HostChange:
    """What the scan `scan` changes. `open_rows` are all open rows of its host and scanner. The
    scan must be the newest one: a scan with a lower `scan_order` changes no row.

    The same scan again gives only what a write that stopped left out."""
    current = {row["finding_key"]: row for row in open_rows}
    # a clock can go back. No row can end before it starts, so the changes then count from the
    # start of the newest row
    at: str = max((scan["@timestamp"], *(r["valid_from"] for r in current.values())), key=time_of)

    def ended(row: Mapping[str, Any]) -> dict[str, Any] | None:
        if time_of(row["valid_from"]) == time_of(at):
            return None  # no T shows it
        return {f: v for f, v in row.items() if f not in _OPEN_ROW_ONLY} | {"valid_to": at}

    new: list[dict[str, Any]] = []
    changed: list[RowChange] = []
    seen = host_rows(scan, findings)
    for key, row in seen.items():
        old = current.get(key)
        if old is None:
            times = {"first_seen_at": at, "sla_clock_at": at, "valid_from": at}
            new.append(row | _HUMAN_DEFAULTS | times | {"present": True, "valid_to": OPEN_END})
            continue
        update = {f: v for f, v in row.items() if old.get(f) != v}
        if not old["present"] or update.keys() - _NO_COPY:
            update |= {"present": True, "valid_from": at}
            changed.append(RowChange(key, ended(old), update))
        elif update:
            changed.append(RowChange(key, None, update))
    for key, old in current.items():
        if old["present"] and key not in seen:
            changed.append(RowChange(key, ended(old), {"present": False, "valid_from": at}))
    return HostChange(at=at, new=new, changed=changed)
