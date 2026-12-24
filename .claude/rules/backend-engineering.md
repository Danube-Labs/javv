---
paths:
  - "backend/src/**"
  - "scanner/src/**"
  - "libs/**"
  - "backend/tests/**"
  - "scanner/tests/**"
---

# Day-one engineering rules (from `docs/research/STACK-BEST-PRACTICES.md`)

Loaded when you touch backend or scanner source.

- `AsyncOpenSearch` only in request paths (no sync client / blocking calls in `async def`); one client in
  `lifespan`, injected via `Depends`, `await`-closed on shutdown.
- `extra="forbid"` on all **request** models; validate `cluster_id` shape at the edge.
- `dynamic:false` + explicit `keyword`/`text` mappings on every index template. Never aggregate on `text`.
- Always inspect `_bulk` `response["errors"]` + per-item status; backoff on 429/503 (the only flow control
  without a broker - make it a shared, well-tested helper).
- Time-series indices: partition by `cluster_id`, monthly rollover, 1 primary shard, **drop whole indices**
  for retention. **`delete_by_query` is not banned outright**: the rule targets the time-series
  append family. The rule permits five uses, and each one says so in its own header. A sixth needs a ruling:
  - `jobs/findings_cleanup.py`: the `findings` cache.
  - `jobs/report_sweep.py`: small bounded ops indices.
  - `jobs/session_sweep.py`: expired `system-sessions` rows (issue 532).
  - `admin/cluster_delete.py`: the rows of one retired cluster in the shared indices, always on an exact
    `cluster_id` term (issue 765). Its next-night pass does the same for rows written after the delete
    (issue 778).
  - `jobs/periods_sync.py`: the period rows that ended before the oldest scan of a cluster, always on an
    exact `cluster_id` term and the end time (issue 1429, R3).
- PIT + `search_after` (delete the PIT in `finally`) for deep paging/sweeps; `from/size` only under 10k.
- **Logging** has its own rule (`.claude/rules/logging.md`, loads alongside this one) — a shared
  library on both stacks, never `console.*`/`print`.
