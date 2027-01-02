"""A page of Findings, of the audit log or of the findings of the hosts.

Each of these walks holds an OpenSearch PIT. A first page takes one of the PIT slots of the user
(`query/pit_guard.py`), and the slot stays with the walk until it ends. Here, each error of
a walk gets its status code. So a cursor that expired or that somebody changed never gives a 500,
and neither does a store that is down.
"""

from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from fastapi import HTTPException
from opensearchpy.exceptions import ConnectionError as OSConnectionError
from opensearchpy.exceptions import ConnectionTimeout

from backend.auth.principal import Principal
from backend.core.metrics import OS_REQUEST_ERRORS
from backend.query import pit_guard
from backend.query.search import CursorExpired, cursor_pit_id

log = structlog.get_logger()


async def read_walk_page(
    principal: Principal,
    read: Callable[[], Awaitable[dict[str, Any]]],
    *,
    name: str,
    cursor: str | None,
    keep_open: bool,
) -> dict[str, Any]:
    """The answer of `read`, which has a `next_cursor`. `name` is the `format` in the log."""
    slot: pit_guard.Slot | None = None  # a first page opens a PIT, so it takes a slot
    if cursor is None:
        try:
            slot = pit_guard.acquire(principal.user_id)
        except pit_guard.PitCapExceeded as exc:
            log.warning("PIT cap reached for principal", format=name)
            raise HTTPException(429, str(exc), headers={"Retry-After": "5"}) from exc
    try:
        out = await read()
    except CursorExpired as exc:
        pit_guard.release(principal.user_id, slot)
        if cursor is not None:  # its PIT does not exist any more
            pit_guard.release_pit(principal.user_id, cursor_pit_id(cursor))
        raise HTTPException(410, str(exc)) from exc
    except ValueError as exc:  # a cursor, a sort or an order that is not valid
        pit_guard.release(principal.user_id, slot)
        raise HTTPException(422, str(exc)) from exc
    except (OSConnectionError, ConnectionTimeout) as exc:
        pit_guard.release(principal.user_id, slot)
        kind = "timeout" if isinstance(exc, ConnectionTimeout) else "conn"
        OS_REQUEST_ERRORS.labels(kind).inc()
        raise HTTPException(503, "search backend unavailable — retry") from exc
    except BaseException:
        pit_guard.release(principal.user_id, slot)
        raise
    walk = out["next_cursor"] or cursor
    pit_guard.settle(
        principal.user_id,
        slot,
        cursor_pit_id(walk) if walk else None,
        # the last page closed its PIT, but not when a later page has `keep_open`
        ended=out["next_cursor"] is None and not (keep_open and cursor is not None),
    )
    return out
