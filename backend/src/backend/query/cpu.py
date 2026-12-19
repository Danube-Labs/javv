"""The worker threads of the CPU steps of a read at a past time (issue 1371).

On a large cluster each of these steps takes seconds, so they leave the event loop. They run in a
small pool of their own (`JAVV_PAST_TIME_CPU_THREADS`), not in the default pool of asyncio:

- The interpreter lock runs one thread of Python at a time. More CPU threads give no more speed.
  Each one only makes the event loop wait longer for its turn, and each answer with it, also
  `/healthz`.
- The default pool also runs the DNS lookups of the client of the store. A long step there delays
  each new connection to the store.
"""

import asyncio
import contextvars
import functools
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from backend.core.settings import get_settings

THREAD_NAME = "javv-cpu"

_pool_state: tuple[asyncio.AbstractEventLoop, ThreadPoolExecutor] | None = None


def _pool() -> ThreadPoolExecutor:
    # one pool for each event loop, as the guard of the rebuilds: the backend has one loop, a test
    # run has one for each test
    global _pool_state
    loop = asyncio.get_running_loop()
    if _pool_state is None or _pool_state[0] is not loop:
        if _pool_state is not None:
            _pool_state[1].shutdown(wait=False)
        pool = ThreadPoolExecutor(
            max_workers=get_settings().past_time_cpu_threads, thread_name_prefix=THREAD_NAME
        )
        _pool_state = (loop, pool)
    return _pool_state[1]


async def run_cpu[T](fn: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
    """`fn(*args, **kwargs)` in a thread of the pool, with the context of the caller, as
    `asyncio.to_thread` does. A step waits when each thread of the pool is busy."""
    call = functools.partial(contextvars.copy_context().run, fn, *args, **kwargs)
    return await asyncio.get_running_loop().run_in_executor(_pool(), call)
