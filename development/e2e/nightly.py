#!/usr/bin/env python3
"""The nightly test (issue 1457): the newest release and `main` side by side, on one store with 30
days of history. nightly.sh makes the store and the two backends, and then starts this file.

  python3 development/e2e/nightly.py <run folder> <store container> <port of release> <port of main>

The reads are the list `READS` of `backend/tests/test_work_does_not_grow.py`, now and at a past
time. So a new route is here with no change. Each round asks the two versions the same question,
and the version that goes first changes. For each read it measures the time, the CPU and the peak
memory of the backend, and the bytes that the store sends. Then each version gets the same pushes
for a cluster of its own, and `main` reads the two clusters.

`main` also builds the period rows of the release again. The job of the period rows must find
nothing to change, because each version wrote the same rows in its pushes.

The run folder gets `results.json` with each measurement, and `report.md`, also when the run stops
in the middle. `faults` has the reasons that fail a run. It does not judge a time or a size.

nightly-expected.json is a list of the differences that `main` has on purpose:
  {"read": "past contributors", "reason": "...", "release": 500}
`read` is the name in the report. `release` is the status of the release, when it is not 200.
"""

import asyncio
import http.client
import json
import os
import random
import statistics
import subprocess
import sys
import time
import traceback
import urllib.request
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SIDES = ("release", "main")
ROUNDS = 8  # an even number, so each version goes first in half of the rounds
MEASURES = ("ms", "cpu_ms", "peak_mib", "store_kib")
# values that follow the clock of the request, not the data
CLOCK_VALUES = {"silent_for_seconds"}
# values that follow the clock of a push. The two versions cannot push at one time
PUSH_VALUES = {"completed_at", "ingested_at", "inventory_order"}
# some reads of the growth test need another value in this data
PARAMS = {
    "images/timeline": {"image_repo": "registry.example/app-0"},
    # an export with more than JAVV_EXPORT_MAX_ROWS rows gets a refusal
    "findings/export.csv": {"severity": "critical"},
    "findings/export.vex": {"severity": "critical"},
}
# what `main` reads from the two clusters of the pushes
WRITTEN = ("findings/facets", "findings/groups", "images", "trends/findings")
NO_CLUSTER = "no-such-cluster"

type Result = dict[str, Any]
type Numbers = dict[str, dict[str, list[float]]]


class Answer(NamedTuple):
    status: int  # 0: no answer
    body: Any
    history: tuple[str, ...] = ()  # why the read took the scan history


# --- one comparison --------------------------------------------------------------------------


def new_check() -> dict[str, Any]:
    return {
        "equal": True,
        "nothing": False,
        "again": 0,
        "status": dict.fromkeys(SIDES, 200),
        "history": [],
    }


def compare(
    check: dict[str, Any], ask: Callable[[str], Answer], order: Sequence[str]
) -> dict[str, Answer]:
    """Asks the two sides and notes what is wrong. A fault stays when a later round is good."""

    def both() -> dict[str, Answer]:
        answers = {side: ask(side) for side in order}
        for side, answer in answers.items():
            if check["status"][side] == 200:
                check["status"][side] = answer.status
            check["history"] = sorted({*check["history"], *answer.history})
        return answers

    def same(answers: dict[str, Answer]) -> bool:
        return answers["release"][:2] == answers["main"][:2]

    answers = both()
    if not same(answers) and all(a.status == 200 for a in answers.values()):
        # a finding can pass its SLA time between the two requests. A second try finds that
        check["again"] += 1
        answers = both()
    check["equal"] = check["equal"] and same(answers)
    return answers


def plain(value: Any, without: set[str] = CLOCK_VALUES) -> Any:
    """An answer without the values that follow a clock."""
    if isinstance(value, dict):
        return {k: plain(v, without) for k, v in value.items() if k not in without}
    return [plain(v, without) for v in value] if isinstance(value, list) else value


# --- the report ------------------------------------------------------------------------------


def _checks(result: Result) -> dict[str, dict[str, Any]]:
    return result["reads"] | result["pushed"]


def faults(result: Result, expected: list[dict[str, Any]]) -> list[str]:
    """Why the run fails, one line for each reason."""
    listed = {e["read"]: e for e in expected}
    out = [f"the run stopped: {result['stopped']}"] if result["stopped"] else []
    if not result["reads"] or not result["pushed"] or not result["pushes"]:
        out.append("the run did not compare everything")
    for name, check in _checks(result).items():
        status = check["status"]
        if status["main"] != 200:
            out.append(f"`{name}`: `main` answers {status['main'] or 'nothing'}")
        elif not check["equal"] and name in listed:
            if status["release"] != (old := listed[name].get("release", 200)):
                out.append(
                    f"`{name}`: the release answers {status['release']}, not {old}"
                )
        elif not check["equal"]:
            out.append(f"`{name}`: the answers are different")
        if check["nothing"]:
            out.append(f"`{name}`: it finds nothing in the data")
        if check["history"]:
            why = ", ".join(check["history"])
            out.append(f"`{name}`: it took the scan history ({why})")
    for name in listed:
        if result["stopped"]:
            break  # a read that did not run is no reason to change the list
        if name not in _checks(result):
            out.append(
                f"`{name}` is in the list of expected differences, but is no read"
            )
        elif _checks(result)[name]["equal"]:
            out.append(f"`{name}` is in the list of expected differences, but is equal")
    return out


def middle(values: list[float]) -> str:
    return f"{statistics.median(values):,.0f}" if values else "-"


def _row(name: str, answers: str, sides: Numbers) -> str:
    cells = " | ".join(middle(sides[s][m]) for m in MEASURES for s in SIDES)
    return f"| {name} | {answers} | {cells} |"


def report(result: Result, expected: list[dict[str, Any]]) -> str:
    reasons = {e["read"]: e["reason"] for e in expected}
    found = faults(result, expected)
    versions = result["versions"]
    units = ("ms", "CPU ms", "Peak MiB", "Store KiB")
    head = " | ".join(f"{unit} {side}" for unit in units for side in SIDES)
    table = [f"| Name | Answers | {head} |", "|---|---|" + "---:|" * 8]

    def answers(name: str, check: dict[str, Any]) -> str:
        return "equal" if check["equal"] else reasons.get(name, "**different**")

    lines = [
        f"# Nightly test: {versions['release']} and `main` {versions['main']}",
        "",
        f"{result['findings']:,} findings, {len(result['rounds'])} rounds, {result['machine']}.",
        "",
        "## Result",
        "",
        *([f"- {f}" for f in found] or ["The two versions give the same answers."]),
        "",
        "## Reads",
        "",
        "Each number is the middle one of the rounds. The peak memory is that of the process.",
        "",
        *table,
        *(
            _row(n, answers(n, c), c["sides"])
            for n, c in sorted(result["reads"].items())
        ),
        "",
        "## Pushes",
        "",
        "Each number is the middle one of the images and the scanners.",
        "",
        *table,
        *(_row(n, "-", sides) for n, sides in sorted(result["pushes"].items())),
        "",
        "## What each version wrote",
        "",
        *(f"- {n}: {answers(n, c)}" for n, c in sorted(result["pushed"].items())),
    ]
    if result["only_main"]:
        new = ", ".join(f"`{n}`" for n in result["only_main"])
        lines += ["", f"The release does not have these reads: {new}."]
    return "\n".join(lines) + "\n"


# --- the measurements ------------------------------------------------------------------------


def store_kib(container: str) -> float:
    """What the store sent since its start."""
    path = "/sys/class/net/eth0/statistics/tx_bytes"
    out = subprocess.run(
        ["docker", "exec", container, "cat", path], check=True, capture_output=True
    )
    return int(out.stdout) / 1024


def cpu_ms(pid: int) -> float:
    """The CPU time of all threads, in nanoseconds in the file."""
    files = Path(f"/proc/{pid}/task").glob("*/schedstat")
    return sum(int(f.read_text().split()[0]) for f in files) / 1e6


def peak_mib(pid: int) -> float:
    text = Path(f"/proc/{pid}/status").read_text()
    return int(text.split("VmHWM:")[1].split()[0]) / 1024


def clear_cache(store: str) -> None:
    """The version that asks second gets no help from the first one."""
    url = f"{store}/_cache/clear?request=true&query=true"
    urllib.request.urlopen(
        urllib.request.Request(url, method="POST"), timeout=60
    ).read()


@contextmanager
def measured(
    numbers: dict[str, list[float]], pid: int, container: str
) -> Iterator[None]:
    clear_cache(os.environ["JAVV_OPENSEARCH_URL"])
    Path(f"/proc/{pid}/clear_refs").write_text("5")  # the peak starts again
    start, sent, cpu = peak_mib(pid), store_kib(container), cpu_ms(pid)
    began = time.perf_counter()
    yield
    numbers["ms"].append((time.perf_counter() - began) * 1000)
    numbers["cpu_ms"].append(cpu_ms(pid) - cpu)
    numbers["peak_mib"].append(peak_mib(pid))
    numbers["store_kib"].append(store_kib(container) - sent)
    numbers["start_mib"].append(start)  # the memory of the process before the work


def no_numbers() -> Numbers:
    return {s: {m: [] for m in (*MEASURES, "start_mib")} for s in SIDES}


# --- the run ---------------------------------------------------------------------------------


def run(result: Result, folder: Path, container: str, ports: dict[str, str]) -> None:
    # these need the packages of the backend, and the report does not
    sys.path.insert(0, str(ROOT / "backend/tests"))
    import as_of_ab as ab
    import bench_refresh as bench
    import httpx
    import nightly_seed as seed
    from backend.core.opensearch_client import build_client
    from backend.core.settings import get_settings
    from backend.jobs.periods_sync import run_periods_sync
    from test_work_does_not_grow import GETS, NO_DATA, NOW_ONLY, READS

    os.environ["JAVV_AB_PASSWORD"] = bench.ADMIN_PW
    sides = {
        name: ab.Side(
            name,
            f"http://127.0.0.1:{port}",
            int((folder / f"{name}.pid").read_text()),
            folder / f"{name}.log",
            ROOT,
        )
        for name, port in ports.items()
    }
    for side in sides.values():
        side.login()
    old_routes = json.loads(sides["release"].call("GET", "/openapi.json", [], "s")[1])[
        "paths"
    ]

    def ask(name: str, path: str, params: dict[str, str]) -> Answer:
        cluster = params["cluster_id"]
        try:
            status, raw = sides[name].call("GET", path, list(params.items()), "nightly")
        except (OSError, http.client.HTTPException) as exc:  # it died during the answer
            return Answer(0, repr(exc))
        if path.endswith("export.vex"):
            raw = ab.stable_export(raw)
        body = json.loads(
            ab.canonical(status, raw).decode().replace(cluster, "<cluster>")
        )[1]
        lines = sides[name].reader_lines("nightly")
        history = {str(x["history_reason"]) for x in lines if x.get("history_reason")}
        return Answer(status, plain(body), tuple(sorted(history)))

    async def period_rows(name: str, **cluster: Any) -> None:
        """A backend uses the period rows only when this job ran after its start. The job never ran
        for this data, so it builds each image one time and compares it with the written rows."""
        result["at"] = name
        client = build_client(get_settings())
        try:
            counts = await run_periods_sync(client, limit_s=float("inf"), **cluster)
        finally:
            await client.close()
        if counts["failed"] or not counts["built"]:
            raise RuntimeError(
                f"the job of the period rows did not build them: {counts}"
            )
        equal = not counts["written"] and not counts["deleted"]
        result["pushed"][name] = new_check() | {"equal": equal, "counts": counts}

    def note_difference(
        name: str, params: dict[str, str], answers: dict[str, Answer]
    ) -> None:
        file = folder / "different" / f"{name}.json".replace("/", "_")
        file.parent.mkdir(exist_ok=True)
        found = {"params": params} | {s: a._asdict() for s, a in answers.items()}
        file.write_text(json.dumps(found, indent=1, sort_keys=True))

    asyncio.run(period_rows("period rows of the release", rebuild=seed.CLUSTER))
    page = {"cluster_id": seed.CLUSTER, "size": "1"}
    result["findings"] = ask("main", READS["findings"][0], page).body["total"]["value"]
    now = datetime.now(UTC)
    for turn in range(ROUNDS):
        order = SIDES if turn % 2 else SIDES[::-1]
        # the last one is before the triage of the seed
        at = (now - timedelta(days=2 + 3 * turn, hours=turn)).isoformat()
        for when, read in ((w, r) for w in ("now", "past") for r in sorted(READS)):
            name = result["at"] = f"{when} {read}"
            path, needs = READS[read]
            if path not in old_routes:
                result["only_main"] = sorted({*result["only_main"], name})
                continue
            if when == "past" and (read in NOW_ONLY or "as_of" not in GETS[path]):
                continue
            params = {"cluster_id": seed.CLUSTER, **needs, **PARAMS.get(read, {})}
            params |= {"as_of": at} if when == "past" else {}
            check = result["reads"].setdefault(
                name, new_check() | {"sides": no_numbers()}
            )

            def timed(s: str) -> Answer:
                with measured(check["sides"][s], sides[s].pid, container):  # noqa: B023
                    return ask(s, path, params)  # noqa: B023

            answers = compare(check, timed, order)
            if answers["release"][:2] != answers["main"][:2]:
                note_difference(f"{name}, round {turn + 1}", params, answers)
            if turn == 0 and read not in NO_DATA and answers["main"].status == 200:
                none = ask("main", path, params | {"cluster_id": NO_CLUSTER})
                check["nothing"] = none.body == answers["main"].body
        result["rounds"].append({"past": at, "first": order[0]})
        sys.stdout.write(f"round {turn + 1} of {ROUNDS}\n")
        sys.stdout.flush()

    async def pushes() -> None:
        """The same images for each version, three times. The job runs after the first scan, so the
        rows of the other scans are the rows that the pushes wrote."""
        rng = random.Random(7)
        images = [seed.Image(rng, n, findings=1000) for n in range(10)]
        largest = max(images, key=lambda i: len(i.rows["trivy"]))
        async with httpx.AsyncClient(timeout=300, limits=seed.CONNECTIONS) as client:
            tokens = {
                (s, scanner): await seed.token_for(
                    client, {"cookie": side.cookie}, f"push-{s}", scanner, side.base
                )
                for s, side in sides.items()
                for scanner in seed.SCANNERS
            }

            async def send(s: str, scanner: str, path: str, body: Any = None) -> Any:
                return await seed.send(
                    client, sides[s].base + path, tokens[s, scanner], body
                )

            scans = (
                ("a first scan", 4),
                ("a scan with no change", 3),
                ("a scan with changes", 2),
            )
            for scan, hours in scans:
                name = result["at"] = f"push, {scan}"
                if scan == "a scan with changes":
                    for image in images:
                        image.next_day(rng)
                at = now - timedelta(hours=hours)
                for scanner in seed.SCANNERS:
                    run_id = f"push-{scanner}-{hours}"
                    orders = {
                        s: (await send(s, scanner, "/api/v1/scan-runs"))["scan_order"]
                        for s in SIDES
                    }
                    for image in images:
                        for s in SIDES if image.number % 2 else SIDES[::-1]:
                            body = seed.envelope(
                                f"push-{s}", scanner, image, run_id, int(orders[s]), at
                            )
                            numbers = no_numbers()[s]
                            with measured(numbers, sides[s].pid, container):
                                await send(s, scanner, "/api/v1/ingest/scan", body)
                            rows = [
                                name,
                                *([f"{name}, largest image"] * (image is largest)),
                            ]
                            for row in rows:
                                kept = result["pushes"].setdefault(row, no_numbers())[s]
                                for measure, values in numbers.items():
                                    kept[measure] += values
                    done = {
                        "scan_run_id": run_id,
                        "expected_count": len(images),
                        "started_at": at.isoformat(),
                    }
                    for s in SIDES:
                        await send(s, scanner, "/api/v1/inventory-runs", done)
                if scan == "a first scan":
                    await period_rows("period rows of the first push")

    asyncio.run(pushes())
    after = datetime.now(
        UTC
    ).isoformat()  # the pushes sent their inventory some moments ago
    time.sleep(2)
    for when, extra in (
        ("now", {}),
        ("past", {"as_of": after}),
    ):
        for read in WRITTEN:
            name = result["at"] = f"pushed data, {when} {read}"
            path, needs = READS[read]

            def written(cluster: str) -> Answer:
                got = ask("main", path, {"cluster_id": cluster, **needs, **extra})  # noqa: B023
                return got._replace(body=plain(got.body, PUSH_VALUES))

            check = result["pushed"].setdefault(name, new_check())
            answers = compare(check, lambda s: written(f"push-{s}"), SIDES)
            if answers["main"].status == 200:
                check["nothing"] = written(NO_CLUSTER).body == answers["main"].body
            if not check["equal"]:
                note_difference(name, {**needs, **extra}, answers)


def machine() -> str:
    cpu = Path("/proc/cpuinfo").read_text().split("model name\t: ")[1].splitlines()[0]
    return f"{os.cpu_count()} CPUs, {cpu}"


def main(folder: Path, container: str, ports: dict[str, str]) -> int:
    result: Result = {
        "versions": json.loads((folder / "versions.json").read_text()),
        "date": datetime.now(UTC).isoformat(),
        "machine": machine(),
        "findings": 0,
        "rounds": [],
        "reads": {},
        "only_main": [],
        "pushes": {},
        "pushed": {},
        "at": "the start",
        "stopped": "",
    }
    try:
        run(result, folder, container, ports)
    except Exception as exc:  # noqa: BLE001 - the report must have the measurements and the reason
        traceback.print_exc()
        result["stopped"] = f"at {result['at']}, {type(exc).__name__}: {str(exc)[:300]}"
    expected = json.loads((HERE / "nightly-expected.json").read_text())
    (folder / "results.json").write_text(json.dumps(result, indent=1))
    (folder / "report.md").write_text(report(result, expected))
    found = faults(result, expected)
    sys.stdout.write(
        "\n".join(found or ["the two versions give the same answers"]) + "\n"
    )
    return 1 if found else 0


if __name__ == "__main__":
    run_folder, store, release_port, main_port = sys.argv[1:]
    sys.exit(
        main(Path(run_folder), store, {"release": release_port, "main": main_port})
    )
