"""Scanner-token auth: `live_token` finds the token of a request in `system-tokens`, and the
dependencies below use it for the light routes (scan runs, scan scope, inventory runs). Generic 401
(no token-existence oracle); tokens never logged.

The hardened ingest POST calls `live_token` itself: it interleaves the rate limit and its own
rejection metrics with the lookup. A user session has its own regime (`auth/principal.py`, D33).
"""

from typing import Annotated, Any, cast

import structlog
from fastapi import Depends, HTTPException, Request

from backend.core.metrics import AUTH_FAILURES
from backend.core.rate_limit import SlidingWindowLimiter
from backend.core.security import (
    PUSH_HOSTS,
    PUSH_IMAGES,
    hash_token,
    token_can,
    token_expired,
    tokens_match,
)
from backend.core.settings import get_settings

log = structlog.get_logger()


# at most one warning for each token in a window: these routes have no rate limit, so a sender could
# choose the volume of the log. The metric still counts each refusal
_refusal_warned = SlidingWindowLimiter()

_PUSHES = {PUSH_IMAGES: "images", PUSH_HOSTS: "hosts"}


def cannot_push(scope: str) -> str:
    """The text of the 403 for a token without `scope`."""
    return f"this token cannot push {_PUSHES[scope]}"


async def live_token(client: Any, candidate: str) -> tuple[str, dict[str, Any]] | None:
    """The id and the document of the token with the hash `candidate`. None for a token that does
    not exist, is disabled or is expired."""
    hits = await client.search(
        index="system-tokens",
        body={"query": {"term": {"token_hash": candidate}}, "size": 1},
    )
    docs = hits["hits"]["hits"]
    if not docs:
        return None
    token = docs[0]["_source"]
    if (
        not tokens_match(candidate, token["token_hash"])  # constant-time, belt & braces
        or token.get("disabled")
        or token_expired(token)  # lifecycle: an expired token is dead (audit m-3)
    ):
        return None
    return docs[0]["_id"], token


async def require_token(request: Request) -> dict[str, Any]:
    """Resolve the `Authorization: Bearer <token>` header → its `system-tokens` doc, else 401."""
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer ") or len(auth) > 512:
        raise HTTPException(401, "invalid token")
    candidate = hash_token(auth.removeprefix("Bearer "), pepper=get_settings().secret_key)
    found = await live_token(cast(Any, request.app.state.opensearch), candidate)
    if found is None:
        raise HTTPException(401, "invalid token")  # generic — no existence oracle
    return found[1]


def require_push(scope: str):
    """Dependency factory: `Depends(require_push(PUSH_IMAGES))` → the token doc, or 403 for a live
    token without the scope. On a route of the images, a token for hosts could close an inventory
    with no image, and JAVV would show that nothing runs."""

    async def _gate(
        request: Request, token: Annotated[dict[str, Any], Depends(require_token)]
    ) -> dict[str, Any]:
        if not token_can(token, scope):
            AUTH_FAILURES.labels("token_scope").inc()
            if not _refusal_warned.is_limited(token["token_hash"], 1):
                log.warning(
                    "scanner token refused",
                    path=request.url.path,
                    cluster_id=token["cluster_id"],
                    scanner=token["scanner"],
                    push_scope=token["scope"],
                )
            raise HTTPException(403, cannot_push(scope))
        return token

    return _gate
