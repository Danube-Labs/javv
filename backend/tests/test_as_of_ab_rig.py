"""The step of the rows in the A/B rig of the past-time reads (`development/e2e/as_of_ab.py`,
issue 1371). The rig itself needs two backends and runs by hand."""

import importlib.util
from datetime import UTC, datetime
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


class _Side:
    """One backend that gives one page. Its log holds the end line of a read of present rows."""

    name = "b"

    def call(self, *_: Any) -> tuple[int, bytes]:
        return 200, b'{"data": [], "next_cursor": null}'

    def reader_lines(self, _rid: str) -> list[dict[str, Any]]:
        return [{"path": "present_rows", "rows_ms": 12.5, "total_ms": 40.0}]

    def cpu_ms(self) -> float:
        return 0.0

    def rss_mib(self) -> float:
        return 0.0


def test_a_case_of_present_rows_puts_the_step_of_the_rows_in_the_csv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ab, "search_stats", lambda _store: (0, 0))
    case = ab.Case("c", datetime(2026, 1, 1, tzinfo=UTC), "core", "page", "/api/v1/findings")
    row = ab.run_side(_Side(), case, 1)
    assert (row["history_ms"], row["reader_ms"]) == (12.5, 40.0)
