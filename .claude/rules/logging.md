---
paths:
  - "backend/src/**"
  - "scanner/src/**"
  - "libs/**"
  - "frontend/src/**/*.ts"
  - "frontend/src/**/*.vue"
  - "frontend/server/**"
---

# Logging (shared library on both stacks — never `console.*`, never `print`)

> **One carve-out, and it is structural, not a file list:** `print()` is allowed only inside
> `if __name__ == "__main__":` blocks — stdout-as-output for CLI entry points (the job CLIs,
> `core/tokens.py`, `core/bootstrap.py`, `auth/reset_password.py`, `tools/export_openapi.py`,
> scanner `compat.py`), enforced by `backend/tests/test_logging_discipline.py`. Everything inside a
> request path, job body, or library uses the logger. A CLI whose stdout is its answer (a token, a
> password) sends its log lines to stderr, as `auth/reset_password.py` does.

Loaded when you touch source on either stack.

One pipeline per stack, structured, event-first. Ad-hoc logging is lint-banned, not merely discouraged.

**Backend** — `structlog.get_logger()` only, configured once by
`javv_common.logging.configure_logging()` (`libs/javv-common/`). The scanner uses the *same* call, so
both emit identical JSON.
- **Event name first, context as kwargs** — never an f-string sentence:
  `log.info("scan done", image_ref=ref, findings=n, duration_s=1.2)`, not `log.info(f"scanned {ref}")`.
  Structured fields are queryable; prose is not.
- **Bind who/where once per unit of work** with `structlog.contextvars.bind_contextvars(...)`
  (`cluster_id`, `scanner`, `scan_run_id`) and every later line carries it automatically.
- **Secrets are redacted by a processor**, not by remembering: bearer tokens and sensitive-looking
  keys become `[REDACTED]` on the way out. Don't defeat it by pre-formatting a token into a string.
- Level via `JAVV_LOG_LEVEL`. INFO = progress a human wants; WARNING = degraded-but-continuing
  (skipped image, dead-letter, a cap hit); ERROR = the unit of work failed.

**Frontend** — `@/lib/logger` only (`logger.debug|info|warn|error(event, fields?)`). **`console.*` is
lint-banned** and CI fails on it. Same shape as the backend: an event name plus a fields object.

**Frontend server** (`frontend/server/`, the frontend container's Node process, issue 452) —
`server/log.mjs` only: JSON lines to stdout in the backend's shape (`timestamp`, `level`, `event`,
then fields), the backend's level names, `JAVV_LOG_LEVEL` with the same fail-fast on an unknown
name. `console.*` is lint-banned there too. It logs startup and failures only, since the backend
already writes one line per request. Redaction is by omission: no header, body or query string goes
in a line (`serve.spec.ts` greps the server for it). Its 502 falls under the exception below.

**Ops parity is not optional on bounded or streamed paths.** An endpoint that caps (413/429) logs a
`warning` *and* bumps its metric; a streaming export counts rows and bytes in the stream's `finally`,
so a client disconnect still records what left the building.

**A slow read logs the time of its steps (issue 1318).**

- Use this rule for a read or a job that can take more than about one second.
- When you add or change such a read or job, make it write one line at `info` when it ends.
- The line gives the time of each step and the size of the work, for example the rows. It can give a time, such as `as_of`. It never gives a filter value.
- The request line gives only the total time. Without the step times, the log of a deployment cannot show the slow step.
- The rule also covers the exports and the reads of a dashboard.
- `StepTimes` (`core/step_times.py`) measures the steps and gives the fields. Use it for a new line.
- The push of a host writes `host scan committed` (`services/host_ingest.py`, issue 1458). When it stops, it writes the warning `host scan stopped`. The last step in that line is the one that failed. The end of a host cycle writes `host run committed` and `host run stopped` in the same way (`services/host_run.py`).
- The reads of the host findings write `host read` (`query/host_findings.py`, issue 1461). The step `hosts` finds the hosts in the cluster. At a past time, they write `past-time read` in its place, with the same word in `read` after `host_`, for example `host_page`. The step `in_work` finds the pushes that run now. These reads hold one page in memory, so they write no `past-time read started`.
- The list of the hosts, its filter counts and the scans of one host (`query/host_list.py`) write the same two lines. Their step `records` reads the newest record of each host. The steps `order` and `counts` are for the list and the top hosts.
- The past-time reads write `past-time read` (`query/as_of_t.py`). They also write `past-time read started` when their work starts. A read that an OOM kill stops then still shows in the log (issue 1341). A read of present rows reads the rows of the latest scans, not the history: its step is `rows`, not `history`, and it adds the step `first_seen`. It reads its rows and the first seen times at one time. Thus the two steps overlap, and the sum of the steps can be more than `total_ms` (issue 1371).
- With `JAVV_MAX_CONCURRENT_PAST_TIME_HISTORY_SEARCHES=1`, a read of present rows reads the first seen times after the rows.
- The end line of a past-time read names the path in `path` (`periods`, `present_rows` or `full_rebuild`).
- The end line also gives the longest stop of the event loop in `loop_block_max_ms` (issue 1371). That is one stop, not the wait of a request: one `/healthz` takes about 11 turns of the loop and can wait for a stop in each. On the plain asyncio loop (a job from the command line), two stops with one turn between them count as one. The served backend runs on uvloop, which counts them apart. A page of present rows that shows the paths adds the step `paths` (issue 1318, slices 3 to 5).
- An export at a past time adds the step `paths` for its rows that have paths. It gives its rows to the report drain in pages, and the step `write` is the time that the drain uses for them (issue 1429). An export that stops early writes no end line of the read. Each end line of an export of the report drain gives `total_ms` (issue 1318, slice 6).
- The reads of the findings ask the period rows first (`query/as_of_periods.py`, issue 1429). Only a page of gone findings with the sort on the last scan does not. Their steps are `check`, `triage`, `search` and `last_scans`. When the period rows cannot give the answer, the read takes the history. Its end line then gives the `history_reason`, and `javv_past_time_history_reads_total` counts it.
- A read that rebuilds the history reads all scan records of each scanner and image. Its end line gives their number in `runs` (issue 1349).
- After a read of present rows ends, the backend keeps a copy of its rows (`query/as_of_keep.py`, issue 1404). A later read with the same inputs takes the copy and runs only its own steps, such as `filter` and `paths`. Its end line gives `kept: true` and the age of the copy in `kept_age_s`. A read whose rows the backend does not keep writes `past-time copy not kept` with its `reason`.

**One exception: a rejection an unauthenticated sender can repeat with no budget is metric-only**,
because a line per request would let the sender choose our log volume. Today that is ingest's 401,
decided before any token is known. A rejection with a budget but an attacker-chosen key logs at most
once per key per window (ingest's 429); the frontend server's 502 while the backend is down logs
once per window with the count it held back. Everything past authentication logs a warning, since the
per-token rate limit already bounds it (issue 523).
