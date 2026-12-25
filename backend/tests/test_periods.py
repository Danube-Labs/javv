"""The period rows (issue 1429): one row for each time in which a finding stays the same.

The unit cases hold the comparison of one scan with the open rows of its image. The parity cases
take the seeds of `test_as_of_t_parity.py` and build the period rows from the history in the store.
Then they compare the rows at each time of the seed, present and gone, with the rows that the
rebuild of the history gives.
"""

import random
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

import pytest

from backend.core.bootstrap import INDEX_TEMPLATES
from backend.query.search import SearchFilters
from backend.sla.overdue import HANDLED_STATES, compute_overdue
from backend.sla.policy import SlaPolicy
from backend.snapshots.periods import (
    OPEN_END,
    PERIODS_SERIES,
    ImageBuild,
    PeriodChange,
    build_order,
    build_periods,
    compare_scan,
    period_id,
    visible_runs,
)
from os_env import requires_opensearch
from test_as_of_t_parity import (
    CLUSTER,
    SEEDS,
    RebuildReader,
    _event_times,
    _grid,
    _refresh,
    all_rows,
)

DIGEST = "sha256:" + "aa11" * 16


def _at(day: int, hour: int = 0) -> str:
    return f"2026-11-{day:02d}T{hour:02d}:00:00+00:00"


def _run(order: int, at: str, *, scanner: str = "trivy", **over: Any) -> dict[str, Any]:
    """A scan record, as the catalog holds it."""
    return {
        "commit_key": f"{scanner}-{order}",
        "scan_order": order,
        "@timestamp": at,
        "cluster_id": "c-periods",
        "scanner": scanner,
        "image_digest": DIGEST,
        "image_repo": "registry.example/app",
        "tag": "1.0",
    } | over


def _finding(name: str, *, cve: str = "CVE-2026-0001", **over: Any) -> dict[str, Any]:
    """A history row, as the ingest writes it."""
    return {
        "finding_key": name,
        "vuln_id": cve,
        "package_name": "openssl",
        "package_version": "3.0.1",
        "namespaces": ["shop"],
        "severity": "HIGH",
        "severity_canonical": "high",
        "cvss": 7.5,
        "fixable": True,
        "fixed_version": "3.0.2",
        "ptype": "os",
        "kev": False,
        "locations_total": 0,
    } | over


class Rows:
    """The rows of one image in memory. It writes a change as the store does."""

    def __init__(self) -> None:
        self.by_id: dict[str, dict[str, Any]] = {}

    def open(self) -> list[dict[str, Any]]:
        return [r for r in self.by_id.values() if r["valid_to"] == OPEN_END]

    def add_new(self, change: PeriodChange) -> None:
        for row in change.new:
            assert period_id(row) not in self.by_id
            self.by_id[period_id(row)] = dict(row)

    def end_old(self, change: PeriodChange) -> None:
        for row_id, end in change.ended.items():
            self.by_id[row_id]["valid_to"] = end
        for row in self.by_id.values():
            row["sla_clock_at"] = change.clocks.get(row["cve_id"], row["sla_clock_at"])

    def scan(self, run: dict[str, Any], *findings: dict[str, Any]) -> PeriodChange:
        change = compare_scan(run, findings, self.open())
        self.add_new(change)
        self.end_old(change)
        return change

    def periods(self, finding_key: str) -> list[tuple[str, str, bool]]:
        rows = [r for r in self.by_id.values() if r["finding_key"] == finding_key]
        return sorted((r["valid_from"], r["valid_to"], r["present"]) for r in rows)

    def last(self, finding_key: str) -> dict[str, Any]:
        (row,) = [r for r in self.open() if r["finding_key"] == finding_key]
        return row


NOTHING = PeriodChange(new=[], ended={}, clocks={})


# --- one scan against the open rows ---------------------------------------------------------


def test_a_new_finding_starts_an_open_row() -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a"))
    assert rows.last("a") == {
        "kind": "period",
        "cluster_id": "c-periods",
        "scanner": "trivy",
        "image_digest": DIGEST,
        "finding_key": "a",
        "cve_id": "CVE-2026-0001",
        "package_name": "openssl",
        "installed_version": "3.0.1",
        "image_repo": "registry.example/app",
        "tag": "1.0",
        "namespaces": ["shop"],
        "severity": "HIGH",
        "severity_canonical": "high",
        "severity_rank": 4,
        "cvss": 7.5,
        "fixable": True,
        "fixed_version": "3.0.2",
        "ptype": "os",
        "kev": False,
        "locations_total": 0,
        "present": True,
        "first_seen_at": _at(1),
        "sla_clock_at": _at(1),
        "valid_from": _at(1),
        "valid_to": OPEN_END,
    }


def test_a_scan_with_the_same_findings_changes_nothing() -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a"), _finding("b"))
    assert rows.scan(_run(2, _at(2)), _finding("b"), _finding("a")) == NOTHING


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("severity", "CRITICAL"),
        ("severity", "High"),  # the same severity in other letters: the page shows the word
        ("cvss", 9.1),
        ("cvss", None),
        ("fixable", False),
        ("fixed_version", "3.0.3"),
        ("ptype", None),
        ("kev", True),
        ("namespaces", ["shop", "web"]),
        ("locations_total", 2),
        ("locations_total", None),  # the scan did not report paths, which is not "no paths"
    ],
)
def test_a_changed_value_ends_the_row_and_starts_a_new_one(field: str, value: Any) -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a"))
    rows.scan(_run(2, _at(2)), _finding("a", **{field: value}))
    assert rows.periods("a") == [(_at(1), _at(2), True), (_at(2), OPEN_END, True)]
    assert rows.last("a")[field] == value
    assert rows.last("a")["first_seen_at"] == _at(1)


@pytest.mark.parametrize("over", [{"image_repo": "registry.example/new"}, {"tag": "1.1"}])
def test_a_new_image_name_starts_a_new_row(over: dict[str, str]) -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a"))
    rows.scan(_run(2, _at(2), **over), _finding("a"))
    assert rows.periods("a") == [(_at(1), _at(2), True), (_at(2), OPEN_END, True)]
    assert rows.last("a").items() >= over.items()


def test_the_severity_comes_from_the_word_of_the_scanner() -> None:
    # a history row from before mapping v15 has no `severity_canonical`
    old = _finding("a", severity="Negligible")
    del old["severity_canonical"]
    rows = Rows()
    rows.scan(_run(1, _at(1)), old)
    assert rows.last("a")["severity_canonical"] == "negligible"
    assert rows.last("a")["severity_rank"] == 1


@pytest.mark.parametrize("unrecorded", ["null", "absent"])
def test_a_missing_kev_value_is_not_a_change(unrecorded: str) -> None:
    # the history rows from before mapping v20 have no KEV value
    old = _finding("a", kev=None)
    if unrecorded == "absent":
        del old["kev"]
    rows = Rows()
    rows.scan(_run(1, _at(1)), old)
    assert rows.last("a")["kev"] is False
    assert rows.scan(_run(2, _at(2)), _finding("a", kev=False)) == NOTHING


def test_a_finding_that_a_scan_does_not_report_is_gone() -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a"), _finding("b"))
    change = rows.scan(_run(2, _at(2)), _finding("b"))
    assert [r["finding_key"] for r in change.new] == ["a"]
    assert rows.periods("a") == [(_at(1), _at(2), True), (_at(2), OPEN_END, False)]
    assert rows.scan(_run(3, _at(3)), _finding("b")) == NOTHING  # gone stays gone, in one row


def test_a_clean_scan_ends_each_finding() -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a"), _finding("b"))
    rows.scan(_run(2, _at(2)))
    assert [r["present"] for r in rows.open()] == [False, False]


def test_a_gone_finding_keeps_the_values_of_its_last_scan() -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a"))
    rows.scan(_run(2, _at(2), image_repo="registry.example/new", tag="2.0"))
    gone = rows.last("a")
    assert gone["present"] is False
    assert (gone["image_repo"], gone["tag"]) == ("registry.example/app", "1.0")


def test_a_finding_that_comes_back_keeps_its_first_time() -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a"))
    rows.scan(_run(2, _at(2)))
    rows.scan(_run(3, _at(3)), _finding("a"))
    assert rows.periods("a") == [
        (_at(1), _at(2), True),
        (_at(2), _at(3), False),
        (_at(3), OPEN_END, True),
    ]
    assert rows.last("a")["first_seen_at"] == _at(1)


def test_a_scan_changes_the_rows_of_its_own_scanner_only() -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("t"))
    rows.scan(_run(1, _at(2), scanner="grype"), _finding("g"))
    rows.scan(_run(2, _at(3), scanner="grype"))
    assert rows.last("t")["present"] is True
    assert rows.last("g")["present"] is False


# --- a scan that comes again ----------------------------------------------------------------


def test_the_same_scan_again_changes_nothing() -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a"), _finding("b"), _finding("c"))
    second = [_finding("a", cvss=9.9), _finding("d")]
    rows.scan(_run(2, _at(2)), *second)
    assert rows.scan(_run(2, _at(2)), *second) == NOTHING


@pytest.mark.parametrize("written", [0, 1, 2, 3])
def test_a_write_that_stopped_gets_its_missing_part(written: int) -> None:
    # the writer adds the new rows first and ends the old rows after them. It can stop after any
    # of the new rows, and before the end times
    second = [_finding("a", cvss=9.9), _finding("d", cve="CVE-2026-0002")]  # "b" goes away
    whole, stopped = Rows(), Rows()
    for rows in (whole, stopped):
        rows.scan(_run(1, _at(1)), _finding("a"), _finding("b"))
    whole.scan(_run(2, _at(2)), *second)

    change = compare_scan(_run(2, _at(2)), second, stopped.open())
    assert len(change.new) == 3
    stopped.add_new(PeriodChange(new=change.new[:written], ended={}, clocks={}))
    stopped.scan(_run(2, _at(2)), *second)

    assert stopped.by_id == whole.by_id


# --- the clock of the SLA -------------------------------------------------------------------


def test_a_new_package_of_a_known_cve_takes_the_clock_of_the_cve() -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a"))
    rows.scan(_run(2, _at(5)), _finding("b"))  # the package changed: a new finding, the same CVE
    assert rows.last("b")["first_seen_at"] == _at(5)
    assert rows.last("b")["sla_clock_at"] == _at(1)  # from a gone finding


def test_the_clock_is_shared_between_the_scanners() -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("t"))
    rows.scan(_run(1, _at(2), scanner="grype"), _finding("g"))
    assert rows.last("g")["sla_clock_at"] == _at(1)


def test_an_earlier_scan_of_the_other_scanner_moves_the_clock_back() -> None:
    rows = Rows()
    other = _finding("other", cve="CVE-2026-0002")
    rows.scan(_run(1, _at(5), scanner="grype"), _finding("g"), other)
    rows.scan(_run(2, _at(6), scanner="grype"), _finding("g", cvss=9.9), other)
    # the scan of Trivy started before the two, and it arrives after them
    change = rows.scan(_run(1, _at(3)), _finding("t"))
    assert change.clocks == {"CVE-2026-0001": _at(3)}
    clocks = {(r["finding_key"], r["valid_from"]): r["sla_clock_at"] for r in rows.by_id.values()}
    assert clocks == {
        ("g", _at(5)): _at(3),  # the row that ended too
        ("g", _at(6)): _at(3),
        ("other", _at(5)): _at(5),
        ("t", _at(3)): _at(3),
    }


# --- all rows of one image ------------------------------------------------------------------


def test_only_the_scans_that_a_time_can_show_count() -> None:
    runs = [
        _run(1, _at(1)),
        _run(2, _at(9)),  # its clock was ahead: scan 3 is newer at each time that has scan 2
        _run(3, _at(4)),
        _run(4, _at(4)),  # the same time as scan 3: the newer one counts
        _run(5, _at(6)),
        _run(2, _at(5), scanner="grype"),  # each scanner has its own order
    ]
    kept = [(r["scanner"], r["scan_order"]) for r in visible_runs(reversed(runs))]
    assert kept == [("trivy", 1), ("trivy", 4), ("grype", 2), ("trivy", 5)]


def test_two_scans_in_one_millisecond_have_the_same_time() -> None:
    # OpenSearch keeps a time in milliseconds, so a read finds the two scans at the same times
    early, late = "2026-11-01T00:00:00.123100+00:00", "2026-11-01T00:00:00.123900+00:00"
    kept = visible_runs([_run(1, early), _run(2, late)])
    assert [r["scan_order"] for r in kept] == [2]


def test_a_time_with_no_zone_is_utc() -> None:
    # the ingest once took such a time, and OpenSearch reads it as UTC
    old = _run(1, "2026-11-01T06:00:00")
    built = build_periods([old, _run(2, _at(1, 7))], {"trivy-1": [_finding("a")]})
    assert [(r["valid_from"], r["valid_to"], r["present"]) for r in built] == [
        ("2026-11-01T06:00:00", _at(1, 7), True),
        (_at(1, 7), OPEN_END, False),
    ]


def test_two_times_with_other_offsets_are_compared_as_times() -> None:
    # 08:30+02:00 is 06:30 in UTC, so it is before 07:00 although its text is not
    early = _run(1, "2026-11-01T08:30:00+02:00", scanner="grype")
    built = build_periods(
        [_run(1, _at(1, 7)), early], {"trivy-1": [_finding("t")], "grype-1": [_finding("g")]}
    )
    assert {r["sla_clock_at"] for r in built} == {"2026-11-01T08:30:00+02:00"}


def test_no_namespaces_is_an_empty_list() -> None:
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a", namespaces=None))
    assert rows.last("a")["namespaces"] == []
    assert rows.scan(_run(2, _at(2)), _finding("a", namespaces=[])) == NOTHING


def test_a_build_gives_the_rows_of_the_scans_one_after_the_other() -> None:
    scans = [
        (_run(1, _at(1)), [_finding("a"), _finding("b")]),
        (_run(1, _at(2), scanner="grype"), [_finding("g")]),
        (_run(2, _at(3)), [_finding("a", cvss=9.9)]),
        (_run(3, _at(4)), [_finding("a", cvss=9.9), _finding("b")]),
    ]
    rows = Rows()
    for run, findings in scans:
        rows.scan(run, *findings)
    # a retry across a rollover stores the scan record and the history rows two times
    runs = [run for run, _ in scans] + [scans[0][0]]
    history = {run["commit_key"]: findings * 2 for run, findings in scans}
    built = build_periods(reversed(runs), history)
    assert {period_id(r): r for r in built} == rows.by_id
    assert len(built) == len(rows.by_id) == 6


def test_an_image_with_no_scan_has_no_rows() -> None:
    assert build_periods([], {}) == []


type _Scans = list[tuple[dict[str, Any], list[Any]]]


def _build(known: list[dict[str, Any]], scans: _Scans) -> list[Any]:
    build = ImageBuild(known, [run for run, _ in scans])
    found = {run["commit_key"]: findings for run, findings in scans}
    for run, shown in build_order([run for run, _ in scans]):
        (build.add if shown else build.add_hidden)(run, found[run["commit_key"]])
    return sorted(build.rows(), key=period_id)


def _short_history() -> tuple[_Scans, _Scans]:
    """The scans of six days, and the ones that stay after the retention dropped two."""
    old, gone, back = _finding("old"), _finding("gone"), _finding("back", cve="CVE-2026-0002")
    scans = [
        (_run(1, _at(1)), [old, gone, back]),
        (_run(2, _at(2)), [old, back]),
        (_run(3, _at(3)), [old | {"cvss": 9.0}]),
        (_run(4, _at(4)), [old | {"cvss": 9.0}, back]),
        (_run(5, _at(5)), [old | {"cvss": 1.0}, _finding("new")]),
        (_run(6, _at(6)), [_finding("new"), gone]),
    ]
    return scans, scans[2:]


def test_a_build_from_a_shorter_history_changes_no_row() -> None:
    scans, left = _short_history()
    full = _build([], scans)
    assert _build(full, left) == full
    # from the history alone, the first times are later: the known rows prevent that
    alone = {r["finding_key"]: r["first_seen_at"] for r in _build([], left)}
    assert alone == {"old": _at(3), "gone": _at(6), "back": _at(4), "new": _at(5)}


def test_a_build_after_the_delete_of_the_old_rows_keeps_the_first_times() -> None:
    # R3 deleted the rows that ended before the oldest scan, so only newer rows know the times
    scans, left = _short_history()
    known = [r for r in _build([], scans) if r["valid_to"] > _at(3)]
    for _ in range(2):
        again = _build(known, left)
        assert again == known
        known = again


def test_a_gone_finding_that_no_scan_of_the_history_has_stays() -> None:
    # the oldest scan ended it, and R3 deleted its row from before that scan
    scans = [
        (_run(1, _at(1)), [_finding("a"), _finding("b")]),
        (_run(2, _at(2)), [_finding("a")]),
        (_run(3, _at(3)), [_finding("a")]),
    ]
    known = [r for r in _build([], scans) if r["valid_to"] > _at(2)]
    assert _build(known, scans[1:]) == known
    back = [*scans[1:], (_run(4, _at(4)), [_finding("a"), _finding("b")])]
    assert {r["first_seen_at"] for r in _build(known, back)} == {_at(1)}


def test_with_the_full_history_the_known_rows_do_not_count() -> None:
    scans, _ = _short_history()
    full = _build([], scans)
    wrong = [r | {"first_seen_at": _at(1), "cvss": 0.1, "valid_from": _at(2)} for r in full]
    assert _build(wrong, scans) == full


def test_a_known_row_that_two_scans_opened_counts_one_time() -> None:
    # a push that stopped between the new row and the end of the old one
    scans, left = _short_history()
    full = _build([], scans)
    assert _build([r | {"valid_to": OPEN_END} for r in full], left) == full


def test_a_known_row_goes_on_when_the_scans_do_not_end_it() -> None:
    # a scan that nobody counted before gives the old value again
    known = _build(
        [], [(_run(1, _at(1)), [_finding("a")]), (_run(3, _at(3)), [_finding("a", cvss=9.0)])]
    )
    left = [(_run(2, _at(2)), [_finding("a")]), (_run(3, _at(3)), [_finding("a")])]
    (row,) = _build(known, left)
    assert (row["valid_from"], row["valid_to"], row["cvss"]) == (_at(1), OPEN_END, 7.5)


def test_a_known_clock_follows_the_findings_of_the_image() -> None:
    scans = [(_run(n, _at(n)), [_finding("a")]) for n in (1, 2)]
    earlier = [r | {"sla_clock_at": "2026-10-01T00:00:00+00:00"} for r in _build([], scans)]
    rows = _build(earlier, [(_run(3, _at(3)), [_finding("a"), _finding("b")])])
    assert {r["sla_clock_at"] for r in rows} == {_at(1)}


def test_the_scans_of_two_scanners_that_cross_at_the_retention() -> None:
    # the scan of Grype is later than the one of Trivy, but it arrived first and went first
    trivy, grype = _finding("t"), _finding("g", cve="CVE-2026-0002")
    scans = [
        (_run(1, _at(2, 13), scanner="grype"), [grype]),
        (_run(1, _at(2, 12)), [trivy]),
        (_run(2, _at(3)), [trivy]),
        (_run(2, _at(3, 1), scanner="grype"), [grype]),
    ]
    full = _build([], scans)
    assert _build(full, scans[1:]) == full


def test_a_late_scan_that_is_older_than_a_lost_one() -> None:
    a, b = _finding("a"), _finding("b")
    scans = [
        (_run(1, _at(1)), [a]),
        (_run(3, _at(3)), [a, b]),  # the first scan with `b`
        (_run(2, _at(2)), [a]),  # late: it arrived in the next index
        (_run(4, _at(4)), [a, b]),
    ]
    full = _build([], scans)
    assert _build(full, scans[2:]) == full


def test_a_late_scan_changes_the_rows_from_a_lost_scan() -> None:
    a, b = _finding("a"), _finding("b")
    # the lost scan 3 was the first one with `b`. The late scan 2 has it too, and is older
    known = _build([], [(_run(1, _at(1)), [a]), (_run(3, _at(3)), [a, b])])
    left = [(_run(2, _at(2)), [a, b]), (_run(4, _at(4)), [a, b])]
    first = {r["finding_key"]: r["first_seen_at"] for r in _build(known, left)}
    assert first == {"a": _at(1), "b": _at(2)}
    # the scan 3 ended `b`, and the late scan 2 did not have it before that
    known = _build([], [(_run(1, _at(1)), [a, b]), (_run(3, _at(3)), [a])])
    left = [(_run(2, _at(2)), [a]), (_run(3, _at(3)), [a])]
    for scans in (left, [left[0], (_run(4, _at(4)), [a])]):  # and the scan 3 is lost too
        gone = [r["valid_from"] for r in _build(known, scans) if not r["present"]]
        assert gone == [_at(2)]


def test_two_scanners_with_one_time_at_the_retention() -> None:
    scans = [
        (_run(n, _at(n), scanner=scanner), [_finding(f"{scanner}-a")] * (n != 2 or key))
        for n in (1, 2, 3)
        for key, scanner in enumerate(("trivy", "grype"))
    ]
    full = _build([], scans)
    known = [r for r in full if r["valid_to"] > _at(2)]
    assert _build(known, scans[2:]) == known


def _random_scans(rng: random.Random, *, cross: bool, ahead: bool = False) -> _Scans:
    scans: _Scans = []
    for n in range(8):
        for scanner, minute in (("trivy", 0), ("grype", 30)):
            move = rng.randrange(-29, 30) if cross else 0
            if ahead and rng.random() < 0.2:  # later than the next scans of its scanner
                move += rng.randrange(26, 60) * 60
            at = datetime.fromisoformat(_at(1 + n)) + timedelta(minutes=minute + move + 60)
            found = [
                _finding(f"{scanner}-{i}", cve=f"CVE-2026-000{i % 2}", cvss=rng.randrange(1, 3))
                for i in range(4)
                if rng.random() < 0.7
            ]
            scans.append((_run(n, at.isoformat(), scanner=scanner), found))
    return scans


@pytest.mark.parametrize(
    ("cross", "ahead"),
    [(False, False), (True, False), (True, True)],
    ids=["in order", "crossed", "clock ahead"],
)
def test_random_scans_and_a_retention(cross: bool, ahead: bool) -> None:
    """The scans arrive in one order and have times in another one. The retention drops the ones
    that arrived first. The rows that the image has must stay, also over a second build."""
    changed = 0
    for seed in range(400):
        rng = random.Random(seed)
        scans = _random_scans(rng, cross=cross, ahead=ahead)
        full = _build([], scans)
        left = scans[rng.randrange(1, 13) :]
        assert _build(full, left) == full, seed
        # R3 deletes by the oldest scan that stays
        oldest = min((run["@timestamp"] for run, _ in left), key=datetime.fromisoformat)
        known = [r for r in full if r["valid_to"] > oldest]
        changed += known != full
        again = _build(known, left)
        assert again == known, seed
    assert changed > 300


def test_random_scans_and_a_late_one_after_a_retention() -> None:
    """The late scan arrives when the history has lost older scans. The build must give the first
    times, the clocks and the present rows of a build that knows each scan. For a gone finding, the
    values can be those of an older scan: a lost scan that changed nothing left no row."""

    def told(rows: list[dict[str, Any]]) -> dict[str, Any]:
        still = [r for r in rows if r["valid_to"] == OPEN_END]
        assert len({r["finding_key"] for r in still}) == len(still)
        return {
            r["finding_key"]: (r["present"] and r["cvss"], r["first_seen_at"], r["sla_clock_at"])
            for r in still
        }

    for seed in range(600):
        rng = random.Random(seed)
        scans = _random_scans(rng, cross=True)
        late = scans.pop(rng.randrange(0, 12))
        left = scans[rng.randrange(1, 11) :]
        known = _build([], scans)
        if rng.random() < 0.5:  # the job deleted the old rows before the late scan arrived
            oldest = min((run["@timestamp"] for run, _ in left), key=datetime.fromisoformat)
            known = [r for r in known if r["valid_to"] > oldest]
        rows = _build(known, [*left, late])
        assert told(rows) == told(_build([], [*scans, late])), seed
        assert _build(rows, [*left, late]) == rows, seed


def test_the_first_seen_time_and_the_clock_count_each_scan() -> None:
    """Also a scan that no time shows as the latest one, because its clock was ahead."""
    hidden = 0
    for seed in range(400):
        scans = _random_scans(random.Random(seed), cross=True, ahead=True)
        first: dict[str, str] = {}
        clock: dict[str, str] = {}
        for run, findings in scans:
            for f in findings:
                for known, key in ((first, f["finding_key"]), (clock, f["vuln_id"])):
                    known[key] = min(known.get(key, run["@timestamp"]), run["@timestamp"])
        rows = _build([], scans)
        assert {r["finding_key"]: r["first_seen_at"] for r in rows} == first, seed
        assert {r["cve_id"]: r["sla_clock_at"] for r in rows} == clock, seed
        hidden += sum(not shown for _, shown in build_order([run for run, _ in scans]))
        # the ingest writes the next scan from the open rows alone. It must give the same rows
        next_run = _run(99, _at(20))
        want = _build([], [*scans, (next_run, scans[0][1])])
        change = compare_scan(next_run, scans[0][1], [r for r in rows if r["valid_to"] == OPEN_END])
        got = {r["finding_key"]: r["first_seen_at"] for r in change.new}
        assert got.items() <= {r["finding_key"]: r["first_seen_at"] for r in want}.items(), seed
    assert hidden > 100


def test_two_runs_with_one_order_give_one_answer() -> None:
    runs = [_run(1, _at(1)), _run(1, _at(2), commit_key="other"), _run(2, _at(3))]
    want = [_at(1), _at(2), _at(3)]
    assert [r["@timestamp"] for r in visible_runs(runs)] == want
    assert [r["@timestamp"] for r in visible_runs(runs[::-1])] == want


def test_the_mapping_holds_each_field_of_a_row() -> None:
    template = INDEX_TEMPLATES[PERIODS_SERIES]
    assert template["index_patterns"] == [f"{PERIODS_SERIES}-*"]
    mapped = template["template"]["mappings"]["properties"]
    rows = Rows()
    rows.scan(_run(1, _at(1)), _finding("a"))
    of_a_state_row = {"applied_orders", "scans_in_work", "in_work_from"}
    of_a_check_row = {"checked_to", "oldest_scan", "history_indices", "history_from"}
    assert set(mapped) == set(rows.last("a")) | of_a_state_row | of_a_check_row


# --- against the reader of today ------------------------------------------------------------

_SAME = (
    "scanner",
    "image_digest",
    "image_repo",
    "tag",
    "namespaces",
    "cve_id",
    "package_name",
    "installed_version",
    "severity",
    "severity_canonical",
    "severity_rank",
    "cvss",
    "fixable",
    "fixed_version",
    "ptype",
    "locations_total",
)


def _ms(value: str | datetime) -> datetime:
    at = datetime.fromisoformat(value) if isinstance(value, str) else value
    return at.replace(microsecond=at.microsecond // 1000 * 1000)


async def _history(client: Any, prefix: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    async def docs(series: str) -> list[dict[str, Any]]:
        resp = await client.search(
            index=f"{prefix}{series}-{CLUSTER}-*", body={"size": 10_000, "query": {"match_all": {}}}
        )
        assert resp["hits"]["total"]["value"] == len(resp["hits"]["hits"])
        return [h["_source"] for h in resp["hits"]["hits"]]

    by_commit: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in await docs("javv-finding-occurrences"):
        by_commit[row["commit_key"]].append(row)
    return await docs("javv-scan-events"), by_commit


@requires_opensearch
@pytest.mark.parametrize("seed", list(SEEDS))
async def test_the_rows_at_each_time_are_the_rows_of_the_rebuild(real_os: Any, seed: str) -> None:
    client, prefix = real_os
    await SEEDS[seed](client, prefix)
    await _refresh(client, prefix)
    runs, history = await _history(client, prefix)
    images = {r["image_digest"] for r in runs}
    built = [
        row
        for digest in images
        for row in build_periods((r for r in runs if r["image_digest"] == digest), history)
    ]
    assert len({period_id(r) for r in built}) == len(built)

    reader, seen = RebuildReader(), {True: 0, False: 0}
    events, _ = await _event_times(client, prefix)
    for t in _grid(events):
        at = [r for r in built if _ms(r["valid_from"]) <= _ms(t) < _ms(r["valid_to"])]
        mine = {(r["present"], r["finding_key"]): r for r in at}
        assert len(mine) == len(at)
        theirs = {
            (present, r["finding_key"]): r
            for present in (True, False)
            for r in await all_rows(
                reader.findings_snapshot(
                    client,
                    cluster_id=CLUSTER,
                    t=t,
                    filters=SearchFilters(present=present),
                    sort="severity_rank",
                    order="desc",
                    prefix=prefix,
                )
            )
        }
        assert mine.keys() == theirs.keys(), t
        verdicts = compute_overdue(
            at,
            policy=SlaPolicy(),
            now=t,
            kev={r["finding_key"]: r["kev"] for r in at},
            clock={(r["cve_id"], r["image_digest"]): r["sla_clock_at"] for r in at},
        )
        for key, row in mine.items():
            want = theirs[key]
            seen[row["present"]] += 1
            assert {f: row[f] for f in _SAME} == {f: want[f] for f in _SAME}, t
            assert _ms(row["first_seen_at"]) == _ms(want["first_seen_at"]), t
            # the history gives such a finding a resolved time from before its last scan
            if not row["present"] and seed != "clock_ahead":
                assert _ms(row["valid_from"]) == _ms(want["resolved_at"]), t
            if want["state"] not in HANDLED_STATES:  # triage is not in the rows
                verdict = verdicts[row["finding_key"]]
                assert verdict.overdue == want["overdue"], t
                assert _ms(verdict.due_at or t) == _ms(want["due_at"] or t), t
    # in these two seeds, no scan that is still in the history drops a finding
    assert seen[True] > 0 and (seen[False] > 0) == (seed not in ("before_kev", "retention_drop"))
