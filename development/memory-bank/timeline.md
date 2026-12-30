# Timeline

How JAVV got to this point. Each part gives its dates and the issues or PRs to read for the details.
A number in this file is a GitHub issue or PR of `Danube-Labs/javv`. Until 2026-10-27, the name of
the repository was `javv-poc`. The rename kept the numbers.

## 1. Design (2026-06-13 to 2026-06-29)

- The design went through four versions. Versions 1 to 3 are frozen in `.deprecated/`. Version 4 is
  the live design in [`docs/engineering/`](../../docs/engineering/): `PLAN.md` (the decisions
  D1 to D47, the data model, the milestones), `SPEC.md` (the requirements) and `ARCHITECTURE.md`.
- Design audits changed the decisions: `docs/engineering/AUDIT.md` (2026-06-21, D28 to D36) and
  the rounds in `docs/engineering/AUDIT-RESPONSE.md` (D37 to D40).
- The repository got its process before the code: release-please, Renovate, commitlint, the CI
  gate, pre-commit hooks, `REPO-MAP.md`, and one GitHub issue for each bolt on a project board
  (PRs 9 to 59).

## 2. The bolts (2026-06-28 to 2026-10-09)

Each bolt has a brief in [`development/bolts/`](../../development/bolts/) and a tracking issue with
the label `bolt`. On 2026-10-26 the bolts became history (issue 1012): each bolt README ends with
an Updates entry that says so, and work after M10 follows one issue for each feature.

| Bolt | Issue | Closed | What it built |
|---|---|---|---|
| M0 | 22 | 2026-06-30 | The scanner package: discovery, Trivy and Grype adapters, the envelope, the push |
| M0b | 60 | 2026-07-01 | The scanner images, published, and the compatibility CI (D41) |
| M1 | 23 | 2026-07-02 | The backend skeleton, the index bootstrap, the hardened ingest, observability |
| M2 | 24 | 2026-07-02 | Snapshot and restore |
| M3 | 25 | 2026-07-03 | Scan order (D45), partial merge (D31), the watermark CAS (D40), reconcile, staleness (D20) |
| M4 | 26 | 2026-07-04 | The scan-events logs, rollover and retention for each cluster, scanner disagreement (D5) |
| M5a | 27 | 2026-07-04 | Passwords, sessions, lockout, the bootstrap admin, capability RBAC (D33), the tenant filter |
| M5b | 28 | 2026-07-04 | The VEX triage state machine and the structured audit writer (D1, D32) |
| M5c | 29 | 2026-07-05 | Decisions and their projection onto findings (D3, D4, D17, D22) |
| M5d | 30 | 2026-07-05 | SLA and overdue, bulk triage, the risk-accept approval list (D6) |
| M6 | 31 | 2026-07-05 | Search, facets, groups, trends, contributors, CSV and VEX export |
| M7 | 32 | 2026-07-07 | Scheduled export: the queue, the drain, the download, the bell (D24) |
| M8a | 33 | 2026-07-07 | An occurrence snapshot for each scan, and the inventory commit |
| M8b | 34 | 2026-07-07 | Reads at a past time (D28) |
| M8c | 240 | 2026-07-07 | The reads the UI needed: audit log, scanner provenance, running images, cluster registry |
| M8d | 241 | 2026-07-08 | The package type in the envelope |
| M8e | 242 | 2026-07-08 | Saved views on the server |
| M9a | 35 | 2026-07-08 | The frontend: scaffold, tokens, the API client, the shell, the filter module |
| M9b | 36 | 2026-07-10 | The findings grid, the finding detail and the triage panel |
| M9c | 37 | 2026-07-11 | Overview, All clusters, Running images |
| M9d | 38 | 2026-07-13 | Audit log, scanner status, contributors, approvals |
| M9e | 39 | 2026-07-16 | The Settings area, with Data and OpenSearch |
| M9f | 40 | 2026-07-17 | Search, the bell, saved views, RBAC in the UI, empty states |
| M10 | 41 | 2026-10-09 | The app images, docker compose, three Helm charts, signed releases, the docs site |

Audits during the bolts:

- Issues 138 to 144 (2026-07-04): triage and audit correctness, auth hardening, user and role admin.
- Issues 185 to 192 (2026-07-06): input checks, export limits, read robustness. It ended in 0.3.0.
- Issue 224 (2026-07-07): the M9 bolt READMEs changed to match the backend before the UI started.
- Issue 343 (2026-07-11) and the F-numbered findings (2026-07-13): honest error states, owner checks
  on reports, CSV formula neutralization, large views split into panels (issue 384).

## 3. Between M9f and M10 (2026-07-18 to 2026-10-02)

The pre-M10 gate (issue 555, phase 1): the team finishes everything not marked post-MVP before M10 starts.

- 2026-07-18 to 2026-08-03: the data inspector and its repair actions (issue 406), the jobs lease
  (issue 459), filter negation and click to exclude (issue 349), the browser log beacon
  (issue 453), the PR review protocol (implementer and reviewer, PR 482), and `CLAUDE.md` split
  into path rules (PR 480).
- 2026-08-04 to 2026-09-24: no merges.
- 2026-09-25 to 2026-09-29: plain words in code and docs (issue 543), expired sessions removed
  (issue 532), failed ingests recorded and shown (issue 357), the date-bomb sweep and the weekly
  shifted-clock run (issue 533), the supply chain (issue 552: Renovate, SHA-pinned actions,
  gitleaks, Scorecard), signed scanner images (issue 74), the docs brought back in line with the
  code (issue 588), and the release plan: the MVP is 0.6 or 0.7, then hardening, then 1.0 (PR 628).
- 2026-10-01 to 2026-10-02: the About and Guide pages (issue 341), a design review (issues 659,
  674, 681), and the backend runs its own background jobs (issue 691, D47).

## 4. M10 and the MVP release (2026-10-03 to 2026-10-09)

- The app images and docker compose (issue 452), the three Helm charts (issue 725), signed images
  with SBOMs (issue 615), and the deploy guide (issue 329).
- 0.6.0 was cut on 2026-10-06 but published nothing. 0.6.1 was the first release that published
  the images and the charts (after PR 753 changed the release workflow).
- Cluster retirement (issues 765, 778) and a reset for a forgotten password (issue 761).
- The operator docs site (issue 639), with the operator pages in strict STE (issue 796).
- M10 closed on 2026-10-09 with release 0.7.0. The rulings of that day are in `rulings.md`.

## 5. Hardening for 1.0 (2026-10-09 to now)

On 2026-10-10 each open issue went into the 1.0.0 milestone (issue 555, phase 3).

- **Bug hunt** (issue 790, 2026-10-09 to 2026-10-14): a fresh install as a stranger, upgrades with
  real data, failures on purpose, hostile ingest input, and a review of the PRs with no recorded
  review. Area issues 817 and 829 to 833. All its changes shipped in 0.8.0.
- **Docs passes:** issue 857 (all docs against 0.8.0), issue 939 (the docs site), and the strict
  STE pass (issue 796).
- **Plug and play** (issue 869): a compose setup script, and a sign-in message when the browser
  refuses the cookie.
- **Upgrades** (issue 261): a release only adds to the mappings, keeps a removed route for one
  release, and the Compose job tests an upgrade and a rollback across releases.
- **Private registries** (issue 739): a registry login that the scanner chart mounts.
- **Security review of 0.8.2** (issue 892): who can undo a risk accept, account events in the audit
  log, sessions out of snapshots, a CSP on the frontend server.
- **The app feels responsive** (issue 902): a loading bar, early page code, a short page fade.
- **Triage videos** (issue 699): six videos and their pages in Use JAVV on the docs site.
- **Plain audit text** (issues 909 to 912, 918, 931, 933).
- **Filters with several values** (issues 949, 950, 952), then follow-up bugs (issues 961, 962,
  965, 969, 975, 979, 980, 983, 984).
- **Roles and permissions:** the Roles card shows what each role can do (issue 990), a separate
  `can_export` permission (issue 243).
- **Composable dashboards** (issue 440, 2026-10-24 to 2026-10-26): a catalog of panels that load
  their own data, `system-dashboards` with private, everyone or role sharing, a
  `can_edit_dashboards` permission, list, read, export and import, then edit mode on a gridstack
  grid with a popover for panel settings. PRs 996, 1001, 1002, 1003, 1007, 1008, 1010.
  These changes shipped in 0.8.9 (2026-10-26). Release 0.9.0 marks them as a minor release.
- **An MCP server for AI agents** (issue 1096, 2026-11-04 to 2026-11-06): a probe with live
  clients, then MCP tokens, the endpoint with read tools, write tools for triage and decisions, the
  Settings section "AI agents (MCP)", the Guide section and the docs page. The PRs are 1099 to
  1103, then 1105. These changes shipped in 0.9.6 (2026-11-06).
- **The install test of 0.9.7** (issue 1108, 2026-11-07): a test installed 0.9.7 two times by the
  published docs, with docker compose and with Helm, and with scanners in a k3d cluster. Both
  installs passed. The changes after the test: the UI of Settings, the windows and the Images CSV (issue 1127, PRs
  1128 and 1130 to 1134), and the install docs (issues 1125 and 1126, PR 1135). These changes
  shipped in 0.9.8 (2026-11-07).
- **The checks after the install test** (2026-11-08 to 2026-11-09): a walk of ten screens found copy,
  controls and counts to clean up (issue 1140, PRs 1144 to 1151, then issue 1152, PR 1160). A test
  of the push page on a Nomad cluster gave two pages: scan a Nomad cluster and scan a Docker Compose
  host (issue 1155, PRs 1156 to 1159, then issue 1161, PRs 1164 and 1165). The Guide got five
  sections and addresses the reader as "you" (issue 1142, PR 1166). The seven videos show the
  current words of the app (issue 1143, PR 1167). Two backend tests no longer fail by chance (issue
  1137, PR 1141). These changes shipped in 0.9.9 (2026-11-09).
- **The work for 0.9.10** (2026-11-09 to 2026-11-17). The milestone 0.9.10 held the issues.
  - Dashboards: the panels Vulnerabilities over time and Top CVEs, with the MCP tool `top_cves`
    (issue 1176, PRs 1178 and 1179).
  - One shared style for the card frame, the card heading and the menu panel (issues 1181 and
    1191, PR 1196). The docs agree with the code (issue 1190 part 1, PR 1195).
  - A finding shows the files where the scanner found it (issue 1077): ingest and the findings
    read (PR 1198), the scanner (PR 1200), the finding page and the image page (PR 1203). Grype
    0.121.3 (PRs 1204 and 1202).
  - The README has a new walkthrough and new highlights (PRs 1169, 1174 and 1180). The final stage
    of each image upgrades its OS packages (PR 1173).
  - The rulings of the plan for AI vulnerability research (issue 1193, PR 1194).
  - Two skills for text: `docs-voice` (PR 1171) and `ste80-humanizer` (PR 1206).
  - Nomad and Docker scans send the paths too (issue 1199). Shared rules in `base.css` for the
    tables, the screen heads, the chart strips and the note lines (issues 1190, 1197 and 1214).
  - The finding page: one row for the head band and the Triage cell, the panel "Note and more"
    and plain card text (issue 1205). Changes for more than 10 rows of a package, the count button
    and long package names (issues 1227, 1229, 1231 and 1236).
  - The app says "vulnerability" for the ID of a finding (issue 1224). The four popovers open
    from their arrow (issue 1240). Two e2e specs pass on the dev stack and in CI (issue 1223).
  - The user pages, the Guide, the seven videos and the README GIF show the app of this release.
    The spotlight of a video comes after the camera stops (issue 1220).
  - The check before the tag (issue 1245): the Risk-accept window in strict STE, one style for
    the filter labels, reduced motion on seven controls, and the paths in the CSV and CycloneDX
    exports.
  - These changes shipped in 0.9.10 (2026-11-17).
- **The work for 0.9.11** (2026-11-17 to 2026-11-19).
  - The text of the app in strict STE, with one name for each thing (issue 1247). A test holds the
    template text to the rules (PR 1252). All screens changed in one PR (PR 1255). The seven videos
    and the README GIF show the new text, and the video "Build a dashboard" keeps each spotlight
    in the view (PR 1258).
  - A local hook refuses a commit, a push or a post that runs even when the text linter fails (PR
    1257).
  - Older items (issue 1246, PR 1259): one page load before sign-in, a typed test fixture with no
    `dueAt` warnings, and why `uv run` builds again under faketime on Ubuntu 26.04.
  - These changes shipped in 0.9.11 (2026-11-19).
- **The work for 0.9.12** (2026-11-19 to 2026-11-21): fewer vulnerabilities in the JAVV images
  (issue 1263), and the Content-Security-Policy of the frontend server (issues 1272 and 1275).
  - A rig runs the old and the new images side by side after each image build (PR 1264).
  - The images leave out the package managers of their bases: pip, npm, npx, corepack and yarn
    (PR 1265).
  - The backend and the two scanner images moved from `python:3.12-slim` to `python:3.12-alpine`
    (PR 1267), then to `python:3.14-alpine` (PR 1269).
  - The CI test CA passes the strict TLS check of Python 3.13 and later (PR 1268). The scanner
    logs why the scope request failed. Ingest refuses JSON nested deeper than 64 levels (PR 1269).
  - The chart tooltips are DOM nodes, so the policy of the frontend server keeps their dots (issue
    1272, PR 1273). The CI job `frontend-smoke` serves the build with `serve.mjs`, and an e2e test
    fails when its page breaks the policy (PR 1274).
  - Issue 1275, the follow-ups of issue 1272: a review of PRs 1273 and 1274 and the changes after
    it, with the value of a tooltip row in the mono font (PR 1276). The browser logs each policy
    violation as `client.csp violation` (PR 1277). The dev server sends the policy (PR 1278). The
    frontend server no longer logs a 502 for a browser that left, and a long wait gives
    `backend slow` (PR 1279).
  - These changes shipped in 0.9.12 (2026-11-21).
- **The work for 0.9.13** (2026-11-21 to 2026-11-23): Node.js 26 (issue 1283).
  - The frontend image, CI and the dev setup run Node.js 26, and the frontend tests run on Vitest
    5 (PR 1285). The workflows use `actions/checkout` 7, `actions/setup-node` 7,
    `actions/upload-artifact` 7 and `astral-sh/setup-uv` 10 (PR 1287).
  - Renovate keeps PrimeVue on version 4 and `@primeuix/themes` on version 2, their last versions
    with the MIT license (issue 597, PR 1284). The dependency policy keeps Python on 3.14 (PR 1288).
  - These changes shipped in 0.9.13 (2026-11-23).
- **The work for 0.9.14** (2026-11-23 to 2026-11-25): five issues from a 0.9.13 deployment
  (issues 1291 to 1294, and issue 1313).
  - The hover boxes of the chart strips name their unit, and the band of strips does not clip the
    top line of a hover box (issue 1292, PR 1295).
  - An image name with a tag and a digest keeps its tag (issue 1294, PR 1297).
  - The API takes a Tag filter, and a past time gives the image names of that time (issue 1294,
    PR 1298). Findings takes the Tag filter and a No tag flag (PR 1300).
  - A New findings strip under Scan ingest counts the findings first seen in each day or hour, by
    severity (issue 1292, PRs 1303 and 1304). A dashboard can show it as a panel (PR 1305).
  - The Scan ingest strip and its dashboard panel take the filters that a scan record holds
    (issue 1293, PRs 1306, 1307 and 1308).
  - A range of 2 days or less that ends now starts at its exact time, on the clock of the backend
    (issue 1291, PRs 1311 and 1312). An Exact range of the time picker that ends now starts at its
    From time (issue 1313, PR 1314).
  - The audited lines of PRs 1297 to 1305 are in strict STE (PR 1315).
  - These changes shipped in 0.9.14 (2026-11-25).
- **The work for 0.9.15** (2026-11-25 to 2026-11-26): the filter list of Findings (issue 1317)
  and the first slice of the slow reads at a past time (issue 1318).
  - The facets count the image and the tag, now and at a past time (issue 1317, PR 1320).
  - The filter list of Findings has an Image group and a Tag group, and Findings has a Tag column
    (issue 1317, PR 1322).
  - The Tag and Assignee lists leave out the empty value. A long answer of the MCP tool
    `count_findings` keeps the first values of each list, and its `cut` field tells how many
    (issue 1317, PR 1323).
  - Each read at a past time writes one `past-time read` line at `info`, with the time of each
    step. At a past time, a groups cursor with no key gets a 422 before the read starts (issue
    1318, slice 1, PR 1324).
  - These changes shipped in 0.9.15 (2026-11-26).
- **The work for 0.10.0** (2026-11-26 to 2026-12-11): the slow reads at a past time (issue 1318)
  and a pass over the whole UI (issue 1347). The operator ruled that this work makes a minor
  release, 0.10.0, not 0.9.16 (PR 1367).
  - A CI test compares a reference reader and a candidate reader at a past time, on seven built
    edge cases of the scan history. A rig compares the past-time reads of `main` and of a branch
    on one store, through HTTP (PR 1336). The slices that change the reader must pass both.
  - Reads with the same inputs at a past time share one rebuild. The setting
    `JAVV_MAX_CONCURRENT_PAST_TIME_REBUILDS` limits the rebuilds at one time (issue 1341, PR 1342).
  - A read of present rows at a past time reads the rows of the latest scans, not the whole
    history (issue 1318, PR 1348). The exports at a past time do the same (PR 1351). The Findings
    screen at a past time went from about 7 s to 2.6 to 3.0 s on the dev store.
  - A rebuild reads all runs of an image, not only the first 1,000 (issue 1349, PR 1361). It
    sends fewer history searches, several at one time (issue 1363, PR 1364).
  - `frontend/DESIGN.md` §12 has the 20 design laws and the 20 practical tips (PR 1350).
  - The tokens: layered shadows, slate lines, the button font and the motion tokens (issue 1347,
    PR 1354). The shell: the slate top bar, the cluster glyph and the sidebar head (PR 1355). All
    clusters: the cluster cards, Needs attention and the count of a numbers strip (PR 1356).
  - The quiet text `--soft` passes AA on the press fill (issue 1353, PR 1359).
  - On All clusters, a change of the scanner switch moves the page with motion, not in one frame
    (issue 1365, PR 1366).
  - OpenSearch 3.10.1, and a rollback keeps the newer OpenSearch (PR 1339). Grype 0.122.1 is the
    current scanner version (PRs 1338 and 1340).
  - These changes shipped in 0.10.0 (2026-12-11).
- **0.10.1, a security patch** (2026-12-16): from 2026-12-12 to about 2026-12-15, GitHub hid the
  organization. Its images, charts and docs site were not public, and no workflow or Renovate run
  happened. A copy of 0.10.0 went to Docker Hub for one deployment. After the flag ended, the
  Renovate updates merged (PRs 1372 to 1381). Trivy 0.77.0 became the current scanner version in two
  steps (PRs 1383 and 1384), after Renovate stopped its own PR 1374. The release built all images
  again.
- **The work for 0.10.2** (2026-12-17 to 2026-12-22): the reads at a past time on a large cluster
  (issues 1371 and 1404). It also holds the problems of the UI that the operator found (issue 1409).
  - A read of one image reads the rows of that image only (issue 1371, PR 1392). The end line of a
    read names its path and the longest stop of the event loop (PR 1388).
  - The backend makes fewer full collections of the garbage collector (PR 1393). The SLA step does
    not copy each row (PR 1398).
  - The CPU steps of a read give the event loop turns, with no thread (PR 1399). A read takes its
    present rows in parts, with the first seen times at one time (PR 1402).
  - `docs/DEPLOYING.md` gives the memory of the backend for large clusters (issue 1404, PR 1406).
    The backend keeps a copy of the present rows of a read for a later read (PR 1407).
  - Each cluster has one color (issue 1409, PR 1414). A dashboard can save its cluster (PRs 1415
    and 1421). A bar of the scan chart counts images, not scans (PR 1413).
  - Each button and each row that opens something sinks 1px on a press (PRs 1412, 1417 and 1418).
    The Data inspector has a Copy button for the whole answer (PR 1411).
  - Three small corrections: no value buttons on the image page (PR 1410), the arrow of a dropdown
    (PR 1416) and the border of the scanner switch (PR 1420).
  - A read that keeps no copy and a saved cluster that JAVV does not list each write a log line
    (PR 1422).
  - CI runs the backend tests on the Python version of the images (PR 1394).
  - These changes shipped in 0.10.2 (2026-12-22). The Helm charts and the docs of the release came
    about 1 h 50 min after the release page. Six tries to push the charts failed, because the
    registry of GitHub showed a new chart too late. The seventh try passed. PR 1423 makes the next
    releases push a chart again in the same job.
- **The work for 0.10.3** (2026-12-22 to 2026-12-25): an index for the reads at a past time (issue
  1429). It has one row for each time in which a finding stays the same.
  - The index has its mapping, and the ingest writes the rows of each scan (PRs 1432 and 1433).
  - The new job `periods_sync` builds the rows from the scan history (PR 1434).
  - The Findings screen reads the index at a past time (PR 1438). The findings trend, the groups
    and the gone findings do the same (PR 1439).
  - The exports at a past time read the index in pages. A VEX export of more than 50 million
    characters works, also for the current findings (PR 1440).
  - The release job pushes a Helm chart again when the registry shows it late (PR 1423).
  - `docs/engineering/INDEX-MAP.md` tells how to read the `kev` value of a history row (issue 1344,
    PR 1428).
  - Before the release, a test compared `main` with 0.10.2 and found no wrong value in about 15,500
    comparisons. The operator then decided that the index stays.
  - These changes shipped in 0.10.3 (2026-12-25). The images, the charts and the docs published on
    the first try.
- **The work for 0.10.4** (2026-12-26 to 2026-12-30): two corrections, and a guard against slow
  reads before a release.
  - The panel Top components accepts the filter SLA breached (issue 1441, PR 1452).
  - Contributors works when people triaged more than 10,000 findings one by one. The
    measurement for issue 1457 found this fault (issue 1468, PR 1469).
  - All clusters asks only for the counts that it shows (PR 1454). Issues 903 and 884 closed as not
    planned.
  - The growth test fails when the work of a read or a push grows with the data (issue 1457, PRs
    1467 and 1470). The rules for speed are in a rule file (PR 1471).
  - The nightly test compares the newest release with `main` on a cluster with about 260,000
    findings (issue 1457, PR 1474).
  - Grype 0.124.0 is the current version (PRs 1446 and 1449), and the MCP server uses version 2.4.1
    of its library (PR 1473).
  - These changes shipped in 0.10.4 (2026-12-30). The images, the charts and the docs published on
    the first try.

## 6. Releases

Each release in `CHANGELOG.md`, with what it brought. `CHANGELOG.md` has the full list of changes.

| Release | Date | What it brought |
|---|---|---|
| 0.10.4 | 2026-12-30 | Contributors works when people triaged more than 10,000 findings one by one (issue 1468). The panel Top components accepts the filter SLA breached (issue 1441). All clusters shows its cards after 0.7 s, against 1.1 s in 0.10.3, on a store with about 260,000 findings (PR 1454). Grype 0.124.0 is the current scanner version. The tool list of the MCP server is 16% shorter. No new setting. The database schema stays 26 |
| 0.10.3 | 2026-12-25 | The reads at a past time use a new index, `javv-finding-periods-<cluster_id>` (issue 1429). On a store with about 260,000 findings, a Findings screen takes 0.5 s, and the Overview takes 0.2 s. In 0.10.2, they took 23 s and 38 s. A CSV export of all findings takes 48 s, against 182 s. The peak memory of the backend is 130 to 214 MiB in these tests, against 1.2 to 3.6 GiB. VEX exports of more than 50 million characters work. A scan push takes longer: 438 ms with 300 findings, against 334 ms. One new job and three new settings. The database schema goes from 23 to 26 |
| 0.10.2 | 2026-12-22 | The reads at a past time are faster. On a store with about 260,000 rows, a Findings screen takes 16 to 21 s. In 0.10.1, it took 29 to 36 s. The image page takes less than 1 s, against about 33 s (issue 1371). A second Findings screen at the same time takes 3 to 4 s, from a copy that the backend keeps for 120 s (issue 1404). Each cluster has one color, and a dashboard can save its cluster. The scan chart counts images. Buttons and rows sink 1px on a press (issue 1409). Five new settings. The database schema stays 23 |
| 0.10.1 | 2026-12-16 | A security patch: all images built again. The images have a newer `python:3.14-alpine` base image and newer Python and JavaScript libraries (FastAPI 0.168, gridstack 14.1.1, Vue Router 5.7.1). Trivy 0.77.0 is the current scanner version. The database schema stays the same. |
| 0.10.0 | 2026-12-11 | Issue 1347 changed the whole UI: layered shadows, slate lines and the slate top bar. All clusters has cluster cards and Needs attention, and the numbers strips count to a new value. A change of the scanner switch on All clusters moves the page with motion (issue 1365). A read of present rows at a past time reads the latest scans, not the whole history (issue 1318). Reads with the same inputs share one rebuild (issue 1341). OpenSearch 3.10.1. The database schema stays 23 |
| 0.9.15 | 2026-11-26 | Findings has an Image group and a Tag group in its filter list, and a Tag column (issue 1317). The Tag and Assignee lists leave out the empty value. Each read at a past time logs the time of each of its steps (issue 1318). The database schema stays 23 |
| 0.9.14 | 2026-11-25 | Findings takes a Tag filter and a No tag flag, and an image name with a tag and a digest keeps its tag (issue 1294). A New findings strip sits under Scan ingest (issue 1292). Scan ingest follows the scan filters of its screen (issue 1293). A range of 2 days or less that ends now starts at its exact time (issues 1291 and 1313). The database schema stays 23 |
| 0.9.13 | 2026-11-23 | The frontend image, CI and the dev setup run Node.js 26, and the frontend tests run on Vitest 5 (issue 1283). The web app uses Vue 3.5.46. The database schema stays 23 |
| 0.9.12 | 2026-11-21 | The JAVV images have 88 findings, against 1,517 on 0.9.11: Python 3.14 on Alpine and no package managers (issue 1263). Ingest refuses JSON nested deeper than 64 levels. The chart tooltips show their dots under the policy (issue 1272). The backend log shows the policy violations of the browser, and the frontend server logs `backend slow` in place of false 502 warnings (issue 1275). The database schema stays 23 |
| 0.9.11 | 2026-11-19 | The text of the app is in strict STE, with one name for each thing (issue 1247). Some labels have new names, for example the MCP level "Write and accept risks". The page loads one time before sign-in (issue 1246). The videos and the README walkthrough show the new text. The database schema stays 23 |
| 0.9.10 | 2026-11-17 | A finding shows the files where the scanner found it, on the screens and in the CSV and CycloneDX exports (issues 1077, 1199 and 1245). Two dashboard panels (issue 1176). A new layout for the finding page (issue 1205). The app says "vulnerability" (issue 1224). The popovers open from their arrow (issue 1240). Each image upgrades its OS packages (issue 1172). Grype 0.121.3. The store schema is 23, and the backend takes reports of format 5 |
| 0.9.9 | 2026-11-09 | Pages and jobs to scan a Nomad cluster and a Docker Compose host (issue 1155). The image page has one band of three columns, and Findings has a Digest filter. A saved view asks first, in a window. One close button and plain words on each screen (issues 1140 and 1152). Five new Guide sections that address you (issue 1142). The scanner images use Trivy 0.76.2 |
| 0.9.8 | 2026-11-07 | The Images CSV has the counts of each scanner (issue 1127). The Settings menu, the scope bar and the Roles table are easier to read. Windows have no border line. The install docs check the signatures of the images and charts before they run them. They tell how scanners in a different cluster get to JAVV (issues 1125 and 1126) |
| 0.9.7 | 2026-11-07 | A test with a live agent client found five errors of the MCP server (issue 1110). Each tool refuses an argument that it does not take. The tool texts tell a closed cursor. A 429 tells the limit and the wait. One row of an answer always goes out. The MCP token table fits its card (issues 1111 to 1115). A docs page connects Claude Code to the MCP server |
| 0.9.6 | 2026-11-06 | An MCP server for AI agents at `/api/v1/mcp`, off by default. MCP tokens have one of three levels, and each tool call writes an audit row (issue 1096). Add panel puts the new panel under the others (issue 1090). A video for the page "Build a dashboard" (issue 1009) |
| 0.9.5 | 2026-11-03 | Dashboard panels have their own filters (issues 999 and 1063). A filter list finds a value past the top 32 (issue 1064). Scan and image counts count findings, not the entries of a scanner report (issue 1076). The scanner chart uses Grype 0.121.1 |
| 0.9.4 | 2026-10-30 | Each window has the dark blue head of the tables (issue 1049). Text boxes, dropdowns, search boxes and window footer buttons have one look on every screen (issues 1050 and 1053). Checks and a lint rule keep them the same (issue 1055). Dashboard panels are as tall as their content (issue 1045). The release PR gets a What's new section (issue 1061) |
| 0.9.3 | 2026-10-29 | Role names show in words on every screen, and the id stays the value. Every control in a screen head is 30px high, with a 1px edge under it (issue 1039) |
| 0.9.2 | 2026-10-29 | A saved card opens its item from a click anywhere on the card, and its hover keeps the card white. The badge of a dashboard card has a color for each audience, and role names show with spaces. The primary button is slate, not coral (issue 1004) |
| 0.9.1 | 2026-10-27 | At a past time, a KEV finding gets the KEV SLA deadline (issue 1000). Segmented controls have names for screen readers (issue 1011). The docs agree with the code of 0.9.0 (issue 1017), and the bolts are frozen as history (issue 1012) |
| 0.9.0 | 2026-10-26 | No code changes after 0.8.9. It marks the 0.8.9 changes as a minor release (ruling of 2026-10-26) |
| 0.8.9 | 2026-10-26 | Composable dashboards (issue 440), the Roles card (issue 990) and the `can_export` permission (issue 243). Release 0.9.0 marks these changes. |
| 0.8.8 | 2026-10-23 | Filter counts and pairs (issues 975, 979, 980, 983) |
| 0.8.7 | 2026-10-23 | Filters take several values (issues 949, 950, 952) |
| 0.8.6 | 2026-10-20 | The audit log names each action (issue 933) |
| 0.8.5 | 2026-10-19 | Plain audit field names (issue 931). A docs folder for each release (issue 925) |
| 0.8.4 | 2026-10-19 | The loading bar and page motion (issue 902). Changes to the activity card |
| 0.8.3 | 2026-10-17 | Scan scope by owner kind (issue 891) |
| 0.8.2 | 2026-10-16 | Compose setup script (issue 869), private registries (issue 739) |
| 0.8.1 | 2026-10-15 | Guide section heads. A scheduled bulk triage checks its patch (issue 854) |
| 0.8.0 | 2026-10-14 | The bug hunt (issue 790). Planned as 0.7.3, renamed on 2026-10-14. |
| 0.7.2 | 2026-10-11 | Bug hunt changes: a fresh install, refused reads, scans by digest |
| 0.7.1 | 2026-10-10 | Bug hunt changes: navigation, the temporary password session, empty replies |
| 0.7.0 | 2026-10-09 | M10 closes. `JAVV_SECRET_KEY`. A docs version for each release |
| 0.6.3 | 2026-10-09 | A dependency update only |
| 0.6.2 | 2026-10-08 | Cluster retirement (issue 765) and a reset for a forgotten password (issue 761) |
| 0.6.1 | 2026-10-06 | The MVP release: the first that published the images and the charts, signed |
| 0.6.0 | 2026-10-06 | The three Helm charts, the javv user in OpenSearch. This release published nothing. |
| 0.5.1 | 2026-10-04 | The app images and docker compose (issue 452) |
| 0.5.0 | 2026-10-03 | The backend runs its own background jobs (D47, issue 691). Crash and maintenance pages |
| 0.4.13 | 2026-10-02 | Three layout changes |
| 0.4.12 | 2026-10-02 | Rows open from the keyboard. Filters use the names that users see |
| 0.4.11 | 2026-10-02 | Status colors, a page for unknown addresses |
| 0.4.10 | 2026-10-01 | Plain UI copy: no em dashes, no decision codes |
| 0.4.9 | 2026-10-01 | Each screen fits at 1024, 1366 and 1920 |
| 0.4.8 | 2026-10-01 | The About and Guide pages. The scanner push checked in CI |
| 0.4.7 | 2026-09-29 | Signatures on the scanner images (issue 74) |
| 0.4.6 | 2026-09-27 | Browser logs reach the backend. Failed ingests recorded and shown (issue 357) |
| 0.4.5 | 2026-07-30 | Click to exclude, more CSV exports, the package filter |
| 0.4.4 | 2026-07-27 | Filter negation and the unassigned flag (issue 349) |
| 0.4.3 | 2026-07-26 | The scanner checks that it reached the cluster it was told |
| 0.4.2 | 2026-07-19 | The jobs lease guards both doors (issue 459) |
| 0.4.1 | 2026-07-18 | The data inspector and its repair actions (issue 406) |
| 0.4.0 | 2026-07-17 | M9f: empty states, command palette, the bell, saved views v2 |
| 0.3.11 | 2026-07-17 | Cluster in the URL, CVE detail, cleanup window for each cluster |
| 0.3.10 | 2026-07-16 | M9d and M9e: audit log, scanner status, contributors, approvals, settings |
| 0.3.9 | 2026-07-11 | M9c: Running images. Grid and chip work |
| 0.3.8 | 2026-07-11 | M9c: Overview and All clusters |
| 0.3.7 | 2026-07-10 | M9b: the findings grid and triage. The UI kit, motion and toasts |
| 0.3.6 | 2026-07-10 | M9a: the frontend scaffold, the API client, the shell, the filter module |
| 0.3.5 | 2026-07-08 | M8d package type, M8e saved views, full-word severities (D46) |
| 0.3.4 | 2026-07-08 | M8b and M8c: past-time reads, audit read, running images, cluster registry |
| 0.3.3 | 2026-07-07 | M8a: occurrence snapshots and the inventory commit |
| 0.3.2 | 2026-07-07 | M7: the report queue, drain, download and the bell |
| 0.3.1 | 2026-07-07 | Scanner freshness read, settings checked at start, more metrics. M7 starts |
| 0.3.0 | 2026-07-06 | End of the audit wave (issues 185 to 192) |
| 0.2.16 | 2026-07-06 | Changes from the audit wave (issues 185 to 192) |
| 0.2.15 | 2026-07-05 | M6: CSV and VEX export, the past-time seam |
| 0.2.14 | 2026-07-05 | M6: contributors. One log line for each request |
| 0.2.13 | 2026-07-05 | M6: trends |
| 0.2.12 | 2026-07-05 | M6: faceted search and group paging |
| 0.2.11 | 2026-07-05 | M6 starts: an ingest conflict no longer gives a 500 |
| 0.2.10 | 2026-07-05 | M5d: SLA, bulk triage, the approval list |
| 0.2.9 | 2026-07-05 | M5c: decisions and projection |
| 0.2.8 | 2026-07-05 | The shared logging library |
| 0.2.7 | 2026-07-05 | Changes from the first audit (issues 138 to 144) |
| 0.2.6 | 2026-07-04 | M5b: the triage state machine and the audit writer |
| 0.2.5 | 2026-07-04 | M5a: passwords, sessions, lockout, bootstrap admin, capability RBAC |
| 0.2.4 | 2026-07-04 | M4: write aliases, retention sweep, scanner disagreement flags |
| 0.2.3 | 2026-07-03 | M3: scan order, partial merge, watermark CAS, reconcile, staleness |
| 0.2.2 | 2026-07-02 | The envelope carries the effective config (schema v3, D44) |
| 0.2.1 | 2026-07-02 | M2 snapshot and restore. Scan flags and scan scope as settings (D43) |
| 0.2.0 | 2026-07-02 | M1: the backend skeleton, index bootstrap, hardened ingest, observability |
| 0.1.2 | 2026-07-01 | The envelope carries the observed topology (schema v2) |
| 0.1.1 | 2026-07-01 | A scan failure of one image no longer stops the cycle |
| 0.1.0 | 2026-06-30 | First release: the M0 scanner package and the M0b image publish (PR 58, PR 63) |
