# Testing

Test taxonomy + conventions. The plan of an issue names the spec file of each slice. The *how*
lives here.

## Test layers

### 1. Unit - pure, fast, no I/O
The default. Anything that's a pure function of its inputs:
- OpenSearch **query/aggregation builders** (assert the emitted DSL body, not a live cluster).
- **Severity normalizer** (each scanner's vocab → `crit/high/med/low`, verbatim word preserved).
- **Projection logic** (decision precedence, `apply_both`, expiry).
- FE **option-builders** + emitted query params (Vitest).

No network, no containers. Milliseconds.

### 2. Integration - against a real OpenSearch container
For anything that depends on OpenSearch behavior (merge semantics, `update_by_query`, aggregations, CAS):
- Spin a **real containerized OpenSearch** (testcontainers / docker-compose); never mock the client.
- `pytest-asyncio` + `httpx.AsyncClient` against the actual FastAPI app + ingest path.
- Each test isolates by a unique `cluster_id` (and cleans up its indices).
- Covers: ingest round-trips, partial-doc merge, reconcile-on-commit, watermark guard, PIT two-step queries.
- **The cross-stack round trip** (issue 631) runs in `scanner-images.yml`'s compat job, per supported scanner
  version: the real binary scans the two compat fixtures, `scanner.compat --push` sends each through the real cycle
  to a real backend, and `development/scripts/check-ingest-roundtrip.sh` checks the run in the store: the
  history rows per severity against the counts of the stored scan event (both count findings, issue
  1076), its `report_entries` against the entries that were sent, the file paths of each history row
  against the paths that were sent for its finding (issue 1077), its scanner version, and the committed inventory. The
  second fixture has the same CVE in many Go binaries, so repeated rows.
  `backend/tests/test_ingest_roundtrip_script.py` runs the script on a run with a repeated entry.

**The work of a read does not grow with the data (issue 1457).** A read that loads all rows of
a cluster gives the correct answer, so a test of the answer passes. On a large cluster such a read
took up to 51 s (issue 1371). `backend/tests/test_work_does_not_grow.py` sends each read of a
cluster to a small one. Then it sends the read to a cluster with 4 times the findings, to one with
4 times the images and to one with 4 times the triaged findings. It compares the number of requests
to OpenSearch and the size of the answers. It measures no time.
- **A new GET route with the parameter `cluster_id`:** the test measures it with no change. If it
  needs another parameter, add that to `NEEDS`. If it also shows rows with no cluster, as the audit
  log does, add a filter there that leaves them out, because the other tests write such rows. If it
  has `as_of` and refuses a past time, add it to `NOW_ONLY`. If the seed has no data for it, give
  the seed data. `NO_DATA` is only for settings and tokens. A sort or a filter with a code path of
  its own gets a line in `READS`.
- **A new GET route with no `cluster_id`** fails the test until it is in `OTHERS`, with the reason
  why its work does not follow the data of a cluster.
- **When the test fails,** let OpenSearch filter, sort, count and page. Do not make the limit
  higher.
- **A read that must break a rule,** such as an export, goes in `GROWS` with the rule and the reason.
  The other rules still apply to it. The review examines each new line there. The test fails when
  such a read does not break its rule any more.
- **A push** has a test of its own. A scan with no change sends the same number of requests for 4
  times the findings. The test names the number of documents that it writes. A change of that number
  is a decision, so the pull request explains it. By design, a push loads the findings of its image,
  about 2,300 bytes for each. The test does not measure this.
- **What it does not show:**
  - the size of an answer for more images
  - the work for more scans, more decisions or more clusters. All clusters sends requests for each
    cluster (issue 903).
  - a POST that reads a cluster, such as a bulk triage
  - how much a read in `GROWS` grows. The test only knows that it does.
- **The last two tests run the readers of 0.9.14 and 0.10.2.** They show that the rules find a read
  that loads all rows.

### 3. Golden fixtures - checked-in real data + expected output
The anti-regression backbone for the data model. A real scanner envelope (or sequence of scans) in, the
expected resulting docs out. **Mandatory golden coverage for:**
- Severity canonicalization (M0)
- Golden-envelope ingest round-trip (M1 gate)
- Partial-doc merge - scanner fields update, human fields untouched (M3)
- Out-of-order scan: older run never flips **or re-creates** a finding (M3/D40 keystone)
- Clean rescan: resolved CVE drops from "now" immediately; reads as clean at T, not as prior snapshot (M3/M8b)
- Reconcile-on-commit `present=false` (M3)

Fixtures live next to the code they test (`tests/fixtures/`), are real scanner output where possible, and are
regenerated only with an explicit, reviewed reason.

### 4. E2E smoke - Playwright, real browser against the running app
For the **frontend** only: a thin set of **smoke** flows (not exhaustive UI coverage) proving the app boots
and the core loop round-trips. Keep it to a handful of fast, deterministic specs in the `Frontend` CI gate:
- App shell loads, routes render, login works, and the **degraded banner** shows when `/readyz` is down (M9a).
- **Core triage loop:** findings grid lists from a seeded backend → open a finding → a triage action persists
  and the row re-renders (M9b - the core-loop gate).
- **Server-side-everything holds:** the grid pages/filters via backend queries (assert the network calls; no
  client-side counting).
Run Playwright against a **built frontend + a seeded backend** (real OpenSearch container). The CI job
serves the build with `frontend/server/serve.mjs`, which sends the Content-Security-Policy of a deployed
JAVV. `vite preview` sends no policy (issue 1272). The dev server sends it, unless
`VITE_DEVTOOLS=true` turns it off (issue 1275). Playwright **MCP**
drives the same browser interactively during dev (authoring/debugging these specs) - see
[`TOOLING-AND-MCP.md`](../../docs/research/TOOLING-AND-MCP.md); the committed specs are what gate CI.

**As built — the spec suite (M9f slice 5, same CI job):** `frontend/playwright.config.ts` +
`frontend/tests/e2e/*.spec.ts` (`npm run test:e2e`), run right after the route walk against the
same built FE + seeded backend. Twenty-two spec files, one worker, zero retries; among them: login
round-trip incl. the bad-password path (`app.spec.ts`) · the core triage persist-and-revert loop
(`triage-loop.spec.ts`) · the degraded banner via a `/readyz` route intercept — the mount-time
health check makes it deterministic, no 30s poll wait (`degraded-banner.spec.ts`) · grid
paging/filtering asserted on the NETWORK — cursor + filter params must ride backend requests
(`paging.spec.ts`) · the `/inspect` console loops and its capability gate (`inspect.spec.ts`) ·
the grid value actions' layout rules, which jsdom cannot judge (`value-actions.spec.ts`) · the
client-events beacon end to end: a real `logger.warn` in the built app, flushed by `pagehide`,
must appear as a `client.<name>` line in the backend's log (`beacon.spec.ts`; the job writes
backend stdout to `development/e2e/logs/backend.log` for it) · a slow cluster list, where the
Findings loading row must not pass for a data row, and a click whose page is still loading when
the list lands must still open it (`slow-cluster-list.spec.ts`, issues 786 and 669) · every text
box, dropdown, search box and window footer button on each screen and in each window has the kit's
line, corner, fill and type face, and its fill and line both change under the pointer
(`kit-consistency.spec.ts`, issue 1055, and `frontend/DESIGN.md` §5) · each chart tooltip under the
policy, with a dot in each row (`chart-tooltips.spec.ts`, issue 1272) · a browser clock 40 minutes
ahead or behind draws the same hours on a strip for "Last 1 hour" (`time-range.spec.ts`, issue
1291). Selectors and login come from
`scripts/walk.mjs` (still the one owner).

**Where the suite must pass (issue 1223, D1).** The gate is the built app against the seeded
store, as in CI. A spec that reads only must also pass when it runs alone against the dev stack:
the dev server runs a development build of Vue, and the dev store has other data than the seed.
To run one spec against the dev stack, from `frontend/`:
`JAVV_BASE=http://127.0.0.1:5173 JAVV_USER=admin JAVV_PASS=<password> npx playwright test tests/e2e/kit-consistency.spec.ts`.
The dev store must have the seeded viewer `smoke-viewer` (`development/scripts/seed-smoke.sh`).

Never run these specs against the dev store, because they write to it:
- `inspect.spec.ts` runs a real staleness sweep. On 2026-11-14 it marked 82,820 dev findings stale.
- `triage-loop.spec.ts` saves a triage decision and then reverts it. The journal keeps both.
- `dashboards.spec.ts` creates dashboards and deletes them. The audit log keeps them.
- `fresh-install.spec.ts` creates a scanner token.

**A code error fails the test (issue 749).** Every spec takes `test` and `expect` from
`tests/e2e/helpers.ts`, whose `test` fails a test whose page logs `page error` or `app error`,
or throws an error it never catches. Those leave a working page on screen, so a spec's own
assertions pass over them. `page crashed` and `page failed to load` draw the error page and are
left to the specs. A test that causes a code error on purpose empties its `codeErrors` list.
`page-errors.spec.ts` proves the catching, and fails naming any spec that takes `test` or `expect`
from Playwright directly.

**A policy violation fails the test (issue 1272).** The same `test` fails a test whose page breaks
the Content-Security-Policy of the frontend server. The browser drops the style or the script that
the policy refuses, and the page stays on screen with a part missing. The policy refused the style
attributes of the old chart tooltips, so a deployed JAVV showed them as bare text. The check works
only behind `frontend/server/serve.mjs`. `chart-tooltips.spec.ts` and the two policy cases of
`page-errors.spec.ts` call `requirePolicy`: they skip on a server with no policy, and fail in CI.
`CI=false` and `CI=0` do not count as CI. Before its check, the fixture makes one round trip into
the page (`settlePolicy`), so a violation in the last moment of a test still fails it. The fixture
watches the page of the test only. A spec that opens a page in a second browser context calls
`watchPolicy` for that page. `dashboards.spec.ts` does so for the viewer. In CI the frontend server
writes its log to `development/e2e/logs/serve.log`, which the failure record keeps (issue 1275).
A test that needs a style of its own uses `addStyle` or `addStyleOnEachPage` from `helpers.ts`.
They give the style the nonce of the page. The policy refuses `page.addStyleTag`.

**As built (audit F-14/#383, CI job `frontend-smoke`):**
- **One walk, two consumers.** `frontend/scripts/walk.mjs` owns the route matrix (per-route
  *data-ready* selector, not the shell), the layout laws (no horizontal scroll · no off-viewport
  bleed outside a scroller · no sibling-card overlap) and the login flow. The CI gate
  (`scripts/ci-smoke.mjs`, run via `npm run smoke`) and the authoring visual rig
  (`scripts/visual-capture.mjs`, screenshots + HTML dumps + forced states, desktop **and** phone)
  both import it — a renamed selector breaks one file, loudly.
- **A grid row is a data row (issue 786).** The grids render their loading and empty messages as a
  table body row, and Findings shows "Loading findings…" until the cluster list arrives. A wait for
  `.tbl tbody tr` takes that message as a row, and a click on it goes nowhere. In the gate (the
  smoke and the e2e specs), a wait for or click on a grid row that could be such a message uses
  `DATA_ROW` from `walk.mjs`; `slow-cluster-list.spec.ts` delays the cluster list to hold that in
  place. The authoring rig (`visual-capture.mjs`) still has its own row waits.
- **The seed is the golden fixture.** `development/scripts/seed-smoke.sh` logs in as the bootstrap
  admin (rotating `must_change`), mints an ingest token and pushes
  `backend/tests/fixtures/envelope-trivy-golden.json` + the inventory-run commit. When the ingest
  contract changes, the fixture PR updates the smoke for free — never hand-edit a second envelope.
  It pushes that envelope to **two clusters** (issue 666): the fixture's own and a second id the
  script rewrites with `jq` at seed time (no second file), sorting after the first so a fresh
  browser still selects the golden cluster.
- **One click does what it says (issue 666).** After the walk, the smoke clicks every sidebar item,
  a fleet row of the cluster that is not selected, and (with `--core-loop`, since it writes) a
  saved view with a 7-day window, and requires each to land on its first click. A route walk by
  URL can't see a click whose state change cancels its own navigation; this phase can. It also
  opens an address no route matches and requires the not-found page inside the shell, with a
  working way back (issue 674: that address used to render an empty body).
- **Desktop-only gate** (ruling on #387): no phone layout exists yet; phone runs in the rig as
  warn-only screenshots and flips to gating when a responsive pass lands.
- **Determinism rules:** event-based waits only in the gate (no arbitrary sleeps beyond the
  route-settle pacing); deep interactions (dialogs, forced states, drafts) stay in the rig, out of
  the gate; the walk's PIT-budget env raise is documented in `docs/CONFIGURATION.md`, "CI gate values".

### 5. Image A/B - the old and the new images side by side
Each change to an image (a Dockerfile, a base image, the packages in it) gets one run of
`development/e2e/image-ab.sh` before review (operator, 2026-11-19, issue 1263).
CI builds the images and starts them, but a base or package change can still break an image
without breaking a test. The rig runs the published images and the new build one after the
other, each on a new store, and compares the image facts, the start, sign-in, ingest, every GET
route, a scan cycle of each scanner image, the log events, the times and the memory. Its
`report.md` goes in the PR body. The rig exits 1 when the two runs work differently, and the
cases of `backend/tests/test_image_ab_compare.py` hold what fails it.

### 6. The nightly test - the newest release and `main` on a large cluster
A workflow runs `development/e2e/nightly.sh` each night (issue 1457). It compares the answers of each
read on a cluster with about 260,000 findings and 30 days of scans. It also compares what a push and
the job of the period rows write, and it keeps the times. It finds a problem after the merge. The
growth test above finds a read that loads all rows before the merge.

- **A change of an answer on purpose** adds a line to `development/e2e/nightly-expected.json` in the
  same PR, with the reason. A run that fails for a line that no longer applies asks to remove it.
- `backend/tests/test_nightly_report.py` holds the comparison, what fails a run, and the form of the
  data.
- `development/e2e/README.md`, "The nightly test", tells how to read a run.

## Conventions
- **Deterministic:** freeze time; no calls to real registries/vuln-DBs; seed any randomness.
- **No fixed date where code compares it to the real clock (issue 533).** Such a test passes
  today and fails on a calendar day nobody chose. Two shapes: a *past* date read through a window
  measured from now (a `days` window, an SLA cutoff) ages out of it; a *future* date (an expiry,
  an `as_of`) stops being future. The clock may be read by the server, not the test (a route's
  default window, the SLA filter, the token mint's expiry check), so a test that never calls
  `datetime.now()` can still carry one. Fix, in this order: freeze a module-level `NOW` and inject
  it where the code takes a `now` / `t` / `anchor` (`test_query_approvals.py`); otherwise build
  the date from `datetime.now(UTC)` ± a delta. Never widen the window to buy time. Dates compared
  only with each other (ordering, equality, an explicit `t` into a pure function) are fine as
  literals.
  - **Frontend (issue 564):** the same rule, with the clock usually read inside the component or
    helper rather than the spec. Pass a frozen clock through the seam where one exists —
    `refNowMs(t, wallMs)`, `expiryStatus(…, nowMs)`, `bucketEndT(…, nowMs)`,
    `dbAgeSeconds(…, nowMs)`, `SlaCell`'s `nowMs` prop, `tokenStatus` / `mintExpiry(…, now)` —
    otherwise pin it with `vi.setSystemTime`, otherwise build the date from `Date.now()`. Note that
    `vi.useFakeTimers()` alone does **not** pin a day: its clock starts at the real now (it only
    controls how time advances).
  - **The net under the rule:** `.github/workflows/clock-drift.yml` runs weekly (and on any edit to
    itself) with the clock shifted forward — backend `+90d`, frontend `+365d` — so a date bomb
    inside that horizon fails there instead of on `main`. A red run is a finding, not a flake:
    fix the test per this rule. The run moves the clock of the tests, not the clock of OpenSearch.
    So a test can also fail because the code compares a time of the backend with a time that
    OpenSearch wrote, such as the creation time of an index. Such a test reads the two times in
    one clock (`one_clock` in `test_periods_job.py`). Reproduce locally with libfaketime:
    `uv sync --all-extras --dev` on the real clock, then `faketime -f '+90d' uv run --no-sync
    pytest …`. The `-f` is required. Without `--no-sync`, uv can build the local packages again
    under the shifted clock, and the fetch from pypi.org then fails (issue 1182). That happens
    where libfaketime also shifts file times (Ubuntu 26.04, not 24.04): uv then sees
    `pyproject.toml` as newer than the install (issue 1246). **Never against
    the shared dev store:** the admin-jobs tests run the real staleness sweep over it, and at a
    shifted clock every scanner looks silent, so every real finding goes `stale` (it happened
    2026-09-26: 60,355 findings). Point `JAVV_OPENSEARCH_URL` at a throwaway OpenSearch (tests
    and app both read it).
    If a shifted run did hit the dev store, run `uv run python -m backend.jobs.staleness` on the
    real clock — it reverts re-seen findings to their `pre_stale_status`.
- **Concurrency tests are required** where the design relies on it: concurrent ingest+triage (`retry_on_conflict`),
  out-of-order commits, reconcile-to-zero-conflicts.
- A bug fix starts with a **failing test that reproduces it**, then the fix (TDD).
- Tests assert **behavior/contract**, not internal call shapes, except for DSL-builder unit tests (whose
  contract *is* the emitted body).
- **Suite budget (#221, re-set from measurements in issue 550):** the backend Pytest step **< 5 min in
  CI** (162–257 s on `main`, 2026-09-27) and CI's own command locally (`pytest -n 2 -m "not serial"`,
  then `-m serial`) **< 7 min** (347 s on the dev store after the issue 550 fix). The old "< 90 s local"
  was never met. Bootstrap runs ONCE per session (`tests/conftest.py`); a new test file must not re-run
  `bootstrap()`/`seed_default_roles()` per test on the shared indices. If the suite drifts past the bar,
  that's a named regression — profile with `--durations=25` before adding capacity.
- **A prefixed bootstrap tears down with `drop_prefix` (`tests/os_env.py`, issue 550).** It removes
  the prefix's indices AND its index templates; templates outlive their indices. Teardowns that
  dropped only indices leaked ~1,236 templates per local run into the shared dev store, and 51k of
  them made every later test ~5× slower there while CI (always an empty store) never noticed.
  `real_os` already does this; a hand-rolled prefix fixture must call it too.
- **Store-exclusive tests get `@pytest.mark.serial`.** A test that mutates GLOBAL store state other
  tests depend on (disabling every enabled admin, wiping a shared index) poisons concurrent tests
  under `-n N` — this broke main's CI 2026-07-07 (an admin demote-race test 401'd a concurrent
  test's session). CI runs `-n 2 -m "not serial"` then `-m serial` alone; a plain local `pytest`
  is serial anyway. Prefer NOT needing the marker (unique users/cluster_ids, self-scoped sweeps) —
  it's for tests whose semantics genuinely require store-wide exclusivity.
