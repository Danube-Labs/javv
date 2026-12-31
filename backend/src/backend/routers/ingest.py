"""POST /api/v1/ingest/scan (the scan of an image), /ingest/host (the scan of a host) and
/ingest/host-run (the hosts of a scan cycle, issue 1458) — the hardened untrusted-input surface
(M1, SEC-3/D38). They share each defense; `_Push` has what is different.

Order of defenses: rate limit → bearer token (peppered-SHA-256 lookup, constant-time) → the scope
of the token (images or hosts) → streamed compressed-size cap (Content-Length is never trusted)
→ gzip decompression cap (zip bomb) → JSON depth cap → JSON parse → full-envelope `extra="forbid"`
validation → token↔payload scope binding (a team-A token cannot push team-B data) →
commit-then-cache writes. 401 is generic (no token-existence oracle); tokens are never logged.
Every rejection past the token check is also recorded for the failed-ingests table
(`services/ingest_failures.py`, issue 357) without changing the response.
"""

import json
import re
import uuid
import zlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import accumulate
from typing import Any, Required, TypedDict, cast

import structlog
from fastapi import APIRouter, HTTPException, Request
from opensearchpy.exceptions import ConflictError, TransportError
from pydantic import ValidationError

from backend.core.auth import cannot_push, live_token
from backend.core.errors import store_unavailable
from backend.core.metrics import (
    FINDINGS_WRITTEN,
    HOST_ROWS_WRITTEN,
    HOST_SCANS_ACCEPTED,
    INGEST_ACCEPTED,
    INGEST_REJECTED,
)
from backend.core.rate_limit import SlidingWindowLimiter
from backend.core.security import PUSH_HOSTS, PUSH_IMAGES, hash_token, token_can
from backend.core.settings import get_settings
from backend.jobs.staleness import read_staleness_timers
from backend.models.envelope import (
    MAX_HOST_ID,
    HostEnvelope,
    HostRun,
    IngestEnvelope,
    PushEnvelope,
)
from backend.repositories.bulk import BulkError
from backend.services.host_ingest import ingest_host as write_host_scan
from backend.services.host_run import RunIdInUse, close_host_run
from backend.services.ingest import ingest_envelope
from backend.services.ingest_failures import clean_text, record_ingest_failure
from backend.services.scan_orders import max_allocated

log = structlog.get_logger()


class _Scope(TypedDict):
    """The authenticated token's scope, named on every post-auth rejection line."""

    cluster_id: str
    scanner: str


class _Known(TypedDict, total=False):
    """What a rejection can name: the scope, and the image, the host or the scan cycle when the body
    gives it."""

    scope: Required[_Scope]
    image_ref: str
    host_id: str
    scan_run_id: str


# Failed ingests has a column for the image only, so the Error text names the others
_NAMED_IN_ERROR = {"host_id": "host", "scan_run_id": "scan cycle"}


@dataclass(frozen=True)
class _Push[E: PushEnvelope]:
    """What is different between the push of an image, of a host, and of a scan cycle of hosts."""

    needs: str  # the scope that the token must have
    envelope: type[E]
    names: str  # the field that names the image, the host or the cycle
    stamp: str  # the field of the token with the time of its last push
    commit: Callable[[Any, E], Awaitable[dict[str, Any]]]  # writes, and gives the answer

    def known(self, scope: _Scope, name: Any) -> _Known:
        """`name` is the value of the field `names`. A body that is not valid can hold any value
        there."""
        named = {self.names: name} if isinstance(name, str) else {}
        return cast(_Known, {"scope": scope, **named})


class _Rejection(HTTPException):
    """An ingest refusal, carrying what the failed-ingests record needs beyond the response."""

    def __init__(
        self,
        status: int,
        detail: str,
        reason: str,
        record: str,
        image_ref: str | None,
        failure_id: str | None,
    ):
        super().__init__(status, detail)
        self.reason = reason
        self.record = record
        self.image_ref = image_ref
        self.failure_id = failure_id


def _reject(
    status: int,
    reason: str,
    detail: str,
    *,
    warn: bool = True,
    scope: _Scope | None = None,
    record: str | None = None,
    image_ref: str | None = None,
    **fields: Any,
) -> _Rejection:
    """Count + raise, and log a warning unless `warn=False`. `reason` is a bounded metric label
    (never user input). A rejection an unauthenticated sender can repeat with no budget (401)
    passes `warn=False`: a line per request would let it choose our log volume (logging.md).

    `scope` = the rejection came after the token check. Only those are recorded for the
    failed-ingests table, so only they get a `failure_id`: the warning carries it and the record
    is written under it, which joins a table row to its log line. `record` is the table's Error
    text when it says more than `detail`."""
    INGEST_REJECTED.labels(reason=reason).inc()
    failure_id = None if scope is None else uuid.uuid4().hex
    if scope is not None:
        fields |= {"failure_id": failure_id, **scope}
    for field, word in _NAMED_IN_ERROR.items():
        if field in fields:
            fields[field] = name = clean_text(fields[field])[:MAX_HOST_ID]
            record = f"{word} {name}: {record or detail}"
    if warn:
        log.warning("ingest rejected", reason=reason, status=status, **fields)
    return _Rejection(status, detail, reason, record or detail, image_ref, failure_id)


def _first_error(exc: ValidationError) -> str:
    """`findings.3.severity: missing` — the location comes from the schema, except where a
    forbidden extra key names itself; the recorder caps it either way. The rejected input is
    never echoed."""
    first = exc.errors()[0]
    loc = ".".join(clean_text(str(part))[:64] for part in first["loc"])
    return f"{loc}: {first['type']}" if loc else first["type"]


# The deepest JSON that ingest parses, the cap of docs/INGEST-CONTRACT.md; an envelope needs about
# 8 levels. Since Python 3.13, json.loads stops at the end of the stack, not at a fixed count, so
# without this cap the depth that fails would depend on the stack of the process (issue 1263).
MAX_JSON_DEPTH = 64
# a JSON string, unrolled so that an unterminated one cannot backtrack
_JSON_STRING = re.compile(rb'"[^"\\]*(?:\\.[^"\\]*)*"', re.DOTALL)
_NOT_A_BRACKET = bytes(b for b in range(256) if b not in b"[]{}")
# an opener as the signed byte +1, a closer as -1
_TO_STEPS = bytes.maketrans(b"[{]}", b"\x01\x01\xff\xff")


def json_too_deep(raw: bytes, limit: int = MAX_JSON_DEPTH) -> bool:
    """True when the brackets of `raw` nest deeper than `limit`. Brackets in a string do not
    count. The depth is the highest running sum of the brackets, one pass in C whatever the shape
    of the body: about 1 s for 60 MiB of brackets."""
    brackets = _JSON_STRING.sub(b"", raw).translate(None, _NOT_A_BRACKET)
    if brackets.count(b"[") + brackets.count(b"{") <= limit:
        return False
    return max(accumulate(memoryview(brackets.translate(_TO_STEPS)).cast("b"))) > limit


_MAPPING_REFUSALS = frozenset({"mapper_parsing_exception", "document_parsing_exception"})


def _mapping_refusal(exc: BulkError) -> str | None:
    """The error type when the store refused an item for its content, not for its own state."""
    for item in exc.items:
        kind = (item.get("error") or {}).get("type")
        if kind in _MAPPING_REFUSALS:
            return str(kind)
    return None


async def _check_clock(client: Any, env: PushEnvelope, known: _Known) -> None:
    """The scanner's clock decides `last_seen_at`, and so when a finding goes stale (issue 832).
    Ahead past the tolerance, the finding would stay open until that date; older than the
    cluster's staleness period, it would go stale on the next sweep."""
    now = datetime.now(UTC)
    ahead = timedelta(minutes=get_settings().ingest_future_tolerance_minutes)
    if env.last_seen_at > now + ahead:
        raise _reject(
            422,
            "clock_skew",
            "last_seen_at is ahead of the server's clock",
            last_seen_at=env.last_seen_at.isoformat(),
            **known,
        )
    timers = await read_staleness_timers(client, cluster_id=env.cluster_id)
    if env.last_seen_at < now - timedelta(days=timers.freshness_days):
        raise _reject(
            422,
            "clock_skew",
            "last_seen_at is older than the staleness period",
            last_seen_at=env.last_seen_at.isoformat(),
            freshness_days=timers.freshness_days,
            **known,
        )


router = APIRouter(prefix="/api/v1/ingest", tags=["ingest"])

# Its own instance, keyed on token hashes: an unauthenticated flood here must never spend the
# budget of a logged-in principal's telemetry (516). This is the map the m-1 hard eviction in
# `SlidingWindowLimiter` exists for — the key space is attacker-supplied and reached BEFORE the
# token is verified, so it grows on garbage.
_limiter = SlidingWindowLimiter()
# The 429 is decided before the token is verified, so its key is whatever a sender puts in the
# header. At most one warning per key per window; the metric still counts every rejection.
_rate_limit_warned = SlidingWindowLimiter()


async def _read_capped(request: Request, cap: int, scope: _Scope) -> bytes:
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > cap:  # enforced while reading — the header may lie
            raise _reject(
                413, "too_large", "compressed body too large", limit_bytes=cap, scope=scope
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _decompress_capped(raw: bytes, cap: int, scope: _Scope) -> bytes:
    d = zlib.decompressobj(wbits=31)  # gzip container
    try:
        out = d.decompress(raw, cap + 1)
    except zlib.error as exc:
        raise _reject(400, "bad_gzip", "invalid gzip body", scope=scope) from exc
    if len(out) > cap or d.unconsumed_tail:
        raise _reject(  # zip bomb
            413, "too_large", "decompressed body too large", limit_bytes=cap, scope=scope
        )
    return out


async def _commit_image(client: Any, env: IngestEnvelope) -> dict[str, Any]:
    written = await ingest_envelope(client, env)
    INGEST_ACCEPTED.labels(scanner=env.scanner).inc()
    FINDINGS_WRITTEN.labels(scanner=env.scanner).inc(written)
    # findings = the findings written to the cache (0 for a stale scan_order); entries = the rows
    # of the scanner report, which repeat a finding once per file that holds it (issue 1076)
    log.info(
        "ingest committed",
        scan_run_id=env.scan_run_id,
        findings=written,
        entries=len(env.findings),
    )
    return {"accepted": True, "findings": written, "commit": env.scan_run_id}


async def _commit_host(client: Any, env: HostEnvelope) -> dict[str, Any]:
    done = await write_host_scan(client, env)
    HOST_SCANS_ACCEPTED.labels(scanner=env.scanner, result=done.result).inc()
    HOST_ROWS_WRITTEN.labels(scanner=env.scanner).inc(done.written)
    return {
        "accepted": True,
        "result": done.result,
        "findings": done.rows,
        "commit": env.scan_run_id,
    }


async def _commit_host_run(client: Any, run: HostRun) -> dict[str, Any]:
    done = await close_host_run(client, run)
    return {
        "accepted": True,
        "hosts": sum(done.states.values()),
        **done.states,
        "push_missing": done.push_missing,
        "commit": run.scan_run_id,
    }


_IMAGE = _Push(PUSH_IMAGES, IngestEnvelope, "image_ref", "last_ingest_at", _commit_image)
_HOST = _Push(PUSH_HOSTS, HostEnvelope, "host_id", "last_host_ingest_at", _commit_host)
# also stamps the time: a cluster with no host that a scanner can read still sends its cycles
_HOST_RUN = _Push(PUSH_HOSTS, HostRun, "scan_run_id", "last_host_ingest_at", _commit_host_run)


async def _store_envelope[E: PushEnvelope](
    client: Any, push: _Push[E], env: E, known: _Known
) -> dict[str, Any]:
    """The checks that read the store, then the writes. Returns the answer."""
    # the contract's "do not make up a value": an order above what scan-runs handed out would move
    # the pair's sequence past every real cycle, up to where scan-runs can allocate no more
    # (issue 831)
    allocated = await max_allocated(client, env.cluster_id, env.scanner)
    if env.scan_order > allocated:
        raise _reject(
            422,
            "unallocated_order",
            "scan_order was not handed out by POST /api/v1/scan-runs",
            scan_order=env.scan_order,
            max_allocated=allocated,
            **known,
        )

    await _check_clock(client, env, known)

    structlog.contextvars.bind_contextvars(cluster_id=env.cluster_id, scanner=env.scanner)
    try:
        return await push.commit(client, env)
    except RunIdInUse as exc:
        raise _reject(422, "invalid_envelope", str(exc), **known) from exc
    except BulkError as exc:
        refused = _mapping_refusal(exc)
        if refused is not None:  # the data can never be stored: a retry would fail the same way
            raise _reject(
                422,
                "invalid_envelope",
                "envelope rejected: the store refused a field",
                record=f"the store refused a field: {refused}",
                **known,
            ) from exc
        raise _reject(
            503,
            "storage_error",
            "storage temporarily unavailable",
            **known,
        ) from exc


@router.post("/scan", status_code=202)
async def ingest_scan(request: Request) -> dict[str, Any]:
    return await _ingest(request, _IMAGE)


@router.post("/host", status_code=202)
async def ingest_host(request: Request) -> dict[str, Any]:
    return await _ingest(request, _HOST)


@router.post("/host-run", status_code=202)
async def ingest_host_run(request: Request) -> dict[str, Any]:
    return await _ingest(request, _HOST_RUN)


async def _ingest(request: Request, push: _Push[Any]) -> dict[str, Any]:
    settings = get_settings()
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer ") or len(auth) > 512:
        raise _reject(401, "bad_token", "invalid token", warn=False)
    candidate = hash_token(auth.removeprefix("Bearer "), pepper=settings.secret_key)

    if _limiter.is_limited(candidate, settings.ingest_rate_limit_per_minute):
        first_in_window = not _rate_limit_warned.is_limited(candidate, 1)
        raise _reject(429, "rate_limited", "rate limit exceeded", warn=first_in_window)

    client = cast(Any, request.app.state.opensearch)
    found = await live_token(client, candidate)
    if found is None:
        raise _reject(401, "bad_token", "invalid token", warn=False)  # generic — no oracle

    # authenticated from here on, and already rate-limited per token: every rejection below logs
    # a bounded warning naming whose scanner it was (the token's scope, never the token), and is
    # recorded for the failed-ingests table under that same scope
    token_doc_id, token = found
    scope = _Scope(cluster_id=token["cluster_id"], scanner=token["scanner"])
    try:
        if not token_can(token, push.needs):  # before the body: this token can never push it
            raise _reject(
                403,
                "scope_mismatch",
                cannot_push(push.needs),
                push_scope=token["scope"],
                scope=scope,
            )
        return await _ingest_authenticated(request, push, client, token_doc_id, scope)
    except _Rejection as exc:
        await record_ingest_failure(
            client,
            # every site below the token check passes `scope`, so the id is always set; the
            # fallback only keeps a site that forgot it recorded rather than dropped
            failure_id=exc.failure_id or uuid.uuid4().hex,
            cluster_id=scope["cluster_id"],
            scanner=scope["scanner"],
            reason=exc.reason,
            status=exc.status_code,
            error=exc.record,
            image_ref=exc.image_ref,
        )
        raise


async def _ingest_authenticated(
    request: Request, push: _Push[Any], client: Any, token_doc_id: str, scope: _Scope
) -> dict[str, Any]:
    settings = get_settings()
    raw = await _read_capped(request, settings.ingest_max_compressed_bytes, scope)
    if request.headers.get("content-encoding", "").lower() == "gzip":
        raw = _decompress_capped(raw, settings.ingest_max_body_bytes, scope)
    elif len(raw) > settings.ingest_max_body_bytes:
        raise _reject(
            413,
            "too_large",
            "body too large",
            limit_bytes=settings.ingest_max_body_bytes,
            scope=scope,
        )

    if json_too_deep(raw):
        raise _reject(
            400, "bad_json", f"body nests deeper than {MAX_JSON_DEPTH} levels", scope=scope
        )
    try:
        parsed = json.loads(raw)
    # RecursionError: a body the cap above let through that still ends the stack
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as exc:
        raise _reject(400, "bad_json", "body is not valid JSON", scope=scope) from exc
    try:
        env = push.envelope.model_validate(parsed)
    except ValidationError as exc:
        name = cast(dict[str, Any], parsed).get(push.names) if isinstance(parsed, dict) else None
        detail = f"envelope rejected: {exc.error_count()} error(s)"
        raise _reject(
            422,
            "invalid_envelope",
            detail,
            record=f"{detail}; first: {_first_error(exc)}",
            errors=exc.error_count(),
            **push.known(scope, name),
        ) from exc

    known = push.known(scope, getattr(env, push.names))
    # authz binding (SEC-3): the token's scope must match the payload it pushes
    if env.cluster_id != scope["cluster_id"] or env.scanner != scope["scanner"]:
        raise _reject(
            403,
            "scope_mismatch",
            "token not valid for this cluster/scanner",
            payload_cluster_id=env.cluster_id,
            payload_scanner=env.scanner,
            **known,
        )

    try:
        answer = await _store_envelope(client, push, env, known)
    except TransportError as exc:
        if not store_unavailable(exc):
            raise
        # the store went away mid-push: the scanner retries this, as for a bulk failure
        raise _reject(
            503,
            "storage_error",
            "storage temporarily unavailable",
            error=type(exc).__name__,
            **known,
        ) from exc

    # server-side timestamp — the scanner-down guard must not be gameable by a client clock (M-3);
    # this records when the backend last accepted a push, not the scanner's self-reported scan
    # time. Best-effort: the ingest is already committed, so a version conflict here (two
    # same-token pushes racing the stamp — found by the #117 bench) must not 500 an accepted
    # push; the racer just wrote an equally-fresh timestamp.
    try:
        await client.update(
            index="system-tokens",
            id=token_doc_id,
            body={"doc": {push.stamp: datetime.now(UTC).isoformat()}},
            params={"retry_on_conflict": "3"},
        )
    except ConflictError:
        log.warning("push time not written: a racer stamped a newer one", field=push.stamp)
    return answer
