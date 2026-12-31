"""The rows of the host findings (issue 1458): one row for each vulnerability in each source
package, on one host.

The unit cases hold the grouping of a scan, and the comparison of a scan with the open rows of its
host. The random cases compare the rows at each time with the scans that made them. One case writes
the changes to a real store and reads them at each time.
"""

import random
from collections.abc import Iterable
from typing import Any

import pytest

from backend.core.bootstrap import INDEX_TEMPLATES, MUTABLE_INDEXES
from backend.core.identifiers import hash_id
from backend.query.cpu import run_all
from backend.repositories.bulk import bulk_write
from backend.services.merge import HUMAN_FIELDS
from backend.snapshots import host_rows as host_rows_mod
from backend.snapshots.host_rows import (
    HOST_FINDINGS_SERIES,
    HOST_SCANS_SERIES,
    HostChange,
    source_name,
)
from backend.snapshots.periods import OPEN_END, period_id, time_of
from os_env import requires_opensearch

CLUSTER = "c-hosts"
HOST = "node-1"


def _at(hour: int, minute: int = 0) -> str:
    return f"2026-12-31T{hour:02d}:{minute:02d}:00+00:00"


def _scan(at: str, **over: Any) -> dict[str, Any]:
    return {
        "cluster_id": CLUSTER,
        "host_id": HOST,
        "host_group": "workers",
        "scanner": "grype",
        "@timestamp": at,
    } | over


def _finding(package: str = "libssl3", *, source: str = "openssl", **over: Any) -> dict[str, Any]:
    """One finding of the scanner, as a push sends it."""
    return {
        "vuln_id": "CVE-2026-0001",
        "source_package": source,
        "package_name": package,
        "package_version": "3.0.1",
        "severity": "High",
        "cvss": 7.5,
        "epss": 0.1,
        "kev": False,
        "fixable": True,
        "fixed_version": "3.0.2",
    } | over


def host_rows(scan: dict[str, Any], findings: Iterable[dict[str, Any]]) -> dict[str, Any]:
    return run_all(host_rows_mod.host_rows(scan, findings))


def compare_host_scan(
    scan: dict[str, Any],
    findings: Iterable[dict[str, Any]],
    open_rows: list[dict[str, Any]],
    left_over: Iterable[dict[str, Any]] = (),
) -> HostChange:
    rows = host_rows(scan, findings)
    return run_all(host_rows_mod.compare_host_scan(scan, rows, open_rows, left_over))


def _key(source: str = "openssl", cve: str = "CVE-2026-0001", **over: str) -> str:
    of = {"cluster_id": CLUSTER, "host_id": HOST, "scanner": "grype"} | over
    return hash_id(of["cluster_id"], of["host_id"], of["scanner"], cve, source)


class Store:
    """The rows of one host in memory, and the mark of a push in work. OpenSearch handles each row
    of a bulk request on its own, so a write can stop after each row."""

    def __init__(self) -> None:
        self.by_id: dict[str, dict[str, Any]] = {}
        self.in_work_from: str | None = None

    def open(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.by_id.values() if r["valid_to"] == OPEN_END]

    def left_over(self) -> list[dict[str, Any]]:
        since = self.in_work_from
        ended = [r for r in self.by_id.values() if r["valid_to"] != OPEN_END]
        return [r for r in ended if since and time_of(r["valid_to"]) >= time_of(since)]

    def write(self, change: HostChange, *, stop_after: int | None = None) -> None:
        """With `stop_after`, the write stops after that number of rows."""
        self.in_work_from = min(self.in_work_from or change.at, change.at, key=time_of)
        steps: list[tuple[str, dict[str, Any]]] = [(r["finding_key"], r) for r in change.new]
        assert not any(key in self.by_id for key, _ in steps)
        steps += [(period_id(row), row) for row in change.ended]
        steps += list(change.updates.items())
        for row_id, row in steps[:stop_after]:
            self.by_id[row_id] = self.by_id.get(row_id, {}) | row
        if stop_after is None:
            self.in_work_from = None

    def compare(self, at: str, *findings: dict[str, Any], **over: Any) -> HostChange:
        return compare_host_scan(_scan(at, **over), findings, self.open(), self.left_over())

    def scan(self, at: str, *findings: dict[str, Any], **over: Any) -> HostChange:
        change = self.compare(at, *findings, **over)
        self.write(change)
        return change

    def periods(self, key: str) -> list[tuple[str, str, bool]]:
        rows = [r for r in self.by_id.values() if r["finding_key"] == key]
        return sorted((r["valid_from"], r["valid_to"], r["present"]) for r in rows)

    def at(self, t: str) -> dict[str, dict[str, Any]]:
        """The present rows at T by their key. Two rows of a finding at one T are an error."""
        found: dict[str, dict[str, Any]] = {}
        for row in self.by_id.values():
            if time_of(row["valid_from"]) <= time_of(t) < time_of(row["valid_to"]):
                assert row["finding_key"] not in found
                found[row["finding_key"]] = row
        return {key: row for key, row in found.items() if row["present"]}


# --- the rows of a scan ---------------------------------------------------------------------


def test_the_packages_of_one_source_make_one_row() -> None:
    (row,) = host_rows(
        _scan(_at(1)),
        [_finding("openssl"), _finding("libssl3"), _finding("libssl3")],
    ).values()
    assert row == {
        "kind": "finding",
        "cluster_id": CLUSTER,
        "host_id": HOST,
        "host_group": "workers",
        "scanner": "grype",
        "finding_key": _key(),
        "cve_id": "CVE-2026-0001",
        "source_package": "openssl",
        "severity": "High",
        "severity_canonical": "high",
        "severity_rank": 4,
        "cvss": 7.5,
        "epss": 0.1,
        "kev": False,
        "fixable": True,
        "fixed_version": "3.0.2",
        "packages": [
            {"name": "libssl3", "version": "3.0.1"},
            {"name": "openssl", "version": "3.0.1"},
        ],
        "package_count": 2,
    }


def test_a_cve_in_two_sources_makes_two_rows() -> None:
    rows = host_rows(_scan(_at(1)), [_finding(), _finding("curl", source="curl")])
    assert set(rows) == {_key(), _key("curl")}


def test_the_highest_severity_wins() -> None:
    """The words are the ones that the scanners send: Trivy in capitals, Grype in title case."""
    (row,) = host_rows(
        _scan(_at(1)),
        [
            _finding("a", severity="Low", cvss=None, epss=None, fixable=False, fixed_version=None),
            _finding("b", severity="CRITICAL", cvss=9.8, kev=True),
            _finding("c", severity="Medium", cvss=5.0, epss=0.7),
        ],
    ).values()
    assert (row["severity"], row["severity_canonical"], row["severity_rank"]) == (
        "CRITICAL",
        "critical",
        5,
    )
    assert (row["cvss"], row["epss"], row["kev"]) == (9.8, 0.7, True)
    assert (row["fixable"], row["fixed_version"]) == (True, "3.0.2")


def test_a_severity_that_nobody_knows_is_the_lowest() -> None:
    (row,) = host_rows(
        _scan(_at(1)), [_finding("a", severity="whatever"), _finding("b", severity="Negligible")]
    ).values()
    assert row["severity_canonical"] == "negligible"


def test_a_row_without_values_has_none() -> None:
    bare = {"cvss": None, "epss": None, "fixable": False, "fixed_version": None}
    (row,) = host_rows(_scan(_at(1)), [_finding(**bare)]).values()
    assert {f: row[f] for f in bare} == bare


def test_the_order_of_the_findings_does_not_count() -> None:
    findings = [
        _finding("a", severity="HIGH", fixed_version="3.0.2"),
        _finding("b", severity="High", fixed_version="1:3.0.2", cvss=8.1),
        _finding("b", severity="Low", package_version="2", epss=0.4, fixed_version=None),
    ]
    want = host_rows(_scan(_at(1)), findings)
    assert host_rows(_scan(_at(1)), findings[::-1]) == want
    assert len(want) == 1


@pytest.mark.parametrize(
    ("name", "want"),
    [
        ("linux", "linux"),
        ("linux-signed", "linux"),
        ("linux-signed-aws", "linux-aws"),
        ("linux-signed-hwe-7.0", "linux-hwe-7.0"),
        # Debian puts the architecture at the end
        ("linux-signed-amd64", "linux"),
        ("linux-signed-arm64", "linux"),
        ("linux-signed-i386", "linux"),
        ("linux-signed-6.12-amd64", "linux-6.12"),
        ("linux-signed-5.10-arm64", "linux-5.10"),
        ("linux-6.12", "linux-6.12"),
        ("linux-meta", "linux-meta"),
        ("efilinux-signed", "efilinux-signed"),
        ("grub2-signed", "grub2-signed"),
    ],
)
def test_the_signed_kernel_is_the_kernel(name: str, want: str) -> None:
    assert source_name(name) == want


def test_a_kernel_image_and_its_modules_make_one_row() -> None:
    (row,) = host_rows(
        _scan(_at(1)),
        [
            _finding("linux-image-7.0.0-56-generic", source="linux-signed"),
            _finding("linux-modules-7.0.0-56-generic", source="linux"),
        ],
    ).values()
    assert (row["source_package"], row["package_count"]) == ("linux", 2)


@pytest.mark.parametrize("field", ["cluster_id", "host_id", "scanner"])
def test_the_key_holds_the_cluster_the_host_and_the_scanner(field: str) -> None:
    (key,) = host_rows(_scan(_at(1), **{field: "other"}), [_finding()])
    assert key == _key(**{field: "other"}) != _key()


# --- one scan against the open rows ---------------------------------------------------------


def test_a_new_finding_starts_an_open_row() -> None:
    store = Store()
    change = store.scan(_at(1), _finding())
    assert (change.at, change.ended, change.updates) == (_at(1), [], {})
    (row,) = store.open()
    assert {
        f: v for f, v in row.items() if f not in host_rows(_scan(_at(1)), [_finding()])[_key()]
    } == {
        "present": True,
        "first_seen_at": _at(1),
        "sla_clock_at": _at(1),
        "valid_from": _at(1),
        "valid_to": OPEN_END,
        "state": "open",
        "assignee": None,
        "notes": None,
        "vex_justification": None,
        "state_decision_id": None,
        "pre_stale_status": None,
    }


def test_the_same_result_changes_nothing() -> None:
    store = Store()
    store.scan(_at(1), _finding("a"), _finding("b"))
    assert store.scan(_at(2), _finding("b"), _finding("a")) == HostChange(_at(2), [], [], {})


@pytest.mark.parametrize(
    ("field", "value", "also"),
    [
        ("severity", "Low", {"severity_canonical": "low", "severity_rank": 2}),
        ("cvss", 9.1, {}),
        ("kev", True, {}),
        ("fixable", False, {}),
        ("fixed_version", "3.0.3", {}),
        ("package_version", "3.0.1-2", {"packages": [{"name": "libssl3", "version": "3.0.1-2"}]}),
    ],
)
def test_a_changed_value_ends_a_copy_of_the_old_row(field: str, value: Any, also: Any) -> None:
    store = Store()
    store.scan(_at(1), _finding())
    (before,) = store.open()
    change = store.scan(_at(2), _finding(**{field: value}))

    new = also | ({} if field == "package_version" else {field: value})
    assert change.updates == {_key(): new | {"present": True, "valid_from": _at(2)}}
    assert store.periods(_key()) == [(_at(1), _at(2), True), (_at(2), OPEN_END, True)]
    (old,) = store.at(_at(1)).values()
    assert all(old[f] == before[f] for f in old if f != "valid_to")


def test_another_package_of_the_source_is_a_change() -> None:
    store = Store()
    store.scan(_at(1), _finding("a"))
    store.scan(_at(2), _finding("a"), _finding("b"))
    assert store.at(_at(1))[_key()]["package_count"] == 1
    assert store.at(_at(2))[_key()]["package_count"] == 2


def test_a_new_epss_value_makes_no_copy() -> None:
    store = Store()
    store.scan(_at(1), _finding(epss=0.1))
    change = store.scan(_at(2), _finding(epss=0.2))
    assert (change.ended, change.updates) == ([], {_key(): {"epss": 0.2}})
    assert store.periods(_key()) == [(_at(1), OPEN_END, True)]


def test_a_new_node_pool_makes_no_copy() -> None:
    store = Store()
    store.scan(_at(1), _finding())
    change = store.scan(_at(2), _finding(), host_group="large")
    assert (change.ended, change.updates) == ([], {_key(): {"host_group": "large"}})


def test_a_scan_that_sends_no_node_pool_has_none() -> None:
    scan = _scan(_at(1))
    del scan["host_group"]
    assert host_rows(scan, [_finding()])[_key()]["host_group"] is None


def test_a_finding_that_a_scan_does_not_report_is_gone() -> None:
    store = Store()
    store.scan(_at(1), _finding(), _finding("curl", source="curl"))
    change = store.scan(_at(2), _finding())
    assert change.updates == {_key("curl"): {"present": False, "valid_from": _at(2)}}
    assert store.periods(_key("curl")) == [(_at(1), _at(2), True), (_at(2), OPEN_END, False)]
    assert set(store.at(_at(1))) == {_key(), _key("curl")}
    assert set(store.at(_at(2))) == {_key()}
    # gone one time only
    assert store.scan(_at(3), _finding()) == HostChange(_at(3), [], [], {})


def test_a_clean_scan_ends_each_finding() -> None:
    store = Store()
    store.scan(_at(1), _finding(), _finding("curl", source="curl"))
    assert len(store.scan(_at(2)).updates) == 2
    assert store.at(_at(2)) == {}


def test_a_finding_that_comes_back_keeps_its_first_time_and_its_triage() -> None:
    store = Store()
    store.scan(_at(1), _finding())
    store.by_id[_key()] |= {"state": "acknowledged", "assignee": "ana"}
    store.scan(_at(2))
    store.scan(_at(3), _finding())
    assert store.periods(_key()) == [
        (_at(1), _at(2), True),
        (_at(2), _at(3), False),
        (_at(3), OPEN_END, True),
    ]
    row = store.by_id[_key()]
    assert (row["first_seen_at"], row["sla_clock_at"]) == (_at(1), _at(1))
    assert (row["state"], row["assignee"]) == ("acknowledged", "ana")


def test_no_scan_changes_the_triage_and_no_copy_holds_it() -> None:
    human = {
        "state": "not_affected",
        "assignee": "ana",
        "notes": "seen",
        "vex_justification": "component_not_present",
        "state_decision_id": "d-1",
        "pre_stale_status": "open",
    }
    assert human.keys() == HUMAN_FIELDS
    store = Store()
    store.scan(_at(1), _finding())
    store.by_id[_key()] |= human
    for hour, findings in ((2, [_finding(cvss=9.9)]), (3, []), (4, [_finding(epss=0.5)])):
        change = store.scan(_at(hour), *findings)
        (copy,), (update,) = change.ended, change.updates.values()
        assert not update.keys() & human.keys()
        assert not copy.keys() & (human.keys() | {"epss"})
    assert {f: store.by_id[_key()][f] for f in human} == human


def test_a_new_kernel_keeps_the_row_of_a_vulnerability_that_stays() -> None:
    store = Store()
    store.scan(_at(1), _finding("linux-image-7.0.0-44", source="linux-signed"))
    change = store.scan(_at(2), _finding("linux-image-7.0.0-56", source="linux-signed"))
    assert change.new == []
    assert store.by_id[_key("linux")]["first_seen_at"] == _at(1)


# --- a clock that goes back, and a write that stops -----------------------------------------


def test_a_clock_that_goes_back_ends_no_row_before_its_start() -> None:
    store = Store()
    store.scan(_at(5), _finding(), _finding("curl", source="curl"))
    store.scan(_at(6), _finding(cvss=9.9), _finding("curl", source="curl"))
    change = store.scan(_at(3), _finding(cvss=1.0), _finding("zlib1g", source="zlib"))

    assert change.at == _at(6)
    assert store.periods(_key("curl")) == [(_at(5), _at(6), True), (_at(6), OPEN_END, False)]
    # no T can show the row that started and ended at 06:00, so it has no copy
    assert store.periods(_key()) == [(_at(5), _at(6), True), (_at(6), OPEN_END, True)]
    assert {k: r["cvss"] for k, r in store.at(_at(6)).items()} == {_key(): 1.0, _key("zlib"): 7.5}


def test_two_times_with_other_offsets_are_compared_as_times() -> None:
    store = Store()
    store.scan("2026-12-31T06:00:00+02:00", _finding())  # 04:00 UTC
    assert store.scan(_at(5), _finding(cvss=9.9)).at == _at(5)
    # the same time in another zone: no T shows the row that ends now
    assert store.scan("2026-12-31T07:00:00+02:00", _finding(cvss=1.0)).ended == []


@pytest.mark.parametrize("now", [[_finding()], [_finding(cvss=9.8)], [_finding(cvss=1.0)], []])
@pytest.mark.parametrize("hour", [1, 2, 3])
def test_a_copy_with_no_update_gets_a_new_end(now: list[dict[str, Any]], hour: int) -> None:
    """The scan of 02:00 stops after the copy. The next one can have the old values again, and its
    clock can be behind."""
    store = Store()
    store.scan(_at(1), _finding())
    store.write(store.compare(_at(2), _finding(cvss=9.8)), stop_after=1)
    assert [p[:2] for p in store.periods(_key())] == [(_at(1), _at(2)), (_at(1), OPEN_END)]

    change = store.scan(_at(hour), *now)

    assert change.at == _at(hour)
    assert [p[:2] for p in store.periods(_key())] == [
        (_at(1), _at(hour)),
        (_at(hour), OPEN_END),
    ]
    for t in (_at(1), _at(1, 30), _at(2), _at(2, 30), _at(3)):
        store.at(t)  # one row at most
    assert store.scan(_at(4), *now) == HostChange(_at(4), [], [], {})


def test_a_copy_of_a_gone_finding_with_no_update_gets_a_new_end() -> None:
    store = Store()
    store.scan(_at(1), _finding())
    store.scan(_at(2))
    store.write(store.compare(_at(3), _finding()), stop_after=1)  # back again, and it stops
    store.scan(_at(4))
    assert store.periods(_key()) == [
        (_at(1), _at(2), True),
        (_at(2), _at(4), False),
        (_at(4), OPEN_END, False),
    ]


def test_a_push_that_stopped_does_not_touch_the_rows_that_it_completed() -> None:
    store = Store()
    store.scan(_at(1), _finding(), _finding("curl", source="curl"))
    late = store.compare(_at(2), _finding(cvss=9.8), _finding("curl", source="curl", cvss=9.8))
    store.write(late, stop_after=3)  # the two copies, and one of the updates
    change = store.scan(_at(3), _finding(cvss=9.8), _finding("curl", source="curl", cvss=9.8))
    assert len(change.ended) == len(change.updates) == 1


def _content(rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The rows without the times and the fields of the open row only."""
    skip = HUMAN_FIELDS | {"epss", "present"}
    skip |= {"valid_from", "valid_to", "first_seen_at", "sla_clock_at"}
    return {k: {f: v for f, v in r.items() if f not in skip} for k, r in rows.items()}


def _random_findings(rng: random.Random) -> list[dict[str, Any]]:
    return [
        _finding(
            package,
            source=source,
            vuln_id=f"CVE-2026-{cve}",
            severity=rng.choice(["High", "Low"]),
            package_version=rng.choice(["1", "2"]),
            epss=rng.random(),
        )
        for source, package in (("openssl", "libssl3"), ("openssl", "openssl"), ("curl", "curl"))
        for cve in range(3)
        if rng.random() < 0.6
    ]


@pytest.mark.parametrize("seed", range(60))
def test_the_rows_at_each_time_are_the_rows_of_the_scan_of_that_time(seed: int) -> None:
    """Some pushes stop after some rows. Then the same scan comes again, or only the next one."""
    rng, store = random.Random(seed), Store()
    first: dict[str, str] = {}
    scans: list[tuple[str, list[dict[str, Any]]]] = []
    for hour in range(1, 13):
        at, findings = _at(hour), _random_findings(rng)
        # the last push completes: until the next one, a push that stopped can leave two rows
        if hour < 12 and rng.random() < 0.5:
            store.write(store.compare(at, *findings), stop_after=rng.randrange(20))
            if rng.random() < 0.5:
                for key in host_rows(_scan(at), findings).keys() & store.by_id.keys():
                    first.setdefault(key, at)
                continue
        store.scan(at, *findings)
        scans.append((at, findings))
        for key in host_rows(_scan(at), findings):
            first.setdefault(key, at)
        assert store.scan(at, *findings) == HostChange(at, [], [], {})
    assert len(scans) > 4
    for at, findings in scans:
        want = host_rows(_scan(at), findings)
        assert _content(store.at(at)) == _content(want)
        seen = {k: r["first_seen_at"] for k, r in store.at(at).items()}
        assert seen == {k: first[k] for k in want}
        assert store.at(at.replace(":00:00", ":30:00")) == store.at(at)


@pytest.mark.parametrize("seed", range(60))
def test_with_any_clock_the_newest_scan_is_the_state_of_now(seed: int) -> None:
    rng, store = random.Random(seed), Store()
    for _ in range(12):
        at, findings = _at(rng.randrange(6)), _random_findings(rng)
        while rng.random() < 0.4:  # one push or more that stop, and do not come again
            other = _at(rng.randrange(6))
            change = store.compare(other, *_random_findings(rng))
            store.write(change, stop_after=rng.randrange(20))
        change = store.scan(at, *findings)
        assert _content(store.at(change.at)) == _content(host_rows(_scan(at), findings))
        for hour in range(7):
            store.at(_at(hour, 30))  # one row for each finding at most


# --- the mapping and the store --------------------------------------------------------------


_KW = {"type": "keyword"}
_SHOWN = {"type": "keyword", "index": False, "doc_values": False}  # never searched
_DATE = {"type": "date"}
_FLAG = {"type": "boolean"}
_COUNTS = {
    count: {"type": "integer"}
    for count in ("crit", "high", "med", "low", "negligible", "unknown", "total", "fixable")
}
# an index that exists keeps its types, and the rows of the hosts have no rollover
_TYPES = {
    HOST_FINDINGS_SERIES: {
        **dict.fromkeys(("kind", "cluster_id", "host_id", "host_group", "scanner"), _KW),
        **dict.fromkeys(("finding_key", "cve_id", "source_package", "fixed_version"), _KW),
        "packages": {"properties": {"name": _KW, "version": _SHOWN}},
        "package_count": {"type": "integer"},
        "severity": _SHOWN,
        "severity_canonical": _KW,
        "severity_rank": {"type": "byte"},
        "cvss": {"type": "float"},
        "epss": {"type": "float"},
        **dict.fromkeys(("kev", "fixable", "present", "restart_needed"), _FLAG),
        **dict.fromkeys(("first_seen_at", "sla_clock_at", "valid_from", "valid_to"), _DATE),
        **dict.fromkeys(("state", "vex_justification", "assignee", "pre_stale_status"), _KW),
        "state_decision_id": _KW,
        "notes": {"type": "text"},
        "scan_order": {"type": "long"},
        **dict.fromkeys(("scan_run_id", "result_digest", "os", "kernel"), _KW),
        **dict.fromkeys(("last_scan_at", "in_work_from"), _DATE),
        "counts": {"properties": _COUNTS},
    },
    HOST_SCANS_SERIES: {
        **dict.fromkeys(("@timestamp", "ingested_at", "scanner_db_built"), _DATE),
        **dict.fromkeys(("kind", "scan_run_id", "cluster_id", "scanner", "scanner_version"), _KW),
        **dict.fromkeys(("scanner_db_version", "host_id", "host_group", "os", "kernel"), _KW),
        **dict.fromkeys(("state", "reason"), _KW),
        "hosts": {"type": "integer"},
        **dict.fromkeys(("scan_order", "report_entries", "left_out"), {"type": "long"}),
        **dict.fromkeys(("restart_needed", "applied"), _FLAG),
        **_COUNTS,
        "schema_version": {"type": "short"},
    },
}


@pytest.mark.parametrize("series", _TYPES)
def test_each_field_has_its_type(series: str) -> None:
    template = INDEX_TEMPLATES[series]
    assert template["index_patterns"] == [f"{series}-*"]
    assert template["template"]["mappings"]["properties"] == _TYPES[series]


def test_the_mapping_holds_each_field_of_a_row() -> None:
    store = Store()
    store.scan(_at(1), _finding())
    (row,) = store.open()
    assert row.keys() <= _TYPES[HOST_FINDINGS_SERIES].keys()
    # a value of a finding has the type that the same value has for an image
    of_images = MUTABLE_INDEXES["findings"]["mappings"]["properties"]
    for field in (_TYPES[HOST_FINDINGS_SERIES].keys() & of_images.keys()) - {"severity"}:
        assert _TYPES[HOST_FINDINGS_SERIES][field] == of_images[field], field


@requires_opensearch
async def test_a_real_store_gives_the_state_at_each_time(real_os: Any) -> None:
    client, prefix = real_os
    index = f"{prefix}{HOST_FINDINGS_SERIES}-{CLUSTER}-000001"

    async def search(*clauses: dict[str, Any]) -> list[dict[str, Any]]:
        body = {"size": 100, "query": {"bool": {"filter": list(clauses)}}}
        return [h["_source"] for h in (await client.search(index=index, body=body))["hits"]["hits"]]

    async def push(at: str, *findings: dict[str, Any]) -> HostChange:
        rows = await search({"term": {"valid_to": OPEN_END}}) if at != _at(1) else []
        change = compare_host_scan(_scan(at), findings, rows)
        lines: list[dict[str, Any]] = []
        for row in change.new:
            lines += [{"create": {"_index": index, "_id": row["finding_key"]}}, row]
        for row in change.ended:
            lines += [{"index": {"_index": index, "_id": period_id(row)}}, row]
        await bulk_write(client, lines)
        updates: list[dict[str, Any]] = []
        for key, doc in change.updates.items():
            at_key = {"_index": index, "_id": key, "retry_on_conflict": 3}
            updates += [{"update": at_key}, {"doc": doc}]
        await bulk_write(client, updates)
        await client.indices.refresh(index=index)
        return change

    async def at_time(t: str) -> dict[str, dict[str, Any]]:
        rows = await search(
            {"term": {"present": True}},
            {"range": {"valid_from": {"lte": t}}},
            {"range": {"valid_to": {"gt": t}}},
        )
        assert len({r["finding_key"] for r in rows}) == len(rows)
        return {r["finding_key"]: r for r in rows}

    curl = _finding("curl", source="curl")
    await push(_at(1), _finding(), curl)
    await client.update(index=index, id=_key(), body={"doc": {"state": "acknowledged"}})
    await client.indices.refresh(index=index)
    # the values come back from the store as they went in, so the same result writes nothing
    assert await push(_at(2), _finding(), curl) == HostChange(_at(2), [], [], {})
    await push(_at(3), _finding(cvss=9.8, epss=0.33))

    assert {k: r["cvss"] for k, r in (await at_time(_at(2))).items()} == {
        _key(): 7.5,
        _key("curl"): 7.5,
    }
    now = await at_time(_at(3))
    assert set(now) == {_key()}
    assert (now[_key()]["cvss"], now[_key()]["epss"]) == (9.8, 0.33)
    assert now[_key()]["state"] == "acknowledged"
    assert len(await search({"term": {"severity_canonical": "high"}})) == 4
    # the name of an installed package finds its rows, and the source has another name
    of_libssl = await search({"term": {"packages.name": "libssl3"}})
    assert {r["finding_key"] for r in of_libssl} == {_key()}
