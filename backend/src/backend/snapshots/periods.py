"""The period rows (issue 1429): one row for each time in which a finding stays the same.

The history (`snapshots/occurrences.py`) holds one row for each finding in each scan. Most scans
find the same as the scan before them. So a period row holds the values of a finding from
`valid_from` until `valid_to`, and the state of a cluster at T is the rows with
`valid_from <= T < valid_to`. A finding that a scan does not report gets a row with
`present: false`, which keeps the values of its last scan. The history stays the source: these
rows can be built again from it.

`compare_scan` compares one scan with the open rows of its image, and `ImageBuild` builds all rows
of one image, one scan after the other, with that comparison. No I/O.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from backend.models.envelope import SEVERITY_RANK, canonical_severity

PERIODS_SERIES = "javv-finding-periods"
# the end of an open row. A date far away, not an empty field: one range clause then finds the
# rows at T
OPEN_END = "9999-12-31T00:00:00+00:00"
# before each scan. As `in_work_from` of a state row: the rows can be wrong at each time
ALL_TIMES = "1970-01-01T00:00:00+00:00"


@dataclass(frozen=True)
class PeriodChange:
    """What one scan changes in the rows of its image. Write `new` first: a write that stops
    after it leaves two open rows for a finding, and the next comparison ends the older one.
    Write `clocks` last, and in the open rows after the ended ones: the comparison sees only open
    rows, so one with the old clock shows that the write stopped."""

    new: list[dict[str, Any]]
    ended: dict[str, str]  # the id of a row -> its `valid_to`
    clocks: dict[str, str]  # cve_id -> the `sla_clock_at` of all its rows, ended ones too


def period_id(row: Mapping[str, Any]) -> str:
    return f"{row['finding_key']}:{row['valid_from']}"


@lru_cache(maxsize=4096)
def time_of(value: str) -> datetime:
    """A time as OpenSearch compares it: a `date` field has no microseconds, and a time with no
    zone is UTC."""
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return at.replace(microsecond=at.microsecond // 1000 * 1000)


def _values(run: Mapping[str, Any], finding: Mapping[str, Any]) -> dict[str, Any]:
    """The values that start a new row when one of them changes."""
    # derived, as the past-time reader does: the rows from before mapping v15 do not hold it
    severity = canonical_severity(finding["severity"] or "")
    return {
        "image_repo": run.get("image_repo"),
        "tag": run.get("tag"),
        "namespaces": finding.get("namespaces") or [],
        "severity": finding["severity"],
        "severity_canonical": severity,
        "severity_rank": SEVERITY_RANK[severity],
        "cvss": finding.get("cvss"),
        "fixable": finding.get("fixable"),
        "fixed_version": finding.get("fixed_version"),
        "ptype": finding.get("ptype"),
        # the rows from before mapping v20 have no value. It counts as false, or the first scan
        # after that upgrade would start a new row for each finding
        "kev": bool(finding.get("kev")),
        "locations_total": finding.get("locations_total"),
    }


def compare_scan(
    run: Mapping[str, Any],
    findings: Iterable[Mapping[str, Any]],
    open_rows: Iterable[dict[str, Any]],
) -> PeriodChange:
    """What the scan `run` (its scan record) changes. `findings` are its history rows, and
    `open_rows` the open rows of its image, of both scanners: the SLA clock counts the two.

    The scan must be newer than each scan of the same scanner in the rows, and those scans must
    be there in full. For another scan, build the image again. The same scan again gives only
    what a write that stopped left out."""
    at = run["@timestamp"]
    ended: dict[str, str] = {}
    current: dict[str, dict[str, Any]] = {}
    for row in sorted(open_rows, key=lambda r: time_of(r["valid_from"])):
        older = current.get(row["finding_key"])
        if older is not None:
            ended[period_id(older)] = row["valid_from"]
        current[row["finding_key"]] = row

    new: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()
    for finding in findings:
        key = finding["finding_key"]
        seen.add(key)
        values = _values(run, finding)
        row = current.get(key)
        if row is not None and row["present"] and all(row[f] == v for f, v in values.items()):
            continue
        new[key] = {
            "kind": "period",
            "cluster_id": run["cluster_id"],
            "scanner": run["scanner"],
            "image_digest": run["image_digest"],
            "finding_key": key,
            "cve_id": finding["vuln_id"],
            "package_name": finding["package_name"],
            "installed_version": finding["package_version"],
            **values,
            "present": True,
            "first_seen_at": at if row is None else row["first_seen_at"],
            "valid_from": at,
            "valid_to": OPEN_END,
        }
    for key, row in current.items():
        if row["scanner"] == run["scanner"] and row["present"] and key not in seen:
            new[key] = row | {"present": False, "valid_from": at}
    for key in new.keys() & current.keys():
        ended[period_id(current[key])] = at

    # the clock of a CVE is its earliest first seen time in the image, gone findings too (D21).
    # It does not change with T: a finding at T has a first seen time at or before T
    clocks: dict[str, str] = {}
    for row in (*current.values(), *new.values()):
        clock = clocks.get(row["cve_id"])
        if clock is None or time_of(row["first_seen_at"]) < time_of(clock):
            clocks[row["cve_id"]] = row["first_seen_at"]
    return PeriodChange(
        new=[row | {"sla_clock_at": clocks[row["cve_id"]]} for row in new.values()],
        ended=ended,
        clocks={
            row["cve_id"]: clocks[row["cve_id"]]
            for row in current.values()
            if time_of(row["sla_clock_at"]) != time_of(clocks[row["cve_id"]])
        },
    )


def scan_rank(run: Mapping[str, Any]) -> tuple[int, datetime, str]:
    """The scan with the highest rank is the newest one of its scanner. The order decides (D40). A
    sender can give one order to two runs, so the time and the key make the answer the same each
    time."""
    return run["scan_order"], time_of(run["@timestamp"]), run["commit_key"]


def visible_runs(runs: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The scans of one image that some T can show as the latest one, in the order of their time.
    The latest scan at T has the highest `scan_order`, so a scan whose clock was ahead of a newer
    scan is never the latest."""
    earliest: dict[str, datetime] = {}
    kept: list[Mapping[str, Any]] = []
    for run in sorted(runs, key=scan_rank, reverse=True):
        at = time_of(run["@timestamp"])
        if run["scanner"] in earliest and at >= earliest[run["scanner"]]:
            continue  # also the copy of a scan record in a second backing index
        earliest[run["scanner"]] = at
        kept.append(run)
    return sorted(kept, key=lambda r: time_of(r["@timestamp"]))


class ImageBuild:
    """Builds the period rows of one image: its scans come in one after the other, in the order of
    `visible_runs`.

    `known` are the rows that the image has already, and `start` is the time of the oldest scan
    that the history holds. The retention drops old scans, so the build goes on from the findings
    as they were just before `start`. Thus they keep the first seen times that the history lost
    (R1 of issue 1429). With the full history, no finding is from before `start`."""

    def __init__(self, known: Iterable[Mapping[str, Any]] = (), *, start: str = ALL_TIMES) -> None:
        self._start = time_of(start)
        self._current: dict[str, dict[str, Any]] = {}
        for row in sorted(known, key=lambda r: time_of(r["valid_from"])):
            at = time_of(row["valid_from"])
            if at < self._start:  # the last one of a finding was valid just before `start`
                before = {**row}
            elif at == self._start and time_of(row["first_seen_at"]) < at:
                # the scan at `start` made this row, and the row before it is not there any more.
                # The opposite of the row makes that scan give the same row again
                before = {**row, "present": not row["present"], "valid_from": row["first_seen_at"]}
            else:
                continue
            # open: the scans that come in decide when it ends
            self._current[row["finding_key"]] = {**before, "valid_to": OPEN_END}
        self._rows = {period_id(row): row for row in self._current.values()}

    def add(self, run: Mapping[str, Any], findings: Iterable[Mapping[str, Any]]) -> None:
        change = compare_scan(run, findings, self._current.values())
        for row_id, end in change.ended.items():
            self._rows[row_id]["valid_to"] = end
        for row in change.new:
            self._rows[period_id(row)] = self._current[row["finding_key"]] = row
        if change.clocks:  # only a known row can have an old clock: the scans come in time order
            for row in self._rows.values():
                row["sla_clock_at"] = change.clocks.get(row["cve_id"], row["sla_clock_at"])

    def rows(self) -> list[dict[str, Any]]:
        """All rows of the image, without those that ended before the oldest scan (R3)."""
        return [r for r in self._rows.values() if time_of(r["valid_to"]) > self._start]


def build_periods(
    runs: Iterable[Mapping[str, Any]], findings: Mapping[str, Iterable[Mapping[str, Any]]]
) -> list[dict[str, Any]]:
    """All period rows of one image with its full history. `runs` are its scan records, and
    `findings` holds the history rows of each scan by its `commit_key`."""
    build = ImageBuild()
    for run in visible_runs(runs):
        build.add(run, findings.get(run["commit_key"], ()))
    return build.rows()
