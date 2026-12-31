"""The rows of the host findings (issue 1458): one row for each vulnerability in each source
package, on one host.

A scanner reports a finding for each installed package. The packages of one source share their
vulnerabilities, so `host_rows` puts them into one row. A row counts from `valid_from` until
`valid_to`. The state of a host at T is the rows with `valid_from <= T < valid_to`.

The `_id` of an open row is its `finding_key`, so its triage stays on it for its full life. When a
value changes, `compare_host_scan` gives a copy of the old values, with its end time, and an update
of the open row. A finding that a scan does not report stays as an open row with `present: false`.
JAVV does not keep the pushes, so nothing can build these rows again. No I/O.

The functions are steps (`query/cpu.py`): a push of 50,000 findings gives the event loop turns.
"""

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from backend.core.identifiers import hash_id
from backend.models.envelope import SEVERITY_RANK, canonical_severity
from backend.query.cpu import PAUSE_EVERY, Step
from backend.services.merge import HUMAN_FIELDS
from backend.snapshots.periods import OPEN_END, time_of

HOST_FINDINGS_SERIES = "javv-host-findings"
HOST_SCANS_SERIES = "javv-host-scans"

# A new finding starts with these. A user or a job changes them later, a scan never does
_HUMAN_DEFAULTS: dict[str, Any] = dict.fromkeys(sorted(HUMAN_FIELDS)) | {"state": "open"}
# Only the open row has these. At a past time, the triage comes from the audit log, and JAVV shows
# no EPSS value: it changes each day, and a copy for each change makes the index much larger
_OPEN_ROW_ONLY = HUMAN_FIELDS | {"epss"}
# A change of these updates the open row and makes no copy
_NO_COPY = {"epss", "host_group"}

# The signed kernel is a source package of its own, with the same code. Ubuntu names it
# `linux-signed` or `linux-signed-aws`. Debian adds the architecture at the end:
# `linux-signed-amd64` or `linux-signed-6.12-amd64`
_SIGNED_KERNEL = re.compile(r"^linux-signed(.*?)(-(amd64|arm64|i386))?$")


@dataclass(frozen=True)
class HostChange:
    """What one scan changes in the rows of its host.

    Write `new` and `ended` first, and `updates` only after each of these is in the store. An update
    with no copy loses the old values, and nothing can build them again. A write that stops leaves
    copies with no update: the next comparison takes them as `left_over`. An update holds no triage
    field, so OpenSearch can repeat it when a user changes the row at the same time
    (`retry_on_conflict`)."""

    at: str  # the time from which the changes count
    new: list[dict[str, Any]]  # the `_id` of each one is its `finding_key`
    ended: list[dict[str, Any]]  # copies of old rows. The `_id` of each one is `period_id`
    updates: dict[str, dict[str, Any]]  # `finding_key` -> a partial document for the open row


def host_record_id(scan_run_id: str, host_id: str, scanner: str) -> str:
    """The `_id` in `javv-host-scans`. A host has one record for each cycle: the push of its scan
    replaces the record that tells that nobody scanned it."""
    return hash_id(scan_run_id, host_id, scanner)


def source_name(name: str) -> str:
    return _SIGNED_KERNEL.sub(r"linux\1", name)


def _highest(values: Iterable[float | None]) -> float | None:
    return max((v for v in values if v is not None), default=None)


def _group_values(findings: list[Mapping[str, Any]]) -> dict[str, Any]:
    """The values of one row. The order of the findings must not count: if it does, the same
    result in another order changes the row."""
    word = min(
        (f["severity"] for f in findings),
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
) -> Step[dict[str, dict[str, Any]]]:
    """The rows of a scan by their `finding_key`, with the fields that come from the scanner."""
    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for n, finding in enumerate(findings, 1):
        if n % PAUSE_EVERY == 0:
            yield
        group = finding["vuln_id"], source_name(finding["source_package"])
        groups.setdefault(group, []).append(finding)
    rows: dict[str, dict[str, Any]] = {}
    for n, ((cve_id, source_package), group) in enumerate(groups.items(), 1):
        if n % PAUSE_EVERY == 0:
            yield
        key = hash_id(scan["cluster_id"], scan["host_id"], scan["scanner"], cve_id, source_package)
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


def result_digest(rows: Mapping[str, Mapping[str, Any]]) -> Step[str]:
    """The same digest tells that a scan found the same rows (`host_rows`) as the one before it."""
    digest = hashlib.sha256()
    for n, key in enumerate(sorted(rows), 1):
        if n % PAUSE_EVERY == 0:
            yield
        digest.update(json.dumps(rows[key], sort_keys=True).encode())
    return digest.hexdigest()


def compare_host_scan(
    scan: Mapping[str, Any],
    rows: Mapping[str, dict[str, Any]],
    open_rows: Iterable[Mapping[str, Any]],
    left_over: Iterable[Mapping[str, Any]] = (),
) -> Step[HostChange]:
    """What the scan `scan` changes. `rows` are its rows (`host_rows`), and `open_rows` are all open
    rows of its host and scanner. The scan must be the newest one: a scan with a lower `scan_order`
    changes no row.

    After a push that stopped, `left_over` are the copies that end at or after the time of that
    push. A copy whose open row did not change then counts beside that row."""
    current = {row["finding_key"]: row for row in open_rows}
    # a clock can go back. No row can end before it starts, so the changes then count from the
    # start of the newest row
    at: str = max((scan["@timestamp"], *(r["valid_from"] for r in current.values())), key=time_of)
    not_updated = {
        copy["finding_key"]
        for copy in left_over
        if copy["valid_from"] == current.get(copy["finding_key"], {}).get("valid_from")
    }
    change = HostChange(at=at, new=[], ended=[], updates={})

    def end(row: Mapping[str, Any], update: dict[str, Any]) -> None:
        key = row["finding_key"]
        # no T shows a row that ends when it starts. But a copy that is there must get this end
        if time_of(row["valid_from"]) < time_of(at) or key in not_updated:
            old = {f: v for f, v in row.items() if f not in _OPEN_ROW_ONLY}
            change.ended.append(old | {"valid_to": at})
        change.updates[key] = update | {"valid_from": at}

    for n, (key, row) in enumerate(rows.items(), 1):
        if n % PAUSE_EVERY == 0:
            yield
        old = current.get(key)
        if old is None:
            times = {"first_seen_at": at, "sla_clock_at": at, "valid_from": at}
            change.new.append(
                row | _HUMAN_DEFAULTS | times | {"present": True, "valid_to": OPEN_END}
            )
            continue
        update = {f: v for f, v in row.items() if old.get(f) != v}
        if not old["present"] or update.keys() - _NO_COPY or key in not_updated:
            end(old, update | {"present": True})
        elif update:
            change.updates[key] = update
    for n, (key, old) in enumerate(current.items(), 1):
        if n % PAUSE_EVERY == 0:
            yield
        if key not in rows and (old["present"] or key in not_updated):
            end(old, {"present": False})
    return change
