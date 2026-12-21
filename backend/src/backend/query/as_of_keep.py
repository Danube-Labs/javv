"""The copies of the reads of present rows at a past time that the backend keeps after a read
ends (issue 1404). A second read with the same inputs takes the kept rows and reads nothing from
the store.

A copy holds the rows after the replay of triage, the decisions and the SLA verdicts at T. Triage
and decisions record the time of the server, so a later change has a time after T and changes no
row of a copy. Two changes can: a scan that started at or before T and commits later, and the SLA
policy, which the read takes as it is now. So a commit, a drop of history and a cluster delete
drop the copies of their cluster (`drop_kept`), and a change of the SLA policy drops all copies.

A count of drops for each cluster keeps a read that ran during a drop from keeping its rows: the
read can hold the rows from before the change.

One store for each event loop, as the guard of the reads in `as_of_t.py`: the backend has one
loop, and a test run has one for each test. A job that runs from the command line is a process
of its own: it cannot drop the copies of the backend, and the time to live bounds that case."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Any

from backend.core.settings import get_settings

Rows = list[dict[str, Any]]


@dataclass
class Copy:
    cluster_id: str
    rows: Rows
    pairs: int
    made: float  # the clock of the store at the end of the read
    timer: asyncio.TimerHandle | None = None


class KeptRows:
    """At most `copies` copies, each for `seconds`, each with at most `max_rows` rows. The copy
    that a read used least recently goes first. `call_later` gives each copy a timer that drops
    it when its time ends, so a copy that no read asks for again leaves the memory; without it,
    a copy leaves at the next read of its key."""

    def __init__(
        self,
        *,
        copies: int,
        seconds: float,
        max_rows: int,
        clock: Callable[[], float] = time.monotonic,
        call_later: Callable[..., asyncio.TimerHandle] | None = None,
    ) -> None:
        self.copies = copies
        self.seconds = seconds
        self.max_rows = max_rows
        self._clock = clock
        self._call_later = call_later
        self._kept: OrderedDict[Hashable, Copy] = OrderedDict()
        self._drops: dict[str, int] = {}
        self._drops_all = 0

    def __len__(self) -> int:
        return len(self._kept)

    def drops(self, cluster_id: str) -> tuple[int, int]:
        """The count of drops for `cluster_id`. A read takes it when it starts and gives it to
        `put`, so the store keeps no rows that a drop during the read made old."""
        return (self._drops.get(cluster_id, 0), self._drops_all)

    def age(self, copy: Copy) -> float:
        """The seconds since the read of `copy` ended."""
        return self._clock() - copy.made

    def get(self, key: Hashable) -> Copy | None:
        copy = self._kept.get(key)
        if copy is None:
            return None
        if self._clock() - copy.made >= self.seconds:  # the timer can run late
            self._remove(key)
            return None
        self._kept.move_to_end(key)
        return copy

    def put(
        self, key: Hashable, cluster_id: str, rows: Rows, *, pairs: int, since: tuple[int, int]
    ) -> bool:
        """Keep the rows of a read that ended. `since` is `drops(cluster_id)` at the start of the
        read. Returns False when the store keeps nothing."""
        if self.copies < 1 or len(rows) > self.max_rows or since != self.drops(cluster_id):
            return False
        self._remove(key)
        copy = Copy(cluster_id, rows, pairs, self._clock())
        if self._call_later is not None:
            copy.timer = self._call_later(self.seconds, self._expire, key, copy)
        self._kept[key] = copy
        while len(self._kept) > self.copies:
            self._remove(next(iter(self._kept)))
        return True

    def drop(self, cluster_id: str | None = None) -> None:
        """Drop the copies of `cluster_id`, or all copies with None."""
        if cluster_id is None:
            self._drops_all += 1
            keys = list(self._kept)
        else:
            self._drops[cluster_id] = self._drops.get(cluster_id, 0) + 1
            keys = [k for k, c in self._kept.items() if c.cluster_id == cluster_id]
        for key in keys:
            self._remove(key)

    def _expire(self, key: Hashable, copy: Copy) -> None:
        if self._kept.get(key) is copy:
            self._remove(key)

    def _remove(self, key: Hashable) -> None:
        copy = self._kept.pop(key, None)
        if copy is not None and copy.timer is not None:
            copy.timer.cancel()  # a handle that is cancelled lets go of its arguments, the rows
            copy.timer = None


_state: tuple[asyncio.AbstractEventLoop, KeptRows] | None = None


def kept() -> KeptRows:
    """The store of the running event loop."""
    global _state
    loop = asyncio.get_running_loop()
    if _state is None or _state[0] is not loop:
        if _state is not None:
            _state[1].drop()
        s = get_settings()
        _state = (
            loop,
            KeptRows(
                copies=s.past_time_keep_copies,
                seconds=s.past_time_keep_seconds,
                max_rows=s.past_time_keep_max_rows,
                call_later=loop.call_later,
            ),
        )
    return _state[1]


def drop_kept(cluster_id: str | None = None) -> None:
    """Drop the kept copies of `cluster_id`, or all copies with None. A process with no store
    has nothing to drop."""
    if _state is not None:
        _state[1].drop(cluster_id)
