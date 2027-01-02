"""The period rows (issue 1429): one row for each time in which a finding stays the same.

The history (`snapshots/occurrences.py`) holds one row for each finding in each scan. Most scans
find the same as the scan before them. So a period row holds the values of a finding from
`valid_from` until `valid_to`. The state of a cluster at T is the rows with
`valid_from <= T < valid_to`. A finding that a scan does not report gets a row with
`present: false`, which keeps the values of its last scan. The history stays the source: these
rows can be built again from it.

`compare_scan` compares one scan with the open rows of its image. `ImageBuild` builds all rows of
one image with that comparison, one scan after the other. No I/O.
"""

from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from types import MappingProxyType
from typing import Any

from backend.models.envelope import SEVERITY_RANK, canonical_severity

PERIODS_SERIES = "javv-finding-periods"
# the end of an open row. A date far away, not an empty field: one range clause then finds the
# rows at T
OPEN_END = "9999-12-31T00:00:00+00:00"
# before each scan. As `in_work_from` of a state row: the rows can be wrong at each time
ALL_TIMES = "1970-01-01T00:00:00+00:00"
# the `_id` of the check row of a cluster
CHECK_ID = "check"


@dataclass(frozen=True)
class PeriodChange:
    """What one scan changes in the rows of its image.

    Write `new` first. A write that stops after it leaves two open rows for a finding, and the
    next comparison ends the older one. Write `clocks` last, and in the open rows after the ended
    ones. The comparison sees only open rows, so one with the old clock shows that the write
    stopped."""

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


def valid_at(t: datetime) -> list[dict[str, Any]]:
    """The clauses of the rows that count at T."""
    iso = t.isoformat()
    return [{"range": {"valid_from": {"lte": iso}}}, {"range": {"valid_to": {"gt": iso}}}]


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
        # the rows from before mapping v20 have no value. It counts as false. If not, the first
        # scan after that upgrade starts a new row for each finding
        "kev": bool(finding.get("kev")),
        "locations_total": finding.get("locations_total"),
    }


def _row(
    run: Mapping[str, Any], finding: Mapping[str, Any], *, present: bool, first_seen_at: str
) -> dict[str, Any]:
    return {
        "kind": "period",
        "cluster_id": run["cluster_id"],
        "scanner": run["scanner"],
        "image_digest": run["image_digest"],
        "finding_key": finding["finding_key"],
        "cve_id": finding["vuln_id"],
        "package_name": finding["package_name"],
        "installed_version": finding["package_version"],
        **_values(run, finding),
        "present": present,
        "first_seen_at": first_seen_at,
        "valid_from": run["@timestamp"],
        "valid_to": OPEN_END,
    }


def compare_scan(
    run: Mapping[str, Any],
    findings: Iterable[Mapping[str, Any]],
    open_rows: Iterable[dict[str, Any]],
    known_first: Mapping[str, str] = MappingProxyType({}),
) -> PeriodChange:
    """What the scan `run` (its scan record) changes. `findings` are its history rows, and
    `open_rows` the open rows of its image, of the two scanners: the SLA clock counts them all.
    `known_first` has first seen times from scans that the history lost, by `finding_key`.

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
        row = current.get(key)
        values = _values(run, finding)
        if row is not None and row["present"] and all(row[f] == v for f, v in values.items()):
            continue
        first = row["first_seen_at"] if row else min(known_first.get(key, at), at, key=time_of)
        new[key] = _row(run, finding, present=True, first_seen_at=first)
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


def build_order(runs: Iterable[Mapping[str, Any]]) -> list[tuple[Mapping[str, Any], bool]]:
    """Each scan of one image one time, in the order of time, and if some T shows it as the latest
    one. At one time, such a scan comes first."""
    runs = list(runs)
    shown = {run["commit_key"] for run in visible_runs(runs)}
    each = {run["commit_key"]: run for run in runs}  # a retry can store a scan record two times
    order = [(run, key in shown) for key, run in each.items()]
    return sorted(order, key=lambda r: (time_of(r[0]["@timestamp"]), not r[1]))


def _content(row: Mapping[str, Any]) -> dict[str, Any]:
    """What a row tells about its finding, without the times."""
    times = ("first_seen_at", "sla_clock_at", "valid_from", "valid_to")
    return {field: value for field, value in row.items() if field not in times}


class ImageBuild:
    """Builds the period rows of one image: its scans come in one after the other, in the order of
    `build_order`.

    `known` are the rows that the image has already. `scans` are the scans that the history holds.
    With the full history, no known row counts.

    The retention drops old scans. A known row whose scan is not there any more is the only record
    of that scan. So the build puts it in at its time. Thus the rows and the first seen times from
    lost scans stay (R1 of issue 1429)."""

    def __init__(
        self, known: Iterable[Mapping[str, Any]] = (), scans: Iterable[Mapping[str, Any]] = ()
    ) -> None:
        self._rows: dict[str, dict[str, Any]] = {}
        self._current: dict[str, dict[str, Any]] = {}
        self._first: dict[str, str] = {}
        self._lost: deque[tuple[Mapping[str, Any], bool]] = deque()  # in the order of time
        held: dict[str, set[datetime]] = {}
        for scan in scans:
            held.setdefault(scan["scanner"], set()).add(time_of(scan["@timestamp"]))
        for row in sorted(known, key=lambda r: time_of(r["valid_from"])):
            times, key = held.get(row["scanner"], set()), row["finding_key"]
            first_lost = time_of(row["first_seen_at"]) not in times
            if first_lost:
                self._first[key] = row["first_seen_at"]  # the same in all rows of a finding
            if time_of(row["valid_from"]) not in times:
                self._lost.append((row, True))
            elif first_lost:
                # the history can have no scan with this finding: then only this row knows it
                self._lost.append((row, False))

    def _put_lost(self, until: str) -> None:
        """The known rows up to `until`. If a scan of the history made the row, it counts only when
        its finding has no row yet."""
        while self._lost and time_of(self._lost[0][0]["valid_from"]) <= time_of(until):
            row, always = self._lost.popleft()
            row = {**row, "valid_to": OPEN_END}  # what comes next decides when it ends
            older = self._current.get(row["finding_key"])
            if older is not None:
                if not always or _content(older) == _content(row):
                    continue
                older["valid_to"] = row["valid_from"]
                # a late scan can have the finding before the lost one
                row["first_seen_at"] = min(
                    older["first_seen_at"], row["first_seen_at"], key=time_of
                )
            self._rows[period_id(row)] = self._current[row["finding_key"]] = row

    def add_hidden(self, run: Mapping[str, Any], findings: Iterable[Mapping[str, Any]]) -> None:
        """A scan that no T shows as the latest one. It changes no finding of the rows. But the
        history knows its findings from its time on, as gone ones, and their first seen times and
        clocks count. So a finding with no row yet gets one."""
        self._put_lost(run["@timestamp"])
        for finding in findings:
            key, at = finding["finding_key"], run["@timestamp"]
            if key not in self._current:
                first: str = min(self._first.get(key, at), at, key=time_of)
                row = _row(run, finding, present=False, first_seen_at=first)
                row["sla_clock_at"] = first  # `rows` sets the one of the CVE
                self._rows[period_id(row)] = self._current[key] = row

    def add(self, run: Mapping[str, Any], findings: Iterable[Mapping[str, Any]]) -> None:
        self._put_lost(run["@timestamp"])
        change = compare_scan(run, findings, self._current.values(), self._first)
        for row_id, end in change.ended.items():
            self._rows[row_id]["valid_to"] = end
        for row in change.new:
            self._rows[period_id(row)] = self._current[row["finding_key"]] = row

    def rows(self) -> list[dict[str, Any]]:
        self._put_lost(OPEN_END)
        clocks: dict[str, str] = {}
        for row in self._current.values():
            clock = clocks.get(row["cve_id"], row["first_seen_at"])
            clocks[row["cve_id"]] = min(clock, row["first_seen_at"], key=time_of)
        for row in self._rows.values():
            row["sla_clock_at"] = clocks[row["cve_id"]]
        return list(self._rows.values())


def build_periods(
    runs: Iterable[Mapping[str, Any]], findings: Mapping[str, Iterable[Mapping[str, Any]]]
) -> list[dict[str, Any]]:
    """All period rows of one image with its full history. `runs` are its scan records, and
    `findings` holds the history rows of each scan by its `commit_key`."""
    build = ImageBuild()
    for run, shown in build_order(runs):
        (build.add if shown else build.add_hidden)(run, findings.get(run["commit_key"], ()))
    return build.rows()
