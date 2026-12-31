"""Shared read-side bearer-token auth (D43). A FastAPI dependency that resolves + validates a token
against `system-tokens` and returns its doc. Generic 401 (no token-existence oracle); tokens never
logged. Used by token-authenticated GETs (scan-scope, …).

The hardened ingest POST keeps its own inline auth on purpose — it interleaves rate-limiting and
rejection metrics with the lookup. This dependency is the lighter read-path equivalent. Real
capability-based RBAC replaces both in M5a (D33).
"""

from typing import Annotated, Any, cast

import structlog
from fastapi import Depends, HTTPException, Request

from backend.core.metrics import AUTH_FAILURES
from backend.core.security import (
    PUSH_IMAGES,
    hash_token,
    token_can,
    token_expired,
    tokens_match,
)
from backend.core.settings import get_settings

log = structlog.get_logger()


async def require_token(request: Request) -> dict[str, Any]:
    """Resolve the `Authorization: Bearer <token>` header → its `system-tokens` doc, else 401."""
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer ") or len(auth) > 512:
        raise HTTPException(401, "invalid token")
    candidate = hash_token(auth.removeprefix("Bearer "), pepper=get_settings().secret_key)
    client = cast(Any, request.app.state.opensearch)
    hits = await client.search(
        index="system-tokens",
        body={"query": {"term": {"token_hash": candidate}}, "size": 1},
    )
    docs = hits["hits"]["hits"]
    token = docs[0]["_source"] if docs else None
    if (
        token is None
        or not tokens_match(candidate, token["token_hash"])  # constant-time, belt & braces
        or token.get("disabled")
        or token_expired(token)  # lifecycle: an expired token is dead (audit m-3)
    ):
        raise HTTPException(401, "invalid token")  # generic — no existence oracle
    return token


async def require_images_token(
    request: Request, token: Annotated[dict[str, Any], Depends(require_token)]
) -> dict[str, Any]:
    """`require_token` for a route of the image scans. A token for hosts only gets 403: with it, a
    host scan could close an inventory with no image, and JAVV would show that nothing runs."""
    if not token_can(token, PUSH_IMAGES):
        AUTH_FAILURES.labels("token_scope").inc()
        log.warning(
            "scanner token refused",
            path=request.url.path,
            cluster_id=token["cluster_id"],
            scanner=token["scanner"],
            scope=token["scope"],
        )
        raise HTTPException(403, "this token cannot push images")
    return token
