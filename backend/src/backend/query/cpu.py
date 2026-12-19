"""The CPU steps of a read at a past time give the event loop a turn (issue 1371).

On a large cluster each of these steps takes seconds. A step is a generator: it pauses after each
`PAUSE_EVERY` items, and `run_cpu` gives the event loop a turn at a pause when the step has worked
for `JAVV_PAST_TIME_YIELD_MS` since the last turn. Thus the backend answers other requests during
the step, also `/healthz`.

A worker thread did the same with 2 to 6 times the CPU on the mock store: the event loop and the
thread gave the interpreter lock to each other, and each change cost a sleep and a wake-up in the
kernel. The steps stay on the event loop for that reason.
"""

import asyncio
import time
from collections.abc import Generator

from backend.core.settings import get_settings

# the items between two pauses: a pause costs a `yield` and a clock read, so it comes after a
# block of items, not after each one
PAUSE_EVERY = 1000

type Step[T] = Generator[None, None, T]


async def run_cpu[T](step: Step[T]) -> T:
    """Runs `step` to its end on the event loop and gives its value. At each pause after
    `JAVV_PAST_TIME_YIELD_MS` of work, the other tasks of the loop run once."""
    slice_s = get_settings().past_time_yield_ms / 1000
    last = time.perf_counter()
    while True:
        try:
            next(step)
        except StopIteration as done:
            return done.value
        if time.perf_counter() - last >= slice_s:
            # one `sleep(0)` puts the step back in the queue before the callbacks that the poll
            # of the same turn makes ready (a socket, a timer), so they would wait for the next
            # block of work: the second one puts the step behind them
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            last = time.perf_counter()


def run_all[T](step: Step[T]) -> T:
    """Runs `step` to its end with no pause, for a caller with no event loop to give a turn to."""
    while True:
        try:
            next(step)
        except StopIteration as done:
            return done.value
