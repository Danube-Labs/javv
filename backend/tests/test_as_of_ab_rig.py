"""The step of the rows in the A/B rig of the past-time reads (`development/e2e/as_of_ab.py`,
issue 1371). The rig itself needs two backends and runs by hand."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("as_of_ab", ROOT / "development/e2e/as_of_ab.py")
assert _spec and _spec.loader
ab = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ab)


@pytest.mark.parametrize(
    ("lines", "want"),
    [
        ([{"path": "present_rows", "rows_ms": 12.5}], 12.5),
        ([{"path": "full_rebuild", "history_ms": 30.0}], 30.0),
        # a side on 0.10.1 or before has `history_ms` on the two paths and no `path`
        ([{"history_ms": 30.0, "first_seen_ms": 4.0}], 30.0),
        # one case can send several reads
        ([{"rows_ms": 12.5}, {"history_ms": 30.0}], 42.5),
        # a read that shares the rows of another read has no step of its own, `rows` is a count
        ([{"shared": True, "rows": 228330, "total_ms": 9.0}], 0),
        ([], 0),
    ],
)
def test_the_rig_reads_the_step_of_the_rows_of_the_two_paths(
    lines: list[dict[str, Any]], want: float
) -> None:
    assert ab.rows_step_ms(lines) == want
