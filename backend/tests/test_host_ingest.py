"""The push of a host, `POST /api/v1/ingest/host` (issue 1458).

The route has the limits and the failure records of the push of an image (test_ingest_route.py): the
two share one flow, and the cases here hold what is different. The cases of the writes use a real
OpenSearch, and stop a push after each of its documents. The rows themselves: test_host_periods.py.
"""

import asyncio
import gzip
import json
import random
import uuid
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import structlog
from opensearchpy import AsyncOpenSearch, NotFoundError
from opensearchpy.exceptions import ConnectionError as OSConnectionError
from pydantic import ValidationError

from backend.core import key_lock
from backend.core.bootstrap import INDEX_TEMPLATES
from backend.core.metrics import (
    HOST_ROWS_WRITTEN,
    HOST_SCANS_ACCEPTED,
    INGEST_ACCEPTED,
    INGEST_REJECTED,
)
from backend.core.security import hash_token, mint_token
from backend.core.settings import get_settings
from backend.main import create_app
from backend.models.envelope import HostEnvelope
from backend.query.cpu import run_all
from backend.repositories.bulk import BulkError
from backend.routers import ingest as ingest_mod
from backend.services import host_ingest
from backend.services.host_ingest import HostScanResult, ingest_host
from backend.services.scan_orders import allocate_scan_order
from backend.snapshots import host_rows as rows_mod
from backend.snapshots.host_rows import HOST_FINDINGS_SERIES, HOST_SCANS_SERIES
from backend.snapshots.periods import OPEN_END
from os_env import OS_URL, requires_opensearch

CLUSTER = "c-host-push"
HOST = "node-1.example"
DAY = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)


def _at(hour: int, minute: int = 0) -> str:
    return (DAY + timedelta(hours=hour, minutes=minute)).isoformat()


def _finding(source: str = "openssl", package: str = "libssl3", **over: Any) -> dict[str, Any]:
    return {
        "vuln_id": "CVE-2026-0001",
        "source_package": source,
        "package_name": package,
        "package_version": "3.0.1",
        "severity": "High",
        "cvss": 7.5,
        "epss": 0.1,
        "kev": False,
        "fixable": True,
        "fixed_version": "3.0.2",
    } | over


def _body(order: int = 1, *findings: dict[str, Any], **over: Any) -> dict[str, Any]:
    """The scan with the number `order`. It runs at that hour of yesterday."""
    return {
        "schema_version": 1,
        "cluster_id": CLUSTER,
        "scanner": "grype",
        "host_id": HOST,
        "host_group": "workers",
        "os": "ubuntu 26.04",
        "kernel": "7.0.0-56-generic",
        "restart_needed": True,
        "scan_run_id": f"run-{order}",
        "scan_order": order,
        "last_seen_at": _at(order),
        "scanner_version": "0.124.0",
        "scanner_db_version": "v6.1.9",
        "scanner_db_built": _at(0),
        "left_out": 12,
        "findings": list(findings),
    } | over


def _env(order: int, *findings: dict[str, Any], **over: Any) -> HostEnvelope:
    return HostEnvelope.model_validate(_body(order, *findings, **over))


# --- the envelope ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "over",
    [
        {"extra": 1},
        {"schema_version": 2},
        {"scanner": "snyk"},
        {"cluster_id": "UPPER-case"},
        {"host_id": ""},
        {"host_id": "a" * 254},
        {"host_id": "-node"},
        {"host_id": "node|1"},
        {"host_id": "node 1"},
        {"host_id": "node\n1"},
        {"host_id": "node-1\n"},
        {"host_group": ""},
        {"host_group": "g" * 257},
        {"os": "o" * 257},
        {"kernel": "k" * 257},
        {"left_out": -1},
        {"left_out": 10_000_001},
        {"scan_order": -1},
        {"scan_run_id": ""},
        {"last_seen_at": "2026-12-31T00:00:00"},  # no time zone
        {"findings": [_finding(source="")]},
        {"findings": [_finding(source="s" * 513)]},
        {"findings": [_finding(package="")]},
        {"findings": [_finding(package="p" * 513)]},
        {"findings": [_finding(vuln_id="C" * 129)]},
        {"findings": [_finding(package_version="1" * 257)]},
        {"findings": [_finding(severity="H" * 65)]},
        {"findings": [_finding(cvss=10.1)]},
        {"findings": [_finding(epss=1.1)]},
        {"findings": [_finding(locations=["/a"])]},
        {"findings": [{k: v for k, v in _finding().items() if k != "source_package"}]},
    ],
    ids=lambda over: json.dumps(over)[:40],
)
def test_the_envelope_refuses(over: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as refused:
        HostEnvelope.model_validate(_body() | over)
    assert refused.value.error_count() == 1


def test_the_envelope_needs_only_what_names_the_scan() -> None:
    optional = {"host_group", "os", "kernel", "restart_needed", "left_out"}
    optional |= {"scanner_version", "scanner_db_version", "scanner_db_built"}
    env = HostEnvelope.model_validate({k: v for k, v in _body().items() if k not in optional})
    assert env.left_out == 0
    assert {getattr(env, field) for field in optional - {"left_out"}} == {None}
    for field in _body().keys() - optional:
        with pytest.raises(ValidationError):
            HostEnvelope.model_validate({k: v for k, v in _body().items() if k != field})


def test_a_push_takes_as_many_findings_as_the_push_of_an_image() -> None:
    one = _finding()
    assert len(_env(1, *[one] * 100_000).findings) == 100_000
    with pytest.raises(ValidationError):
        _env(1, *[one] * 100_001)


# --- the route ------------------------------------------------------------------------------


class FakeStore:
    """One token, and the order that `POST /api/v1/scan-runs` gave. It keeps the other writes."""

    def __init__(self, token: str, **over: Any) -> None:
        self.token = {
            "token_hash": hash_token(token, pepper=get_settings().secret_key),
            "cluster_id": CLUSTER,
            "scanner": "grype",
            "scope": "push:hosts",
            "disabled": False,
        } | over
        self.indexed: list[dict[str, Any]] = []
        self.updated: list[dict[str, Any]] = []
        self.indices = self

    async def search(self, **_: Any) -> dict[str, Any]:
        return {"hits": {"hits": [{"_id": "t1", "_source": self.token}]}}

    async def get(self, *, index: str, **_: Any) -> dict[str, Any]:
        if index == "javv-scan-orders":
            return {"_source": {"max_allocated_scan_order": 5}}
        raise NotFoundError(404, "not_found", {})  # no setting of the cluster: the defaults apply

    async def exists_alias(self, **_: Any) -> bool:
        return True

    async def index(self, **kw: Any) -> dict[str, Any]:
        self.indexed.append(kw)
        return {}

    async def update(self, **kw: Any) -> dict[str, Any]:
        self.updated.append(kw)
        return {}


async def _post(store: Any, token: str, body: bytes, path: str = "host") -> httpx.Response:
    app = create_app()
    app.state.opensearch = store
    headers = {"Authorization": f"Bearer {token}", "Content-Encoding": "gzip"}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        return await http.post(f"/api/v1/ingest/{path}", content=body, headers=headers)


def _gz(body: Any) -> bytes:
    return gzip.compress(json.dumps(body).encode())


@pytest.fixture
def logs(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The lines of the route and of the service. `create_app` sets the global config again, so each
    logger gets a chain of its own."""
    capture = structlog.testing.LogCapture()
    for module in (ingest_mod, host_ingest):
        monkeypatch.setattr(module, "log", structlog.wrap_logger(None, processors=[capture]))
    return capture.entries


@pytest.fixture
def written(monkeypatch: pytest.MonkeyPatch) -> list[HostEnvelope]:
    """The pushes that get to the writes."""
    pushes: list[HostEnvelope] = []

    async def write(_: Any, env: HostEnvelope) -> HostScanResult:
        # each line of the push names the cluster and the scanner through these
        bound = structlog.contextvars.get_contextvars()
        assert (bound["cluster_id"], bound["scanner"]) == (env.cluster_id, env.scanner)
        pushes.append(env)
        return HostScanResult("changed", rows=7, written=9)

    monkeypatch.setattr(ingest_mod, "write_host_scan", write)
    return pushes


async def test_an_accepted_push_counts_apart_from_the_images(written: list[HostEnvelope]) -> None:
    accepted = HOST_SCANS_ACCEPTED.labels(scanner="grype", result="changed")._value
    rows = HOST_ROWS_WRITTEN.labels(scanner="grype")._value
    images = INGEST_ACCEPTED.labels(scanner="grype")._value
    before = accepted.get(), rows.get(), images.get()
    store = FakeStore(token := mint_token())
    r = await _post(store, token, _gz(_body(1, _finding())))
    assert (r.status_code, r.json()) == (
        202,
        {"accepted": True, "result": "changed", "findings": 7, "commit": "run-1"},
    )
    assert [env.host_id for env in written] == [HOST]
    assert (accepted.get(), rows.get(), images.get()) == (before[0] + 1, before[1] + 9, before[2])
    # the time of the last push of an image stays: a push of a host must not hide its scanner
    (stamp,) = store.updated
    assert stamp["body"]["doc"].keys() == {"last_host_ingest_at"}
    assert store.indexed == []


@pytest.mark.parametrize("scope", ["push:hosts", "push:findings push:hosts"])
async def test_a_token_for_hosts_pushes_a_host(scope: str, written: list[HostEnvelope]) -> None:
    store = FakeStore(token := mint_token(), scope=scope)
    assert (await _post(store, token, _gz(_body()))).status_code == 202


async def test_the_two_pushes_of_a_token_share_its_rate_limit(
    written: list[HostEnvelope], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "ingest_rate_limit_per_minute", 1, raising=False)
    store = FakeStore(token := mint_token(), scope="push:findings push:hosts")
    assert (await _post(store, token, _gz(_body()))).status_code == 202
    assert (await _post(store, token, _gz({}), path="scan")).status_code == 429
    assert (await _post(store, token, _gz(_body()))).status_code == 429


def _body_with(**over: Any) -> bytes:
    return _gz(_body() | over)


# (case, body, token, status, reason, what the Error text says after the name of the host)
_AHEAD = (datetime.now(UTC) + timedelta(days=1)).isoformat()
_OLD = (datetime.now(UTC) - timedelta(days=4)).isoformat()  # the default period is 3 days
REFUSED: list[tuple[str, bytes, dict[str, Any], int, str, str]] = [
    (
        "extra field",
        _body_with(extra=1),
        {},
        422,
        "invalid_envelope",
        "envelope rejected: 1 error(s); first: extra: extra_forbidden",
    ),
    (
        "no source",
        _body_with(findings=[_finding(source="")]),
        {},
        422,
        "invalid_envelope",
        "envelope rejected: 1 error(s); first: findings.0.source_package: string_too_short",
    ),
    (
        "other cluster",
        _body_with(cluster_id="c-other-one"),
        {},
        403,
        "scope_mismatch",
        "token not valid for this cluster/scanner",
    ),
    (
        "other scanner",
        _gz(_body()),
        {"scanner": "trivy"},
        403,
        "scope_mismatch",
        "token not valid for this cluster/scanner",
    ),
    (
        "made up order",
        _body_with(scan_order=6),
        {},
        422,
        "unallocated_order",
        "scan_order was not handed out by POST /api/v1/scan-runs",
    ),
    (
        "clock ahead",
        _body_with(last_seen_at=_AHEAD),
        {},
        422,
        "clock_skew",
        "last_seen_at is ahead of the server's clock",
    ),
    (
        "old scan",
        _body_with(last_seen_at=_OLD),
        {},
        422,
        "clock_skew",
        "last_seen_at is older than the staleness period",
    ),
]


async def _refused(
    store: FakeStore,
    token: str,
    body: bytes,
    logs: list[Any],
    status: int,
    reason: str,
    path: str = "host",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Sends a push that the route must refuse. Gives its warning and its failure record."""
    count = INGEST_REJECTED.labels(reason=reason)._value
    before = count.get()
    r = await _post(store, token, body, path)
    assert (r.status_code, count.get()) == (status, before + 1)
    (line,) = [e for e in logs if e["event"] == "ingest rejected"]
    (write,) = store.indexed
    record = write["body"]
    assert write["index"] == f"javv-ingest-failures-{CLUSTER}"
    assert (line["log_level"], line["reason"], record["reason"]) == ("warning", reason, reason)
    assert line["failure_id"] == record["failure_id"] == write["id"]
    assert record["image_ref"] is None
    assert store.updated == []
    return line, record


@pytest.mark.parametrize(
    ("body", "token_over", "status", "reason", "error"),
    [case[1:] for case in REFUSED],
    ids=[case[0] for case in REFUSED],
)
async def test_a_refused_push_names_its_host(
    written: list[HostEnvelope],
    logs: list[Any],
    body: bytes,
    token_over: dict[str, Any],
    status: int,
    reason: str,
    error: str,
) -> None:
    store = FakeStore(token := mint_token(), **token_over)
    line, record = await _refused(store, token, body, logs, status, reason)
    assert line["host_id"] == HOST
    assert record["error"] == f"host {HOST}: {error}"
    assert written == []


async def test_a_host_name_that_is_not_valid_cannot_change_the_log(logs: list[Any]) -> None:
    store = FakeStore(token := mint_token())
    body = _body_with(host_id="x\n" + "y" * 400)
    line, record = await _refused(store, token, body, logs, 422, "invalid_envelope")
    assert line["host_id"] == "x " + "y" * 251
    assert record["error"].startswith(f"host x {'y' * 251}: envelope rejected: 1 error(s)")


@pytest.mark.parametrize(
    ("body", "status", "reason"),
    [
        (b"not-gzip", 400, "bad_gzip"),
        (gzip.compress(b"{not json"), 400, "bad_json"),
        (gzip.compress(b'{"a":' * 65 + b"1" + b"}" * 65), 400, "bad_json"),
        (_gz([1]), 422, "invalid_envelope"),
        (_body_with(host_id=5), 422, "invalid_envelope"),
        (gzip.compress(b"0" * (61 * 1024 * 1024)), 413, "too_large"),
        (b"\x1f\x8b" + b"0" * (11 * 1024 * 1024), 413, "too_large"),
    ],
    ids=["gzip", "json", "depth", "a list", "a number", "body", "compressed"],
)
async def test_a_push_with_no_readable_host_names_none(
    logs: list[Any], body: bytes, status: int, reason: str
) -> None:
    store = FakeStore(token := mint_token())
    line, record = await _refused(store, token, body, logs, status, reason)
    assert "host_id" not in line and not record["error"].startswith("host ")


async def test_a_token_for_images_pushes_no_host(logs: list[Any]) -> None:
    store = FakeStore(token := mint_token(), scope="push:findings")
    # the body has more bytes than the limit: the answer comes before the read
    body = b"\x1f\x8b" + b"0" * (11 * 1024 * 1024)
    line, record = await _refused(store, token, body, logs, 403, "scope_mismatch")
    assert record["error"] == "this token cannot push hosts"
    assert line["push_scope"] == "push:findings"


@pytest.mark.parametrize(
    ("error", "status", "reason", "text"),
    [
        (BulkError([{"status": 503}]), 503, "storage_error", "storage temporarily unavailable"),
        (
            OSConnectionError("N/A", "refused", None),
            503,
            "storage_error",
            "storage temporarily unavailable",
        ),
        (
            BulkError([{"status": 400, "error": {"type": "mapper_parsing_exception"}}]),
            422,
            "invalid_envelope",
            "the store refused a field: mapper_parsing_exception",
        ),
    ],
)
async def test_a_write_that_fails_is_a_refused_push(
    logs: list[Any],
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    status: int,
    reason: str,
    text: str,
) -> None:
    async def fail(*_: Any) -> HostScanResult:
        raise error

    monkeypatch.setattr(ingest_mod, "write_host_scan", fail)
    store = FakeStore(token := mint_token())
    _, record = await _refused(store, token, _gz(_body()), logs, status, reason)
    assert record["error"] == f"host {HOST}: {text}"


# --- the writes -----------------------------------------------------------------------------


@pytest.fixture
async def store(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncOpenSearch]:
    """The shared store, with a cluster of its own for the test."""
    monkeypatch.setitem(globals(), "CLUSTER", f"c-host-{uuid.uuid4().hex[:8]}")
    connection = AsyncOpenSearch(hosts=[OS_URL])
    yield connection
    await connection.close()


async def _all(
    store: AsyncOpenSearch, series: str, *clauses: dict[str, Any]
) -> list[dict[str, Any]]:
    index = f"{series}-{CLUSTER}-*"
    await store.indices.refresh(index=index)
    body = {"size": 10_000, "query": {"bool": {"filter": list(clauses)}}}
    found = await store.search(index=index, body=body)
    return [hit["_source"] | {"_id": hit["_id"]} for hit in found["hits"]["hits"]]


_OPEN = {"term": {"valid_to": OPEN_END}}


async def _state(
    store: AsyncOpenSearch, host: str = HOST, scanner: str = "grype"
) -> dict[str, Any]:
    index = f"{HOST_FINDINGS_SERIES}-{CLUSTER}"
    return (await store.get(index=index, id=f"state:{host}:{scanner}"))["_source"]


async def _rows_at(store: AsyncOpenSearch, t: str, host: str = HOST) -> dict[str, dict[str, Any]]:
    """The present rows of the host at T. Two rows of a finding at one T are an error."""
    in_time = [{"range": {"valid_from": {"lte": t}}}, {"range": {"valid_to": {"gt": t}}}]
    of_host = [{"term": {"kind": "finding"}}, {"term": {"host_id": host}}]
    rows = await _all(store, HOST_FINDINGS_SERIES, *of_host, *in_time)
    by_key = {row["finding_key"]: row for row in rows}
    assert len(by_key) == len(rows)
    return {key: row for key, row in by_key.items() if row["present"]}


def _want(env: HostEnvelope) -> dict[str, dict[str, Any]]:
    scan = {"cluster_id": CLUSTER, "host_id": env.host_id, "scanner": env.scanner}
    scan |= {"host_group": env.host_group}
    return run_all(rows_mod.host_rows(scan, [dict(f) for f in env.findings]))


async def _assert_rows(store: AsyncOpenSearch, t: str, env: HostEnvelope) -> None:
    """The rows at T are the rows of the scan `env`. No past T shows the EPSS value."""
    got, want = await _rows_at(store, t, env.host_id), _want(env)
    assert got.keys() == want.keys(), t
    for key, row in want.items():
        assert {f: got[key][f] for f in row if f != "epss"} == {
            f: v for f, v in row.items() if f != "epss"
        }, t


@requires_opensearch
async def test_the_first_scan_writes_its_rows_its_record_and_its_state(
    store: AsyncOpenSearch,
) -> None:
    findings = [_finding(), _finding(package="openssl"), _finding("curl", "curl", severity="Low")]
    done = await ingest_host(store, _env(3, *findings))
    assert done == HostScanResult("changed", rows=2, written=2)
    await _assert_rows(store, _at(3), _env(3, *findings))

    counts = {"crit": 0, "high": 1, "med": 0, "low": 1, "negligible": 0, "unknown": 0}
    counts |= {"total": 2, "fixable": 2}
    host = {"cluster_id": CLUSTER, "host_id": HOST, "host_group": "workers", "scanner": "grype"}
    system = {"os": "ubuntu 26.04", "kernel": "7.0.0-56-generic", "restart_needed": True}
    state = await _state(store)
    assert len(state.pop("result_digest")) == 64
    assert state == host | system | {
        "kind": "state",
        "scan_order": 3,
        "scan_run_id": "run-3",
        "last_scan_at": _at(3),
        "in_work_from": None,
        "counts": counts,
    }
    (record,) = await _all(store, HOST_SCANS_SERIES)
    del record["_id"]
    arrived = datetime.fromisoformat(record.pop("ingested_at"))
    assert datetime.now(UTC) - arrived < timedelta(minutes=1)
    assert record == host | system | counts | {
        "@timestamp": _at(3),
        "kind": "host",
        "state": "scanned",
        "scan_run_id": "run-3",
        "scan_order": 3,
        "scanner_version": "0.124.0",
        "scanner_db_version": "v6.1.9",
        "scanner_db_built": _at(0),
        "report_entries": 3,
        "left_out": 12,
        "applied": True,
        "schema_version": 1,
    }
    # `dynamic: false` drops a field that the mapping does not have, and no write fails
    for series, doc in ((HOST_FINDINGS_SERIES, state), (HOST_SCANS_SERIES, record)):
        mapped = INDEX_TEMPLATES[series]["template"]["mappings"]["properties"]
        assert doc.keys() <= mapped.keys()


@requires_opensearch
async def test_a_repeated_result_writes_no_row(store: AsyncOpenSearch) -> None:
    findings = [_finding(), _finding("curl", "curl")]
    await ingest_host(store, _env(1, *findings))
    rows = await _all(store, HOST_FINDINGS_SERIES, {"term": {"kind": "finding"}})
    # another order of the findings, and a new kernel on the host
    again = _env(2, *findings[::-1], kernel="7.0.0-60-generic", restart_needed=False)
    done = await ingest_host(store, again)
    assert done == HostScanResult("unchanged", rows=2, written=0)
    assert await _all(store, HOST_FINDINGS_SERIES, {"term": {"kind": "finding"}}) == rows
    state = await _state(store)
    assert (state["scan_order"], state["last_scan_at"]) == (2, _at(2))
    assert (state["kernel"], state["restart_needed"]) == ("7.0.0-60-generic", False)
    assert len(await _all(store, HOST_SCANS_SERIES)) == 2


@requires_opensearch
async def test_each_scan_stays_in_the_past(store: AsyncOpenSearch) -> None:
    scans = [
        _env(1, _finding(), _finding("curl", "curl")),
        _env(2, _finding(cvss=9.8), _finding("zlib", "zlib1g")),
        _env(3),
        _env(4, _finding(cvss=9.8, epss=0.9), _finding("curl", "curl")),
        _env(5, _finding(cvss=9.8, epss=0.2), _finding("curl", "curl"), host_group="large"),
    ]
    results = [await ingest_host(store, env) for env in scans]
    # a copy and an update for each changed row. A new EPSS value or node pool is an update only
    assert [r.written for r in results] == [2, 5, 4, 4, 2]
    for env in scans[:4]:
        t = _at(env.scan_order, 30)
        if env.scan_order < 4:
            await _assert_rows(store, t, env)
    await _assert_rows(store, _at(5), scans[4])
    now = await _rows_at(store, _at(5))
    assert {row["first_seen_at"] for row in now.values()} == {_at(1)}
    assert {row["epss"] for row in now.values()} == {0.2, 0.1}


@requires_opensearch
async def test_a_scan_does_not_change_the_triage(store: AsyncOpenSearch) -> None:
    index = f"{HOST_FINDINGS_SERIES}-{CLUSTER}"
    await ingest_host(store, _env(1, _finding()))
    (key,) = _want(_env(1, _finding()))
    human = {"state": "acknowledged", "assignee": "ana", "notes": "seen"}
    await store.update(index=index, id=key, body={"doc": human})
    for order, findings in ((2, [_finding(cvss=1.0)]), (3, []), (4, [_finding()])):
        await ingest_host(store, _env(order, *findings))
    row = (await store.get(index=index, id=key))["_source"]
    assert {field: row[field] for field in human} == human


@requires_opensearch
async def test_a_late_scan_changes_no_row(store: AsyncOpenSearch) -> None:
    await ingest_host(store, _env(5, _finding()))
    before = await _all(store, HOST_FINDINGS_SERIES)
    late = _env(4, _finding("curl", "curl"), last_seen_at=_at(6))
    done = await ingest_host(store, late)
    assert done == HostScanResult("late", rows=1, written=0)
    assert await _all(store, HOST_FINDINGS_SERIES) == before
    applied = {r["scan_order"]: r["applied"] for r in await _all(store, HOST_SCANS_SERIES)}
    assert applied == {5: True, 4: False}


@requires_opensearch
async def test_a_scan_has_one_record_with_its_newest_result(store: AsyncOpenSearch) -> None:
    env = _env(1, _finding())
    await ingest_host(store, env)
    assert (await ingest_host(store, env)).result == "unchanged"
    # a second scan of the host in the same cycle
    both = _env(1, _finding(), _finding("curl"))
    assert (await ingest_host(store, both)).result == "changed"
    (record,) = await _all(store, HOST_SCANS_SERIES)
    assert (record["total"], record["applied"]) == (2, True)
    await ingest_host(store, _env(2))
    # now it is late, but the rows had it
    assert (await ingest_host(store, both)).result == "late"
    assert await _all(store, HOST_SCANS_SERIES, {"term": {"scan_order": 1}}) == [record]


@requires_opensearch
async def test_hosts_and_scanners_do_not_touch_each_other(store: AsyncOpenSearch) -> None:
    one = _finding()
    pushes = [
        _env(1, one),
        _env(1, one, host_id="node-2"),
        _env(1, one, scanner="trivy"),
    ]
    for env in pushes:
        assert (await ingest_host(store, env)).written == 1
    await ingest_host(store, _env(2))  # the finding of one of them is gone
    left = await _all(store, HOST_FINDINGS_SERIES, {"term": {"present": True}}, _OPEN)
    assert {(r["host_id"], r["scanner"]) for r in left} == {("node-2", "grype"), (HOST, "trivy")}
    # the scans of one cycle have one `scan_run_id`, and each one has a record of its own
    assert len(await _all(store, HOST_SCANS_SERIES)) == 4
    assert (await _state(store, "node-2"))["counts"]["total"] == 1
    assert (await _state(store))["counts"]["total"] == 0


@requires_opensearch
async def test_a_host_with_more_rows_than_a_page(
    store: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(host_ingest, "_PAGE", 7)
    monkeypatch.setattr(host_ingest, "ROWS_PER_SHORT_BULK", 5)
    many = [_finding(f"source-{n}", f"package-{n}") for n in range(23)]
    real_bulk = store.bulk
    sizes: list[int] = []

    async def bulk(body: list[dict[str, Any]]) -> Any:
        sizes.append(len(body) // 2)
        return await real_bulk(body=body)

    monkeypatch.setattr(store, "bulk", bulk)
    await ingest_host(store, _env(1, *many))
    newer = [f | {"cvss": 9.9} for f in many[:-1]]
    done = await ingest_host(store, _env(2, *newer))
    assert done.written == 2 * 23
    assert max(sizes) == 5
    await _assert_rows(store, _at(1), _env(1, *many))
    await _assert_rows(store, _at(2), _env(2, *newer))


@requires_opensearch
async def test_the_read_gives_each_copy_of_a_finding(
    store: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    """More copies of one finding than a page holds."""
    for order in range(1, 7):
        await ingest_host(store, _env(order, _finding(cvss=order)))
    monkeypatch.setattr(host_ingest, "_PAGE", 2)
    index = f"{HOST_FINDINGS_SERIES}-{CLUSTER}"
    open_rows, copies = await host_ingest._read_rows(store, index, _env(7), _at(1))
    assert [row["cvss"] for row in open_rows] == [6]
    assert [row["cvss"] for row in copies] == [1, 2, 3, 4, 5]


@requires_opensearch
async def test_a_new_row_that_is_there_already_stops_the_push(store: AsyncOpenSearch) -> None:
    """The read did not give the row, so the comparison is wrong. A push that goes on writes the
    values of this scan nowhere."""
    await ingest_host(store, _env(1))
    (key,) = _want(_env(2, _finding()))
    index = f"{HOST_FINDINGS_SERIES}-{CLUSTER}"
    await store.index(index=index, id=key, body={"kind": "finding", "host_id": "node-2"})
    with pytest.raises(BulkError) as refused:
        await ingest_host(store, _env(2, _finding()))
    assert [item["status"] for item in refused.value.items] == [409]


@requires_opensearch
async def test_a_push_waits_for_the_one_before_it(store: AsyncOpenSearch) -> None:
    """A scanner that got no answer in time sends the same scan again, while the first one runs."""
    findings = [_finding(f"source-{n}") for n in range(50)]
    env = _env(1, *findings)
    done = await asyncio.gather(*(ingest_host(store, env) for _ in range(4)))
    assert sorted(d.result for d in done) == ["changed", "unchanged", "unchanged", "unchanged"]
    # no lock stays for a host with no push. A case that failed before this one can hold its own
    assert not [key for key in key_lock._locks if CLUSTER in key]
    await _assert_rows(store, _at(1), env)


@requires_opensearch
async def test_the_first_pushes_of_a_cluster_can_come_at_one_time(store: AsyncOpenSearch) -> None:
    pushes = [
        _env(1, _finding(), host_id=f"node-{n}", scanner=scanner)
        for n in range(8)
        for scanner in ("trivy", "grype")
    ]
    done = await asyncio.gather(*(ingest_host(store, env) for env in pushes))
    assert {d.written for d in done} == {1}


@requires_opensearch
async def test_a_write_makes_no_index_after_a_cluster_delete(
    store: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The delete comes between the check of the alias and the first write."""

    async def no_check(*_: Any) -> None: ...

    monkeypatch.setattr(host_ingest, "ensure_write_alias", no_check)
    with pytest.raises(BulkError):  # the route answers 503, and it records the refusal
        await ingest_host(store, _env(1, _finding()))
    assert not await store.indices.exists(index=f"{HOST_FINDINGS_SERIES}-{CLUSTER}")


@requires_opensearch
async def test_the_guards_of_each_request(
    store: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each guard is for a fault that a test cannot make: a shard that does not answer, a cluster
    delete in the middle of a push, and a user who changes the row at the same time."""
    await ingest_host(store, _env(1, *_FIRST))
    real_search, real_bulk = store.search, store.bulk
    searches: list[Any] = []
    actions: list[dict[str, Any]] = []

    async def search(**kw: Any) -> Any:
        searches.append(kw["params"])
        return await real_search(**kw)

    async def bulk(body: list[dict[str, Any]]) -> Any:
        actions.extend(body[::2])
        return await real_bulk(body=body)

    monkeypatch.setattr(store, "search", search)
    monkeypatch.setattr(store, "bulk", bulk)
    await ingest_host(store, _env(2, *_SECOND))
    assert searches == [{"allow_partial_search_results": "false"}] * 2
    # the mark, the new row, the copies, then the updates, the record and the state. Each one goes
    # through the shared writer, which waits and tries again when the store is busy
    ops = [op for action in actions for op in action]
    assert ops == ["index", "create", "index", "index", "update", "update", "index", "index"]
    values = [value for action in actions for value in action.values()]
    assert all(value["require_alias"] for value in values)
    assert [v["retry_on_conflict"] for v in values if "retry_on_conflict" in v] == [3, 3]


# --- a push that stops ----------------------------------------------------------------------


@asynccontextmanager
async def _stops_after(client: Any, documents: int) -> AsyncIterator[None]:
    """OpenSearch takes this number of documents, then the connection breaks. OpenSearch handles
    each row of a bulk request on its own, so the stop can be in the middle of one."""
    left = documents
    real_bulk = client.bulk

    async def bulk(body: list[dict[str, Any]]) -> Any:
        nonlocal left
        take = min(left, len(body) // 2)
        left -= take
        answer = await real_bulk(body=body[: 2 * take]) if take else None
        if 2 * take < len(body):
            raise OSConnectionError("N/A", "stopped", None)
        return answer

    client.bulk = bulk
    try:
        yield
    finally:
        client.bulk = real_bulk


_FIRST = [_finding(), _finding("curl", "curl"), _finding("zlib", "zlib1g")]
# one new finding, one changed, one gone, one the same
_SECOND = [_finding(cvss=9.8), _finding("curl", "curl"), _finding("bash", "bash")]
# the mark, a new row, two copies, two updates, the record, the state
_DOCUMENTS = 8


@requires_opensearch
@pytest.mark.parametrize("documents", range(_DOCUMENTS))
async def test_the_next_push_completes_one_that_stopped(
    store: AsyncOpenSearch, documents: int, logs: list[Any]
) -> None:
    first, second = _env(1, *_FIRST), _env(2, *_SECOND)
    for host in ("same-again", "next-scan", "next-is-old"):
        await ingest_host(store, _env(1, *_FIRST, host_id=host))
        async with _stops_after(store, documents):
            with pytest.raises(OSConnectionError):
                await ingest_host(store, _env(2, *_SECOND, host_id=host))
        state = await _state(store, host)
        # the mark comes before each row, and goes after the last one
        assert state["in_work_from"] == (_at(2) if documents else None)
        assert state["scan_order"] == (2 if documents else 1)
    stopped = [line for line in logs if line["event"] == "host scan stopped"]
    assert len(stopped) == 3
    assert {line["error"] for line in stopped} == {"ConnectionError"}
    # the last step in the line is the one that failed
    step = ["mark", *["write"] * 5, "record", "record"][documents]
    assert list(stopped[0])[list(stopped[0]).index("total_ms") + 1 :][-3:][0] == f"{step}_ms"

    # the scanner sends the same scan again
    await ingest_host(store, _env(2, *_SECOND, host_id="same-again"))
    await _assert_rows(store, _at(1, 30), _env(1, *_FIRST, host_id="same-again"))
    await _assert_rows(store, _at(2), _env(2, *_SECOND, host_id="same-again"))

    # or it does not, and the next scan has another result
    third = _env(3, _finding(cvss=1.0), host_id="next-scan")
    await ingest_host(store, third)
    await _assert_rows(store, _at(1, 30), _env(1, *_FIRST, host_id="next-scan"))
    await _assert_rows(store, _at(3), third)

    # or the next scan has the result of the last good one: its digest is the one in the state row
    same = _env(3, *_FIRST, host_id="next-is-old")
    await ingest_host(store, same)
    for t in (_at(1, 30), _at(3)):
        await _assert_rows(store, t, same)
    for t in (_at(1), _at(1, 30), _at(2), _at(2, 30), _at(3)):
        for host in ("same-again", "next-scan", "next-is-old"):
            await _rows_at(store, t, host)  # one row for each finding at most
    assert (first.scan_order, second.scan_order) == (1, 2)


@requires_opensearch
async def test_the_documents_of_a_push(store: AsyncOpenSearch) -> None:
    """The case above stops after each document. This one holds their number."""
    await ingest_host(store, _env(1, *_FIRST))
    async with _stops_after(store, _DOCUMENTS):
        await ingest_host(store, _env(2, *_SECOND))


@requires_opensearch
async def test_an_older_scan_does_not_change_the_rows_of_a_newer_push_that_stopped(
    store: AsyncOpenSearch,
) -> None:
    await ingest_host(store, _env(1, *_FIRST))
    async with _stops_after(store, 4):
        with pytest.raises(OSConnectionError):
            await ingest_host(store, _env(3, *_SECOND))
    before = await _all(store, HOST_FINDINGS_SERIES)
    assert (await ingest_host(store, _env(2, _finding("bash")))).result == "late"
    assert await _all(store, HOST_FINDINGS_SERIES) == before
    await ingest_host(store, _env(3, *_SECOND))
    await _assert_rows(store, _at(2), _env(1, *_FIRST))
    await _assert_rows(store, _at(3), _env(3, *_SECOND))


@requires_opensearch
async def test_a_second_stop_keeps_the_earlier_mark(store: AsyncOpenSearch) -> None:
    """The copies of the first stop end at 02:00. With the mark of the second one, the next push
    does not see them, and their findings have two rows from 01:00 to 02:00."""
    await ingest_host(store, _env(1, *_FIRST))
    for order, documents in ((2, 4), (3, 1)):
        async with _stops_after(store, documents):
            with pytest.raises(OSConnectionError):
                await ingest_host(store, _env(order, *_SECOND))
    assert (await _state(store))["in_work_from"] == _at(2)
    fourth = _env(4, *_FIRST)
    await ingest_host(store, fourth)
    assert (await _state(store))["in_work_from"] is None
    for t in (_at(1), _at(1, 30), _at(4)):
        await _assert_rows(store, t, fourth)
    for t in (_at(2), _at(3)):  # with the new row that the second scan wrote
        assert (await _rows_at(store, t)).keys() == _want(_env(4, *_FIRST, _SECOND[2])).keys()


@requires_opensearch
async def test_a_clock_that_goes_back_moves_the_mark_back(store: AsyncOpenSearch) -> None:
    for order, hour in ((1, 6), (2, 4)):
        async with _stops_after(store, 1):
            with pytest.raises(OSConnectionError):
                env = _env(order, *_FIRST, last_seen_at=_at(hour))
                await ingest_host(store, env)
        assert (await _state(store))["in_work_from"] == _at(hour)


def _some(rng: random.Random) -> list[dict[str, Any]]:
    return [
        _finding(source, vuln_id=f"CVE-2026-{cve}", cvss=rng.choice([1.0, 9.0]), epss=rng.random())
        for source in ("openssl", "curl")
        for cve in range(3)
        if rng.random() < 0.6
    ]


@requires_opensearch
@pytest.mark.parametrize("seed", range(6))
async def test_the_rows_at_each_time_are_the_rows_of_the_scan_of_that_time(
    store: AsyncOpenSearch, seed: int
) -> None:
    """Some pushes stop after some documents. Then the same scan comes again, or the next one."""
    rng = random.Random(seed)
    scans: list[HostEnvelope] = []
    for order in range(1, 11):
        env = _env(order, *_some(rng))
        if rng.random() < 0.5 and order < 10:
            async with _stops_after(store, rng.randrange(12)):
                try:
                    await ingest_host(store, env)
                except OSConnectionError:
                    if rng.random() < 0.5:
                        continue
        await ingest_host(store, env)
        scans.append(env)
    assert len(scans) > 4
    for env in scans:
        await _assert_rows(store, _at(env.scan_order), env)


# --- the CPU, the log and the counter -------------------------------------------------------


def _pauses(step: Any) -> tuple[int, Any]:
    pauses = 0
    while True:
        try:
            next(step)
            pauses += 1
        except StopIteration as done:
            return pauses, done.value


def test_each_cpu_step_of_a_push_gives_the_event_loop_a_turn() -> None:
    """A step with no pause stops the backend for about 1 s with 50,000 findings."""
    scan = {"cluster_id": CLUSTER, "host_id": HOST, "scanner": "grype", "@timestamp": _at(1)}
    findings: Iterable[Any] = [_finding(f"source-{n}") for n in range(3_500)]
    made, rows = _pauses(rows_mod.host_rows(scan, findings))
    assert made == 6  # 3 for the findings, 3 for the rows
    assert _pauses(rows_mod.result_digest(rows))[0] == 3
    pauses, change = _pauses(rows_mod.compare_host_scan(scan, rows, []))
    assert (pauses, len(change.new)) == (3, 3_500)
    assert _pauses(rows_mod.compare_host_scan(scan, {}, change.new))[0] == 3


@requires_opensearch
async def test_a_push_runs_each_cpu_step_with_turns(
    store: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_run, steps = host_ingest.run_cpu, []

    async def run(step: Any) -> Any:
        steps.append(step.__name__)
        return await real_run(step)

    monkeypatch.setattr(host_ingest, "run_cpu", run)
    await ingest_host(store, _env(1, _finding()))
    assert steps == ["host_rows", "result_digest", "compare_host_scan"]


def test_a_value_that_changes_gives_another_digest() -> None:
    scan = {"cluster_id": CLUSTER, "host_id": HOST, "scanner": "grype", "host_group": "a"}

    def digest(*findings: dict[str, Any], **over: Any) -> str:
        return run_all(rows_mod.result_digest(run_all(rows_mod.host_rows(scan | over, findings))))

    one = digest(_finding(), _finding("curl"))
    assert digest(_finding("curl"), _finding()) == one
    others = [digest(), digest(_finding()), digest(_finding(), _finding("curl"), host_group="b")]
    for field, value in (
        ("vuln_id", "CVE-2026-0002"),
        ("package_name", "x"),
        ("package_version", "2"),
        ("severity", "Low"),
        ("cvss", 1.0),
        ("epss", 0.9),
        ("kev", True),
        ("fixable", False),
        ("fixed_version", "4"),
    ):
        others.append(digest(_finding() | {field: value}, _finding("curl")))
    assert len({one, *others}) == 1 + len(others)


@requires_opensearch
async def test_the_log_gives_the_steps_and_the_size_of_a_push(
    store: AsyncOpenSearch, logs: list[Any]
) -> None:
    await ingest_host(store, _env(1, *_FIRST, _finding(package="openssl")))
    await ingest_host(store, _env(2, *_SECOND))
    await ingest_host(store, _env(3, *_SECOND))
    lines = [line for line in logs if line["event"] == "host scan committed"]
    sizes = ("result", "entries", "rows", "new", "ended", "updated")
    assert [tuple(line[f] for f in sizes) for line in lines] == [
        ("changed", 4, 3, 3, 0, 0),
        ("changed", 3, 3, 1, 2, 2),
        ("unchanged", 3, 3, 0, 0, 0),
    ]
    assert {(line["log_level"], line["host_id"]) for line in lines} == {("info", HOST)}
    steps = [{f for f in line if f.endswith("_ms")} for line in lines]
    short = {"total_ms", "wait_ms", "rows_ms", "state_ms", "record_ms"}
    assert steps[2] == short
    assert steps[0] == steps[1] == short | {"mark_ms", "read_ms", "compare_ms", "write_ms"}


@requires_opensearch
async def test_a_push_through_the_route_writes_the_store(store: AsyncOpenSearch) -> None:
    token = mint_token()
    doc, doc_id = FakeStore(token).token, f"{CLUSTER}-t"
    await store.index(index="system-tokens", id=doc_id, body=doc, params={"refresh": "true"})
    order = await allocate_scan_order(store, CLUSTER, "grype")
    results: list[str] = []
    for _ in range(2):
        r = await _post(store, token, _gz(_body(order, _finding())))
        assert (r.status_code, r.json()["findings"]) == (202, 1)
        results.append(r.json()["result"])
    assert results == ["changed", "unchanged"]
    assert len(await _all(store, HOST_FINDINGS_SERIES, _OPEN)) == 1
    stamped = (await store.get(index="system-tokens", id=doc_id))["_source"]
    at = datetime.fromisoformat(stamped["last_host_ingest_at"])
    assert datetime.now(UTC) - at < timedelta(minutes=1)
    assert "last_ingest_at" not in stamped
