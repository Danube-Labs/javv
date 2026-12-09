# JAVV end-to-end smoke — results (2026-07-05)

Level-2 smoke: **real Trivy + Grype scanners run as host processes against the k3d `alpha`
cluster, pushing to a locally-running backend + fresh OpenSearch.** No CronJobs / Helm (that
packaging is deferred to M10). This is risk-register #134's ingest smoke.

Environment: OpenSearch 3.7.0 (docker, wiped fresh), backend on `localhost:8000`
(`JAVV_ENV=dev`), k3d `alpha`, trivy + grype on PATH. Bootstrap admin `admin` / `smoke-admin-pw`
(rotated to `smoke-admin-rotated-pw` on first login).

Per-component logs live in `./logs/` (gitignored): `backend.log`, `scanner-trivy.log`,
`scanner-grype.log`, `jobs.log`, `cluster.log`, `opensearch.log`.

---

## Workloads scanned

Empty scan-scope = **scan everything running**, so all 9 distinct image digests cluster-wide were
scanned (our 4 `javv-smoke` targets + 5 kube-system system images). The `javv-smoke` targets:

| Deployment | Image | Pods | Distinct digest |
|---|---|---|---|
| vuln-nginx | **nginx:1.21.6** | 3 | `sha256:2bcabc…` |
| nginx-second | **nginx:1.23.4** | 1 | `sha256:f5747a…` |
| vuln-python | python:3.9.16-slim | 1 | `sha256:5cde4e…` |
| vuln-alpine | alpine:3.14 | 1 | `sha256:0f2d5c…` |

The two nginx tags were the point of this run — see the tag-comparison result below.

---

## What worked ✅

1. **Fresh bootstrap** — backend startup created all 12 indices + 4 roles + seeded the admin,
   idempotently, MAPPING_VERSION 7 (`backend.log`, "bootstrap complete").
2. **Auth lifecycle** — login → forced `must_change` password rotation → server-side session
   cookie → `/auth/me` shows `must_change:false`, capabilities `["*"]`.
3. **Two nginx tags behave as distinct targets** (the thing you asked to see):
   - nginx:1.21.6 (older): **trivy 759 / grype 745**
   - nginx:1.23.4 (newer): **trivy 634 / grype 620**
   - ~120 fewer findings on the newer tag — real CVE reduction between tags, tracked per-digest,
     never collapsed across tags.
4. **Digest-dedup (D30)** — nginx:1.21.6's 3 pods collapsed to **1 scan / 1 image doc with
   `replicas: 3`**. N pods → 1 scan, as designed.
5. **Both scanners delivered all 9 images, 0 dead-lettered** — Trivy and Grype cycles clean.
6. **Per-scanner separation is sacred** — totals are reported separately (trivy 2064 /
   grype 2168), never summed or merged.
7. **Per-image count disagreement (D5b, `count_delta`)** — populated on every image both scanners
   hit. Most striking: **alpine 3.14 → trivy 0 vs grype 73 (`count_delta -73`)** (see caveat #4).
8. **Per-finding severity disagreement (D5a, `disagree` flag)** — 701 findings flagged on *each*
   scanner's side, symmetric, as designed.
9. **Server-stamped `ingested_at` (task F)** — present on every scan-event and distinct from the
   client `@timestamp` (e.g. `ingested_at 07:50:24` vs `@timestamp 07:50:07`), which is what makes
   retention safe against a backdated scanner clock.
10. **Idempotency / re-scan (watermark CAS)** — a **second** Trivy cycle left the findings count
    unchanged (2064 → 2064, updated in place by `finding_key`, no duplicates) while `scan_order`
    advanced monotonically **1 → 2**. Each cycle is its own catalog commit (distinct `commit_key`).
11. **Background jobs** — `staleness` and `lifecycle` sweeps both ran with **0 errors**
    (0 staled / 0 rolled / 0 dropped — correct for fresh, tiny indices).
12. **Logging** — structured JSON per event with a `request_id` correlator; the redaction
    processor masks token/secret/password keys and scrubs `Bearer …`. Example ingest line:
    ```json
    {"scan_run_id":"b24a93…","findings":0,"event":"ingest committed",
     "request_id":"9eb3a1c1…","cluster_id":"fcbcbe84…","scanner":"trivy",
     "level":"info","timestamp":"2026-07-05T07:50:22.506991Z"}
    ```

---

## What didn't work / quirks worth noting ⚠️

1. **Redaction is over-broad on field *names*.** At bootstrap the log line for created indices
   rendered `"system-tokens": "[REDACTED]"` — the redactor masks any key containing `token`, so it
   masked the *index name* (a non-secret). Fails safe (never leaks), but it's noisy and can hide
   harmless values. Candidate follow-up: tighten `_SENSITIVE_KEY` or redact by value shape, not key
   substring. (`backend/src/backend/core/logging.py:16`)
2. **`image` docs have no `image_ref` field.** The tag is stored split as `image_repo` + `tag`
   (e.g. `nginx` + `1.21.6`), not as a combined `image_ref`. Anything on the FE expecting
   `image_ref` will get null — align the M9x image views to `image_repo`/`tag`.
3. **Empty scope scans the whole cluster.** With no scan-scope configured, the scanner enumerated
   kube-system system images too (traefik, coredns, metrics-server, local-path, pause). Expected
   (empty scope = scan everything), but if you want to smoke *only* `javv-smoke`, set a namespace
   scan-scope first.
4. **Trivy reported 0 findings on alpine:3.14** (grype found 73). Not a pipeline failure — both
   scanned the digest (the catalog has a trivy scan-event with `total=0`) — but alpine 3.14 is EOL
   and Trivy may skip an EOL secdb. Verify before reading `trivy 0` as "clean". This is exactly the
   cross-scanner divergence the disagreement flags exist to surface.
5. **Present=false reconcile was NOT exercised.** The second cycle scanned an unchanged cluster, so
   nothing flipped `present=false`. To see a real fixed-CVE tombstone, redeploy a workload at a
   patched tag and re-scan — left for a future run.

---

## Reproduce

`./smoke.sh` in this directory (assumes OpenSearch + k3d `alpha` + backend are up; see the header
of the script). It re-runs the workload deploy → token mint → both scan cycles → verification and
refreshes these logs. The manual first pass that produced this file matched the script step-for-step.

---

# Second run — 2026-07-05 (post-#159 logging + the #158 reconcile phase)

Fresh wipe, same workloads. Everything from run 1 reproduced identically (same per-scanner counts:
trivy 2064 / grype 2168; same two-nginx-tag split; jobs 0 errors). New in this run:

## Reconcile / tombstone phase (#158) ✅ — the previously-unexercised path

Reconcile-on-commit is **per-digest**, so the flip needs the *same* digest re-scanned reporting
fewer findings — `JAVV_TRIVY_SEVERITIES=CRITICAL` does exactly that (mirrors a vuln-DB update
dropping findings for an unchanged image). Measured:

| Step | present=true | present=false |
|---|---|---|
| baseline (full cycle) | 2064 | 0 |
| CRITICAL-only cycle | 59 | **2005 — all 2005 with `resolved_at`** |
| full cycle again | **2064 (exact restore)** | 0 |

Also documented (not asserted): a **disappeared image is deliberately NOT reconciled** — a new tag
is a new digest; the old digest keeps `present=true` until the **staleness sweep** (D20) owns it.
The original #158 text got this wrong; corrected on the issue.

## The new logging (#159), live

- `scanner-trivy.log` / `scanner-grype.log`: JSON per-image progress —
  `{"event":"scanning image","position":"3/9",…}` → `{"event":"scan done","findings":759,
  "duration_s":12.4,…}` → `{"event":"cycle complete","scanned":9,"delivered":9,…}` — every line
  carrying `scanner`/`cluster_id`/`scan_run_id`/`scan_order`.
- `backend.log`: one JSON stream (uvicorn access lines bridged too); `bootstrap complete` now
  lists index names unredacted; `ingest committed` per envelope with `request_id`.
- `backend-debug.log` (`JAVV_LOG_LEVEL=debug`): **every OpenSearch touch** —
  `POST http://localhost:9200/findings/_bulk [status:200 request:0.04s]` — plus the ingest
  sub-step seeds (`ingest: findings merged`, `ingest: findings reconciled absent`).
- The script now **asserts** log content (parseable `ingest committed` JSON, per-image progress
  lines) so a silent logging regression fails the smoke.

## New findings from this run (both fixed in the #158 PR)

1. 🔴 **Backend pytest bricks the dev admin.** The task-D last-admin-guard test disabled every
   other `role=admin` user in the *shared* `system-users` index via update_by_query and never
   restored them — the real bootstrap `admin` stayed `disabled:true` (no audit row: it was a
   direct doc write, not the API — the journal proved this in one query). Any full pytest run
   against the dev OpenSearch would break a subsequent smoke/login. **Fixed**: the test snapshots
   the ids it disables and restores them in a `finally`.
2. 🟠 **`JAVV_LOG_LEVEL=debug` dumped full OpenSearch request/response bodies** through the
   `opensearch` logger's own DEBUG lines — one scan cycle → a 6.3 MB backend log, and bodies are
   exactly what the `opensearchpy.trace` ban exists for. **Fixed** in javv-common: that logger is
   capped at INFO (per-request lines, no bodies) even at debug; pinned by test. Same cycle now
   logs 50 KB.

---

# #249 M0→M8 gate run (2026-07-08)

Full gate before M9: real-scanner smoke (extended to M8 + D46), the new `loadbreak.py`
robustness rig, both perf benches, and the full pytest suite — all against a wiped-fresh store
(OpenSearch 3.7.0, backend `JAVV_ENV=dev`, k3d `alpha`, post-#278 scanner binaries).

## Results — all green

| Component | Result | Real data it asserted on |
|---|---|---|
| `smoke.sh` (M0→M8 + D46) | ✅ green | trivy=2080 / grype=2211 findings; disagree=1426; as-of reconstructs present=2080 vs now=59; SLA overdue 100/100 under a 1-day policy; ptype facet = os,deb,go-module,gobinary,apk,python…; CSV severities = CRITICAL/HIGH/MEDIUM/LOW/UNKNOWN |
| `loadbreak.py` (all phases) | ✅ green | LOAD 5000 envelopes / 8000 HTTP attempts (retries incl.) → 4400 accepted (88%), 600 shed after 6-attempt backoff, 3600 attempt-level 429s, **0×5xx**; CAPTURE 25 endpoints, 0 D46 vocab leaks (quiet + under load); BREAK all abuse cases pass incl. D40 stale-replay → present=1; LIFECYCLE bootstrap idempotent @ MAPPING_VERSION 15; INVARIANTS PIT/as-of/metrics/secret all pass |
| `bench_refresh.py` | ✅ | per-envelope refresh 10.7–12.4 ms — matches the #117 baseline, no regression |
| `bench_read.py` | ✅ | reads under write contention p50 29 ms / p95 90 ms / p99 110 ms, **no 5xx** |
| full pytest (645 tests) | ✅ green | non-serial + serial, both exit 0, zero failures |

## Findings from this run — all were TEST bugs; the product was verified correct each time

The smoke's read/report section (#222) and the new M8/D46 sections had bit-rotted / been written
against assumptions that didn't hold on the real corpus. Each failure was investigated product-side
BEFORE touching the assertion; none masked a product defect.

**smoke.sh:**
1. decision revoke asserted `.revoked` — that field is on the *edit* endpoint; revoke returns `{decision:{revoked_at}}`. Product revokes correctly.
2. SLA read-back compared `="1"` — `critical_days` is a float, reads back `1.0`. Now a numeric `jq ==` compare.
3. `trends/findings` asserted `.series` — that endpoint returns `{new,resolved}` (scans-only has `.series`). Strengthened to require non-empty series.
4. as-of counted page rows with a `<100` corpus guard — real corpus is 2080. Now uses server-side `.total.value`; the check is *stricter* (exact 2080 match).
5. `ingest committed` log line check used `| head -1` under `pipefail` → SIGPIPE race once the log grows. Now `grep -m1`. (Product logs cluster_id on every line — verified.)
6. CSV D46 check matched a quoted `"severity"` header — the header is bare `severity`; the check found its own bug. Also rewrote the `grep -q && fail` pipeline (an early-closing grep could SIGPIPE `sort` and silently miss a real violation).
7. PIT-leak asserted `==0` immediately — but the smoke deliberately opens abandoned first-page cursors whose PITs linger till keep_alive (inherent to pagination). Proved completed reads (contributors/facets/CSV) leak 0 PITs; the check now asserts *completed reads add no PIT*.

**loadbreak.py:**
8. `no_auth` sent `headers={}` through `headers or auth` — `{}` is Python-falsy → resent the token. True no-auth → 401 (verified). Helper now distinguishes `None` from `{}`.
9. scope tests used an uppercase cluster_id / a trivy body with scanner flipped → both 422 on validation *before* the 403 scope check. With valid-shape inputs both correctly 403.
10. D40 ordering replay ran on a load-hammered token (setup pushes 429'd) and built a `shrunk` envelope with inconsistent counts (422). On a fresh token with consistent counts: stale replay → present=1 (watermark held).
11. LOAD classified persistent-429 (correct load-shedding) as a hard failure. Reclassified: fail only on 5xx / non-2xx-non-429 / no-accepts; shed is reported, not fatal.
12. (post-run review) LOAD's summary labeled ATTEMPT counts as envelope counts — "8000 envelopes, 3600 shed" was really 5000 envelopes / 8000 HTTP attempts, with 3600 attempt-level 429s and only 600 envelopes actually shed (each of those after 6 backoff attempts; the other 429s belonged to envelopes that retried and landed). Reporting fixed (`envelopes_sent` vs `http_attempts`); verdict logic was unaffected. The shed itself is arithmetic, not a bug: 20 tokens pushed 250 envelopes each in ~108 s (~139/min demand) against the 120/min/token limiter — no in-window retry can beat a rate limit; the real scanner's next CronJob cycle (D30 rescans everything) is the system-level retry.

Bench idempotency note (pre-existing, not blocking): `bench_read.py` rotates its reader passwords on
first run (must_change), so a second run on the same store can't re-login — run it against a fresh store.

---

# #520 slice 1 — negation, absence and the newer exports (2026-08-02)

First **fully green** smoke on this store since the dev heap was raised to 1 GB (#529). The run
proved the new **phase 8e** and, incidentally, that the rig itself had been unreliable: see
"Findings" below — two of the three defects that surfaced today were masked by the one in front.

## Results — all green

| Component | Result | Real data it asserted on |
|---|---|---|
| `smoke.sh` (all 16 phases) | ✅ green | trivy=22869 / grype=10978 findings; disagree=5859; reconcile CRITICAL-only cycle 22794 → present 472 / absent 22397, full cycle restores **exactly** 22794; CSV rows 22794 == present trivy findings; completed reads leaked 0 PITs |
| — phase 8e negation | ✅ | `exclude_severity=medium` narrows the trivy lens **22794 → 9817**, and no returned row carries `severity_canonical: "medium"`; include+exclude on one field → **422** |
| — phase 8e `package_name` | ✅ | `libmagickwand-6.q16-6` filters to its own rows only |
| — phase 8e absence | ✅ | `unassigned` true+false partitions the lens; excluding a name nobody holds removes **nothing** (pure `must_not`) while `unassigned=true` drops the newly-assigned row; a cleared assignee reads unassigned again (the `""` guard) |
| — phase 8e exports | ✅ | contributors + approvals CSV headers well-formed, sanitizer clean; approvals CSV carries the **whole lens** — 5 rows == server-side `.total` |
| — phase 8e fleet audit | ✅ | `action=login` rows visible under a cluster-scoped read, all `action == "login"`, at least one with `cluster_id: null` |

## Findings from this run

**1. The approvals assertion read the wrong key — caught by its own gate.** It compared the CSV
against `jq '.data | length'`, but that route returns rows under `approvals` with `total` already
unwrapped (`decisions.py:195-198`). jq yields `null` for a missing key and `null | length` is **0**,
so it compared 0 against a real 5 and failed. **The product was correct throughout.** The replacement
compares against the server-side `.total` — stricter, since the export carries the whole lens rather
than a page — and adds a non-vacuous guard. The wider envelope split is recorded as **#530**; it is a
documentation gap, not a standards violation (`api-design.md:33` governs the *cursor* case only).

This is the failure mode worth remembering: a wrong key is **silent and self-consistent**, and would
have *passed* on any corpus holding 0 approvals.

**2. `smoke.sh:266`'s CSV formula-injection check had been incapable of failing** (`| grep -q … &&
fail` — grep exits early, the writer SIGPIPEs, `pipefail` promotes 141, `&& fail` never runs). Fixed
in this slice, deliberately rather than in its own PR.

**3. Correction to #526 §2 — the threshold is NOT the 64 KiB pipe buffer.** The sibling instance
(fixed in #528) fired at **49 KB**, under the buffer, because the match sat ~2 KB in — inside the
writer's first stdio chunk, so grep exited long before the writer finished. The real condition is
*whether the reader exits before the writer finishes*, which depends on match **position** as much as
size. #526 §2's conclusion that `smoke-two-cluster.sh:123/:134` "fire correctly today" needs
re-deriving on that basis.

**4. Instrument note.** `grep` invoked from an agent shell may be a wrapper (ugrep) rather than the
GNU `grep` a *script* gets — shell functions do not propagate into scripts. ugrep does not exit early
the same way and **cannot reproduce** the SIGPIPE class at all. Verify bash pipeline behaviour with
`/usr/bin/grep` named explicitly.

---

# #520 slice 2 — the jobs HTTP door and the system-jobs lease (2026-08-03)

Adds section **7b**. Section 7 has always run the sweeps as CLI modules; the HTTP trigger, its
dry-run and the lease both doors contend for were unexercised.

## Results — all green

| Component | Result | Real data it asserted on |
|---|---|---|
| `smoke.sh` (all phases) | ✅ green | trivy=22869 / grype=10978; disagree=5859; reconcile restores **exactly** 22794; CSV rows 22794 == present trivy findings |
| — 7b HTTP trigger | ✅ | unknown kind → **404**; `dry_run` on `staleness_sweep` → **422**; lifecycle dry-run → **200 inline** with the sorted index list **byte-identical** before and after (it dropped nothing) |
| — 7b lease | ✅ | live heartbeat → `stale:false` + trigger **409**; heartbeat backdated 2h → `stale:true` + trigger **202**; the reclaimed run waited out to `done`, and the seeded `attempt_id` is gone (the lease genuinely changed hands) |

## Notes from this run

**1. The reclaim probe deliberately uses `staleness_sweep`, never `lifecycle_sweep`.** A reclaim
*succeeds*, so the job then really runs — on lifecycle that is `can_drop_index` dropping whole
indices, which would break the smoke's idempotency. `lifecycle_sweep` is used only for the dry-run,
where it is safe by construction and proved so by diffing the index list across it.

**2. The phase waits for the reclaimed run to finalize.** The trigger backgrounds the work
(`admin_jobs.py:147`) and returns 202 immediately; exiting straight after would leave a held lease
for the next run to inherit.

**3. The stale heartbeat is backdated 2 hours, not pinned to `report_lease_ttl_seconds`.** Pinning it
to the knob would let an operator retuning that value silently turn the assertion vacuous.

**4. This phase contains the rig's one sanctioned direct store write** — seeding the lease doc.
There is no API that parks a lease in a held state without actually running a job, and the kind whose
real run is destructive is precisely the one whose lease matters most. Operator-ruled (option a on
issue 520), marked in-place, and superseded in-phase by the reclaim.

**5. `GET /api/v1/admin/jobs` returns `{"jobs": […]}`** — a named-key envelope, not `data`. Noted in
the assertion itself; the wider split is issue 530.

---

# #520 slice 3 gate run (2026-08-03) — client-events beacon section (6c)

Full smoke, exit 0, zero FAIL lines. Corpus: trivy=22869 / grype=10978, disagree=5859; the
reconcile phase restored its 22794 baseline exactly; PIT-leak zero (before=5 after=5).

New section 6c, all green on first gated run:

- valid batch → **204**, and the tagged line lands in `backend.log` as `client.<name>` — the
  namespace property observed, not assumed.
- the probe **forges `username` and `client_event` in its payload**: the server's own attribution
  survives at the top level (`username: admin`, `client_event: true`) while both forged keys stay
  nested under `fields` — nesting-never-splatting proved by reading the actual line.
- oversized value (600 chars vs the 512 cap) → **422 and no line at all** in the stream.
- `level: info` → **422** (unrepresentable in the schema, not filtered in a branch).
- anonymous POST → **401**.

Each probe carries a per-run tag (`smoke<epoch>`); without it a re-run would match the previous
run's line and pass while emitting nothing. The line arrived within the first 0.5 s poll.

---

# Combined-file gate — all three #520 slices on merged `main` (2026-08-03)

`main` @ `87c710e`, full smoke, **exit 0**, zero FAIL lines.

Each slice PR gated its own section against a `main` that lacked the other two, so the merged
`smoke.sh` was unproven by any of them individually. This run is that proof. The three sections are
disjoint (insert points 171 / 240 / 603) and their helpers do not collide (`ce_post` ·
`seed_lease`/`jobs_field`/`jcode` · 8e's export loop).

| Section | Verdict on this run |
|---|---|
| `6c` client events | `204` + namespaced line · forgery stays nested · `422` oversized (no line) · `422` info · `401` anon |
| `7b` jobs door | `404` unknown · `422` dry_run-on-wrong-kind · `200` lifecycle dry-run, index list unchanged |
| `7b` lease | fresh heartbeat → `409` · 2h-silent → `stale:true` → `202` reclaim → `done` (seed superseded) |
| `8e` negation/absence/exports | ALL GREEN |

Pre-existing phases held on the same run: trivy=22869 / grype=10978, disagree=5859, CSV rows 22794
== present trivy findings, completed reads leaked 0 PITs (before=5 after=5).

---

# #520 slice 4 — the browser→log beacon proof (2026-09-29)

`frontend/tests/e2e/beacon.spec.ts`, run locally against a CI-shaped throwaway stack (OpenSearch
3.7.0 on :9201, backend on :8001 appending to `logs/backend.log`, `seed-smoke.sh`, the production
build served by `vite preview`), then in CI's **Frontend smoke** job.

The one seam no earlier layer covered: the unit tests mock `sendBeacon`, and section 6c POSTs with
curl. Here a real call site in the BUILT app (`InspectView`'s `inspect_rejected`, from a 422 on a
three-segment path carrying a per-run marker) is flushed by dispatching `pagehide`, the beacon POST
is observed leaving the browser, and the spec then reads the line back out of the backend's log:

```
{"level": "warning", "event": "client.inspect_rejected", "client_event": true, "username": "admin",
 "fields": {"path": "beacon-1790670447476-bckxgi/_search/x", "status": 422}, ...}
```

| Run | Result |
|---|---|
| beacon spec, production build | **1 passed** (4.9 s) |
| full Playwright suite with it | **exit 0** |
| mutation: built with `VITE_CLIENT_EVENTS=false` | **fails** as it must (`waitForRequest` timeout) |

**Finding (test-side, not product):** Chromium does not expose a `sendBeacon` body to Playwright;
`request.postData()` reads `""` even though the event arrived intact. The first draft asserted the
marker in the request body and failed on exactly that. The spec now observes that the request
left, and proves the content from the log line.

---

## The A/B rig of the past-time reads: the first runs (issue 1318, 2026-12-07)

Setup: the dev store (OpenSearch on `:9200`). Backend A on `:8011` runs `main` (`e6ba0dcb`) from a
worktree. Backend B on `:8012` runs the branch, with the same reader code. Both have
`JAVV_SCHEDULER_ENABLED=false`. Cluster `20c92e68-…`: 90 scan records at 10 distinct scan times,
about 12,000 history rows at a scan time.

| Run | Cases | Result |
|---|---|---|
| A against A, all times of the cluster (30 core times and 3 full times) | 696 | 696 equal, 0 failed requests, the store did not change |
| A against a copy of `main` with `lt` in the T cut of the catalog (`query/pit.py`, `_lte`) | 180 (30 core times) | 11 not equal, at 2 times |

- The planted error showed only at a scan time that has the first scan of an image. That is true
  at each of the 10 scan times: 2 of them have a first scan, and the differences are at these 2. The cause is in the code:
  `latest_committed_runs` decides which images the read takes, and `_committed_asc` (still `lte`)
  gives their rows. A time 1 s before or after a scan time gave no difference.
- The A against A run took 1,905 s of requests on A and 1,895 s on B, over 1,685 requests. A walk
  of one sort at a full time took a median of 50 s. The CSV export at T took 8.5 s, and each VEX
  export about 1.5 s.
- The peak memory of a backend was 221 MiB (A) and 215 MiB (B).
- The trials found three bugs of the rig, and the fixes came before these runs:
  - An error answer holds the `X-Request-ID`, and each side got its own. The rig removes
    `request_id` before the compare. Without it, 21 answers with 422 were not equal.
  - The session cookie is `Secure`, and `urllib` does not send it over http. The rig sends it.
  - A group walk at the default page of 50 took 244 pages for the CVEs, each a full rebuild. The
    rig asks for 500.
- At the first scan time of the cluster, top images gives no image and `inventory: null`: the
  inventory run of that cycle had no commit yet at that time.
- A facets read with a filter that the history does not keep (for example `kev=true`) took about
  0.7 s before its 422: it rebuilds first. This gap is older than the rig.
- After the review of PR 1336, the rig measures the drain of an export (`wait4`, its log, the pause
  between pages at 0), fails a status other than 200, 201 and 422, and compares a page without the
  bytes of its cursor. A against A at the oldest scan time of the same cluster: 172 cases, 172
  equal, 0 failed, and the store did not change. A CSV export at T then took 1.7 s, with a drain
  peak of 153 MiB and a reader line of 808 ms.

## The guard of the past-time reads (issue 1341, 2026-12-08)

Setup: the dev store (OpenSearch on `:9200`). Backend A on `:8011` runs `main` (`e6ba0dcb`, the
same reader code as `main` at `e54e5368`). Backend B on `:8012` runs this branch. The two have
`JAVV_SCHEDULER_ENABLED=false`. B uses the default limit of 3 rebuilds.

The probe sent the three reads of the Findings screen at one time, 3 rounds for each cluster:

| Cluster | Backend A | Backend B |
|---|---|---|
| 45,972 rows | 6.7 to 6.9 s, peak 676 to 734 MiB | 3.2 to 3.4 s, peak 336 to 337 MiB |
| 42,533 rows, 1,285,742 history rows | 7.0 to 7.2 s, peak 579 to 636 MiB | 3.9 s, peak 302 MiB |

- The answers of A and B were equal, and each status was 200.
- The log of A has 18 rebuilds. The log of B has 6 rebuilds and 12 shared reads. Each `wait_ms`
  is 0.
- The backend replaced the request IDs of the probe, because they had `_`. The counts come from
  the log lines.

The A/B run of the rig at the core level (run `20261208T100044Z`):

| Run | Cases | Result |
|---|---|---|
| A against B, 4 clusters, 432 times, 6 reads at each time | 2,592 | 2,592 equal, 0 failed, 0 cut off, the store did not change |

- The run started at 10:00 UTC and stopped at 12:27 UTC.
- The rig sends one read at a time. Thus each read ran its own rebuild, and the median times of A
  and B are almost the same (1,968 ms and 1,958 ms).
- The peak memory of a read was 361 to 497 MiB on A, and 235 to 341 MiB on B. Backend A started
  on 2026-12-07 and ran run 2 and the probe before this run. Backend B started on 2026-12-08. The
  run does not show the cause of this gap.

## The reads of present rows at a past time (issue 1318, slices 3 to 5, 2026-12-08)

Setup: the dev store (OpenSearch on `:9200`). Backend A on `:8011` runs `main` (`ea7f7cc0`).
Backend B on `:8012` runs the branch (`bc973051`). The two have `JAVV_SCHEDULER_ENABLED=false`.

The probe sent the three reads of the Findings screen at one time, 3 rounds for each cluster. The
two backends started fresh before the probe.

| Cluster | Backend A | Backend B |
|---|---|---|
| 02600464 | 3.1 to 3.2 s, peak 332 to 334 MiB | 2.4 to 2.7 s, peak 354 MiB |
| fcbcbe84 | 3.5 to 3.8 s, peak 298 to 299 MiB | 2.7 to 2.9 s, peak 314 to 315 MiB |

- The answers of A and B were equal. A made one rebuild for each screen. B made one read of the
  present rows for each screen, and no rebuild.
- The peak memory of B is 16 to 21 MiB higher. A test with pages of 1,000 rows (in place of
  10,000) gave the same peak and a slower read. The cause is not known.

The A/B run of the rig at the full level (run `20261208T145733Z`):

| Run | Cases | Result |
|---|---|---|
| A against B, 4 clusters, core and full times | 4,680 | 4,680 equal, 0 failed, 0 cut off, the store did not change |

| Read | Cases | A median ms | B median ms |
|---|---|---|---|
| page | 968 | 1,929 | 1,178 |
| facets | 1,196 | 2,133 | 1,328 |
| groups by image | 432 | 2,110 | 1,558 |
| top images | 432 | 2,120 | 1,566 |
| new findings | 432 | 2,115 | 1,551 |
| findings trend | 432 | 1,581 | 1,513 |
| export (drain) | 60 | 2,112 | 2,118 |
| walk of all pages of one sort | 108 | 60,692 | 40,957 |

- The findings trend and the exports keep the rebuild in this change, so their times are almost
  the same on A and B.
- The requests took 19,712 s on A and 14,513 s on B. A sent 2,140,848 queries to OpenSearch, and
  B sent 738,537.
- The peak memory of a read was 205 to 339 MiB on A (median 273), and 120 to 358 MiB on B (median
  282). This agrees with the probe.
- The slowest walk took 339 s on A and 230 s on B.
- The VM paused for about 6 hours during the night, and the run paused with it. It went on after that.
  The rig times each case with a monotonic clock, and no case shows the pause.
- During the last walks, a scratch app took screenshots on the dev backend `:8000` for issue 1347.
  It read at the time of now only. These walks can be a little slower on the two sides.

## Review round 1 of the reads of present rows (issue 1318, 2026-12-09)

Setup: the dev store (OpenSearch on `:9200`). Backend A on `:8011` runs `main` (`ea7f7cc0`).
Backend B on `:8012` runs the fixes of review round 1 (`62bc9fe5`). The two have
`JAVV_SCHEDULER_ENABLED=false`.

The review found that a default Findings screen made two reads of the present rows. The Paths
column shows by default, so the page asks for the paths, and the key of the shared read held
`locations`. The probe and the rig did not send `locations=true`. With the fix, the shared read
holds no paths, and the page reads the paths of its own rows.

The probe sent the three reads of the Findings screen at one time, 3 rounds for each cluster. The
two backends started fresh before each probe. With the Paths column shown:

| Cluster | Backend A | Backend B |
|---|---|---|
| 02600464 | 4.9 to 5.5 s, peak 452 to 453 MiB, 2 rebuilds | 2.6 to 2.8 s, peak 351 to 352 MiB, 1 read |
| fcbcbe84 | 5.6 to 6.5 s, peak 383 to 387 MiB, 2 rebuilds | 2.6 to 3.0 s, peak 313 to 314 MiB, 1 read |

With the Paths column hidden:

| Cluster | Backend A | Backend B |
|---|---|---|
| 02600464 | 3.3 to 3.4 s, peak 333 to 334 MiB | 2.7 to 2.8 s, peak 350 to 351 MiB |
| fcbcbe84 | 4.0 to 4.1 s, peak 299 MiB | 2.6 to 2.9 s, peak 313 MiB |

- The answers of A and B were equal in each round, and each status was 200.
- With the Paths column hidden, the peak memory of B is 14 to 18 MiB higher. The read now frees
  the first seen map before the build, and this saved only 1 to 3 MiB. The cause is not known.
  The operator accepted this gap as a known gap.

The first seen read takes pages of findings. A measurement came before the change of the page
size. Each value is the time of the first seen read, in three runs:

| Page size | fcbcbe84 | 02600464 |
|---|---|---|
| 10,000 | 867 to 1,159 ms | 414 to 530 ms |
| 50,000 | 615 to 769 ms | 390 to 497 ms |

The answers were equal at each size. With pages of 50,000, the read made one pass in place of
five.

The A/B run of the rig at the core level, with the new case "page paths" (`locations=true`,
size 500) at each time (run `20261209T104129Z`):

| Run | Cases | Result |
|---|---|---|
| A against B, 4 clusters, 432 times | 3,024 | 3,024 equal, 0 failed, 0 cut off, the store did not change |

| Read | Cases | A median ms | B median ms |
|---|---|---|---|
| page | 432 | 2,060 | 1,540 |
| page paths | 432 | 1,897 | 1,576 |
| facets | 432 | 2,136 | 1,676 |
| groups by image | 432 | 2,035 | 1,536 |
| top images | 432 | 2,046 | 1,492 |
| new findings | 432 | 2,041 | 1,523 |
| findings trend | 432 | 1,524 | 1,538 |

- The findings trend keeps the rebuild in this change, so its time is almost the same on A and B.
- The requests took 5,113 s on A and 3,816 s on B. A sent 716,247 queries to OpenSearch, and B
  sent 217,405.
- For "page paths", the median of the queries was 308 on A and 54 on B.
- The peak memory of a read was 121 to 341 MiB on A (median 264), and 120 to 356 MiB on B (median
  279).
- The run started at 10:41Z and ended at 13:12Z.

## The exports at a past time on the present rows (issue 1318, slice 6, 2026-12-09)

Setup: the dev store (OpenSearch on `:9200`). Backend A on `:8011` and its drain run `main`
(`252ee91e`). Backend B on `:8012` and its drain run the branch (`be860897`). The two have
`JAVV_SCHEDULER_ENABLED=false`. The rig ran with `--only-exports` (Q17 A): the 5 export cases at
each core time and each full time of the four clusters (run `20261209T142952Z`).

| Run | Cases | Result |
|---|---|---|
| A against B, exports only | 2,220 | 2,220 equal, 0 failed, 0 cut off, the store did not change |

The rig ran the export cases of the 12 full times two times. A full time is also a core time, and
the rig did not record the cases of a run in progress. These 60 cases were equal too. The rig now
records each case that it ran, so the next run runs each case once.

The time of a case includes the start of `uv` and Python. The `past-time read` line of each drain
gives the time of the read itself:

| Export | Read A, median ms | Read B, median ms | `paths_ms` of B, median | Case A / B, median ms |
|---|---|---|---|---|
| CSV, all rows | 1,850 | 2,132 | 592 | 2,863 / 3,230 |
| OpenVEX, Trivy | 1,844 | 1,902 | 424 | 2,636 / 2,813 |
| OpenVEX, Grype | 1,838 | 1,650 | 208 | 2,499 / 2,319 |

- Over all 2,220 reads, the median of the read went from 1,843 to 1,713 ms. `history_ms` went
  from 1,322 to 651 ms. The new steps `first_seen_ms` (315 ms) and `paths_ms` (229 ms, at most
  2,459 ms) use most of that.
- A CSV export holds each row of the cluster. Its paths read takes the rows in batches of 1,024
  findings, and it costs more than the read saves on the history. So the CSV export is slower on B.
- The peak memory of the drain was 126 to 298 MiB on A (median 220) and 126 to 309 MiB on B
  (median 230).
- A sent 544,997 queries to OpenSearch, and B sent 179,918.
- Between 16:00 and 17:20 UTC, a scratch app took screenshots on the dev backend `:8000` for issue
  1347. These cases can be a little slower on the two sides.

The operator chose a probe of a cheaper paths read before the PR: one pass over the rows of the
latest runs, by commit key.

### The probe, the review and the second export run (2026-12-09)

The probe ran on the dev store. It compared the batched paths read (A) with one pass over the
rows of the latest runs, by commit key (B). The answers were equal. On the only cluster with paths, B gave
no gain: 830 against 819 ms at the median of 9 rounds. The operator kept the code.

The review of the slice found the real cause in the logs of the drains. The paths read asked the
store for each row, also for the rows that cannot have paths. Three of the four clusters have no
row with paths. A row with `locations_total` 0 has `[]` in the store, and a row of a scan that did
not report paths has null. The read now asks only for the rows with paths. The paths of all
present rows then took this time at the median of 9 rounds:

| Cluster | Rows with paths | Before, ms | After, ms | Answers |
|---|---|---|---|---|
| `02600464` | 12,613 of 45,860 | 781 | 281 | equal |
| `fcbcbe84` | 0 of 41,588 | 1,069 | 68 | equal |
| `066e41e6` | 0 of 19,804 | 454 | 31 | equal |
| `20c92e68` | 0 of 21,506 | 322 | 33 | equal |

The second run used the same setup, with B at `2f8cbd5c` (run `20261209T191759Z`):

| Run | Cases | Result |
|---|---|---|
| A against B, exports only | 2,160 | 2,160 equal, 0 failed, 0 cut off, the store did not change |

The rig ran each case one time, so the run has 60 cases fewer than the first run.

| Export | Read A, median ms | Read B, median ms | `paths_ms` of B, median | Case A / B, median ms |
|---|---|---|---|---|
| CSV, all rows | 1,762 | 1,479 | 37 | 2,751 / 2,539 |
| OpenVEX, Trivy | 1,753 | 1,453 | 21 | 2,519 / 2,310 |
| OpenVEX, Grype | 1,731 | 1,420 | 10 | 2,370 / 2,066 |
| CycloneDX, Trivy | 1,752 | 1,448 | 21 | 2,485 / 2,247 |
| CycloneDX, Grype | 1,732 | 1,425 | 9 | 2,348 / 2,063 |

- Over all 2,160 reads, the median of the read went from 1,748 to 1,434 ms. `history_ms` went
  from 1,246 to 625 ms, and `first_seen_ms` was 304 ms.
- `paths_ms` was 12 ms at the median and 305 ms at most. In the first run, it was 229 ms at the
  median and 2,459 ms at most.
- The end line of the drain of B gave `total_ms` 1,592 ms at the median.
- The peak memory of the drain was 126 to 298 MiB on A (median 220) and 126 to 309 MiB on B
  (median 232).
- A sent 530,474 queries to OpenSearch, and B sent 113,525.
