"""The rows of the host findings (issue 1458): one row for each vulnerability in each source
package, on one host.

The unit cases hold the grouping of a scan, and the comparison of a scan with the open rows of its
host. The random cases compare the rows at each time with the scans that made them. One case writes
the changes to a real store and reads them at each time.
"""

import random
from typing import Any

import pytest

from backend.core.bootstrap import INDEX_TEMPLATES, MUTABLE_INDEXES
from backend.core.identifiers import hash_id
from backend.repositories.bulk import bulk_write
from backend.services.merge import HUMAN_FIELDS
from backend.snapshots.host_rows import (
    HOST_FINDINGS_SERIES,
    HOST_SCANS_SERIES,
    HostChange,
    compare_host_scan,
    host_rows,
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


def _key(source: str = "openssl", cve: str = "CVE-2026-0001", **over: str) -> str:
    of = {"cluster_id": CLUSTER, "host_id": HOST, "scanner": "grype"} | over
    return hash_id(of["cluster_id"], of["host_id"], of["scanner"], cve, source)


class Store:
    """The rows of one host in memory. It writes a change as OpenSearch does."""

    def __init__(self) -> None:
        self.by_id: dict[str, dict[str, Any]] = {}

    def open(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.by_id.values() if r["valid_to"] == OPEN_END]

    def write(self, change: HostChange, *, stop_after: int | None = None) -> None:
        """With `stop_after`, the write stops after that number of rows. A copy and its update are
        one step, because they go in one bulk request."""
        for row in change.new[:stop_after]:
            assert row["finding_key"] not in self.by_id
            self.by_id[row["finding_key"]] = dict(row)
        left = None if stop_after is None else max(stop_after - len(change.new), 0)
        for row in change.changed[:left]:
            if row.ended is not None:
                self.by_id[period_id(row.ended)] = dict(row.ended)
            self.by_id[row.finding_key].update(row.update)

    def scan(self, at: str, *findings: dict[str, Any], **over: Any) -> HostChange:
        change = compare_host_scan(_scan(at, **over), findings, self.open())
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
    assert (change.at, change.changed) == (_at(1), [])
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
    assert store.scan(_at(2), _finding("b"), _finding("a")) == HostChange(_at(2), [], [])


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

    (row,) = change.changed
    new = also | ({} if field == "package_version" else {field: value})
    assert row.update == new | {"present": True, "valid_from": _at(2)}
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
    (row,) = store.scan(_at(2), _finding(epss=0.2)).changed
    assert (row.ended, row.update) == (None, {"epss": 0.2})
    assert store.periods(_key()) == [(_at(1), OPEN_END, True)]


def test_a_new_node_pool_makes_no_copy() -> None:
    store = Store()
    store.scan(_at(1), _finding())
    (row,) = store.scan(_at(2), _finding(), host_group="large").changed
    assert (row.ended, row.update) == (None, {"host_group": "large"})


def test_a_finding_that_a_scan_does_not_report_is_gone() -> None:
    store = Store()
    store.scan(_at(1), _finding(), _finding("curl", source="curl"))
    (row,) = store.scan(_at(2), _finding()).changed
    assert (row.finding_key, row.update) == (
        _key("curl"),
        {"present": False, "valid_from": _at(2)},
    )
    assert store.periods(_key("curl")) == [(_at(1), _at(2), True), (_at(2), OPEN_END, False)]
    assert set(store.at(_at(1))) == {_key(), _key("curl")}
    assert set(store.at(_at(2))) == {_key()}
    assert store.scan(_at(3), _finding()).changed == []  # gone one time only


def test_a_clean_scan_ends_each_finding() -> None:
    store = Store()
    store.scan(_at(1), _finding(), _finding("curl", source="curl"))
    assert len(store.scan(_at(2)).changed) == 2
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
        for row in store.scan(_at(hour), *findings).changed:
            assert not row.update.keys() & human.keys()
            assert row.ended is not None and not row.ended.keys() & (human.keys() | {"epss"})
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


@pytest.mark.parametrize("seed", range(30))
def test_the_rows_at_each_time_are_the_rows_of_the_scan_of_that_time(seed: int) -> None:
    """Each scan can stop in the middle of its write. Then the same scan comes again."""
    rng, store = random.Random(seed), Store()
    first: dict[str, str] = {}
    scans = [(_at(hour), _random_findings(rng)) for hour in range(1, 13)]
    for at, findings in scans:
        if rng.random() < 0.4:
            store.write(
                compare_host_scan(_scan(at), findings, store.open()), stop_after=rng.randrange(6)
            )
        store.scan(at, *findings)
        for key in host_rows(_scan(at), findings):
            first.setdefault(key, at)
        assert store.scan(at, *findings) == HostChange(at, [], [])
    for at, findings in scans:
        want = host_rows(_scan(at), findings)
        assert _content(store.at(at)) == _content(want)
        assert {k: r["first_seen_at"] for k, r in store.at(at).items()} == {
            k: first[k] for k in want
        }
        assert store.at(at.replace(":00:00", ":30:00")) == store.at(at)


@pytest.mark.parametrize("seed", range(30))
def test_with_any_clock_the_newest_scan_is_the_state_of_now(seed: int) -> None:
    rng, store = random.Random(seed), Store()
    for _ in range(12):
        at, findings = _at(rng.randrange(6)), _random_findings(rng)
        if rng.random() < 0.4:  # a scan that stopped and does not come again
            store.write(
                compare_host_scan(_scan(at), _random_findings(rng), store.open()),
                stop_after=rng.randrange(6),
            )
        change = store.scan(at, *findings)
        assert _content(store.at(change.at)) == _content(host_rows(_scan(at), findings))
        for hour in range(7):
            store.at(_at(hour, 30))  # one row for each finding at most
    for row in store.by_id.values():
        assert time_of(row["valid_from"]) < time_of(row["valid_to"])


# --- the mapping and the store --------------------------------------------------------------


def test_the_mapping_holds_each_field_of_a_row() -> None:
    template = INDEX_TEMPLATES[HOST_FINDINGS_SERIES]
    assert template["index_patterns"] == [f"{HOST_FINDINGS_SERIES}-*"]
    mapped = template["template"]["mappings"]["properties"]
    store = Store()
    store.scan(_at(1), _finding())
    of_the_state_row = {
        "scan_order",
        "scan_run_id",
        "last_scan_at",
        "result_digest",
        "os",
        "kernel",
        "restart_needed",
        "counts",
    }
    assert set(mapped) == set(store.open()[0]) | of_the_state_row
    # a value of a finding has the type that the same value has for an image
    of_images = MUTABLE_INDEXES["findings"]["mappings"]["properties"]
    for field in (mapped.keys() & of_images.keys()) - {"severity"}:
        assert mapped[field] == of_images[field], field
    # shown, never searched
    assert mapped["severity"] == {"type": "keyword", "index": False, "doc_values": False}
    assert mapped["packages"] == {"type": "object", "enabled": False}


def test_the_record_of_a_scan_has_the_age_basis_of_the_retention() -> None:
    template = INDEX_TEMPLATES[HOST_SCANS_SERIES]
    assert template["index_patterns"] == [f"{HOST_SCANS_SERIES}-*"]
    mapped = template["template"]["mappings"]["properties"]
    assert mapped["ingested_at"] == mapped["@timestamp"] == {"type": "date"}
    assert mapped["scan_order"] == {"type": "long"}
    assert mapped["applied"] == {"type": "boolean"}
    assert "packages" not in mapped and "cve_id" not in mapped  # the counts, not the findings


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
        for row in change.changed:
            if row.ended is not None:
                lines += [{"index": {"_index": index, "_id": period_id(row.ended)}}, row.ended]
            lines += [{"update": {"_index": index, "_id": row.finding_key}}, {"doc": row.update}]
        await bulk_write(client, lines)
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
    assert await push(_at(2), _finding(), curl) == HostChange(_at(2), [], [])
    await push(_at(3), _finding(cvss=9.8, epss=0.33))

    assert {k: r["cvss"] for k, r in (await at_time(_at(2))).items()} == {
        _key(): 7.5,
        _key("curl"): 7.5,
    }
    now = await at_time(_at(3))
    assert set(now) == {_key()}
    assert (now[_key()]["cvss"], now[_key()]["epss"]) == (9.8, 0.33)
    assert now[_key()]["state"] == "acknowledged"
    # a store with the template filters on a value and does not search the packages
    assert len(await search({"term": {"severity_canonical": "high"}})) == 4
    assert await search({"term": {"packages.name": "curl"}}) == []
