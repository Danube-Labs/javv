"""The nightly test (`development/e2e/nightly.py`, issue 1457): what fails a run, what its report
shows, and that its data and its lists fit the code of today. The run needs two backends and a
large store, so a workflow does it each night."""

import copy
import json
import random
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from backend.models.envelope import IngestEnvelope

E2E = Path(__file__).resolve().parents[2] / "development/e2e"
sys.path.insert(0, str(E2E))
import nightly  # noqa: E402  # pyright: ignore[reportMissingImports]
import nightly_seed  # noqa: E402  # pyright: ignore[reportMissingImports]

from test_work_does_not_grow import READS  # noqa: E402

EXPECTED = json.loads((E2E / "nightly-expected.json").read_text())


def _sides(release: float, main: float) -> dict[str, dict[str, list[float]]]:
    return {
        "release": {m: [release, release, 9999] for m in nightly.MEASURES},
        "main": {m: [main, main, 9999] for m in nightly.MEASURES},
    }


def _read(**change: Any) -> dict[str, Any]:
    good = {"equal": True, "nothing": False, "status": {"release": 200, "main": 200}}
    return good | {"history": [], "sides": _sides(1200, 40)} | change


def _result(**reads: dict[str, Any]) -> dict[str, Any]:
    return {
        "versions": {"release": "v0.10.3", "main": "abc1234"},
        "rounds": 3,
        "findings": 259931,
        "reads": {"now images": _read()} | {k.replace("_", " "): v for k, v in reads.items()},
        "only_main": [],
        "pushes": {"push, a first scan": _sides(300, 310)},
        "wrote": [],
    }


LISTED = [{"read": "past findings", "reason": "a sort was wrong"}]


def test_equal_answers_pass_also_when_main_is_slower() -> None:
    assert nightly.faults(_result(now_findings=_read(sides=_sides(10, 9000))), []) == []


@pytest.mark.parametrize(
    ("read", "listed", "want"),
    [
        (_read(equal=False), [], ["`past findings`: the answers are different"]),
        (_read(equal=False), LISTED, []),
        # a release removed the difference, so the line must go
        (_read(), LISTED, ["`past findings` is in the list of expected differences, but is equal"]),
        # the two versions refuse the read: equal answers, and no proof of anything
        (
            _read(status={"release": 500, "main": 500}),
            [],
            ["`past findings`: `main` answers 500"],
        ),
        # an expected difference is never a read that `main` refuses
        (
            _read(equal=False, status={"release": 200, "main": 500}),
            LISTED,
            ["`past findings`: `main` answers 500"],
        ),
        # `main` repaired a read that the release refuses: a difference with a reason
        (_read(equal=False, status={"release": 500, "main": 200}), LISTED, []),
        (_read(nothing=True), [], ["`past findings`: it finds nothing in the data"]),
        (
            _read(history=["not_checked"]),
            [],
            ["`past findings`: it took the scan history (not_checked)"],
        ),
    ],
)
def test_what_fails_a_read(
    read: dict[str, Any], listed: list[dict[str, str]], want: list[str]
) -> None:
    assert nightly.faults(_result(past_findings=read), listed) == want


def test_a_name_that_is_no_read_fails() -> None:
    listed = [{"read": "now finding", "reason": "a typing error"}]
    assert nightly.faults(_result(), listed) == [
        "`now finding` is in the list of expected differences, but is no read"
    ]


@pytest.mark.parametrize("part", ["reads", "pushes"])
def test_a_run_that_compared_nothing_fails(part: str) -> None:
    assert nightly.faults(_result() | {part: {}}, []) == ["the run compared nothing"]


def test_a_push_that_writes_other_data_fails() -> None:
    assert nightly.faults(_result() | {"wrote": ["now images"]}, []) == [
        "`now images`: the two versions wrote different data"
    ]


def test_the_report_gives_the_middle_number_of_each_version_and_the_reason() -> None:
    result = _result(past_findings=_read(equal=False), now_findings=_read(equal=False))
    text = nightly.report(result | {"only_main": ["now hosts"]}, LISTED)
    numbers = " | ".join(["1,200", "40"] * 4)
    assert "# Nightly test: v0.10.3 and `main` abc1234" in text
    assert "259,931 findings, 3 rounds." in text
    assert f"| past findings | a sort was wrong | {numbers} |" in text
    assert f"| now findings | **different** | {numbers} |" in text
    assert f"| now images | equal | {numbers} |" in text
    assert "| push, a first scan | - | 300 | 310 |" in text
    assert "The release does not have these reads: `now hosts`." in text
    assert "- `now findings`: the answers are different" in text
    assert "The two versions give the same answers." not in text


def test_the_report_of_a_good_run_says_so() -> None:
    assert "The two versions give the same answers." in nightly.report(_result(), [])


def test_an_answer_is_compared_without_the_values_of_the_clock() -> None:
    answer = [200, {"data": [{"scanner": "trivy", "silent_for_seconds": 7}], "total": 1}]
    before = copy.deepcopy(answer)
    assert nightly.plain(answer) == [200, {"data": [{"scanner": "trivy"}], "total": 1}]
    assert answer == before


def test_the_lists_name_reads_of_the_growth_test() -> None:
    assert set(nightly.PARAMS) <= set(READS)
    assert set(nightly.WRITTEN) <= set(READS)
    for entry in EXPECTED:
        assert set(entry) == {"read", "reason"} and entry["reason"]
        when, _, name = entry["read"].partition(" ")
        assert when in ("now", "past") and name in READS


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


SEVERITIES = nightly_seed.SEVERITIES.values()
