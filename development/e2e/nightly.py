#!/usr/bin/env python3
"""The nightly test (issue 1457): the newest release and `main` side by side, on one store with 30
days of history. nightly.sh makes the store and the two backends, and then starts this file.

  python3 development/e2e/nightly.py <run folder> <store container> <port of release> <port of main>

The reads are the list `READS` of `backend/tests/test_work_does_not_grow.py`, now and at a past
time. So a new route is here with no change. Each round asks the two versions the same question,
and the version that goes first changes. For each read it measures the time, the CPU and the peak
memory of the backend, and the bytes that the store sends. Then each version gets the same pushes
for a cluster of its own, and `main` reads the two clusters.

The run folder gets `results.json` with each measurement, and `report.md`. The exit code is 1 when:
  - `main` refuses a read or a push
  - the two versions give different answers, and nightly-expected.json does not name the read
  - nightly-expected.json names a read whose answers are equal. A release removes a difference, so
    this empties the list
  - a read finds nothing in the data. Two empty answers are equal and prove nothing
  - a read at a past time cannot use the period index and takes the scan history. Its time is then
    not the time of the index

It does not judge a time or a size.

nightly-expected.json is a list of {"read": "now findings/facets", "reason": "..."}, with the name
of the read as the report shows it.
"""

import asyncio
import json
import os
import random
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SIDES = ("release", "main")
ROUNDS = 8  # an even number, so each version goes first in half of the rounds
MEASURES = ("ms", "cpu_ms", "peak_mib", "store_kib")
# values that follow the clock of the request, not the data
CLOCK_VALUES = {"silent_for_seconds"}
# some reads of the growth test need another value in this data
PARAMS = {
    "images/timeline": {"image_repo": "registry.example/app-0"},
    # an export with more than JAVV_EXPORT_MAX_ROWS rows gets a refusal
    "findings/export.csv": {"severity": "critical"},
    "findings/export.vex": {"severity": "critical"},
}
# what `main` reads from the two clusters of the pushes
WRITTEN = ("findings/facets", "findings/groups", "images", "trends/findings")

type Result = dict[str, Any]


# --- the report ------------------------------------------------------------------------------


def faults(result: Result, expected: list[dict[str, str]]) -> list[str]:
    """Why the run fails, one line for each reason."""
    reasons = {e["read"]: e["reason"] for e in expected}
    out = []
    if not result["reads"] or not result["pushes"]:
        out.append("the run compared nothing")
    for name, read in result["reads"].items():
        if read["status"]["main"] >= 400:
            out.append(f"`{name}`: `main` answers {read['status']['main']}")
        elif not read["equal"] and name not in reasons:
            out.append(f"`{name}`: the answers are different")
        if read["nothing"]:
            out.append(f"`{name}`: it finds nothing in the data")
        if read["history"]:
            why = ", ".join(read["history"])
            out.append(f"`{name}`: it took the scan history ({why})")
    for name in reasons:
        if name not in result["reads"]:
            out.append(
                f"`{name}` is in the list of expected differences, but is no read"
            )
        elif result["reads"][name]["equal"]:
            out.append(f"`{name}` is in the list of expected differences, but is equal")
    out += [
        f"`{name}`: the two versions wrote different data" for name in result["wrote"]
    ]
    return out


def middle(values: list[float]) -> str:
    return f"{statistics.median(values):,.0f}" if values else "-"


def _row(name: str, answers: str, sides: dict[str, dict[str, list[float]]]) -> str:
    cells = [f"{middle(sides[s][m])}" for m in MEASURES for s in SIDES]
    return f"| {name} | {answers} | " + " | ".join(cells) + " |"


def report(result: Result, expected: list[dict[str, str]]) -> str:
    reasons = {e["read"]: e["reason"] for e in expected}
    found = faults(result, expected)
    head = " | ".join(
        f"{what} {side}"
        for what in ("ms", "CPU ms", "Peak MiB", "Store KiB")
        for side in SIDES
    )
    table = [f"| Name | Answers | {head} |", "|---|---|" + "---:|" * 8]
    lines = [
        f"# Nightly test: {result['versions']['release']} and `main` {result['versions']['main']}",
        "",
        f"{result['findings']:,} findings, {result['rounds']} rounds.",
        "Each number is the middle one of its rounds.",
        "",
        "## Result",
        "",
        *([f"- {f}" for f in found] or ["The two versions give the same answers."]),
        "",
        "## Reads",
        "",
        *table,
    ]
    for name, read in sorted(result["reads"].items()):
        answers = "equal" if read["equal"] else reasons.get(name, "**different**")
        lines.append(_row(name, answers, read["sides"]))
    lines += ["", "## Pushes", "", *table]
    for name, push in sorted(result["pushes"].items()):
        lines.append(_row(name, "-", push))
    if result["only_main"]:
        new = ", ".join(f"`{n}`" for n in result["only_main"])
        lines += ["", f"The release does not have these reads: {new}."]
    return "\n".join(lines) + "\n"


def plain(value: Any) -> Any:
    """An answer without the values that follow the clock of the request."""
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items() if k not in CLOCK_VALUES}
    return [plain(v) for v in value] if isinstance(value, list) else value


# --- the run ---------------------------------------------------------------------------------


def store_kib(container: str) -> float:
    """What the store sent since its start."""
    path = "/sys/class/net/eth0/statistics/tx_bytes"
    out = subprocess.run(
        ["docker", "exec", container, "cat", path], check=True, capture_output=True
    )
    return int(out.stdout) / 1024


def peak_mib(pid: int) -> float:
    text = Path(f"/proc/{pid}/status").read_text()
    return int(text.split("VmHWM:")[1].split()[0]) / 1024


def check_the_period_rows(*rebuild: str) -> None:
    """A backend uses the period rows only when this job ran after its start. The job never ran for
    the cluster of the seed, so it builds each image one time. `--rebuild` has no time limit."""
    subprocess.run(
        [sys.executable, "-m", "backend.jobs.periods_sync", *rebuild],
        check=True,
        cwd=ROOT / "backend",
    )


def main(run: Path, container: str, ports: dict[str, str]) -> int:
    # these need the packages of the backend, and the report does not
    sys.path.insert(0, str(ROOT / "backend/tests"))
    import as_of_ab as ab
    import bench_refresh as bench
    import httpx
    import nightly_seed as seed
    from test_work_does_not_grow import GETS, NO_DATA, NOW_ONLY, READS

    os.environ["JAVV_AB_PASSWORD"] = bench.ADMIN_PW
    sides = {
        name: ab.Side(
            name,
            f"http://127.0.0.1:{port}",
            int((run / f"{name}.pid").read_text()),
            run / f"{name}.log",
            ROOT,
        )
        for name, port in ports.items()
    }
    for side in sides.values():
        side.login()
    old_routes = json.loads(sides["release"].call("GET", "/openapi.json", [], "s")[1])
    result: Result = {
        "versions": json.loads((run / "versions.json").read_text()),
        "rounds": ROUNDS,
        "findings": 0,
        "reads": {},
        "only_main": [],
        "pushes": {},
        "wrote": [],
    }

    def ask(name: str, path: str, params: dict[str, str], rid: str) -> tuple[int, Any]:
        status, raw = sides[name].call("GET", path, list(params.items()), rid)
        if path.endswith("export.vex"):
            raw = ab.stable_export(raw)
        return status, plain(json.loads(ab.canonical(status, raw)))

    def measured(name: str, work: Any) -> tuple[Any, dict[str, float]]:
        side = sides[name]
        Path(f"/proc/{side.pid}/clear_refs").write_text("5")  # the peak starts again
        sent, cpu, began = store_kib(container), side.cpu_ms(), time.perf_counter()
        answer = work()
        took = (time.perf_counter() - began) * 1000
        numbers = (
            took,
            side.cpu_ms() - cpu,
            peak_mib(side.pid),
            store_kib(container) - sent,
        )
        return answer, dict(zip(MEASURES, numbers, strict=True))

    def empty() -> dict[str, dict[str, list[float]]]:
        return {s: {m: [] for m in MEASURES} for s in SIDES}

    check_the_period_rows("--rebuild", seed.CLUSTER)
    now = datetime.now(UTC)
    for turn in range(ROUNDS):
        order = SIDES if turn % 2 else SIDES[::-1]
        at = (now - timedelta(days=2 + 2.5 * turn, hours=turn)).isoformat()
        for when, name in ((w, n) for w in ("now", "past") for n in sorted(READS)):
            path, needs = READS[name]
            if path not in old_routes["paths"]:
                result["only_main"] = sorted({*result["only_main"], f"{when} {name}"})
                continue
            if when == "past" and (name in NOW_ONLY or "as_of" not in GETS[path]):
                continue
            params = {"cluster_id": seed.CLUSTER, **needs, **PARAMS.get(name, {})}
            params |= {"as_of": at} if when == "past" else {}
            read = result["reads"].setdefault(
                f"{when} {name}",
                {
                    "equal": True,
                    "nothing": False,
                    "status": {},
                    "history": [],
                    "sides": empty(),
                },
            )
            answers = {}
            for s in order:
                rid = f"{turn}-{when}-{s}"
                answers[s], numbers = measured(s, lambda: ask(s, path, params, rid))  # noqa: B023
                for measure, number in numbers.items():
                    read["sides"][s][measure].append(number)
                for line in sides[s].reader_lines(rid):
                    reason = line.get("history_reason")
                    read["history"] = sorted(
                        {*read["history"], *([reason] if reason else [])}
                    )
            if answers["release"] != answers["main"]:
                # a finding can pass its SLA time between the two requests, so ask again
                answers = {s: ask(s, path, params, "again") for s in SIDES}
            if answers["release"] != answers["main"]:
                read["equal"] = False
                file = run / "different" / f"{when} {name}.json".replace("/", "_")
                file.parent.mkdir(exist_ok=True)
                file.write_text(json.dumps(answers, indent=1, sort_keys=True))
            if turn == 0 and name not in NO_DATA and answers["main"][0] < 400:
                other = ask(
                    "main", path, params | {"cluster_id": "no-such-cluster"}, "none"
                )
                here, there = (json.dumps(a) for a in (answers["main"], other))
                read["nothing"] = here.replace(seed.CLUSTER, "") == there.replace(
                    "no-such-cluster", ""
                )
            for s, (status, _) in answers.items():
                read["status"][s] = max(status, read["status"].get(s, 0))
        sys.stdout.write(f"round {turn + 1} of {ROUNDS}\n")
        sys.stdout.flush()

    async def pushes() -> None:
        """The same images for each version, three times. The job runs after the first scan, so the
        rows of the other scans are the rows that the pushes wrote."""
        rng = random.Random(7)
        images = [seed.Image(rng, n, findings=1000) for n in range(10)]
        async with httpx.AsyncClient(timeout=300, limits=seed.CONNECTIONS) as http:
            tokens = {}
            for s, side in sides.items():
                for scanner in seed.SCANNERS:
                    url, session = (
                        f"{side.base}/api/v1/admin/tokens",
                        {"cookie": side.cookie},
                    )
                    body = {"cluster_id": f"push-{s}", "scanner": scanner}
                    r = await http.post(url, json=body, headers=session)
                    r.raise_for_status()
                    tokens[s, scanner] = r.json()["token"]
            scans = (
                ("a first scan", 4),
                ("a scan with no change", 3),
                ("a scan with changes", 2),
            )
            for scan, hours in scans:
                if scan == "a scan with changes":
                    for image in images:
                        image.next_day(rng)
                at = now - timedelta(hours=hours)
                push = result["pushes"].setdefault(f"push, {scan}", empty())
                for scanner in seed.SCANNERS:
                    orders = {}
                    for s, side in sides.items():
                        url = f"{side.base}/api/v1/scan-runs"
                        orders[s] = await seed.send(http, url, tokens[s, scanner])
                    for image in images:
                        for s in SIDES if image.number % 2 else SIDES[::-1]:
                            side, order = sides[s], int(orders[s]["scan_order"])
                            body = seed.envelope(
                                f"push-{s}",
                                scanner,
                                image,
                                f"push-{scanner}-{hours}",
                                order,
                                at,
                            )
                            sent = store_kib(container)
                            Path(f"/proc/{side.pid}/clear_refs").write_text("5")
                            cpu, began = side.cpu_ms(), time.perf_counter()
                            url = f"{side.base}/api/v1/ingest/scan"
                            await seed.send(http, url, tokens[s, scanner], body)
                            took = (time.perf_counter() - began) * 1000
                            push[s]["ms"].append(took)
                            push[s]["cpu_ms"].append(side.cpu_ms() - cpu)
                            push[s]["peak_mib"].append(peak_mib(side.pid))
                            push[s]["store_kib"].append(store_kib(container) - sent)
                if scan == "a first scan":
                    check_the_period_rows()

    asyncio.run(pushes())
    for when, extra in (
        ("now", {}),
        ("past", {"as_of": (now - timedelta(hours=1)).isoformat()}),
    ):
        for name in WRITTEN:
            path, needs = READS[name]
            texts = []
            for s in SIDES:
                answer = ask(
                    "main", path, {"cluster_id": f"push-{s}", **needs, **extra}, "wrote"
                )
                texts.append(
                    json.dumps(answer, sort_keys=True).replace(f"push-{s}", "")
                )
            if texts[0] != texts[1]:
                result["wrote"].append(f"{when} {name}")

    page = {"cluster_id": seed.CLUSTER, "size": "1"}
    result["findings"] = ask("main", "/api/v1/findings", page, "count")[1][1]["total"][
        "value"
    ]
    expected = json.loads((HERE / "nightly-expected.json").read_text())
    (run / "results.json").write_text(json.dumps(result, indent=1))
    (run / "report.md").write_text(report(result, expected))
    found = faults(result, expected)
    sys.stdout.write(
        "\n".join(found or ["the two versions give the same answers"]) + "\n"
    )
    return 1 if found else 0


if __name__ == "__main__":
    folder, store, release_port, main_port = sys.argv[1:]
    sys.exit(main(Path(folder), store, {"release": release_port, "main": main_port}))
