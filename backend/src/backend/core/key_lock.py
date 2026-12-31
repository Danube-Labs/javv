"""One writer at a time for each key, for writes that first read what they change. JAVV runs one
backend, so a lock in the process is sufficient."""

import asyncio
from weakref import WeakValueDictionary

# the dictionary drops a lock that nobody holds
_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def lock_for(key: str) -> asyncio.Lock:
    return _locks.setdefault(key, asyncio.Lock())
