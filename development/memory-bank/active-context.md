# Active context

As of: 2027-01-02

This file shows the open, held and next work on the date above. The live status is on GitHub:
issue 555 (the roadmap) and the 1.0.0 milestone. After each release, a docs PR updates this file.

## Where the project is

- The last release is 0.10.4 (2026-12-30). It holds the work of issues 1441, 1468 and 903 below.
  Release 0.10.3 (2026-12-25) holds the work of issue 1429 below. Release 0.10.2 (2026-12-22)
  holds the work of issues 1371, 1404 and 1409 below.
  Release 0.10.1 (2026-12-16) is a security patch. Release 0.10.0 (2026-12-11) holds the work of
  issues 1318 and 1347 below. The operator ruled it a minor release, not 0.9.16.
- Issue 1318 closed on 2026-12-09. The reads at a past time now read the present rows of the
  latest scans, not the whole scan history. PRs 1324, 1336, 1342, 1348 and 1351 hold its work.
  The Findings screen at a past time went from about 7 s to 2.6 to 3.0 s on the dev store.
  Comment 7567666558 on the issue has the full report.
- After it, only two reads rebuilt the history: the gone findings and the findings trend (Q5). Issue
  1429 changed this (see below).
- PR 1350 put the 20 design laws and the 20 practical tips into `frontend/DESIGN.md` §12.
- Issue 1347 closed on 2026-12-11. `rulings.md` has each ruling of the issue. It was a full pass
  of the UI in three PRs:
  - PR 1354: the layered shadows, the slate lines, the button font and the motion tokens.
  - PR 1355: the slate top bar, the cluster glyph and the sidebar head.
  - PR 1356: the cluster cards of All clusters, Needs attention and the count of a numbers strip.
- Issue 1353 closed on 2026-12-11. The quiet text `--soft` is now `#5a6770`, so it passes AA on
  the press fill: 4.60 to 1, not 4.39 (PR 1359).
- Issue 1263 closed on 2026-12-11, after the operator confirmed the fix on the deployment. The
  JAVV images run Python 3.14 since 0.9.12 (PRs 1268, 1269 and 1270).
- Issues 1349 and 1363 closed on 2026-12-11. The rebuild of a past-time read reads all runs of
  an image (PR 1361), and it sends fewer history searches, several at one time (PR 1364).
- Issue 1365 closed on 2026-12-11. On All clusters, a change of the scanner switch moves the page
  with motion, not in one frame (PR 1366).
- Issue 1371 closed on 2026-12-20. Before it, the Findings screen at a past time took 30 to 43 s
  on a cluster with about 260,000 rows. Comment 7731290470 has the plan, after an adversarial
  review. The operator added slice 2b before slice 3 (comment 7839417012). All slices merged
  from 2026-12-17 to 2026-12-20:
  - PR 1388 (slice 1): the end line of a past-time read gives `path`, `rows_ms` and
    `loop_block_max_ms`.
  - PR 1392 (slice 2): a past-time read of one image reads the rows of that image only. On a
    store with about 260,000 rows, the Image page went from 33 s to 0.6 s.
  - PR 1393 (slice 2b): the setting `JAVV_GC_FULL_COLLECTION_THRESHOLD` (default 100) makes
    fewer full collections of the garbage collector. The Findings screen uses 16% less CPU.
  - PR 1398 (slice 3): the SLA step does not copy each row.
  - PR 1399 (slice 4): the CPU steps of a read give the event loop turns, after
    `JAVV_PAST_TIME_YIELD_MS` of work (default 20). A worker thread used 2 to 6 times the CPU,
    so the steps stay on the event loop (`rulings.md`, 2026-12-19).
  - PR 1402 (slice 5): the read takes its present rows in parts, with the first seen times at
    one time.

  The final measurement compares this code with `main` before the issue (comment 7885831387). The
  A/B rig gave 1,836 equal answers out of 1,836. On the mock store at day 29, one Findings screen
  takes about 20.5 s, against 31.5 to 34 s. The longest `/healthz` during one screen is below
  1 s, against 4.6 to 5.9 s. Two gaps stay:
  - With two screens, the longest `/healthz` is 1.3 to 1.8 s. The goal is below 1 s.
  - With two screens at day 29, the peak memory is 7% to 13% more. The goal is at most 10%.

  Problem 3 (the result of a read after the read ends) and problem 6 (the docs of the memory of
  the backend) moved to issue 1404 (see Next). Comment 7887167277 closes the issue.
- Issue 1404 closed on 2026-12-21. It held problems 3 and 6 of issue 1371. Comment 7891207421
  has the plan.
  - PR 1406 (slice 1): `docs/DEPLOYING.md` gives the memory of the backend for clusters up to
    259,931 rows. One read needs about 141 MiB and 4 KiB for each row. Each read that runs at the
    same time adds about 1 GiB at 260,000 rows.
  - PR 1407 (slice 2): after a read of present rows at a past time, the backend keeps a copy of
    its rows. A later read at the same time takes the copy. On the mock store, a second Findings
    screen took 3.0 to 4.0 s, against 20.4 to 22.9 s. A copy holds about 2 to 2.5 MiB for each
    1,000 rows. The A/B rig gave 1,836 equal answers out of 1,836. `rulings.md` has the six
    rulings of the slice (2026-12-20).
  - An open question stays from slice 1: 4 runs of the measurement used 6.9 to 30 s of system
    CPU. The cause is not known (comment 7891664488).
- Issue 1409 closed on 2026-12-22. It held problems of the UI that the operator found. Comment
  7913204570 has the plan, and `rulings.md` has the rulings.
  - PR 1410: the image page shows no plus and minus buttons on its rows.
  - PR 1411: the Data inspector has a Copy button for the whole answer.
  - PR 1412: each button sinks 1px on a press, through one shared skin.
  - PR 1413: a bar of the scan chart counts each image one time, and the hover gives the runs.
  - PR 1414: each cluster has one color, in its glyph and in the head of its card.
  - PR 1415: a dashboard can save its cluster. It also added a cluster button to the head of a
    dashboard. The operator removed the button on the same day, before a release held it.
  - PR 1416: a dropdown draws its own arrow, so the arrow aligns with the text.
  - PR 1417: rows, menu rows and items of the sidebar sink 1px too. A press on the first pixel of a
    surface keeps its click. A screen reader hears that a Copy button copied the text.
  - PR 1418: the press skin has one selector and one block for motion. A user sees no change.

  Safari did not run the browser tests of PRs 1417 and 1418. Chromium and Firefox did.
- Issue 1344 has its ruling (2026-12-23). The history indices from before mapping v20 do not index
  `kev`, and JAVV does not index their rows again. `docs/engineering/INDEX-MAP.md` tells how to
  read `kev`.
- Issue 1429 closed on 2026-12-25. The reads at a past time use an index with one row for each time
  in which a finding stays the same. It replaced issue 1362, which closed on 2026-12-23. Comment
  7991546105 has the plan in seven slices, and `rulings.md` has the rulings.
  - Slice 0, a probe, ended on 2026-12-24 (comment 8030631670). The operator accepted three changes
    to the plan, C1 to C3 (comment 8031960390).
  - PR 1432 (slice 1): the mapping and the functions that compare a scan with the rows.
  - PR 1433 (slice 2): the ingest writes the rows of each scan.
  - PR 1434 (slice 3): the job `periods_sync` does each build of the rows.
  - PR 1438 (slice 4): the Findings screen reads the index at a past time.
  - PR 1439 (slice 5): the findings trend, the groups, the gone findings and the sort on the last
    scan read the index too.
  - PR 1440 (slice 6): the exports read the index in pages. Before this slice, a VEX export of more
    than 50 million characters always failed. Now it works.

  Then a test compared `main` with release 0.10.2 (comment 8077076180). `main` gave no wrong value
  in about 15,500 comparisons. On the mock store with 30 days of history, a Findings screen took
  0.5 s, against 23 s. The peak memory of the backend was 130 MiB, against 1,648 MiB. The operator
  decided that the index stays. The test has these limits:
  - It did not cover the three known differences in `docs/CONFIGURATION.md`, "Where the two answers
    are different".
  - It cannot find a fault that gives the same wrong number in the two versions.
  - On the oldest of the four dev clusters, it used 54 of the 99 scan times.
- Issue 1441 closed on 2026-12-28. The panel Top components answered with error 500 when it had the
  filter SLA breached. PR 1452 has the fix. A new test sends each filter to each GET route that
  takes the filters of Findings.
- Issue 903 closed on 2026-12-28 as not planned. The page All clusters keeps its 3 requests for each
  cluster. PR 1454 makes the page ask only for the six counts that it shows. On a store with a
  cluster of about 260,000 findings, the cards came after 0.7 s, against 1.1 s in 0.10.3.
- Issue 884 closed on 2026-12-28 as not planned. The preferences in the browser get no version
  number, because no release needed one.
- Issue 1468 closed on 2026-12-29. Contributors answered with error 500 when people triaged more
  than 10,000 findings one by one in the range. PR 1469 makes it read the findings in batches.
- Issue 1457 is open. It is a guard for reads and pushes whose work grows with the data. Three
  slices and the first part of slice 4 merged from 2026-12-29 to 2026-12-30:
  - PRs 1467 and 1470 (slices 1 and 2): the growth test, `backend/tests/test_work_does_not_grow.py`.
    It sends each read and a push to a small cluster and to larger ones.
  - PR 1471 (slice 3): the rules for speed, and a size table in the plan of an issue.
  - PR 1474 (slice 4, part 4a): the nightly test. It compares the newest release with `main` on a
    cluster with about 260,000 findings. PR 1475 made its list of known differences empty after
    release 0.10.4.
- Issue 1458 closed on 2027-01-01. It is the store and the push for host scans, in five slices (comment 8251213135).
  - PR 1477 (slice 1): the two indices and the functions for their rows.
  - PR 1479 (slice 2): a token has a scope (images, hosts, or the two), and each scanner route uses it.
  - PR 1480 (slice 3): `POST /api/v1/ingest/host` takes the scan of a host and writes its rows.
  - PR 1481 (slice 4): `POST /api/v1/ingest/host-run` takes the hosts of a scan cycle, each with its state. It adds
    fields to an index of slice 3, and an index that exists does not get them. So slices 3 and 4 go into
    one release.
  - PR 1484 (slice 5): the window for a new token has the switch Scope, for images, hosts or the two. The list of
    the tokens shows the scope in words.
- The phase is phase 3 of issue 555, which makes JAVV ready for 1.0.

## Next

- Issue 1457, part 4b: the limits of the nightly test for time, memory and answer size. They come
  from ten nights of results, so the work starts on 2027-01-09 or later. Part 4b closes the issue.
- Issue 1239, the Hosts page: comment 8187956506 has the plan, and issues 1458 to 1466 have its
  parts. On 2027-01-02, the operator gave the permission to start one small pod on each node
  (`rulings.md`). Issues 1459 and 1460 have no start yet. They still need the operating system, the
  kernel and the Kubernetes version of the nodes in the largest deployment.
- Issue 1461, the read routes for hosts: comment 8283509630 has the plan in five slices, and comment 8301903703 the six
  decisions of the operator. Slice 1 gives the findings of the hosts now: a page, the filter counts and the groups.
  Slice 2 gives the same three reads at a past time. Slice 3 gives the list of the hosts, its filter counts, the
  scans of one host and the top hosts. The next slices give the top vulnerabilities with the trend, and the cleanup.

Apart from this, the operator chooses the next step from the tables below.

Each step starts on the word of the operator.

## Held

| Issue | What | Note |
|---|---|---|
| 1193 | AI-assisted vulnerability research (alpha): an agent skill with network context | No milestone since 2026-11-17. Step 1 waits for a go. The rulings are in `rulings.md`. |

## Loose ends

Small items that no issue tracks.

- PR 1374 (the Renovate bump of Trivy 0.77.0) closed one second after PR 1383 merged. The event
  names the account of the operator. PR 1383 has no closing keyword. The cause is not known.
- The past-time words of the panel Top components (after issue 1176).
- `deploy/compose/.env.example` has the comment "OpenSearch's admin password:" two times (after issue 1155).
- The intro caption of video 1 keeps "It never merges them" (issue 1143). The operator changed only the label.
- A scheduled rebuild and scan of the published images: not needed now (operator, 2026-11-17, issue 1245).
- Three texts of the app still say "could not": "Findings could not be loaded.", "Events could not
  be loaded." and the answer of a dashboard import that JAVV cannot read. The text test does not
  look for "could not" (after issue 1247).
- On the dev machine, `vitest run` shows no console output of a passing test without
  `--silent=false`. CI shows it. The cause is not known (issue 1246).
- `/readyz` logs nothing when the ping to OpenSearch fails. A certificate that changes after the
  start shows only as 503 `unreachable` (after issue 1263).
- The docs do not tell how a scanner trusts a private CA for an `https` backend (after issue 1263).
- Two library warnings stop a run of the suite with `-W error::DeprecationWarning`: the unset
  `asyncio_default_fixture_loop_scope` of pytest-asyncio, and `enable_cleanup_closed`, which
  opensearch-py passes to aiohttp (after issue 1263).
- In one run of the A/B rig of issue 1263, the peak memory of the backend on Python 3.14 was
  238 MiB. On 3.12 it was 216 MiB. A second run gave 240 MiB, against 225 MiB on 0.9.11. The cause
  is not known.
- The OpenSearch of the `javv-opensearch` chart logs 14 warnings of its security plugin at start.
  The folders `config` and `config/certs` have "insecure file permissions (should be 0700)". The
  files of `opensearch-security/` get the same warning with 0600. The deploy test of 2026-11-20
  found them. No chart changed after 0.9.11, so 0.9.11 most likely has them too. No issue, by the
  word of the operator (after issue 1263).
- `helm uninstall` leaves the four `helm test` pods, because their hook policy is
  `before-hook-creation`. The docs name only the OpenSearch volume that stays (after issue 1263).
- The push line of `javv_docker_push.py` says "135 findings" for an image that has 67 findings in
  JAVV. The line counts the entries of the scanner report. JAVV keeps one finding for each CVE,
  package and version (after issue 1263).
- The browser logs the requests that it stops itself, for example at a page change, as `*_failed`
  warnings, such as `client.scanner_freshness_fetch_failed` with no status. They are noise in the
  backend log. No change, by the word of the operator (after issue 1275).
- A walk of the dev store found no tooltip on the strip Handled findings of Contributors, in the
  range "Last 90 days". On a scratch store the strip shows its tooltip. The cause is not known
  (after issue 1275).
- PR 1423 made the step "Push the charts" of the release job try again. The two steps after it,
  which sign and pull the charts, do not try again. It is not known if the registry can fail them
  in the same way. In releases 0.10.3 and 0.10.4, all steps passed on the first try.
- In the compose file, an empty `JAVV_JOB_<KIND>_CRON` gives the default schedule, not "no schedule".
  `docs/CONFIGURATION.md` tells that an empty value stops the job. This applies to the chart and
  to the backend, but not to `${NAME:-default}` in compose. All jobs have this gap (review of PR
  1434).
- The sweep in `backend/tests/conftest.py` leaves some records of the test clusters in the index
  `system-config`. Their keys start with `cluster-retirement:`, `cluster-delete:`, `retirement:` and
  `staleness:`. On 2026-12-22 the test store held 718 of them. The case `list_clusters` of
  `backend/tests/test_mcp_read_tools.py` failed, and it passed after somebody cleared them by hand.
- At a past time, the rows take a scan by its scan time (`@timestamp`, the start of the scan
  cycle). The Scan ingest strip counts it by the time of the server (`ingested_at`). At a time
  inside a scan cycle, the strip can show fewer scans than the rows. On the dev store, the gap was
  22 s at the median and 23 min at most, over 2,608 scan records. No change, by the word of the
  operator (after issue 1294, comment 7114441137).
- A strip reads its counts when the range changes. When the start of a short range passes an hour,
  the first bar leaves the axis. The count in the head of the strip keeps that bar until the next
  read. No change, by the word of the operator (after issue 1291).
- A scheduled export with "New in range" on and a range of 2 days or less counts the range when the
  export runs. That can be some minutes after the user schedules it (after issue 1291).
- The strips take the clock of the backend from the `Date` header. An ingress or the frontend
  server can set that header with its own clock (after issue 1291).
- The Audit activity strip has no guard against a slow read that lands after a newer one. This gap
  is older than issue 1291.
- An Exact range counts its To time as now only when it is at most 60 seconds before now. The To
  field has minutes only. So a To of the current minute that a user applies in the next minute goes
  to a past time. No change, by the word of the operator (after issue 1313).
- With the parity test of issue 1318, the CI Pytest step of the first push of PR 1336 took 9 min
  9 s. The bar in `development/standards/testing.md` is 5 minutes. The ten CI runs before that PR
  took 5 min 12 s to 8 min 17 s.
- The time of the parallel pass of the CI Pytest step changes with the region of the runner. The
  log of each job names its region. Of 28 runs from 2026-12-16 to 2026-12-18:
  - 6 runs in `us-west-2` and `us-east-1` took 361 to 390 s.
  - 22 runs in the other regions (such as `westus2`, `eastus` and `centralus`) took 372 to 750 s.
    16 of them took 510 s or more.

  On Python 3.14.4 the runs took 361 to 687 s, and on 3.14.11 they took 378 to 750 s. The Python
  version is not the cause. On the dev machine, the same 242 tests took 300 to 303 s on 3.14.4 and
  299 to 301 s on 3.14.11, in three runs each. The cause of the difference between the regions is
  not known. PR 1394 adds the step `Runner machine`, which writes the CPU of each runner to the log
  (issue 1371).
- A probe pressed 370 controls on 8 routes. It found three places with the quiet text on the
  press fill. After PR 1359, each of the three gives 4.60 to 1. The full probe did not run again
  (after issue 1353).
- One run of `npm run test:ci` had a timeout (5000 ms) in `finding-detail-view.spec.ts`. The spec
  passed 3 of 3 times alone, and the next full run passed. The cause is not known (after issue 1347).
- The step `paths` of a past-time read searches the rows of a page outside the place of its
  read. Thus the limit of 12 history searches (`JAVV_MAX_CONCURRENT_PAST_TIME_HISTORY_SEARCHES`)
  does not count those searches (review of PR 1402, issue 1371).
- The read of present rows at a past time and the read of the first seen times have no `term`
  filter on `cluster_id`. The index name and the commit keys, which hash the `cluster_id`, keep
  them to one cluster (review of PR 1402, issue 1371).
- A scratch app of issue 1365 logged `meta_read_failed` and `overview_load_failed` when a script
  left the Overview during its load. Nobody looked into it, so the cause is not known. It can be
  the noise of the requests that the browser stops at a page change (after issue 1365).
- The time of a Contributors read grows with the findings that people triaged one by one. With 70,000
  such findings, it took 6 s in a test. The time of OpenSearch for the same search moved between 51
  and 532 ms, and the cause is not known (after issue 1468).
- In the nightly test, one read is slow on the two versions. It is the read of the gone findings at a
  past time, with the sort on the last scan. It took about 14 s and 1.1 GB of memory. It is the one
  page that stays on the scan history (ruling R6 of issue 1429).

## Open, in the 1.0.0 milestone

| Issue | What |
|---|---|
| 131 | Single sign-on with OIDC or LDAP |
| 597 | Renovate major updates, the last step before 1.0 |
| 697 | A short video of the evolution of JAVV |

## Open, no milestone

| Issue | What | Note |
|---|---|---|
| 1457 | A guard in CI for reads and pushes whose work grows with the data | Part 4b is open, see Next |
| 1177 | Research: what an app is, from Kubernetes labels, as a future triage column | Research |
| 1239 | Host vulnerabilities: a Hosts page for the packages of each node | In work, see Next |
| 1459 to 1466 | The other parts of issue 1239 | 1459 and 1460 wait for the versions of the nodes |

## After 1.0

| Issue | What |
|---|---|
| 308 | Pod and workload mapping for findings |
| 664 | Scheduled backups, with scan history |
| 791 | Trivy and Grype apply the VEX export |
