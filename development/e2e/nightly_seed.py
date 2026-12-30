#!/usr/bin/env python3
"""The data of the nightly test (issue 1457): one cluster with 30 days of made-up scans and triage.

nightly.sh starts it. It sends everything through the routes of a backend, as a scanner and a
person do, so the data has the form that this version writes.

  python3 development/e2e/nightly_seed.py <url of the backend> <clock file> <url of the store>

The ingest refuses a scan that is older than the staleness period or ahead of its own clock. So the
backend runs under libfaketime, and the seed moves its clock through the 30 days: it writes the
seconds to the clock file and waits until the backend shows the new time.

The shape comes from the largest known deployment: 479 images, 253 findings for each image and
scanner, 4 scan cycles each day, and 0.63 scans of an image in a day. Each day some findings come
and go, and some images are replaced. After 30 days the cluster has about 260,000 findings and
4.3 million history rows. No name in the data is real.

NIGHTLY_SCALE (1.0) makes the cluster smaller for a trial on a dev machine.
"""

import asyncio
import json
import math
import os
import random
import sys
import time
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import bench_refresh as bench
import httpx

CLUSTER = "nightly-test"
DAYS = 30
NO_SCANS = {26, 27}  # a scanner that stops for two days
TRIAGE_DAY = 8  # some past times are before the triage, and most are after it
TRIAGED = 10_500  # more than one OpenSearch search can give (10,000), issue 1468
IMAGES, NEW_IMAGES, FINDINGS, SCANS_EACH_DAY = 479, 46, 253, 0.63
SCANNERS = ("trivy", "grype")
# the words as each scanner writes them, and how frequent each one is
SEVERITIES = {
    "critical": (0.03, "CRITICAL", "Critical", "crit"),
    "high": (0.20, "HIGH", "High", "high"),
    "medium": (0.45, "MEDIUM", "Medium", "med"),
    "low": (0.25, "LOW", "Low", "low"),
    "negligible": (0.03, "LOW", "Negligible", "negligible"),
    "unknown": (0.04, "UNKNOWN", "Unknown", "unknown"),
}
TYPES = (
    "debian",
    "ubuntu",
    "alpine",
    "python-pkg",
    "npm",
    "gobinary",
    "jar",
    "gemspec",
)

# uvicorn closes an idle connection after 5 s, so the client closes it first
CONNECTIONS = httpx.Limits(max_connections=60, keepalive_expiry=3)

type Finding = dict[str, Any]


def _skewed(rng: random.Random, n: int) -> int:
    """A number below n. Some numbers are frequent, as one CVE is in many images."""
    return max(0, min(n - 1, int(n ** (rng.random() ** 1.07)) - 1))


def finding(rng: random.Random) -> Finding:
    cve, package = _skewed(rng, 60_000), _skewed(rng, 4_000)
    kind = TYPES[package % len(TYPES)]
    version = f"{package % 9}.{cve % 23}.{rng.randint(0, 3)}"
    paths = rng.choice([1, 1, 2]) if rng.random() < 0.6 else 0
    fixable = rng.random() < 0.55
    return {
        "vuln_id": f"CVE-{2015 + cve % 11}-{10000 + cve}",
        "package_name": f"pkg{package}",
        "package_version": version,
        "severity_canonical": rng.choices(
            list(SEVERITIES), weights=[s[0] for s in SEVERITIES.values()]
        )[0],
        "cvss": round(rng.uniform(1.0, 9.9), 1),
        "fixable": fixable,
        "fixed_version": f"{version}-fix" if fixable else None,
        "epss": None,
        "kev": rng.random() < 0.01,
        "ptype": kind,
        "locations": [
            f"/usr/lib/{kind}/pkg{package}/f{rng.randint(0, 99)}" for _ in range(paths)
        ],
    }


def _add(rows: dict[tuple, Finding], new: Finding) -> None:
    rows[(new["vuln_id"], new["package_name"], new["package_version"])] = new


class Image:
    def __init__(self, rng: random.Random, number: int, findings: int = FINDINGS):
        self.number, self.running = number, True
        self.digest = f"sha256:{rng.getrandbits(256):064x}"
        self.ref = f"registry.example/app-{number % 211}:{1 + number // 211}"
        self.namespaces = [
            f"team-{n:02d}" for n in rng.sample(range(30), rng.choice([1, 1, 1, 2]))
        ]
        # a few images have many findings, and many images have few
        count = max(3, int(rng.lognormvariate(math.log(findings) - 0.32, 0.8)))
        trivy: dict[tuple, Finding] = {}
        for _ in range(count):
            _add(trivy, finding(rng))
        # Grype reports most of what Trivy reports, and some findings of its own
        grype = {k: v for k, v in trivy.items() if rng.random() < 0.85}
        for _ in range(int(count * 0.07)):
            _add(grype, finding(rng))
        self.rows = {"trivy": trivy, "grype": grype}

    def next_day(self, rng: random.Random) -> None:
        """About 0.3% of the findings go away, and about 0.5% are new."""
        for rows in self.rows.values():
            count = len(rows)
            for key in rng.sample(
                list(rows), min(count, int(count * 0.003 + rng.random()))
            ):
                del rows[key]
            for _ in range(int(count * 0.005 + rng.random())):
                _add(rows, finding(rng))


def envelope(
    cluster: str, scanner: str, image: Image, run: str, order: int, at: datetime
) -> dict[str, Any]:
    rows = list(image.rows[scanner].values())
    word = 1 + SCANNERS.index(scanner)
    counts = dict.fromkeys((s[3] for s in SEVERITIES.values()), 0)
    for row in rows:
        counts[SEVERITIES[row["severity_canonical"]][3]] += 1
    return {
        "schema_version": 5,
        "cluster_id": cluster,
        "scanner": scanner,
        "image_digest": image.digest,
        "image_ref": image.ref,
        "namespaces": image.namespaces,
        "replicas": 1,
        "scan_run_id": run,
        "scan_order": order,
        "last_seen_at": at.isoformat(),
        "scanner_version": "nightly",
        "scanner_db_version": f"{at:%Y%m%d}",
        "scanner_db_built": (at - timedelta(hours=3)).isoformat(),
        "effective_config": {
            "tuning": bench._tuning(scanner),
            "scope": {
                "include_namespaces": [],
                "ignore_namespaces": [],
                "exclude_images": [],
                "ignore_kinds": [],
            },
        },
        "counts": {
            **counts,
            "total": len(rows),
            "fixable": sum(r["fixable"] for r in rows),
        },
        "findings": [
            {
                **row,
                "severity": SEVERITIES[row["severity_canonical"]][word],
                "kev": row["kev"] and scanner == "grype",  # Trivy does not report it
            }
            for row in rows
        ],
    }


async def send(http: httpx.AsyncClient, path: str, token: str, body: Any = None) -> Any:
    """One request of a scanner. When the backend is busy, it waits and sends again."""
    wait = 0
    while True:
        r = await http.post(
            path, json=body, headers={"authorization": f"Bearer {token}"}
        )
        if r.status_code < 400:
            return r.json()
        if r.status_code not in (429, 503) or wait == 8:
            raise RuntimeError(f"{path}: {r.status_code} {r.text[:300]}")
        await asyncio.sleep(float(r.headers.get("retry-after", "1")) + wait)
        wait += 1


async def token_for(
    http: httpx.AsyncClient,
    session: dict[str, str],
    cluster: str,
    scanner: str,
    url: str = "",
) -> str:
    body = {"cluster_id": cluster, "scanner": scanner}
    r = await http.post(f"{url}/api/v1/admin/tokens", json=body, headers=session)
    r.raise_for_status()
    return r.json()["token"]


async def scan_cycle(
    http: httpx.AsyncClient,
    token: str,
    scanner: str,
    images: list[Image],
    at: datetime,
    at_one_time: asyncio.Semaphore,
) -> int:
    """One run of a scanner: it takes an order, pushes each image, then says that it is complete."""
    order = int((await send(http, "/api/v1/scan-runs", token))["scan_order"])
    run = f"{CLUSTER}-{scanner}-{at:%Y%m%dT%H%M}"

    async def push(image: Image) -> int:
        async with at_one_time:
            scanned = at + timedelta(seconds=image.number)
            body = envelope(CLUSTER, scanner, image, run, order, scanned)
            await send(http, "/api/v1/ingest/scan", token, body)
            return len(body["findings"])

    rows = sum(await asyncio.gather(*(push(image) for image in images)))
    done = {
        "scan_run_id": run,
        "expected_count": len(images),
        "started_at": at.isoformat(),
    }
    await send(http, "/api/v1/inventory-runs", token, done)
    return rows


async def set_clock(http: httpx.AsyncClient, clock: Path, want: datetime) -> None:
    back = max(0, int((datetime.now(UTC) - want).total_seconds()))
    clock.write_text(f"-{back}\n" if back else "+0\n")
    for _ in range(120):
        shown = parsedate_to_datetime((await http.get("/healthz")).headers["date"])
        if abs((shown - want).total_seconds()) < 120:
            return
        await asyncio.sleep(0.5)
    raise RuntimeError(f"the clock of the backend did not move to {want}")


async def triage(
    http: httpx.AsyncClient, session: dict[str, str], store: str, count: int
) -> int:
    """People work through the findings of the first pages, each finding on its own.

    Each write waits for the next refresh of the index. The seed makes the time between two of them
    shorter, so it ends earlier."""
    refresh = f"{store}/findings/_settings"
    r = await http.put(refresh, json={"index": {"refresh_interval": "100ms"}})
    r.raise_for_status()
    keys: list[str] = []
    cursor: str | None = None
    while len(keys) < count:
        params = {"cluster_id": CLUSTER, "size": "500"} | (
            {"cursor": cursor} if cursor else {}
        )
        r = await http.get("/api/v1/findings", params=params, headers=session)
        r.raise_for_status()
        keys += [row["finding_key"] for row in r.json()["data"]]
        cursor = r.json()["next_cursor"]
        if not cursor:
            break
    at_one_time = asyncio.Semaphore(50)

    async def one(number: int, key: str) -> None:
        patch = {"state": "acknowledged", "assignee": ("alice", "bob")[number % 2]}
        async with at_one_time:
            r = await http.patch(
                f"/api/v1/findings/{key}/triage", json=patch, headers=session
            )
        r.raise_for_status()

    await asyncio.gather(*(one(n, key) for n, key in enumerate(keys[:count])))
    r = await http.put(refresh, json={"index": {"refresh_interval": None}})
    r.raise_for_status()
    return len(keys[:count])


async def decision_and_refused_push(
    http: httpx.AsyncClient, session: dict[str, str], token: str, image: Image
) -> None:
    """One row for the reads of the decisions, and one for the reads of the failed pushes."""
    params = {"cluster_id": CLUSTER, "size": "1"}
    r = await http.get("/api/v1/findings", params=params, headers=session)
    r.raise_for_status()
    decision = {
        "type": "risk_accepted",
        "cve_id": r.json()["data"][0]["cve_id"],
        "scope": {"namespaces": [], "images": []},
        "apply_both_scanners": True,
        "justification": "a test",
        "expiry": (datetime.now(UTC) + timedelta(days=90)).isoformat(),
        "cluster_id": CLUSTER,
    }
    r = await http.post("/api/v1/decisions", json=decision, headers=session)
    r.raise_for_status()
    # the backend refuses a scan that is ahead of its clock
    order = int((await send(http, "/api/v1/scan-runs", token))["scan_order"])
    ahead = datetime.now(UTC) + timedelta(days=1)
    r = await http.post(
        "/api/v1/ingest/scan",
        json=envelope(CLUSTER, "trivy", image, "refused", order, ahead),
        headers={"authorization": f"Bearer {token}"},
    )
    if r.status_code != 422:
        raise RuntimeError(f"a scan from the future got {r.status_code}, not 422")


async def main(url: str, clock: Path, store: str) -> None:
    scale = float(os.environ.get("NIGHTLY_SCALE", "1.0"))
    rng = random.Random(1457)
    images = [Image(rng, n) for n in range(max(1, int(IMAGES * scale)))]
    now, began = datetime.now(UTC), time.monotonic()
    first = (now - timedelta(days=DAYS - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    scans = rows = 0
    async with httpx.AsyncClient(base_url=url, timeout=300, limits=CONNECTIONS) as http:
        session = await bench._login(http)
        http.cookies.clear()
        tokens = {s: await token_for(http, session, CLUSTER, s) for s in SCANNERS}
        at_one_time = asyncio.Semaphore(8)
        for day in range(DAYS):
            for image in images:
                image.next_day(rng)
            for _ in range(int(NEW_IMAGES * scale / DAYS + rng.random())):
                rng.choice([i for i in images if i.running]).running = False
                images.append(Image(rng, len(images)))
            running = [i for i in images if i.running]
            for cycle in range(4):
                start = first + timedelta(
                    days=day, hours=6 * cycle, minutes=rng.randint(0, 30)
                )
                share = 1.0 if day == cycle == 0 else SCANS_EACH_DAY / 4
                parts = {
                    s: [i for i in running if rng.random() < share] for s in SCANNERS
                }
                # the last cycles of today are still in the future
                if day in NO_SCANS or start > now - timedelta(hours=1):
                    continue
                await set_clock(http, clock, start + timedelta(minutes=20))
                rows += sum(
                    await asyncio.gather(
                        *(
                            scan_cycle(http, tokens[s], s, parts[s], start, at_one_time)
                            for s in SCANNERS
                        )
                    )
                )
                scans += sum(map(len, parts.values()))
            if day == TRIAGE_DAY:
                await decision_and_refused_push(
                    http, session, tokens["trivy"], images[0]
                )
                began_triage = time.monotonic()
                done = await triage(http, session, store, max(1, int(TRIAGED * scale)))
                sys.stdout.write(
                    f"triage: {done} findings, {time.monotonic() - began_triage:.0f} s\n"
                )
            took = time.monotonic() - began
            line = {"day": day + 1, "scans": scans, "rows": rows, "seconds": int(took)}
            sys.stdout.write(json.dumps(line) + "\n")
            sys.stdout.flush()
        clock.write_text("+0\n")


if __name__ == "__main__":
    bench.BACKEND = sys.argv[1]
    asyncio.run(main(sys.argv[1], Path(sys.argv[2]), sys.argv[3]))
