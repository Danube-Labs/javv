"""The hosts of a scan cycle, `POST /api/v1/ingest/host-run` (issue 1458).

The route shares one flow with the pushes of an image and of a host, so test_ingest_route.py and
test_host_ingest.py hold the limits. The cases here hold what is different. The cases of the writes
use a real OpenSearch, and stop the call after each of its writes.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import structlog
from opensearchpy import AsyncOpenSearch
from opensearchpy.exceptions import ConnectionError as OSConnectionError
from pydantic import ValidationError

import test_host_ingest as host_push
from backend.core.bootstrap import INDEX_TEMPLATES
from backend.core.metrics import HOST_RUN_HOSTS, HOST_RUN_PUSH_MISSING, HOST_SCANS_ACCEPTED
from backend.core.security import mint_token
from backend.models.envelope import HostRun
from backend.repositories.bulk import BulkError
from backend.routers import ingest as ingest_mod
from backend.services import host_run
from backend.services.host_ingest import ingest_host
from backend.services.host_run import HostRunResult, close_host_run
from backend.services.scan_orders import allocate_scan_order
from backend.snapshots.host_rows import HOST_SCANS_SERIES
from os_env import OS_URL, requires_opensearch

SCANNED = {"host_id": host_push.HOST, "state": "scanned"}
TAINTED = {"host_id": "node-2", "state": "not_scanned", "reason": "tainted"}
TALOS = {"host_id": "node-3", "state": "not_supported", "reason": "no_package_database"}


def _body(order: int = 1, *hosts: dict[str, Any], **over: Any) -> dict[str, Any]:
    """The end of the cycle that `host_push._body` with the same number belongs to."""
    push = host_push._body(order)
    shared = ("cluster_id", "scanner", "scan_run_id", "scan_order", "last_seen_at")
    return (
        {"schema_version": 1, "hosts": list(hosts or (SCANNED,))}
        | {field: push[field] for field in shared}
        | over
    )


def _run(order: int, *hosts: dict[str, Any], **over: Any) -> HostRun:
    return HostRun.model_validate(_body(order, *hosts, **over))


# --- the body -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "over",
    [
        {"extra": 1},
        {"schema_version": 2},
        {"scanner": "snyk"},
        {"cluster_id": "UPPER-case"},
        {"scan_order": -1},
        {"scan_run_id": ""},
        {"scan_run_id": "r" * 129},
        {"last_seen_at": "2026-12-31T00:00:00"},  # no time zone
        {"scanner_version": "0.124.0"},  # a field of a scan
        {"hosts": []},
        {"hosts": [SCANNED, SCANNED]},
        {"hosts": [TAINTED, TAINTED | {"state": "not_supported"}]},
        {"hosts": [SCANNED | {"extra": 1}]},
        {"hosts": [SCANNED | {"host_id": "node 1"}]},
        {"hosts": [SCANNED | {"host_id": "a" * 254}]},
        {"hosts": [SCANNED | {"state": "clean"}]},
        {"hosts": [SCANNED | {"reason": "tainted"}]},
        {"hosts": [TAINTED | {"reason": None}]},
        {"hosts": [TALOS | {"reason": None}]},
        {"hosts": [TAINTED | {"reason": ""}]},
        {"hosts": [TAINTED | {"reason": "Not ready"}]},
        {"hosts": [TAINTED | {"reason": "tainted\n"}]},
        {"hosts": [TAINTED | {"reason": "r" * 65}]},
        {"hosts": [TAINTED | {"reason": "push_missing"}]},  # only JAVV gives it
        {"hosts": [TAINTED | {"host_group": ""}]},
        {"hosts": [TAINTED | {"host_group": "g" * 257}]},
        {"hosts": [TAINTED | {"os": "o" * 257}]},
        {"hosts": [TAINTED | {"kernel": "k" * 257}]},
    ],
    ids=lambda over: json.dumps(over)[:60],
)
def test_the_body_refuses(over: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as refused:
        HostRun.model_validate(_body() | over)
    assert refused.value.error_count() == 1


@pytest.mark.parametrize("field", _body())
def test_the_body_needs_each_field(field: str) -> None:
    with pytest.raises(ValidationError):
        HostRun.model_validate({k: v for k, v in _body().items() if k != field})


def test_a_cycle_has_at_most_ten_thousand_hosts() -> None:
    hosts = [{"host_id": f"node-{n}", "state": "scanned"} for n in range(10_001)]
    assert len(_run(1, *hosts[1:]).hosts) == 10_000
    with pytest.raises(ValidationError):
        _run(1, *hosts)


# --- the route ------------------------------------------------------------------------------


@pytest.fixture
def logs(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    capture = structlog.testing.LogCapture()
    for module in (ingest_mod, host_run):
        monkeypatch.setattr(module, "log", structlog.wrap_logger(None, processors=[capture]))
    return capture.entries


@pytest.fixture
def written(monkeypatch: pytest.MonkeyPatch) -> list[HostRun]:
    """The calls that get to the writes."""
    runs: list[HostRun] = []

    async def write(_: Any, run: HostRun) -> HostRunResult:
        bound = structlog.contextvars.get_contextvars()
        assert (bound["cluster_id"], bound["scanner"]) == (run.cluster_id, run.scanner)
        runs.append(run)
        return HostRunResult({"scanned": 5, "not_scanned": 3, "not_supported": 1}, push_missing=2)

    monkeypatch.setattr(ingest_mod, "close_host_run", write)
    return runs


async def test_the_answer_has_the_hosts_of_each_state(written: list[HostRun]) -> None:
    store = host_push.FakeStore(token := mint_token())
    scans = HOST_SCANS_ACCEPTED.labels(scanner="grype", result="changed")._value
    before = scans.get()
    r = await host_push._post(store, token, host_push._gz(_body()), path="host-run")
    assert (r.status_code, r.json()) == (
        202,
        {
            "accepted": True,
            "hosts": 9,
            "scanned": 5,
            "not_scanned": 3,
            "not_supported": 1,
            "push_missing": 2,
            "commit": "run-1",
        },
    )
    assert [run.scan_run_id for run in written] == ["run-1"]
    assert scans.get() == before
    # without this time, a cluster with only unsupported hosts looks silent to the retirement
    (stamp,) = store.updated
    assert stamp["body"]["doc"].keys() == {"last_host_ingest_at"}


@pytest.mark.parametrize(
    ("over", "token_over", "status", "reason", "error"),
    [
        (
            {"hosts": []},
            {},
            422,
            "invalid_envelope",
            "envelope rejected: 1 error(s); first: hosts: too_short",
        ),
        (
            {"cluster_id": "c-other-one"},
            {},
            403,
            "scope_mismatch",
            "token not valid for this cluster/scanner",
        ),
        (
            {},
            {"scanner": "trivy"},
            403,
            "scope_mismatch",
            "token not valid for this cluster/scanner",
        ),
        (
            {"scan_order": 6},
            {},
            422,
            "unallocated_order",
            "scan_order was not handed out by POST /api/v1/scan-runs",
        ),
        (
            {"last_seen_at": host_push._AHEAD},
            {},
            422,
            "clock_skew",
            "last_seen_at is ahead of the server's clock",
        ),
    ],
    ids=["no hosts", "other cluster", "other scanner", "made up order", "clock ahead"],
)
async def test_a_refused_call_names_its_cycle(
    written: list[HostRun],
    logs: list[Any],
    over: dict[str, Any],
    token_over: dict[str, Any],
    status: int,
    reason: str,
    error: str,
) -> None:
    store = host_push.FakeStore(token := mint_token(), **token_over)
    body = host_push._gz(_body() | over)
    line, record = await host_push._refused(
        store, token, body, logs, status, reason, path="host-run"
    )
    assert line["scan_run_id"] == "run-1" and "host_id" not in line
    assert record["error"] == f"scan cycle run-1: {error}"
    assert written == []


async def test_a_token_for_images_closes_no_cycle(logs: list[Any]) -> None:
    store = host_push.FakeStore(token := mint_token(), scope="push:findings")
    body = host_push._gz(_body())
    _, record = await host_push._refused(
        store, token, body, logs, 403, "scope_mismatch", path="host-run"
    )
    assert record["error"] == "this token cannot push hosts"


@pytest.mark.parametrize(
    ("error", "status", "reason", "text"),
    [
        (BulkError([{"status": 503}]), 503, "storage_error", "storage temporarily unavailable"),
        (host_run.RunIdInUse("the id is in use"), 422, "invalid_envelope", "the id is in use"),
    ],
)
async def test_a_write_that_fails_is_a_refused_call(
    logs: list[Any],
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    status: int,
    reason: str,
    text: str,
) -> None:
    async def fail(*_: Any) -> HostRunResult:
        raise error

    monkeypatch.setattr(ingest_mod, "close_host_run", fail)
    store = host_push.FakeStore(token := mint_token())
    body = host_push._gz(_body())
    _, record = await host_push._refused(store, token, body, logs, status, reason, path="host-run")
    assert record["error"] == f"scan cycle run-1: {text}"


# --- the writes -----------------------------------------------------------------------------


@pytest.fixture
async def store(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncOpenSearch]:
    """The shared store, with a cluster of its own for the test. The pushes go to the same one."""
    monkeypatch.setattr(host_push, "CLUSTER", f"c-host-{uuid.uuid4().hex[:8]}")
    connection = AsyncOpenSearch(hosts=[OS_URL])
    yield connection
    await connection.close()


async def _hosts(store: AsyncOpenSearch, order: int = 1) -> dict[str, dict[str, Any]]:
    """The hosts of a cycle, in all its indices. Two records of a host are an error."""
    of_run = [{"term": {"scan_run_id": f"run-{order}"}}, {"term": {"kind": "host"}}]
    records = await host_push._all(store, HOST_SCANS_SERIES, *of_run)
    by_name = {record["host_id"]: record for record in records}
    assert len(by_name) == len(records)
    return by_name


async def _runs(store: AsyncOpenSearch) -> list[dict[str, Any]]:
    return await host_push._all(store, HOST_SCANS_SERIES, {"term": {"kind": "run"}})


def _states(hosts: dict[str, dict[str, Any]]) -> dict[str, tuple[str, str | None]]:
    return {name: (host["state"], host.get("reason")) for name, host in hosts.items()}


_ALL = {
    host_push.HOST: ("scanned", None),
    "node-2": ("not_scanned", "tainted"),
    "node-3": ("not_supported", "no_package_database"),
}


@requires_opensearch
async def test_each_host_of_the_cycle_has_one_record(store: AsyncOpenSearch) -> None:
    await ingest_host(store, host_push._env(1, host_push._finding()))
    (scan,) = (await _hosts(store)).values()
    facts = {"host_group": "workers", "os": "ubuntu 26.04", "kernel": "7.0.0-56-generic"}
    done = await close_host_run(store, _run(1, SCANNED, TAINTED | facts, TALOS))
    assert done == HostRunResult({"scanned": 1, "not_scanned": 1, "not_supported": 1}, 0)

    hosts = await _hosts(store)
    assert hosts[host_push.HOST] == scan  # the counts of the scan stay
    assert _states(hosts) == _ALL
    record = hosts["node-2"]
    arrived = datetime.fromisoformat(record.pop("ingested_at"))
    assert datetime.now(UTC) - arrived < timedelta(minutes=1)
    del record["_id"]
    cycle = {
        "@timestamp": host_push._at(1),
        "cluster_id": host_push.CLUSTER,
        "scanner": "grype",
        "scan_run_id": "run-1",
        "scan_order": 1,
        "schema_version": 1,
    }
    # no count: a host that nobody scanned must not show as one with 0 findings
    assert record == cycle | facts | TAINTED | {"kind": "host"}
    (run,) = await _runs(store)
    assert run.keys() - cycle.keys() == {"_id", "ingested_at", "kind", "hosts"}
    assert {field: run[field] for field in cycle} == cycle
    assert run["hosts"] == 3
    # `dynamic: false` drops a field that the mapping does not have, and no write fails
    mapped = INDEX_TEMPLATES[HOST_SCANS_SERIES]["template"]["mappings"]["properties"]
    assert (record.keys() | run.keys()) - {"_id"} <= mapped.keys()


@requires_opensearch
async def test_a_scanned_host_with_no_push_is_not_scanned(
    store: AsyncOpenSearch, logs: list[Any]
) -> None:
    missing = HOST_RUN_PUSH_MISSING.labels("grype")._value
    not_scanned = HOST_RUN_HOSTS.labels("grype", "not_scanned")._value
    before = missing.get(), not_scanned.get()
    lost = [{"host_id": f"lost-{n:02}", "state": "scanned"} for n in range(12)]
    done = await close_host_run(store, _run(1, TAINTED, *lost))
    assert done == HostRunResult({"scanned": 0, "not_scanned": 13, "not_supported": 0}, 12)
    assert _states(await _hosts(store))["lost-00"] == ("not_scanned", "push_missing")
    assert (missing.get(), not_scanned.get()) == (before[0] + 12, before[1] + 13)
    (line,) = [line for line in logs if line["log_level"] == "warning"]
    assert (line["event"], line["scan_run_id"]) == ("scanned hosts with no push", "run-1")
    assert (line["hosts"], line["first"]) == (12, [f"lost-{n:02}" for n in range(10)])
    assert await close_host_run(store, _run(1, TAINTED, *lost)) == done
    assert missing.get() == before[0] + 12
    assert len([line for line in logs if line["log_level"] == "warning"]) == 1


@requires_opensearch
async def test_a_push_that_arrives_after_the_end_replaces_the_record(
    store: AsyncOpenSearch,
) -> None:
    await close_host_run(store, _run(1, SCANNED, TAINTED))
    await ingest_host(store, host_push._env(1, host_push._finding()))
    host = (await _hosts(store))[host_push.HOST]
    assert (host["state"], host["total"], "reason" in host) == ("scanned", 1, False)
    done = await close_host_run(store, _run(1, SCANNED, TAINTED))
    assert done == HostRunResult({"scanned": 1, "not_scanned": 1, "not_supported": 0}, 0)


@requires_opensearch
async def test_a_push_during_the_end_of_the_cycle_keeps_its_record(
    store: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = host_run._read_run

    async def then_a_push(*args: Any) -> list[dict[str, Any]]:
        found = await read(*args)
        await ingest_host(store, host_push._env(1, host_push._finding()))
        return found

    monkeypatch.setattr(host_run, "_read_run", then_a_push)
    done = await close_host_run(store, _run(1, SCANNED, TAINTED))
    assert (await _hosts(store))[host_push.HOST]["state"] == "scanned"
    assert done == HostRunResult({"scanned": 1, "not_scanned": 1, "not_supported": 0}, 0)


@requires_opensearch
async def test_a_late_push_replaces_the_record_of_a_host_with_no_scan(
    store: AsyncOpenSearch,
) -> None:
    """The scan of cycle 2 came first, so the one of cycle 1 changes no row. But it is a scan."""
    await close_host_run(store, _run(1, SCANNED))
    await ingest_host(store, host_push._env(2))
    late = host_push._env(1, host_push._finding())
    assert (await ingest_host(store, late)).result == "late"
    host = (await _hosts(store))[host_push.HOST]
    assert (host["state"], host["applied"], host["total"]) == ("scanned", False, 1)
    assert "reason" not in host
    # a record of a scan stays, also in an index before a rollover
    await store.indices.rollover(alias=f"{HOST_SCANS_SERIES}-{host_push.CLUSTER}")
    assert (await ingest_host(store, host_push._env(1))).result == "late"
    assert (await _hosts(store))[host_push.HOST] == host


@requires_opensearch
@pytest.mark.parametrize("first", ["the end", "a push"])
async def test_a_host_with_two_records_counts_one_time(store: AsyncOpenSearch, first: str) -> None:
    """The second record comes after a rollover, so it cannot replace the first one."""
    alias = f"{HOST_SCANS_SERIES}-{host_push.CLUSTER}"
    push = host_push._env(1, host_push._finding())
    run = _run(1, SCANNED, TAINTED)
    await (close_host_run(store, run) if first == "the end" else ingest_host(store, push))
    await store.indices.rollover(alias=alias)
    await ingest_host(store, push)
    done = await close_host_run(store, run)
    assert done == HostRunResult({"scanned": 1, "not_scanned": 1, "not_supported": 0}, 0)
    assert [end["hosts"] for end in await _runs(store)] == [2]


def test_the_record_that_counts_for_a_host() -> None:
    def record(n: int, state: str) -> dict[str, Any]:
        return {"kind": "host", "host_id": "node-1", "state": state, "n": n}

    def counts(*states: str) -> int:
        records = [record(n, state) for n, state in enumerate(states)]
        (one,) = host_run._one_for_each_host(records)
        return one["n"]

    assert counts("scanned", "scanned") == 1
    assert counts("not_scanned", "scanned") == 1
    assert counts("scanned", "not_scanned") == 0
    assert counts("not_scanned", "not_supported") == 1


@requires_opensearch
async def test_two_calls_at_one_time_count_one_time(store: AsyncOpenSearch) -> None:
    missing = HOST_RUN_PUSH_MISSING.labels("grype")._value
    before = missing.get()
    other = {"host_id": "node-9", "state": "scanned"}
    calls = (close_host_run(store, _run(1, *hosts)) for hosts in ((SCANNED,), (SCANNED, other)))
    first, second = await asyncio.gather(*calls)
    assert first == second == HostRunResult({"scanned": 0, "not_scanned": 1, "not_supported": 0}, 1)
    assert missing.get() == before + 1
    assert [run["hosts"] for run in await _runs(store)] == [len(await _hosts(store))] == [1]


@requires_opensearch
@pytest.mark.parametrize("before", ["a push", "the end"])
async def test_a_cycle_cannot_use_the_id_of_another_one(
    store: AsyncOpenSearch, before: str
) -> None:
    if before == "a push":
        await ingest_host(store, host_push._env(1))
    else:
        await close_host_run(store, _run(1, SCANNED))
    records = await host_push._all(store, HOST_SCANS_SERIES)
    with pytest.raises(host_run.RunIdInUse):
        await close_host_run(store, _run(2, TALOS, scan_run_id="run-1"))
    assert await host_push._all(store, HOST_SCANS_SERIES) == records


@requires_opensearch
async def test_a_scanned_host_that_the_list_does_not_have_counts(store: AsyncOpenSearch) -> None:
    await ingest_host(store, host_push._env(1))
    done = await close_host_run(store, _run(1, TAINTED))
    assert done.states == {"scanned": 1, "not_scanned": 1, "not_supported": 0}
    # a scan is a fact, so the state of the list does not replace it
    await ingest_host(store, host_push._env(2))
    await close_host_run(store, _run(2, TAINTED | {"host_id": host_push.HOST}))
    assert _states(await _hosts(store, 2)) == {host_push.HOST: ("scanned", None)}
    assert sorted(run["hosts"] for run in await _runs(store)) == [1, 2]


@requires_opensearch
async def test_a_second_call_writes_nothing(store: AsyncOpenSearch, logs: list[Any]) -> None:
    await ingest_host(store, host_push._env(1))
    first = await close_host_run(store, _run(1, SCANNED, TAINTED, TALOS))
    records = await host_push._all(store, HOST_SCANS_SERIES)
    counted = [HOST_RUN_HOSTS.labels("grype", state)._value.get() for state in first.states]
    other = _run(1, TAINTED | {"reason": "not_ready"}, SCANNED | {"host_id": "node-9"})
    assert await close_host_run(store, other) == first
    assert await host_push._all(store, HOST_SCANS_SERIES) == records
    assert counted == [HOST_RUN_HOSTS.labels("grype", s)._value.get() for s in first.states]
    lines = [line for line in logs if line["event"] == "host run committed"]
    assert [line["repeated"] for line in lines] == [False, True]
    assert len(logs) == 2
    steps = [{field for field in line if field.endswith("_ms")} for line in lines]
    assert steps == [
        {"total_ms", "wait_ms", "read_ms", "write_ms"},
        {"total_ms", "wait_ms", "read_ms"},
    ]


@requires_opensearch
async def test_cycles_scanners_and_clusters_stay_apart(
    store: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each of these pushes has the host, but not in this cycle of this scanner."""
    cluster = host_push.CLUSTER
    await ingest_host(store, host_push._env(1))
    await ingest_host(store, host_push._env(2, scanner="trivy"))
    # the pattern `<cluster>-*` also finds the indices of a cluster with a longer name
    await ingest_host(store, host_push._env(2, cluster_id=f"{cluster}-2"))
    done = await close_host_run(store, _run(2, SCANNED))
    assert done == HostRunResult({"scanned": 0, "not_scanned": 1, "not_supported": 0}, 1)
    await close_host_run(store, _run(2, SCANNED, scanner="trivy"))
    await close_host_run(store, _run(1, SCANNED))
    ends = {(run["scan_run_id"], run["scanner"]) for run in await _runs(store)}
    assert ends == {("run-1", "grype"), ("run-2", "grype"), ("run-2", "trivy")}


@requires_opensearch
async def test_a_cycle_can_continue_after_a_rollover(store: AsyncOpenSearch) -> None:
    """An `_id` is unique in one index only, so a write alone cannot find the records before it."""
    alias = f"{HOST_SCANS_SERIES}-{host_push.CLUSTER}"
    await ingest_host(store, host_push._env(1))
    await store.indices.rollover(alias=alias)
    first = await close_host_run(store, _run(1, SCANNED, TAINTED))
    assert first.states == {"scanned": 1, "not_scanned": 1, "not_supported": 0}
    await store.indices.rollover(alias=alias)
    assert await close_host_run(store, _run(1, SCANNED, TAINTED)) == first
    assert len(await _hosts(store)) == 2 and len(await _runs(store)) == 1


@requires_opensearch
@pytest.mark.parametrize("writes", [0, 1])
async def test_the_next_call_completes_one_that_stopped(
    store: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch, logs: list[Any], writes: int
) -> None:
    await ingest_host(store, host_push._env(1))
    lost = {"host_id": "lost", "state": "scanned"}
    bulk, sent = store.bulk, []

    async def stops(*args: Any, **kw: Any) -> Any:
        sent.append(kw)
        if len(sent) > writes:
            raise OSConnectionError("N/A", "stopped", None)
        return await bulk(*args, **kw)

    with monkeypatch.context() as during:
        during.setattr(store, "bulk", stops)
        with pytest.raises(OSConnectionError):
            await close_host_run(store, _run(1, SCANNED, TAINTED, TALOS, lost))
    assert await _runs(store) == []  # the record of the cycle comes last: the list is not complete
    (line,) = logs
    assert (line["event"], line["log_level"]) == ("host run stopped", "warning")
    assert (line["scan_run_id"], line["error"]) == ("run-1", "ConnectionError")
    steps = {"total_ms", "wait_ms", "read_ms", "write_ms"}
    assert {f for f in line if f.endswith("_ms")} == steps

    done = await close_host_run(store, _run(1, SCANNED, TAINTED, TALOS, lost))
    assert done == HostRunResult({"scanned": 1, "not_scanned": 2, "not_supported": 1}, 1)
    assert _states(await _hosts(store)) == _ALL | {"lost": ("not_scanned", "push_missing")}
    assert [run["hosts"] for run in await _runs(store)] == [4]
    # also when the call that stopped wrote the record of this host
    (warning,) = [line for line in logs if line["event"] == "scanned hosts with no push"]
    assert warning["first"] == ["lost"]


@requires_opensearch
async def test_a_cycle_with_more_hosts_than_a_page(
    store: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(host_run, "_PAGE", 2)
    hosts = [TAINTED | {"host_id": f"node-{n}"} for n in range(7)]
    first = await close_host_run(store, _run(1, *hosts))
    assert first.states["not_scanned"] == 7
    assert await close_host_run(store, _run(1, TALOS)) == first


@requires_opensearch
async def test_the_guards_of_each_request(
    store: AsyncOpenSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No test can take a shard away, or delete a cluster in the middle of a write."""
    searches: list[Any] = []
    actions: list[Any] = []
    search, bulk = store.search, store.bulk

    async def on_search(**kw: Any) -> Any:
        searches.append(kw["params"])
        return await search(**kw)

    async def on_bulk(*, body: list[Any], **kw: Any) -> Any:
        actions.extend(body[::2])
        return await bulk(body=body, **kw)

    monkeypatch.setattr(store, "search", on_search)
    monkeypatch.setattr(store, "bulk", on_bulk)
    await close_host_run(store, _run(1, TAINTED))
    assert [s["allow_partial_search_results"] for s in searches] == ["false"] * 2
    alias = f"{HOST_SCANS_SERIES}-{host_push.CLUSTER}"
    targets = [(a["create"]["_index"], a["create"]["require_alias"]) for a in actions]
    assert targets == [(alias, True)] * 2


@requires_opensearch
async def test_a_call_through_the_route_writes_the_store(
    store: AsyncOpenSearch, logs: list[Any]
) -> None:
    token = mint_token()
    doc, doc_id = host_push.FakeStore(token).token, f"{host_push.CLUSTER}-t"
    await store.index(index="system-tokens", id=doc_id, body=doc, params={"refresh": "true"})
    order = await allocate_scan_order(store, host_push.CLUSTER, "grype")
    body = _body(order, SCANNED, TAINTED)
    r = await host_push._post(store, token, host_push._gz(body), path="host-run")
    assert (r.status_code, r.json()["hosts"], r.json()["push_missing"]) == (202, 2, 1)
    assert len(await _hosts(store, order)) == 2
    (line,) = [line for line in logs if line["event"] == "host run committed"]
    assert (line["log_level"], line["scanned"], line["not_scanned"]) == ("info", 0, 2)
    # the counter corrects itself from the records, so a cycle with no scan holds its number too
    await store.delete(index="javv-scan-orders", id=f"{host_push.CLUSTER}:grype")
    assert await allocate_scan_order(store, host_push.CLUSTER, "grype") == order + 1
