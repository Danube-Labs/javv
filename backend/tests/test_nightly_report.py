"""The nightly test (`development/e2e/nightly.py`, issue 1457): how it compares two answers, what
fails a run, what its report shows, and that its data and its lists fit the code of today. The run
needs two backends and a large store, so a workflow does it each night."""

import json
import random
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from backend.models.envelope import IngestEnvelope

E2E = Path(__file__).resolve().parents[2] / "development/e2e"
sys.path.insert(0, str(E2E))
import nightly  # noqa: E402  # pyright: ignore[reportMissingImports]
import nightly_seed  # noqa: E402  # pyright: ignore[reportMissingImports]
from nightly import Answer  # noqa: E402  # pyright: ignore[reportMissingImports]

# the run takes all four lists, so a new name of one of them fails here and not in the night
from test_work_does_not_grow import GETS, NO_DATA, NOW_ONLY, READS  # noqa: E402

EXPECTED = json.loads((E2E / "nightly-expected.json").read_text())
SEVERITIES = nightly_seed.SEVERITIES.values()


# --- one comparison ---


def _ask(release: list[Answer], main: list[Answer]) -> Callable[[str], Answer]:
    """Gives the answers of each side one after the other. An answer too many is an error."""
    left = {"release": iter(release), "main": iter(main)}
    return lambda side: next(left[side])


GOOD, OTHER = Answer(200, {"total": 1}), Answer(200, {"total": 2})
FAILED = Answer(500, {"detail": "an error"})


@pytest.mark.parametrize(
    ("release", "main", "equal", "again", "status"),
    [
        ([GOOD], [GOOD], True, 0, 200),
        # a difference counts when the second try has it too
        ([GOOD, GOOD], [OTHER, OTHER], False, 1, 200),
        ([GOOD, GOOD], [OTHER, GOOD], True, 1, 200),
        # an answer that `main` refuses gets no second try, which could hide it
        ([GOOD], [FAILED], False, 0, 500),
        ([GOOD], [Answer(0, "no answer")], False, 0, 0),
        # the second try fails
        ([GOOD, GOOD], [OTHER, FAILED], False, 1, 500),
    ],
)
def test_compare(
    release: list[Answer], main: list[Answer], equal: bool, again: int, status: int
) -> None:
    check = nightly.new_check()
    nightly.compare(check, _ask(release, main), nightly.SIDES)
    assert (check["equal"], check["again"], check["status"]["main"]) == (equal, again, status)


def test_a_fault_of_one_round_stays() -> None:
    check = nightly.new_check()
    slow = Answer(200, {"total": 1}, ("not_checked",))
    nightly.compare(check, _ask([GOOD, GOOD], [OTHER, OTHER]), nightly.SIDES)
    nightly.compare(check, _ask([GOOD], [FAILED]), nightly.SIDES)
    nightly.compare(check, _ask([slow], [GOOD]), nightly.SIDES)
    nightly.compare(check, _ask([GOOD], [GOOD]), nightly.SIDES)
    assert check["equal"] is False
    assert check["status"] == {"release": 200, "main": 500}
    assert check["history"] == ["not_checked"]


def test_the_way_of_a_read_is_no_part_of_the_comparison() -> None:
    check = nightly.new_check()
    nightly.compare(check, _ask([Answer(200, 1, ("a_gap",))], [Answer(200, 1)]), nightly.SIDES)
    assert check["equal"] is True


def test_compare_asks_in_the_order_of_the_round() -> None:
    asked: list[str] = []

    def ask(side: str) -> Answer:
        asked.append(side)
        return GOOD

    nightly.compare(nightly.new_check(), ask, ("main", "release"))
    assert asked == ["main", "release"]


def test_plain_leaves_out_the_values_of_a_clock() -> None:
    body = {"data": [{"scanner": "trivy", "silent_for_seconds": 7}], "completed_at": "now"}
    assert nightly.plain(body) == {"data": [{"scanner": "trivy"}], "completed_at": "now"}
    assert "completed_at" not in nightly.plain(body, nightly.PUSH_VALUES)


# --- the reasons and the report ---


def _sides(release: float, main: float) -> dict[str, dict[str, list[float]]]:
    return {
        "release": {m: [release, release, 9999] for m in nightly.MEASURES},
        "main": {m: [main, main, 9999] for m in nightly.MEASURES},
    }


def _check(**change: Any) -> dict[str, Any]:
    return nightly.new_check() | {"sides": _sides(1200, 40)} | change


def _status(release: int, main: int) -> dict[str, dict[str, int]]:
    return {"status": {"release": release, "main": main}}


def _result(**change: Any) -> dict[str, Any]:
    good = {
        "versions": {"release": "v0.10.3", "main": "abc1234"},
        "machine": "4 CPUs, a runner",
        "rounds": [{"past": "2026-12-01", "first": "main"}] * 3,
        "findings": 259931,
        "reads": {"now images": _check()},
        "only_main": [],
        "pushes": {"push, a first scan": _sides(300, 310)},
        "pushed": {"period rows of the release": nightly.new_check()},
        "stopped": "",
    }
    return good | change


def _with(**change: Any) -> dict[str, Any]:
    return _result(reads={"past findings": _check(**change)})


LISTED = [{"read": "past findings", "reason": "a sort was wrong"}]
REPAIRED = [{"read": "past findings", "reason": "the release fails", "release": 500}]


def test_equal_answers_pass_also_when_main_is_slower() -> None:
    assert nightly.faults(_with(sides=_sides(10, 9000)), []) == []


@pytest.mark.parametrize(
    ("change", "listed", "want"),
    [
        ({"equal": False}, [], ["the answers are different"]),
        ({"equal": False}, LISTED, []),
        # the two versions refuse the read: equal answers, and no proof of anything
        (_status(500, 500), [], ["`main` answers 500"]),
        (_status(200, 0), [], ["`main` answers nothing"]),
        # a line of the list never permits a read that `main` refuses
        ({"equal": False} | _status(200, 500), LISTED, ["`main` answers 500"]),
        ({"equal": False} | _status(200, 0), LISTED, ["`main` answers nothing"]),
        # `main` repaired a read that the release refuses
        ({"equal": False} | _status(500, 200), REPAIRED, []),
        # the next release answers. The line must not hide a wrong answer of `main` any more
        (
            {"equal": False} | _status(200, 200),
            REPAIRED,
            ["the release answers 200, the list has another"],
        ),
        ({"nothing": True}, [], ["it finds nothing in the data"]),
        ({"history": ["not_checked"]}, [], ["it took the scan history (not_checked)"]),
    ],
)
def test_what_fails_a_read(
    change: dict[str, Any], listed: list[dict[str, Any]], want: list[str]
) -> None:
    assert nightly.faults(_with(**change), listed) == [f"`past findings`: {w}" for w in want]


def test_a_line_of_the_list_that_does_not_apply_fails() -> None:
    assert nightly.faults(_with(), LISTED) == [
        "`past findings` is in the list of expected differences, but is equal"
    ]
    assert nightly.faults(_result(), LISTED) == [
        "`past findings` is in the list of expected differences, but is no read"
    ]


def test_other_period_rows_fail_and_can_be_in_the_list() -> None:
    name = "period rows of the release"
    result = _result(pushed={name: nightly.new_check() | {"equal": False}})
    assert nightly.faults(result, []) == [f"`{name}`: the answers are different"]
    assert nightly.faults(result, [{"read": name, "reason": "a new column"}]) == []


@pytest.mark.parametrize("part", ["reads", "pushes", "pushed"])
def test_a_run_that_left_out_a_part_fails(part: str) -> None:
    assert nightly.faults(_result(**{part: {}}), []) == ["the run did not compare everything"]


def test_a_run_that_stopped_gives_the_reason_and_the_numbers_so_far() -> None:
    result = _result(stopped="at past findings, FileNotFoundError: /proc/7/stat")
    want = "the run stopped: at past findings, FileNotFoundError: /proc/7/stat"
    # the lines of the list for a read that did not run are no reason
    assert nightly.faults(result, LISTED) == [want]
    text = nightly.report(result, LISTED)
    assert f"- {want}" in text and "| now images | equal | 1,200 | 40 |" in text


def test_a_run_that_stops_writes_its_two_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(result: dict[str, Any], *_: Any) -> None:
        result["at"] = "past findings"
        raise ConnectionResetError("the backend is gone")

    monkeypatch.setattr(nightly, "run", run)
    (tmp_path / "versions.json").write_text('{"release": "v0.10.3", "main": "abc1234"}')
    assert nightly.main(tmp_path, "a-store", {}) == 1
    want = "at past findings, ConnectionResetError: the backend is gone"
    assert json.loads((tmp_path / "results.json").read_text())["stopped"] == want
    assert want in (tmp_path / "report.md").read_text()
    assert want in capsys.readouterr().out


def test_the_report_gives_the_middle_number_of_each_version_and_the_reason() -> None:
    reads = {"past findings": _check(equal=False), "now findings": _check(equal=False)}
    text = nightly.report(_result(reads=reads, only_main=["now hosts"]), LISTED)
    numbers = " | ".join(["1,200", "40"] * 4)
    assert "# Nightly test: v0.10.3 and `main` abc1234" in text
    assert "259,931 findings, 3 rounds, 4 CPUs, a runner." in text
    assert f"| past findings | a sort was wrong | {numbers} |" in text
    assert f"| now findings | **different** | {numbers} |" in text
    assert "| push, a first scan | - | 300 | 310 |" in text
    assert "- period rows of the release: equal" in text
    assert "The release does not have these reads: `now hosts`." in text
    assert "- `now findings`: the answers are different" in text
    assert "The two versions give the same answers." not in text


def test_the_report_of_a_good_run_says_so() -> None:
    assert "The two versions give the same answers." in nightly.report(_result(), [])


# --- the lists and the data ---


def test_the_lists_name_reads_of_the_growth_test() -> None:
    assert set(nightly.PARAMS) | set(nightly.WRITTEN) | set(NOW_ONLY) | set(NO_DATA) <= set(READS)
    assert {path for path, _ in READS.values()} <= set(GETS)
    # the reads of the pushed data must have data, and a past time
    assert not set(nightly.WRITTEN) & (set(NO_DATA) | set(NOW_ONLY))


def test_each_expected_difference_has_a_reason() -> None:
    for entry in EXPECTED:
        assert entry["reason"] and set(entry) <= {"read", "reason", "release"}
        when, _, read = entry["read"].partition(" ")
        assert when not in ("now", "past") or read in READS, entry["read"]


@pytest.mark.parametrize("scanner", nightly_seed.SCANNERS)
def test_the_ingest_takes_a_scan_of_the_seed(scanner: str) -> None:
    rng = random.Random(1)
    image = nightly_seed.Image(rng, 0)
    image.next_day(rng)
    body = nightly_seed.envelope(
        nightly_seed.CLUSTER, scanner, image, "run-1", 1, datetime.now(UTC)
    )
    scan = IngestEnvelope.model_validate(body)
    assert scan.counts.total == len(scan.findings) == len(image.rows[scanner]) > 100
    # the words of the scanner, as it writes them
    words = {f.severity for f in scan.findings}
    assert words == {s[1 + nightly_seed.SCANNERS.index(scanner)] for s in SEVERITIES}
