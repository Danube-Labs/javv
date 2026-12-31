"""The step times of a line in the log (`core/step_times.py`)."""

import time

import pytest

from backend.core.step_times import StepTimes


def test_a_step_that_runs_two_times_has_the_sum_and_a_missing_one_did_not_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # the start, two steps of 0.5 s and 0.25 s, one of 1 s, and the end after 4 s
    clock = iter([10.0, 10.0, 10.5, 11.0, 11.25, 12.0, 13.0, 14.0])
    monkeypatch.setattr(time, "perf_counter", lambda: next(clock))
    steps = StepTimes()
    for name in ("read", "read", "write"):
        with steps.step(name):
            pass
    assert steps.fields() == {"total_ms": 4000.0, "read_ms": 750.0, "write_ms": 1000.0}


def test_a_step_that_fails_has_its_time() -> None:
    steps = StepTimes()
    with pytest.raises(ValueError, match="stop"), steps.step("read"):
        raise ValueError("stop")
    assert steps.fields().keys() == {"total_ms", "read_ms"}
