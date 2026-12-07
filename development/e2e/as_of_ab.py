#!/usr/bin/env python3
"""The A/B test of the past-time reads (issue 1318).

Two backends run on one store: A on the code of `main`, B on the code of a branch. The rig sends
each case to A, then to B, as the admin, and compares the SHA-256 of the canonical JSON of the
two answers. An export case asks each side for a report at T and runs the drain from the working
copy of that side, then compares the bytes of the two files.

  python3 development/e2e/as_of_ab.py --a http://127.0.0.1:8011 --a-pid <pid> --a-log <file> \\
      --a-root <working copy of A> --b http://127.0.0.1:8012 --b-pid <pid> --b-log <file> \\
      --b-root <working copy of B> [--store http://127.0.0.1:9200] [--cluster <id>]... \\
      [--level core|full|all] [--max-times N] [--no-exports] [--resume <run folder>]

The two backends must use the same store and settings, with JAVV_SCHEDULER_ENABLED=false: a
backend with its schedules on runs the report drain itself, so it could build the export of the
other side. Each backend writes its log to its file. The rig reads the `past-time read` line of
each request there, by the `X-Request-ID` that it sends.

Settings: JAVV_AB_PASSWORD (the admin password, as for image-ab.sh). The shell that starts the
rig must also hold the settings of the backend (JAVV_OPENSEARCH_URL, JAVV_SECRET_KEY and the
others), because the drain of each side runs with them.

The cases (rulings Q7 and Q9 of issue 1318):
  core  at each scan time of each cluster, and 1 s before and after it: the first page, the
        facets, the groups by image, the top images, the new findings and the findings trend
  full  at the oldest, a middle and the latest scan time of each cluster: the page walk of each
        sort and order, the gone findings, each facet, each group, each filter alone with "is"
        and "is not", the saved views of the store, six filter sets of the rig, and the exports
        in each format

The run folder (development/e2e/logs/as-of-ab/<time>/) holds:
  cases.csv      one row for each case: the inputs, the two hashes, equal or not, the measures
  diffs/<n>.json the two answers of each case that is not equal
  report.md      the summary
  store.json     the document counts of the store at the start and at the end

The rig writes a row as soon as a case ends, so `--resume <run folder>` continues after a stop.
It exits 1 when a case is not equal, a request fails (no answer, or 5xx), or the store changed.
"""

import argparse
import csv
import hashlib
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Self

SORTS = ("severity_rank", "first_seen_at", "last_scan_at", "cvss")
FACETS = (
    "severity",
    "state",
    "scanner",
    "fixable",
    "kev",
    "disagree",
    "present",
    "ptype",
    "namespaces",
    "assignee",
    "image_repo",
    "tag",
    "overdue",
    "unassigned",
    "untagged",
)
CONTAINS = (
    "ptype",
    "image_repo",
    "tag",
)  # the lists with a value search at a past time
GROUPS = (
    "image_repo",
    "image_digest",
    "namespaces",
    "cve_id",
    "assignee",
    "app",
    "ptype",
)
BOOLS = ("kev", "fixable", "disagree", "present", "overdue", "unassigned", "untagged")
# each list filter of GET /api/v1/findings, with the row field that gives its value
LISTS = {
    "severity": "severity_canonical",
    "state": "state",
    "assignee": "assignee",
    "cve_id": "cve_id",
    "image_repo": "image_repo",
    "namespace": "namespaces",
    "ptype": "ptype",
    "package_name": "package_name",
    "tag": "tag",
}
EXPORTS = (
    ("csv", None),
    ("openvex", "trivy"),
    ("openvex", "grype"),
    ("cyclonedx", "trivy"),
    ("cyclonedx", "grype"),
)
# the history that a past-time read replays: a change of these counts fails the run
STORE_COUNTS = {
    "scan records": ("javv-scan-events-*", None),
    "history rows": ("javv-finding-occurrences-*", None),
    "image records": ("javv-images-*", None),
    "decisions": ("system-decisions", None),
    "finding rows of the audit log": (
        "system-audit-log-*",
        {"term": {"entity_type": "finding"}},
    ),
}
COLUMNS = [
    "case",
    "cluster",
    "as_of",
    "level",
    "read",
    "params",
    "requests",
    "status_a",
    "status_b",
    "hash_a",
    "hash_b",
    "equal",
    "ms_a",
    "ms_b",
    "cpu_ms_a",
    "cpu_ms_b",
    "peak_rss_mib_a",
    "peak_rss_mib_b",
    "os_queries_a",
    "os_queries_b",
    "os_query_ms_a",
    "os_query_ms_b",
    "reader_ms_a",
    "reader_ms_b",
    "history_ms_a",
    "history_ms_b",
]


# --- one backend -----------------------------------------------------------------------------


@dataclass
class Side:
    name: str
    base: str
    pid: int
    log: Path
    root: Path
    cookie: str = ""
    log_offset: int = 0

    def login(self) -> None:
        # the session cookie is Secure by default, and urllib keeps a Secure cookie off plain
        # http, so the rig sends it itself: the backends keep their default settings
        body = json.dumps(
            {"username": "admin", "password": os.environ["JAVV_AB_PASSWORD"]}
        )
        req = urllib.request.Request(
            f"{self.base}/auth/login",
            body.encode(),
            {"content-type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            cookies = r.headers.get_all("set-cookie") or []
        session = [c.split(";", 1)[0] for c in cookies if c.startswith("javv_session=")]
        if not session:
            raise SystemExit(f"backend {self.name}: the sign-in gave no session cookie")
        self.cookie = session[0]
        self.log_offset = self.log.stat().st_size

    def call(
        self,
        method: str,
        path: str,
        params: list[tuple[str, str]],
        rid: str,
        body: Any = None,
    ) -> tuple[int, bytes]:
        url = f"{self.base}{path}" + (
            f"?{urllib.parse.urlencode(params)}" if params else ""
        )
        data = json.dumps(body).encode() if body is not None else None
        headers = {"X-Request-ID": rid, "Cookie": self.cookie}
        if data is not None:
            headers["content-type"] = "application/json"
        req = urllib.request.Request(url, data, headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except (urllib.error.URLError, TimeoutError) as e:
            return 0, str(e).encode()

    def cpu_ms(self) -> float:
        # utime and stime, fields 14 and 15 of /proc/<pid>/stat, in clock ticks
        fields = Path(f"/proc/{self.pid}/stat").read_text().rsplit(")", 1)[1].split()
        return (int(fields[11]) + int(fields[12])) * 1000 / os.sysconf("SC_CLK_TCK")

    def rss_mib(self) -> float:
        for line in Path(f"/proc/{self.pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
        return 0.0

    def reader_lines(self, rid_prefix: str) -> list[dict[str, Any]]:
        """The `past-time read` lines that the backend wrote for the requests of one case."""
        with self.log.open("rb") as f:
            f.seek(self.log_offset)
            chunk = f.read()
        self.log_offset += len(chunk)
        lines = []
        for raw in chunk.splitlines():
            try:
                line = json.loads(raw)
            except ValueError:
                continue
            rid = str(line.get("request_id", ""))
            if line.get("event") == "past-time read" and rid.startswith(rid_prefix):
                lines.append(line)
        return lines

    def drain(self) -> int:
        """Runs the report drain of this side's code, as the scheduler would."""
        done = subprocess.run(
            ["uv", "run", "python", "-m", "backend.jobs.report_drain"],
            cwd=self.root / "backend",
            capture_output=True,
            timeout=3600,
            check=False,
        )
        return done.returncode


class Peak:
    """The largest VmRSS of a process while a case runs, read each 20 ms."""

    def __init__(self, side: Side) -> None:
        self.side, self.peak, self._stop = side, 0.0, threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.peak = max(self.peak, self.side.rss_mib())
            self._stop.wait(0.02)

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()
        self.peak = max(self.peak, self.side.rss_mib())


# --- the store -------------------------------------------------------------------------------


def store_get(store: str, path: str, body: Any = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{store}{path}",
        data,
        {"content-type": "application/json"},
        method="POST" if data else "GET",
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def search_stats(store: str) -> tuple[int, int]:
    """Shard query phases and their milliseconds, over the nodes of the store. These count the
    queries of each shard, not requests, and also count any other user of the store."""
    nodes = store_get(store, "/_nodes/stats/indices/search")["nodes"].values()
    s = [n["indices"]["search"] for n in nodes]
    return sum(x["query_total"] for x in s), sum(x["query_time_in_millis"] for x in s)


def store_counts(store: str) -> dict[str, int]:
    out = {}
    for name, (index, query) in STORE_COUNTS.items():
        body = {"query": query} if query else None
        path = f"/{index}/_count?ignore_unavailable=true"
        out[name] = (
            store_get(store, path, body)["count"]
            if body
            else store_get(store, path)["count"]
        )
    return out


def scan_times(store: str, cluster: str) -> list[datetime]:
    """Each distinct scan time of a cluster, from its scan records."""
    seen: set[str] = set()
    after: list[Any] | None = None
    while True:
        body: dict[str, Any] = {
            "size": 10_000,
            "_source": ["@timestamp"],
            "sort": [{"@timestamp": "asc"}, {"commit_key": "asc"}],
        }
        if after:
            body["search_after"] = after
        hits = store_get(store, f"/javv-scan-events-{cluster}-*/_search", body)["hits"][
            "hits"
        ]
        if not hits:
            break
        seen |= {h["_source"]["@timestamp"] for h in hits}
        after = hits[-1]["sort"]
    return sorted({_parse(v) for v in seen})


def clusters_of(store: str) -> list[str]:
    rows = store_get(store, "/_cat/indices/javv-scan-events-*?format=json&h=index")
    return sorted(
        {r["index"].removeprefix("javv-scan-events-").rsplit("-", 1)[0] for r in rows}
    )


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


# --- the cases -------------------------------------------------------------------------------


@dataclass
class Case:
    cluster: str
    as_of: datetime
    level: str
    read: str
    path: str
    params: list[tuple[str, str]] = field(default_factory=list)
    walk: bool = False  # follow `next_cursor` to the last page
    export: tuple[str, str | None] | None = None

    @property
    def key(self) -> str:
        p = json.dumps(self.params, separators=(",", ":"))
        return f"{self.cluster}|{self.as_of.isoformat()}|{self.read}|{p}"


def core_cases(cluster: str, t: datetime) -> list[Case]:
    c = lambda read, path, **kw: Case(cluster, t, "core", read, path, **kw)
    return [
        c("page", "/api/v1/findings"),
        c("facets", "/api/v1/findings/facets"),
        c(
            "groups image_repo",
            "/api/v1/findings/groups",
            params=[("by", "image_repo"), ("size", "500")],
            walk=True,
        ),
        c("top images", "/api/v1/findings/top-images"),
        c("new findings", "/api/v1/trends/new-findings"),
        c("findings trend", "/api/v1/trends/findings"),
    ]


OWN_SETS = [
    # six filter sets of two to four filters (ruling Q9); "<x>" takes a value of the rows at T
    [("severity", "critical"), ("severity", "high"), ("fixable", "true")],
    [("state", "open"), ("exclude_scanner", "grype"), ("untagged", "false")],
    [
        ("exclude_severity", "low"),
        ("exclude_severity", "negligible"),
        ("overdue", "true"),
    ],
    [("ptype", "<ptype>"), ("exclude_namespace", "kube-system"), ("fixable", "false")],
    [("image_repo", "<image_repo>"), ("severity", "medium"), ("unassigned", "true")],
    [
        ("q", "<q>"),
        ("exclude_state", "risk_accepted"),
        ("scanner", "trivy"),
        ("present", "true"),
    ],
]


def filter_sets(
    rows: list[dict[str, Any]], views: list[dict[str, Any]]
) -> list[tuple[str, list]]:
    """Each filter alone with a value that the rows at T hold, "is" and "is not"; then the six
    filter sets of the rig and the saved views."""

    def first(field_name: str) -> str | None:
        values = set()
        for r in rows:
            v = r.get(field_name)
            values |= {
                str(x)
                for x in (v if isinstance(v, list) else [v])
                if x not in (None, "")
            }
        return min(values) if values else None

    out: list[tuple[str, list]] = []
    for name, row_field in LISTS.items():
        value = first(row_field)
        if value is not None:
            out += [(f"{name}={value}", [(name, value)])]
            out += [(f"exclude_{name}={value}", [(f"exclude_{name}", value)])]
    for name in ("scanner", "image_digest"):
        value = first(name)
        if value is not None:
            out.append((f"{name}={value}", [(name, value)]))
    if first("scanner") is not None:
        out.append(
            (
                f"exclude_scanner={first('scanner')}",
                [("exclude_scanner", first("scanner"))],
            )
        )
    out += [(f"{b}={v}", [(b, v)]) for b in BOOLS for v in ("true", "false")]
    out += [("new_within_days=7", [("new_within_days", "7")])]
    out += [("new_within_seconds=3600", [("new_within_seconds", "3600")])]
    pkg = first("package_name")
    needle = pkg[1:4].upper() if pkg and len(pkg) >= 4 else None
    if needle:
        out.append((f"q={needle}", [("q", needle)]))
    fill = {
        "<ptype>": first("ptype"),
        "<image_repo>": first("image_repo"),
        "<q>": needle,
    }
    for i, filters in enumerate(OWN_SETS, 1):
        params = [(k, fill.get(v, v)) for k, v in filters]
        if all(v is not None for _, v in params):
            out.append((f"set {i}", params))
    for view in views:
        params = []
        for k, v in (view.get("preset") or {}).items():
            for one in v if isinstance(v, list) else [v]:
                if one is not None:
                    params.append(
                        (k, str(one).lower() if isinstance(one, bool) else str(one))
                    )
        out.append((f"view {view.get('name')}", params))
    return out


def full_cases(
    cluster: str,
    t: datetime,
    rows: list[dict[str, Any]],
    facets: dict[str, Any],
    views: list,
) -> list[Case]:
    c = lambda read, path, **kw: Case(cluster, t, "full", read, path, **kw)
    out = [
        c(
            f"walk {s} {o}",
            "/api/v1/findings",
            params=[("sort", s), ("order", o), ("size", "500")],
            walk=True,
        )
        for s in SORTS
        for o in ("asc", "desc")
    ]
    out.append(
        c(
            "walk gone",
            "/api/v1/findings",
            params=[("present", "false"), ("size", "500")],
            walk=True,
        )
    )
    out += [
        c(f"facets {f}", "/api/v1/findings/facets", params=[("fields", f)])
        for f in FACETS
    ]
    out.append(
        c(
            "facets all_filters",
            "/api/v1/findings/facets",
            params=[("all_filters", "true")],
        )
    )
    for f in CONTAINS:
        values = [
            str(b["key"])
            for b in facets.get("facets", {}).get(f, [])
            if len(str(b["key"])) >= 4
        ]
        if values:
            needle = values[0][1:4]
            out.append(
                c(
                    f"facets {f} contains",
                    "/api/v1/findings/facets",
                    params=[("fields", f), ("contains", needle)],
                )
            )
    out += [
        c(
            f"groups {g}",
            "/api/v1/findings/groups",
            params=[("by", g), ("size", "500")],
            walk=True,
        )
        for g in GROUPS
    ]
    for name, params in filter_sets(rows, views):
        out += [
            c(f"page {name}", "/api/v1/findings", params=params),
            c(f"facets {name}", "/api/v1/findings/facets", params=params),
            c(f"new findings {name}", "/api/v1/trends/new-findings", params=params),
        ]
    out += [
        c(f"export {f} {s or 'all'}", "/api/v1/reports", export=(f, s))
        for f, s in EXPORTS
    ]
    return out


# --- one case on one side --------------------------------------------------------------------


def canonical(status: int, raw: bytes) -> bytes:
    try:
        body: Any = json.loads(raw)
    except ValueError:
        body = raw.decode(errors="replace")
    if isinstance(body, dict):
        # an error answer echoes the X-Request-ID, and the rig sends each side its own
        body.pop("request_id", None)
    return json.dumps([status, body], sort_keys=True, separators=(",", ":")).encode()


def stable_export(raw: bytes) -> bytes:
    """An export file without the time of the export: a VEX file holds it in `timestamp`, and
    OpenVEX also in its `@id`. The rig replaces that one value everywhere in the file."""
    try:
        doc = json.loads(raw)
    except ValueError:
        return raw  # CSV: no time of the export in the file
    stamp = doc.get("timestamp") or (doc.get("metadata") or {}).get("timestamp")
    return raw.replace(stamp.encode(), b"<export time>") if stamp else raw


def run_side(side: Side, case: Case, n: int) -> dict[str, Any]:
    rid = f"ab-{n}-{side.name}-"
    base = [("cluster_id", case.cluster), ("as_of", case.as_of.isoformat())]
    q0, qms0 = search_stats(STORE)
    cpu0, started = side.cpu_ms(), time.monotonic()
    answers, statuses, requests = [], [], 0
    with Peak(side) as peak:
        if case.export:
            status, payload = export(side, case, rid)
            statuses.append(status)
            answers.append(payload)
            requests += 1
        else:
            cursor = None
            while True:
                params = base + case.params + ([("cursor", cursor)] if cursor else [])
                status, raw = side.call("GET", case.path, params, f"{rid}{requests}")
                requests += 1
                statuses.append(status)
                answers.append(canonical(status, raw))
                cursor = (
                    json.loads(raw).get("next_cursor")
                    if case.walk and status == 200
                    else None
                )
                if not cursor:
                    break
    ms = (time.monotonic() - started) * 1000
    cpu = side.cpu_ms() - cpu0
    q1, qms1 = search_stats(STORE)
    lines = side.reader_lines(rid)
    joined = b"\n".join(answers)
    return {
        "status": max(statuses),
        "fail": any(s == 0 or s >= 500 for s in statuses),
        "hash": hashlib.sha256(joined).hexdigest(),
        "answer": joined,
        "requests": requests,
        "ms": round(ms, 1),
        "cpu_ms": round(cpu, 1),
        "peak_rss_mib": round(peak.peak, 1),
        "os_queries": q1 - q0,
        "os_query_ms": qms1 - qms0,
        "reader_ms": round(sum(x.get("total_ms", 0) for x in lines), 1),
        "history_ms": round(sum(x.get("history_ms", 0) for x in lines), 1),
    }


def export(side: Side, case: Case, rid: str) -> tuple[int, bytes]:
    """A report at T on this side: enqueue, run this side's drain, read the status, download."""
    assert case.export is not None
    fmt, scanner = case.export
    params: dict[str, Any] = {"format": fmt} | ({"scanner": scanner} if scanner else {})
    body = {
        "kind": "export",
        "cluster_id": case.cluster,
        "run_mode": "now",
        "params": params,
        "as_of_t": case.as_of.isoformat(),
    }
    status, raw = side.call("POST", "/api/v1/reports", [], f"{rid}enqueue", body)
    if status != 201:
        return status, canonical(status, raw)
    report_id = json.loads(raw)["report_id"]
    if side.drain() != 0:
        return 0, b"drain failed"
    status, raw = side.call("GET", f"/api/v1/reports/{report_id}", [], f"{rid}status")
    doc = json.loads(raw) if status == 200 else {}
    if doc.get("status") != "done":
        return status if status != 200 else 0, canonical(status, raw)
    token = doc["download_token"]
    status, raw = side.call(
        "GET",
        f"/api/v1/reports/{report_id}/download",
        [("token", token)],
        f"{rid}download",
    )
    return status, stable_export(raw) if status == 200 else canonical(status, raw)


# --- the run ---------------------------------------------------------------------------------

STORE = "http://127.0.0.1:9200"


def times_of(
    scans: list[datetime], level: str, max_times: int | None
) -> list[tuple[str, datetime]]:
    out: list[tuple[str, datetime]] = []
    if level in ("core", "all"):
        grid = sorted(
            {
                t + d
                for t in scans
                for d in (timedelta(seconds=-1), timedelta(0), timedelta(seconds=1))
            }
        )
        out += [("core", t) for t in grid[:max_times]]
    if level in ("full", "all") and scans:
        picks = sorted({scans[0], scans[len(scans) // 2], scans[-1]})
        out += [("full", t) for t in picks[:max_times]]
    return out


def main() -> int:
    global STORE
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    for s in ("a", "b"):
        ap.add_argument(
            f"--{s}", required=True, help=f"the base URL of backend {s.upper()}"
        )
        ap.add_argument(f"--{s}-pid", type=int, required=True)
        ap.add_argument(f"--{s}-log", type=Path, required=True)
        ap.add_argument(f"--{s}-root", type=Path, required=True)
    ap.add_argument("--store", default=STORE)
    ap.add_argument(
        "--cluster", action="append", help="default: each cluster with scan records"
    )
    ap.add_argument("--level", choices=("core", "full", "all"), default="all")
    ap.add_argument(
        "--max-times", type=int, help="at most N times of each level and cluster"
    )
    ap.add_argument("--no-exports", action="store_true")
    ap.add_argument("--resume", type=Path)
    args = ap.parse_args()
    STORE = args.store

    a = Side("a", args.a, args.a_pid, args.a_log, args.a_root)
    b = Side("b", args.b, args.b_pid, args.b_log, args.b_root)
    for side in (a, b):
        side.login()
        status, raw = side.call(
            "GET", "/api/v1/admin/jobs", [], f"ab-check-{side.name}"
        )
        if status != 200 or json.loads(raw)["scheduler"]["enabled"]:
            sys.stderr.write(
                f"backend {side.name}: the scheduler must be off (status {status})\n"
            )
            return 2

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = args.resume or Path(__file__).parent / "logs" / "as-of-ab" / stamp
    (out / "diffs").mkdir(parents=True, exist_ok=True)
    csv_path = out / "cases.csv"
    done: set[str] = set()
    if csv_path.exists():
        with csv_path.open() as f:
            done = {
                f"{r['cluster']}|{r['as_of']}|{r['read']}|{r['params']}"
                for r in csv.DictReader(f)
            }
    store_file = out / "store.json"
    counts = json.loads(store_file.read_text()) if store_file.exists() else {}
    counts.setdefault("start", store_counts(STORE))
    store_file.write_text(json.dumps(counts, indent=2))

    views_status, views_raw = a.call("GET", "/api/v1/views", [], "ab-views")
    views = json.loads(views_raw).get("views", []) if views_status == 200 else []
    new_file = not csv_path.exists()
    n = len(done)
    with csv_path.open("a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        if new_file:
            writer.writeheader()
        for cluster in args.cluster or clusters_of(STORE):
            for level, t in times_of(
                scan_times(STORE, cluster), args.level, args.max_times
            ):
                if level == "core":
                    cases = core_cases(cluster, t)
                else:
                    # the values of the filters come from A, the reference, at that time
                    base = [
                        ("cluster_id", cluster),
                        ("as_of", t.isoformat()),
                        ("size", "500"),
                    ]
                    _, page = a.call("GET", "/api/v1/findings", base, "ab-values-page")
                    _, fac = a.call(
                        "GET", "/api/v1/findings/facets", base[:2], "ab-values-facets"
                    )
                    rows = json.loads(page).get("data", [])
                    cases = full_cases(cluster, t, rows, json.loads(fac), views)
                    if args.no_exports:
                        cases = [c for c in cases if c.export is None]
                for case in cases:
                    if case.key in done:
                        continue
                    n += 1
                    ra, rb = run_side(a, case, n), run_side(b, case, n)
                    equal = ra["hash"] == rb["hash"]
                    if not equal:
                        (out / "diffs" / f"{n}.json").write_text(
                            json.dumps(
                                {
                                    "case": case.key,
                                    "a": ra["answer"].decode(errors="replace"),
                                    "b": rb["answer"].decode(errors="replace"),
                                },
                                indent=1,
                            )
                        )
                    row = {
                        "case": n,
                        "cluster": case.cluster,
                        "as_of": case.as_of.isoformat(),
                        "level": case.level,
                        "read": case.read,
                        "params": json.dumps(case.params, separators=(",", ":")),
                        "requests": ra["requests"],
                        "equal": equal,
                        "status_a": ra["status"]
                        if not ra["fail"]
                        else f"FAIL {ra['status']}",
                        "status_b": rb["status"]
                        if not rb["fail"]
                        else f"FAIL {rb['status']}",
                    }
                    for k in (
                        "hash",
                        "ms",
                        "cpu_ms",
                        "peak_rss_mib",
                        "os_queries",
                        "os_query_ms",
                        "reader_ms",
                        "history_ms",
                    ):
                        row[f"{k}_a"], row[f"{k}_b"] = ra[k], rb[k]
                    writer.writerow(row)
                    f.flush()

    counts["end"] = store_counts(STORE)
    store_file.write_text(json.dumps(counts, indent=2))
    return report(out, counts)


def _median(rows: list[dict[str, str]], column: str) -> int:
    return round(statistics.median(float(r[column]) for r in rows))


def report(out: Path, counts: dict[str, Any]) -> int:
    with (out / "cases.csv").open() as f:
        rows = list(csv.DictReader(f))
    unequal = [r for r in rows if r["equal"] != "True"]
    failed = [
        r
        for r in rows
        if r["status_a"].startswith("FAIL") or r["status_b"].startswith("FAIL")
    ]
    changed = counts["start"] != counts["end"]
    lines = [
        "# The A/B test of the past-time reads",
        "",
        f"- Cases: {len(rows)}. Equal: {len(rows) - len(unequal)}. Not equal: {len(unequal)}.",
        f"- Failed requests (no answer or 5xx): {len(failed)}.",
        f"- The store {'CHANGED' if changed else 'did not change'} during the run:",
        f"  start {counts['start']}, end {counts['end']}.",
        "",
        "CPU comes from `/proc/<pid>/stat` in clock ticks of 10 ms.",
        "",
        "| Read | Cases | A median ms | B median ms | A median CPU ms | B median CPU ms |",
        "|---|---|---|---|---|---|",
    ]
    by_read: dict[str, list[dict[str, str]]] = {}
    for r in rows:
        key = r["read"] if r["level"] == "core" else r["read"].split(" ")[0]
        by_read.setdefault(key, []).append(r)
    for read, rs in sorted(by_read.items()):
        lines.append(
            f"| {read} | {len(rs)} | {_median(rs, 'ms_a')} | {_median(rs, 'ms_b')} | "
            f"{_median(rs, 'cpu_ms_a')} | {_median(rs, 'cpu_ms_b')} |"
        )
    if unequal:
        lines += ["", "## Cases that are not equal", ""]
        lines += [
            f"- case {r['case']}: {r['cluster']} {r['as_of']} {r['read']} {r['params']}"
            for r in unequal
        ]
    (out / "report.md").write_text("\n".join(lines) + "\n")
    sys.stdout.write(f"{out / 'report.md'}\n")
    return 1 if unequal or failed or changed else 0


if __name__ == "__main__":
    sys.exit(main())
