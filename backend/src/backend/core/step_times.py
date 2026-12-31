"""The step times of one read, push or job, for its line in the log (`.claude/rules/logging.md`,
"A slow read logs the time of its steps"). The request line has only the total."""

import time
from collections.abc import Iterator
from contextlib import contextmanager


class StepTimes:
    """A time is wall time, so it also holds the wait for the event loop. A step that runs two
    times has the sum."""

    def __init__(self) -> None:
        self.started = time.perf_counter()
        self.ms: dict[str, float] = {}  # only the steps that ran: a missing one did not run

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        started = time.perf_counter()
        try:
            yield
        finally:
            self.ms[name] = self.ms.get(name, 0.0) + (time.perf_counter() - started) * 1000

    def fields(self) -> dict[str, float]:
        """`total_ms`, and `<step>_ms` for each step."""
        total = (time.perf_counter() - self.started) * 1000
        return {"total_ms": round(total, 1)} | {
            f"{n}_ms": round(ms, 1) for n, ms in self.ms.items()
        }
