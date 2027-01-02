# JAVV - Index map & mappings (v4)

> **Living doc** (formerly `INDEX-MAP_v4.md` in the old `V4/` folder — suffixes dropped 2026-07-16, #410).
> The v1–v3 evolution trail is frozen in `.deprecated/`; version markers are reserved for frozen generations.

> **The single source of truth for every OpenSearch index**: name, partition key, rollover/retention, and
> pinned mapping. Supersedes the scattered field tables in `PLAN` §5.x. Captured 2026-06-21. All indexes:
> `dynamic: false`. Enum/casing fields use the shared `lc` lowercase normalizer (verbatim in `_source`,
> normalized for aggs/filters - D16). Companion: `FLOW-EXAMPLE.md` (worked example). Diagrams: Mermaid.

## Summary - rolls over or not?

| Index | Shelf | Partition | Rollover | Retention |
|---|---|---|---|---|
| `javv-finding-occurrences-<cluster_id>-*` | append (history) | cluster | **yes** (lifecycle job: size/age/docs) | per-cluster drop-whole-index; **bounds how far back time-travel goes**; a cluster delete drops the cluster's series (issue 765) |
| `javv-scan-events-<cluster_id>-*` | append (trends + **commit catalog**) | cluster (scanner = field, D38) | **yes** | per-cluster drop-whole-index; a cluster delete drops the cluster's series (issue 765) |
| `javv-images-<cluster_id>-*` | append (inventory snapshots, per `inventory_run_id`) | cluster | **yes** | per-cluster drop-whole-index; a cluster delete drops the cluster's series (issue 765) |
| `javv-inventory-runs-<cluster_id>-*` | append (**inventory commit manifest**, 1/run) | cluster | **yes** | per-cluster drop-whole-index; a cluster delete drops the cluster's series (issue 765) |
| `javv-ingest-failures-<cluster_id>-*` | append (pushes rejected past the token check, issue 357) | cluster (scanner = field) | **yes** | per-cluster drop-whole-index (the same `retention_days`); a cluster delete drops the cluster's series (issue 765) |
| `javv-host-scans-<cluster_id>-*` | append (one record for each host in each scan cycle, and one for the cycle, issue 1458) | cluster (scanner = field) | **yes** | Drop of whole indices, with the `retention_days` of the cluster. A cluster delete drops the series. |
| `javv-finding-periods-<cluster_id>` | mutable (**period rows**, issue 1429) | cluster | **no**: one index behind an alias | The lifecycle sweep never rolls or drops it. The job `periods_sync` deletes the rows that ended before the oldest scan. A cluster delete drops it. |
| `javv-host-findings-<cluster_id>` | mutable (**the vulnerabilities of the hosts**, issue 1458) | cluster | **no**: one index behind an alias | The lifecycle sweep never rolls or drops it. A cluster delete drops it. No job deletes its old rows yet (issue 1461). |
| `system-audit-log-*` | append (human-state timeline + trail) | time | **yes** (fleet settings; rollover-ONLY in the sweep - task F m-6, #143) | **keep long** - the sweep NEVER retention-drops it (no expiry in MVP) |
| `javv-metrics-*` *(v1.1)* | append (downsample rollup) | cluster | **yes** | keep long (tiny) |
| `findings` | mutable current-state ("now" cache) | none (field `cluster_id`) | **no** | `stale`/`present` are **flags**; `delete_by_query` only after a **long** window (D37/M12), or for a deleted cluster (issue 765) |
| `javv-scan-watermarks` | mutable (per-digest commit pointer) | none (field `cluster_id`) | **no** | bounded by live fleet; prune with `findings`, and with a deleted cluster (issue 765) |
| `javv-scan-orders` | mutable (**authoritative** `scan_order` counter, D45) | none (field `cluster_id`) | **no** | **none, ever** — `#clusters × #scanners` docs; rebuild-state never touches it. The one exception is deleting a whole cluster (issue 765), which removes that cluster's counters with the rest of it |
| `system-decisions` | mutable (source of truth) | none | **no** | none (lifecycle-stamped; kept for time-travel/audit), except a deleted cluster's (issue 765) |
| `system-users` | mutable | none | **no** | none |
| `system-roles` | mutable (capability bundles) | none | **no** | none |
| `system-tokens` | mutable | none | **no** | manual revoke; a deleted cluster's are deleted (issue 765) |
| `system-mcp-tokens` | mutable (one doc per MCP token, `_id` = its name, issue 1096) | none | **no** | none: manual revoke, and a revoked token stays, disabled, so its name stays taken |
| `system-sessions` | mutable | none | **no** | refused on lookup once `expires_at` passes; deleted by the session sweep (`jobs/session_sweep.py`) after `JAVV_SESSION_SWEEP_GRACE_HOURS` more (default 24h), revoked rows included |
| `system-config` | mutable | none | **no** | none, except a deleted cluster's per-cluster docs (issue 765) |
| `system-tags` | mutable *(planned — not yet created by bootstrap; the tags feature is post-MVP)* | none | **no** | none |
| `system-views` | mutable | none | **no** | none |
| `system-dashboards` | mutable | none | **no** | none: the owner or a holder of `can_manage_settings` deletes one, with `can_edit_dashboards` |
| `system-notifications` | mutable | none | **no** | No job deletes them by age or by read state. The user deletes one (`DELETE /api/v1/notifications/{id}`). The retirement sweep deletes a `cluster_retiring` notice when the cluster scans again or returns. A cluster delete deletes the notices of that cluster (issue 765). |
| `system-reports` | mutable | none | **no** | TTL sweep (`JAVV_EXPORT_TTL_HOURS`, default 24h); a deleted cluster's go with it, chunks included (issue 765) |
| `system-report-chunks` | mutable | none | **no** | TTL sweep with its parent report |
| `system-jobs` | mutable (one lease/status doc per background job kind). The kinds are the three repair actions (issue 406) and six scheduled-only jobs (issues 691, 765 and 1429) | none | **no** | none — bounded at one doc per job kind |
| `restored-*` | copies a restore writes (**Settings › Data & OpenSearch**, `restored-<index>`), never read by JAVV | none | **no** | none: promoting or deleting a copy is a manual step; a cluster delete leaves the copies of that cluster's data in place |

**OpenSearch's `javv` role (issue 729) is drawn from this table:** `findings`, `javv-*` and `system-*` for everything JAVV reads and writes, and `restored-*`, the one pattern outside them, which it may only create and write (a restore). A new index outside these patterns needs the role changed with it (`docs/DEPLOYING.md` § An OpenSearch of your own, the compose file's `configs`).

**Time-travel horizon = per-cluster, "as far back as the data in OpenSearch allows"** - i.e. the oldest
retained `javv-finding-occurrences-<cluster_id>-*` / `javv-images-<cluster_id>-*` window, paired with
`system-audit-log` (kept long) for the human-state dimension. Each cluster's reach is set by its own
retention.

---

## Append shelf (time-partitioned · roll over · drop-whole-index)

### `javv-finding-occurrences-<cluster_id>-*` - full per-scan snapshots (point-in-time scanner facts)
1 immutable row per finding per scan. `_id = hash(scan_run_id + finding_key)` (idempotent). Settings: 1
primary shard, monthly rollover.
```
@timestamp        date          scan time (one value per scan_run_id); display only - not the ordering key (D40)
ingested_at       date          SERVER-stamped append time - the retention age basis (task F m-4, same rule as scan-events/images)
scan_run_id       keyword       the snapshot's run (valid only if a scan-events commit doc exists)
scan_order        long          backend-allocated (D45) monotonic per (cluster,scanner); ordering key (D40/C-r3)
commit_key        keyword       = scan-events commit_key; exact-tuple membership for the symmetric query (D39)
cluster_id        keyword       tenant + routing
scanner           keyword
image_digest      keyword       reconstruction identity (content-addressed)
namespaces        keyword[]    distinct namespaces the digest runs in — a digest can span several (D30 dedup); ns filter = array-contains
vuln_id           keyword       CVE pivot (= cve_id elsewhere)
package_name      keyword
package_version   keyword       (= findings.installed_version)
finding_key       keyword       per-row identity
severity          keyword/lc    as-of-then (verbatim in _source) - display/evidence only
severity_canonical keyword      D46 (#274): the full-word canonical query key, as-of-then
cvss              float         as-of-then
fixable           boolean
fixed_version     keyword
ptype             keyword       package type (M8d/B-1): "os" | ecosystem string; null on v3-era rows
kev               boolean       as-of-then, grype only (issue 1000, mapping v20): the past-time SLA deadline; absent on older rows
locations         keyword[]     as-of-then (issue 1077, mapping v23): the files of the finding in this scan, at most 64, sorted; index:false + doc_values:false (kept in _source, never searched); [] when the scan sent no path; null when the scan was schema 3 or 4 (paths not reported); absent on older rows
locations_total   integer       as-of-then (issue 1077): the full number of paths, also past the cap of 64; null when the scan was schema 3 or 4
schema_version    short
```
*(No `severity_rank` here - OE-5/D38; as-of-T severity sort uses a fixed order map
`crit>high>med>low>negligible>unknown`. No `status` field - absence in a later snapshot = resolved.)*

**Read `kev` from `_source` (issue 1344).** Do not filter, sort or count on `kev` in OpenSearch here. An
upgrade changes only the template, not the mapping of a backing index. Thus an index from before mapping
v20 keeps `kev` in `_source` but does not index it. A filter on `kev` finds no rows there, and OpenSearch
gives no error. The rows from before mapping v20 have no `kev` value at all.

**Read via the catalog (R-CATALOG, D37/D40).** Never `sort @timestamp desc, size 1` on occurrences. First get
the **max-`scan_order`** committed `scan_run_id` from `javv-scan-events` (order by `scan_order`, not
`@timestamp` - D40/C-r3). Then read occurrences for **that exact run** (zero rows = clean image; a clean
rescan writes no rows here). **Symmetric "which images had CVE-Y at T" (D39):** Step 1 pages the
`javv-scan-events` catalog for the **max-`scan_order`** committed `commit_key` per digest ≤ T; Step 2 =
`commit_key IN {…} AND vuln_id=Y` here - **not** a composite "latest snapshot per digest" over occurrences.

### `javv-scan-events-<cluster_id>-*` - receipts + severity-count trends + **commit catalog**
1 immutable doc per (image, scanner, scan). **`scanner` is a field, not in the index name** (D38/M15).
**Authoritative commit catalog** (F1/R-CATALOG, D37): an occurrences snapshot is "latest" only if a matching
doc exists for its full `commit_key` 4-tuple; the point-in-time read resolves the latest committed
`scan_run_id` **here first**, then reads occurrences for that run. A **clean scan still writes a doc**
(`total:0`). `_id = hash(scan_run_id + image_digest + scanner)`. 1 primary shard, monthly rollover.
```
@timestamp        date          display only - NOT the ordering key (D40)
ingested_at       date          SERVER-stamped append time - the retention age basis (task F m-4, #143)
scan_run_id       keyword
scan_order        long          backend-allocated (D45) monotonic per (cluster,scanner); the catalog ordering key (D40/C-r3)
commit_key        keyword       hash(cluster_id + scanner + image_digest + scan_run_id) - 4-tuple commit identity (D37/H3); READ RULE: a rollover-straddling retry duplicates docs across backing indices - count/trend reads dedup by commit_key (cardinality), never raw doc counts (task B, #139)
cluster_id        keyword
scanner           keyword
scanner_version   keyword       self-reported binary version (D41); Trivy Trivy.Version / Grype descriptor.version
scanner_db_version keyword      vuln-DB schema version (D41); Grype descriptor.db.status.schemaVersion / Trivy per-cycle `trivy version` call (#96)
scanner_db_built  date          vuln-DB build time (D41); Grype descriptor.db.status.built / Trivy VulnerabilityDB.UpdatedAt (#96)
effective_config  object (enabled:false)  what the cycle ran with (D44/FR-25): {tuning: per-scanner flags, scope: applied D43 ScanScope} - _source-only (not indexed/aggregatable, display+audit read it off the doc); scan-events ONLY, not findings/images
namespaces        keyword[]    distinct namespaces the digest runs in — a digest can span several (D30 dedup); ns filter = array-contains
image_repo        keyword
image_digest      keyword
tag               keyword
app               keyword
crit high med low negligible unknown total fixable   integer   FINDINGS of the run, one per finding_key (issue 1076): build_docs merges report entries of one key (last wins) and counts by the server severity; total = sum of buckets; clean scan = all 0. Runs stored before mapping v21 counted report entries
report_entries    long          rows of the scanner report in the envelope (issue 1076, v21) - >= total; a report repeats a finding once per file that holds the package. No screen reads it: the audit match with the report. Absent on runs stored before v21. Like any field a version adds to an append series, the template carries it and each cluster's current backing index maps it from its next rollover; until then it is in _source only (the round-trip script reads _source)
schema_version    short
```

### `javv-images-<cluster_id>-*` - inventory snapshots ("running images")
1 immutable doc per (image, scan); each cycle shares one **`inventory_run_id`**, certified complete by a
manifest in `javv-inventory-runs-*` (below). **"Running images now / at T" = the images of the latest
`status=committed` `inventory_run_id` ≤ T** (R-CATALOG, D37/D39) - *not* latest-doc-per-digest, and never an
uncommitted/partial run; an undeployed image is absent from the next committed run and disappears at that run
(no sweep). `_id = hash(scan_run_id + image_digest)`. 1 primary shard, monthly rollover.
```
@timestamp        date
ingested_at       date          SERVER-stamped append time - the retention age basis (task F m-4, #143)
scan_run_id       keyword
inventory_run_id  keyword       the complete inventory run; "running now" = images in the latest one (D37/H5)
cluster_id        keyword
image_digest      keyword
image_repo        keyword
tag               keyword
namespaces        keyword[]    distinct namespaces the digest runs in — a digest can span several (D30 dedup); ns filter = array-contains
app               keyword
scanners          keyword[]     scanners that reported this image this run
crit high med low negligible unknown total fixable   integer   = the scan event's counts: findings, not report entries (issue 1076)
trivy_count grype_count count_delta                  integer   count-disagreement pair (D5b) - each side the findings total of its scanner's latest committed scan
replicas          integer       observed at scan time
schema_version    short
```

### `javv-inventory-runs-<cluster_id>-*` - inventory commit manifest (D39/H4-r2)
1 immutable doc per inventory run - the **catalog for inventory completeness** (the images analog of
scan-events). Written **last**, after the `javv-images` bulk for that run succeeds. "Running images now / at T"
reads only `status=committed` runs **ordered by `inventory_order`** (not `@timestamp` - D40/F-r3), so a partial
run is never mistaken for the live inventory (it falls back to the prior committed run + the staleness banner).
A committed run with zero images is read like any other: it means the cluster runs nothing in scope. A run is partial when an image that **was scanned** did not land (a dead-lettered
push). An image the scanner could not scan at all is not expected, so it does not make the run partial: it is
absent from that run's inventory. The exception is a cycle in which no image scanned: the scanner sends the
discovered count, the run is partial, and the last good inventory keeps answering. `_id = inventory_run_id`. 1 primary shard, monthly rollover.
```
@timestamp        date          run completion time (display)
inventory_run_id  keyword       = the run's id
inventory_order   long          backend-allocated (D45 basis) monotonic per cluster; the "running at T" ordering key (D40/F-r3)
cluster_id        keyword       tenant + routing
started_at        date
completed_at      date
expected_count    integer       images the scanner scanned this run (one it could not scan is left out; all discovered when none scanned, issue 633)
written_count     integer       image docs successfully appended (== expected_count when committed)
status            keyword        committed | partial | failed   (only committed is read)
schema_version    short
```

### `javv-ingest-failures-<cluster_id>-*` - failed-ingest records (issue 357)
1 immutable doc per push the ingest route **rejected after the token check** — the data behind
scanner status's failed-ingests table (When · Scanner · Image · Stage · Error). The 401 and the
pre-token 429 write **nothing**: a write per anonymous request would let a sender choose our write
volume; past the token, the per-token rate limit bounds it. **Routed on the token's
`cluster_id`/`scanner`, never the payload's** (a `scope_mismatch` envelope's self-declared cluster is
the untrusted value). Recording never changes the response: a failed write is logged, counted in
`javv_ingest_failures_unrecorded_total`, and swallowed (`services/ingest_failures.py`). JAVV sees only its own refusal, so there is **no status/retry
field** — retries and dead-lettering stay scanner-side (A-7/D-4). `_id = failure_id`. 1 primary
shard, monthly rollover, retention = the lifecycle's per-cluster `retention_days` (drop-whole-index).
```
@timestamp        date          server time of the rejection
ingested_at       date          same server stamp - the retention age basis (task F m-4)
failure_id        keyword       uuid4 hex; = _id; the unique tiebreak for the newest-first paged read;
                                also on the route's `ingest rejected` warning (row ↔ log-line join)
cluster_id        keyword       the TOKEN's cluster (tenant + routing)
scanner           keyword       the TOKEN's scanner - a field, never in the index name (D38)
stage             keyword       receive | decode | validate | authorize | store
reason            keyword       the javv_ingest_rejected_total label: too_large | bad_gzip | bad_json |
                                invalid_envelope | unallocated_order | clock_skew | scope_mismatch |
                                storage_error
status            short         the HTTP status the scanner was sent
error             keyword       index:false, doc_values:false - display only. Server-authored: the
                                response text, plus the first validation error's location + type
                                (never the rejected input); control chars stripped, ≤ 512 chars
image_ref         keyword       ignore_above 512; best-effort, null until the body parsed as an
                                object; sender-supplied, so capped + stripped like `error`
schema_version    short
```

### `javv-host-scans-<cluster_id>-*` - the hosts of each scan cycle (issue 1458)
1 doc per (host, scanner, scan cycle), and 1 per (scanner, scan cycle). A record of a host holds
the counts of its scan, and not the findings. A scan with no findings also has a record. 1 primary shard, monthly
rollover, retention = the `retention_days` of the cluster (drop-whole-index). A drop does not touch the past-time reads
of the images. The push of a host writes it (`services/host_ingest.py`). The `_id`
is hash(scan_run_id + host_id + scanner), so a second scan of a host in the same cycle replaces the record. A late scan
does not replace the record of a scan, because the rows had the first one. It replaces the record of a host with no scan. The counter of
`scan_order` reads these records too, when it corrects itself.

- **The end of a cycle** (`services/host_run.py`, for `POST /api/v1/ingest/host-run`) writes a record for each host with no
  scan. It has the `state` and the `reason`, and no counts. It has the `_id` that the scan of the host uses, so a push
  that arrives later replaces it. JAVV itself writes the reason `push_missing`: the scanner reported the host as scanned,
  but JAVV had no scan of it.
- **The record of the cycle** (`kind: run`) comes last. So a cycle with this record has all its hosts. Its `_id` is `run:` +
  hash(scan_run_id + scanner).
- **How to read the hosts of a cycle:** take the `kind: run` record with the largest `scan_order` for a scanner. Then read
  the records with its `scan_run_id` and `kind: host`. An index can roll over in a cycle, so read all indices of the
  cluster.
- **At a past time T,** take only the `kind: run` records and the later scans with `@timestamp <= T`. This is the time
  of the scan, as in `valid_from` of the rows. The hosts of the newest cycle have no time limit. A second scan of a host
  in that cycle replaces its record, and the new record has a later time. A push that
  arrives after the end of a cycle changes the record of its host, also for a T in the past.
- **Two records of one host:** an `_id` is unique in one index only. When an index rolls over between two writes for a host in
  one cycle, the host has two records. The record with `state: scanned` counts more, then the one with the newest
  `ingested_at`. So a count of the records can be too high. Count the values of `host_id`.
- **A host with no scan in the newest cycle** keeps its open rows in `javv-host-findings`, with `present: true`. They are from
  its last scan, and the reads show them.
- **The hosts in the cluster** (`query/hosts.py`, issue 1461), for each scanner: the hosts with a record of the
  newest cycle, which is the `kind: run` record with the largest `scan_order`. Also each host with `state: scanned` in a
  record with a larger `scan_order`. With no `kind: run` record, each host with `state: scanned` counts. Each read of the host findings gets these names first, and then takes the rows of these hosts only.
- **The newest record of a host** (`query/host_list.py`, issue 1461): a host with a record of the newest cycle and a later
  scan has two records that count. The list of the hosts takes the one with the largest `scan_order`, for each scanner.
  A search alone cannot do that for a filter, so the backend compares the records.
- **A scanner that stopped for longer than the `retention_days`** has no record here. Then the reads show no host and no
  finding of this scanner, and its rows stay in `javv-host-findings`. The next scan shows them again.
```
@timestamp        date          scan time
ingested_at       date          SERVER-stamped append time - the retention age basis (task F m-4)
kind              keyword       host | run
state             keyword       of a host: scanned | not_scanned | not_supported (mapping v29)
reason            keyword       why the host has no scan, a short code: push_missing, or a code of the scanner (mapping v29)
hosts             integer       of a run: the number of its hosts at the end of the cycle (mapping v29)
scan_run_id       keyword
scan_order        long          from the same counter as the scans of the images (D45)
cluster_id        keyword       tenant + routing
scanner           keyword       a field, never in the index name (D38)
scanner_version   keyword
scanner_db_version keyword
scanner_db_built  date
host_id           keyword       the name of the node
host_group        keyword       the node pool
os                keyword
kernel            keyword       the kernel that runs
restart_needed    boolean       a newer kernel is installed than the one that runs
crit high med low negligible unknown total fixable   integer   the rows of the scan, one for each vulnerability in each source package
report_entries    long          the findings of the scanner in the push, one for each package - >= total
left_out          long          the findings of the other installed kernels, which the scanner did not send
applied           boolean       false for a late scan: it has its record, but it changed no row
schema_version    short
```

### `system-audit-log-*` - structured human-state timeline + trail (SND-2; required for time-travel)
1 immutable, **structured** row per field change (not prose). Source for reconstructing human state at any T
(replay ≤ T in deterministic order, latest-entry-per-field wins) and for Contributors/compliance. Append-only
via a **create-only role** (SEC-1). Time-rollover, **kept long**. Schema enriched for faithful replay (D38/H8).
```
@timestamp        date
event_id          keyword       unique per event; tiebreak for UNRELATED events - same-(entity,field) order by `revision` (D40/H-r3); no monotonic counter (D39/H6-r2)
actor             keyword       user_id (or "system")
action            keyword       enum: assign|note|acknowledge|risk_accept|not_affected|resolve|reopen|
                                login|logout|pwd_change|role_change|token_mint|token_revoke|decision_revoke|...
entity_type       keyword       finding|decision|user|token|session|... (what kind of thing changed)
entity_id         keyword       the entity's id (finding_key for findings, decision_id for decisions, ...)
finding_key       keyword       convenience target for finding actions (= entity_id when entity_type=finding)
target_ids        keyword[]     bulk actions: the FROZEN set of affected ids (not a selector, not a count - H8)
target_selector   object        {cve_id, scope} kept for provenance; replay uses target_ids
result_hash       keyword       hash of the affected-set (audit integrity for very large bulk actions)
result_count      integer       size of the affected set
cluster_id        keyword
field             keyword       e.g. state|assignee|notes
field_type        keyword       scalar|text|json - how to interpret old/new value
revision          long          the finding's resulting version (CAS write); replay orders same-(entity,field) by this, not event_id (D40/H-r3)
old_value         keyword       scalar/text values
new_value         keyword
old_value_json    object        non-scalar before-image (when field_type=json)
new_value_json    object        non-scalar after-image
decision_id       keyword       links to system-decisions when relevant
schema_version    short
```

### `javv-metrics-*` *(v1.1, deferred)* - downsample rollup (cheap multi-year trends, lossy counts).

---

## Mutable shelf (single index · no rollover)

### `findings` - current-state "now" cache (the fast grid)
1 doc per `finding_key`. Scanner fields **partial-merged** each scan (a partial-doc `_update` of scanner
fields only - merge semantics leave human fields untouched; **no preserve script**). Human fields are a
**projected cache** of `system-decisions` + `system-audit-log`. **Reconcile-on-commit** (D37/C2): a committed
scan for `(digest, scanner)` runs `update_by_query` setting `present=false`/`resolved_at` on findings whose
`last_scan_order < the new run's scan_order` (D40 newer-scan-wins — not `last_scan_run_id` equality), so
resolved CVEs leave the "now" grid immediately. **`stale`/`present` are
flags, not deletes** (D37/M12): `delete_by_query` runs only after a **long** retention window (or once gone
from inventory that long), never on the freshness timer. Both create and update are **newer-scan-wins**: a run
skips the cache when its `scan_order ≤ doc.last_scan_order` **or `< the per-digest `javv-scan-watermarks`
watermark** (D40/C-r3 - the watermark also guards *creates*, which per-doc state can't), runs **after** the
commit doc lands (D39/H3-r2), and the reconcile `update_by_query` **retries scoped until zero conflicts**
(D40/E-r3). A crash before the merge self-heals via the scanner-cache rebuild (D40/D-r3).
**Presence ⟂ state (D39/M10-r2):** `present`/`resolved_at` (scan-presence) is orthogonal to `state` (human
lifecycle + system `stale`) - `present=true` = on the latest committed scan; `present=false` + healthy scanner
= resolved-by-scan (fixed); `state=stale` = scanner silent. Every "now" query **must** filter on both
(`present=true` + the screen's `state`) and carry `cluster_id`+`scanner`. Settings: `lc` normalizer; start at 1
primary shard (route/shard by `cluster_id` only if it ever grows large - it scales with live fleet, not time).
**Namespace is multi-valued (D30):** digest-dedup collapses N pods of one image into one scan, but those pods
can live in different namespaces - so `namespaces` is a `keyword[]` (matching the schema-v2 scanner envelope),
not a scalar. `finding_key` excludes it (a vuln is a property of the image, not the namespace). A namespace
filter is an array-contains `terms` match, so the **same** finding surfaces under every namespace it runs in;
per-namespace finding counts therefore **overlap** (only the all-namespaces total is deduped). Resolves the
`namespaces[]` vs singular `namespace` mismatch (project audit finding #1).
```
finding_key       keyword       _id = hash(cluster_id+image_digest+scanner+cve_id+package_name+installed_version)
cluster_id        keyword
scanner           keyword
image_digest      keyword
image_repo        keyword
tag               keyword
namespaces        keyword[]    distinct namespaces the digest runs in — a digest can span several (D30 dedup); ns filter = array-contains
app               keyword
cve_id            keyword
package_name      keyword
installed_version keyword
severity          keyword/lc    verbatim in _source (D16) - display/evidence only
severity_canonical keyword      D46 (#274): the full-word canonical QUERY key (critical|high|medium|low|negligible|unknown) - filters+facets target this
severity_rank     byte          5..0 - sort/range key (findings only - OE-5)
cvss              float
fixable           boolean
fixed_version     keyword
epss              float          grype only (null for trivy)
kev               boolean        grype only
ptype             keyword        package type (M8d/B-1): "os" | verbatim-lowercase ecosystem; null until a v4 scan observes (D30 heals)
locations         keyword[]      the files where the scanner found the finding (issue 1077, mapping v23): the paths of all the report entries of the finding key, joined, sorted, at most 64; index:false + doc_values:false (kept in _source, never searched); scanner field, refreshed per scan; [] when the scan sent no path; null when the scan was schema 3 or 4 (paths not reported)
locations_total   integer        the full number of paths, also past the cap of 64; 0 when the scan sent no path; null when the scan was schema 3 or 4
disagree          boolean        precomputed severity disagreement (D5a)
first_seen_at     date           full precision (not day-grain - D37/M13)
sla_clock_at      date           materialized D21 group clock (issue 363): min first_seen_at across the (cve_id, image_digest) group, cross-scanner, PRESENT rows - derived family like `disagree`, owned by services.sla_clock (recomputed per digest at commit; rebuild-state = backfill/heal). The overdue FILTER ranges on it against live-policy cutoffs; the VERDICT stays read-time (never stored - FR-10 instantness)
last_seen_at      date           full precision; freshness/stale timer reads this
last_scan_run_id  keyword        the run that last reported this finding (D37/C2)
last_scan_order   long           newer-scan-wins guard key: create/update no-op if scan_order ≤ this OR < digest watermark (D40/C-r3)
last_scan_at      date           committed run @timestamp (display)
present           boolean        false once a later committed scan for its (digest,scanner) omits it (D37/C2)
resolved_at       date           when reconcile-on-commit flipped present→false (nullable)
state             keyword        human cache: open|acknowledged|not_affected|risk_accepted|resolved|stale
vex_justification keyword        CISA five (required iff not_affected)
assignee          keyword
notes             text
pre_stale_status  keyword        prior state, for revert on re-push or once confirmed gone; while stale, decision projection keeps it current (issue 705)
state_decision_id keyword        projection provenance (M5c): the decision that set `state`; null = human/direct (direct action outranks rules); expiry-refresh finds projected findings by it
schema_version    short
```

### `javv-scan-watermarks` - per-digest committed-scan watermark (D40/keystone)
The serialization point that makes newer-scan-wins safe **including creates** (per-doc `findings` state can't
guard a finding that doesn't exist yet). 1 doc per `(cluster, scanner, image_digest)`. At commit the backend
**CAS-bumps** `max_committed_scan_order = max(current, my_scan_order)`; if `my_scan_order < max_committed_scan_order`
the run is stale → **skip all cache writes** (history is immutable/idempotent and ordered by `scan_order`, so
stale history is harmless). `_id = hash(cluster_id + scanner + image_digest)`. Mutable, no rollover; bounded by
live fleet (prune alongside `findings`).
```
cluster_id              keyword   tenant filter
scanner                 keyword
image_digest            keyword
max_committed_scan_order long     the watermark - guards both create and update of findings (D40/C-r3)
max_committed_scan_at    date     committed run @timestamp (display)
schema_version          short
```

### `javv-finding-periods-<cluster_id>` - one row for each time in which a finding stays the same (issue 1429)

A **period row** holds the values of a finding from `valid_from` until `valid_to`. The state of a cluster at T is
the rows with `valid_from <= T < valid_to`, so a read at a past time needs no rebuild of the history. The history
stays the source: `snapshots/periods.py` builds these rows from it.

**The ingest and the job `periods_sync` write it. `query/as_of_periods.py` reads it** at a past time
(`JAVV_PAST_TIME_PERIODS`). These reads are the page, the facets, the groups, the top images, the new findings, the
findings trend and the exports. One read stays on the history: a page of gone findings with the sort on the last scan. In
the ingest (`snapshots/period_sync.py`), each scan goes through these steps:

1. Before the commit record: the scan puts its mark into the state row of the image.
2. After the commit record: the ingest compares the scan with the open rows. It writes the new rows, the end times and
   the clocks. Then the scan counts as applied, and its mark goes.

- **The ingest never builds an image from its history.** It writes the rows only when the scan before this one is the
  newest applied scan of the scanner. The scan must also be later in time, and no other scan of the scanner can be in
  work. In all other cases it writes no rows, and `in_work_from` becomes `1970-01-01`: the image waits for a build by
  a job. These cases are a late scan, a gap, an image with a history and no rows, and a scan whose mark failed.
- **How to read the state row:** at a T before `in_work_from`, the rows are right. The empty value means that they are
  right at each T. A mark tells the scanner and the time of its scan. With `moves_clocks`, the scan also changes the
  `sla_clock_at` of rows of the other scanner.
- **How a reader uses it:** each read opens one PIT, and looks at the check row and at the state rows first. A plain
  scan in work follows the newest applied scan in order and in time, and has no `moves_clocks`. For it, the reader
  takes the rows of that image and scanner at 1 ms before the scan. In all other cases with a sign at T, the reader
  uses the scan history. The end line gives the reason (`history_reason`).
- **Which check counts:** a scan can leave no sign (see "A hidden scan" below). So a reader looks at `checked_to`. It
  must be later than three times: the start of the backend, the last failed write and the last drop of history
  (`trusted_from` in `snapshots/period_sync.py`). When a job from the command line drops history, the reader does not
  see that until the next check.
- **Two writers of one image:** each write of the state row is a compare-and-swap on its `_seq_no`. The slower writer
  reads and compares again.
- **After a failed write**, the ingest accepts the push. The mark stays, the log has `period rows not written`, and
  `javv_period_write_failures_total` goes up. The same scan again completes the rows. A newer scan of the scanner asks
  for a build. The two steps have a time limit of 5 s and 10 s, so a store that does not answer does not hold the push.
- **A hidden scan:** a scan can leave no sign, when it wrote neither its mark nor its request for a build. An older
  release writes no signs either. For this case, `applied_orders` names the last 30 scans that the rows hold. The job
  compares them with the scan records that arrived after its last check. Until that check, the rows can be wrong with
  no sign.
- **The job (`jobs/periods_sync.py`, each 10 minutes)** is the only code that builds an image from its history. It
  builds the images that wait, those with a mark older than 5 minutes, and those with a hidden scan. It asks for the
  build in the state row first. Then it waits 30 s, so that no push from before can write. The last step writes the
  state row, only when nobody changed it during the build (`snapshots/period_build.py`).
- **From which time on the history is complete:** the retention can drop the last scan of an image before T. The rows
  still know its findings, and the scan history shows nothing for that image. So the job writes
  `history_from` into the check row, and a reader uses the rows only from that time on. It is the first scan after the
  newest lost scan that the rows know. When no such scan is there, `history_from` is `9999-12-31` until a new scan of
  the image arrives. The job deletes the rows sooner if it can prove that the retention dropped the history (see below).
- **The check row (`_id` = `check`)** tells how far the job looked. With no check row, the job builds each image of
  the cluster. After a return to an older release and a new upgrade, the job finds the scans of the time between.
- **A scan record can stay longer than its history rows**, because the two series roll at different times. Such a scan
  looks clean, so a build does not read it.
- **An image with no history rows left:** a scanner of an image can lose the rows of all its scans in this way. Then
  the job deletes its period rows. The proof is that each scan arrived before the oldest history index that is still
  there. The job also counts closed indices, so a closed index deletes nothing. A newer clean scan keeps the period
  rows.
- **Each search refuses a part of the answer** (`allow_partial_search_results=false`). With a shard that does not
  answer, OpenSearch gives 200 and the other shards. An old index then looks like one that the retention dropped.
- **A new row starts** when a scan changes a value of the block "values" below. A finding that a scan does not
  report gets a row with `present: false`. That row keeps the values of the last scan with the finding, and its
  `valid_from` is the `resolved_at` of the finding.
- **`_id`** = `finding_key` + `:` + `valid_from`, so the same scan writes the same row again.
- **A scan counts only when some T can show it as the latest scan.** A scan can have a later `@timestamp` than a scan
  with a higher `scan_order` (a clock that was ahead). Such a scan changes no finding of the rows. But the history
  counts it for the first seen times and the SLA clocks, so a build counts it too. A finding that only this scan
  reports gets a row with `present: false` from the time of the scan.
- **A gone finding and a clock that was ahead:** the history also takes such a scan as the last scan of a finding. So
  it gives the values of that scan, and a resolved time that can be before it. The rows give the values and the times
  of the scans that some T shows.
- **One index for each cluster, with one shard** (ruling R4). The name is an alias of `-000001`. A full build can go
  into a new index, which then takes the alias. It is not in the `SERIES` of the lifecycle sweep.
- **A build keeps the first seen times** (ruling R1). The retention drops old history, so a build from the history
  alone gives a later `first_seen_at` to an old finding. A row whose scan is not in the history is the only record of
  that scan. A build puts such a row in at its time, so it changes no row from before the oldest scan. A lost scan
  that changed nothing left no row. So after a late scan, the values of a gone finding can be those of an older scan.
- **The retention** (ruling R3): when the oldest scan of the cluster changes, the job deletes the rows that ended before
  it. An image or a scanner with no scan record left loses its rows. The same applies to an image with no history rows
  left (see above). When the image comes back, its first seen times start again. The row of a gone finding stays while
  its image has scans.
- **A gone finding whose last scan the retention deleted:** the rows still show it at a past time, and the history does
  not. The live trend shows it too, until the findings cleanup deletes it.
- **A new field needs work on each index that exists.** An upgrade changes the template only, and this index has no
  rollover. `periods_sync --rebuild <cluster_id>` writes the rows again, but it does not change the mapping.
- The file paths (`locations`) and the last scan of a row are not here. They stay in the history and in the scan
  record. All present findings of one image and scanner have the same last scan, so the sort on it goes by image and
  scanner. The last scan of a gone finding is the newest one at or before `valid_from` whose history rows have the
  finding.
```
kind              keyword        period | state | check
cluster_id        keyword        tenant filter
scanner           keyword
image_digest      keyword
finding_key       keyword
cve_id            keyword
package_name      keyword
installed_version keyword
-- values: a change of one of them starts a new row --
image_repo        keyword        from the scan record of the scan
tag               keyword
namespaces        keyword[]      array-contains, as in the history (D30)
severity          keyword        the word of the scanner (D16): index:false + doc_values:false, shown only
severity_canonical keyword       D46: the QUERY key, derived from `severity`
severity_rank     byte           5..0 - sort key
cvss              float
fixable           boolean
fixed_version     keyword
ptype             keyword
kev               boolean        false when the scan did not record it (history rows from before v20). Safe to filter on here
locations_total   integer        null when the scan did not report paths
-- time --
present           boolean        false = the latest scan does not report the finding
first_seen_at     date           the earliest scan with the finding, kept when it goes and comes back
sla_clock_at      date           the D21 group clock: min first_seen_at of the (cve_id, image_digest) group, both scanners, gone rows too. Equal in all rows of the group, because it does not change with T
valid_from        date           time of the scan that started the row
valid_to          date           time of the scan that ended it; 9999-12-31 = open
-- the state row: one for each image, kind = state --
applied_orders    object (enabled:false)  scanner -> {scan_order, commit_key, at (its @timestamp)} of the newest scan in the rows, and `scans`, the keys of the last 30. The key names the scan: a sender can give one order to two runs
scans_in_work     object (enabled:false)  one mark for each scan whose rows are not complete yet: commit_key -> {scanner, scan_order, at (its @timestamp), marked_at (server time), moves_clocks}
in_work_from      date           from this time on, the rows can be wrong: the earliest `at` of the marks, 1970-01-01 when the image waits for a build, null when the rows are right
-- the check row: one for each cluster, kind = check --
checked_to        date           the job compared each scan record that arrived before this time. It reads 1 hour more at the next check
oldest_scan       date           the oldest scan record at the last check. A later one tells that the retention deleted history
history_indices   keyword[]      the names of the history indices at the last check. When they change, the job writes `history_from` again
history_from      date           from this time on, the history holds each scan that the rows know; null = at all times
```

### `javv-host-findings-<cluster_id>` - the vulnerabilities of the hosts, now and at a past time (issue 1458)

One row for each vulnerability in each source package, on one host. A scanner reports a finding for each installed
package. The packages of one source share their vulnerabilities, so one row lists them all.
`snapshots/host_rows.py` makes the rows and compares a scan with them. `services/host_ingest.py` writes them, for
`POST /api/v1/ingest/host`.

- **How to read it:** the state of a host at T is the rows with `kind: finding`, `present: true` and
  `valid_from <= T < valid_to`. The state of now is the open rows (`valid_to` = `9999-12-31`).
- **A host that left the cluster** keeps its open rows with `present: true`, and no job writes them (issue 1461). So a
  read must also have a filter on the hosts in the cluster. `query/host_findings.py` is the reader.
- **The `_id` of an open row is its `finding_key`:** hash(cluster_id + host_id + scanner + cve_id + source_package).
  The versions of the packages are not in the key. So a package update keeps the row, its triage and its first seen
  time. A new node with the name of an old one keeps the rows of the old one.
- **A changed value** makes a copy of the old row and updates the open row. The `_id` of the copy is
  `finding_key` + `:` + `valid_from`. A push writes all copies first. It sends the updates only after each copy is in
  the store, because an update with no copy loses the old values. An update has `retry_on_conflict`, because a user can
  change the triage of the row at the same time.
- **A push that stops** can leave copies whose open row did not change. Then a finding has two rows for the time of
  the copy. So a push sets `in_work_from` in the state row before its first write, and clears it after the last one.
  If the mark is there already, it keeps the earlier time. The mark comes with the `scan_order` of the push, so an older
  scan does not change its rows. The next push also reads the copies that end at or after the
  mark, and gives them a new end. Before that read, it refreshes the index, and it refuses a part of the answer. If
  not, it does not see the copies, and the two rows stay.
- **A read at a past time T counts a finding one time.** While a state row has the mark, an open row can have a copy
  that also counts at T. So the read gets the `finding_key` of each such copy, and leaves out the open rows with these
  keys. When no copy counts at T, the open row stays. All searches of the read use one PIT of this index. OpenSearch
  gives at most 65,535 keys in one answer. With more, the read answers 503.
- **A push that nobody sends again** ends with the next scan. Some of its changes then start at its own time, and the
  others start at the time of the next scan. Each finding still has one row at each time.
- **A push with the digest of the last one** changes no row, so the push stops there. This is true only when
  `in_work_from` is null. If not, the rows of a push that stopped stay in the state of now.
- **One push at a time** for each host and scanner: a lock in the backend holds the others back. JAVV runs one backend.
- **A request that timed out** can still land later. From the same scan, it writes the same values into the rows. A late
  mark puts back the old state row, and the next push then compares all rows. A request of an older
  scan that lands after the push of the next scan can put back old values, and no mark shows it. A later scan with a
  changed result corrects them. The scans of a host come hours apart, so JAVV does not guard against this.
- **A finding that a scan does not report** gets a copy too, and its open row gets `present: false`. When the finding
  comes back, the open row keeps its triage and its first seen time.
- **Two changes make no copy:** a new `epss` value and a new `host_group`. EPSS changes each day, and a copy for each
  change makes the index much larger. So a read at a past time shows no EPSS value, as for images. It shows the node
  pool that the host had at the last change of the row, or a later one.
- **A copy has no human fields.** At a past time, the triage comes from the audit log, as for images. A row that is
  still open also counts at an old T, and it holds the triage and the EPSS value of now. So a read at a past time must
  not use the human fields or `epss` of any row.
- **The source package** is a part of the key, so it must not change. When the scanner gives no source, it is the name
  of the package. It is never empty. The rows hold the packages of the system only, and not those of a language, such
  as Python.
- **The names of the kernel:** `linux-signed` counts as `linux`, and `linux-signed-aws` as `linux-aws`. Debian adds the
  architecture. So `linux-signed-amd64` counts as `linux`, and `linux-signed-6.12-amd64` as `linux-6.12`.
- **A clock that goes back:** the changes of the scan count from the start of the newest open row. So no row ends
  before it starts.
- **JAVV does not keep the pushes** (ruling of 2026-12-31). The rows are the only source of the past, and nothing can
  build them again. After a fault that writes wrong rows, the next scan makes the present correct, but not the past.
- **Not in a snapshot today:** `DURABILITY_INDICES` (`admin/snapshot.py`) does not hold it. The human fields of the
  hosts are here, and the audit log is in the snapshot.
- **One index for each cluster, with one shard and no rollover.** The name is an alias of `-000001`. The lifecycle
  sweep does not touch it. A new field needs a `put_mapping` on each index that exists.
```
kind              keyword        finding | state
cluster_id        keyword        tenant filter
host_id           keyword        the name of the node
host_group        keyword        the node pool, null when the scan sends none
scanner           keyword
finding_key       keyword
cve_id            keyword
source_package    keyword
-- the values of the scanner: a change of one makes a copy, but not a change of epss --
packages          object         [{name, version}], sorted. `packages.name` is a keyword, so a filter finds a row by an installed package. `packages.version` is index:false + doc_values:false
package_count     integer        the number of packages in the row
severity          keyword        the word of the scanner (D16): index:false + doc_values:false. When the packages of a row have two, the highest one
severity_canonical keyword       D46: the QUERY key, derived from `severity`
severity_rank     byte           5..0 - sort key
cvss              float          the highest one of the packages
epss              float          grype only. On the open row only
kev               boolean        grype only
fixable           boolean        true when one package has a fix
fixed_version     keyword        when the packages have more than one, the first in the order of the text
-- time --
present           boolean        false = the latest scan does not report the finding
first_seen_at     date           the first scan with the finding, kept when it goes and comes back
sla_clock_at      date           = first_seen_at: each row has an SLA clock of its own
valid_from        date           time of the scan that started the row
valid_to          date           time of the scan that ended it; 9999-12-31 = open
-- the human fields, on the open row only, as in `findings` --
state             keyword        open|acknowledged|not_affected|risk_accepted|resolved|stale
vex_justification keyword
assignee          keyword
notes             text
pre_stale_status  keyword
state_decision_id keyword
-- the state row: one for each host and scanner, kind = state --
scan_order        long           of the newest scan that wrote rows, also when its push stopped: a scan with a lower one changes no row
scan_run_id       keyword
last_scan_at      date
in_work_from      date           set from the first write of a push to the last one: the earliest time that its copies can end. null = the rows are right
result_digest     keyword        of the result in the rows. It counts only when `in_work_from` is null
os                keyword
kernel            keyword        the kernel that runs
restart_needed    boolean        a newer kernel is installed than the one that runs
counts            object         {crit, high, med, low, negligible, unknown, total, fixable}, each an integer: the present rows of the host
```

### `javv-scan-orders` - the authoritative `scan_order` allocation counter (D45)
1 doc per `(cluster_id, scanner)` (`_id = <cluster_id>:<scanner>`) - the backend CAS-increments
`max_allocated_scan_order` (`_seq_no`/`_primary_term` guard) when the scanner `POST`s
`/api/v1/scan-runs` at cycle start, and returns the new order (pure Lamport sequence; never a clock,
never regresses; gaps from crashed cycles are harmless). **Separate from the watermarks on purpose:**
watermarks are *derived* (rebuild-state wipes + recomputes them from the catalog); this counter is
*authoritative* - an allocated-but-uncommitted order is invisible to the catalog, so a naive rebuild
could re-issue it. **rebuild-state never touches this index**; the only self-heal is forward
(`max(committed) > counter` → bump up, never down). Mutable, no rollover, **no retention ever** (the one exception: deleting a whole cluster, issue 765, removes its counters);
**not in a snapshot today:** `DURABILITY_INDICES` (`admin/snapshot.py`) is `findings,javv-images-*,system-*,-system-sessions`. The forward-only self-heal keeps a restore safe for committed scans (issue 664). **Also holds the per-cluster `inventory_order` counter**
(M8a slice 2/#33): one doc per cluster under the reserved scanner key `__inventory__`
(`_id = <cluster_id>:__inventory__`, same shape/CAS; self-heal floor = max committed
`inventory_order` in `javv-inventory-runs`, allocated at cycle-END commit).
```
cluster_id               keyword   tenant filter
scanner                  keyword
max_allocated_scan_order long      the counter - strictly increasing per (cluster_id, scanner)
allocated_at             date      last allocation time (display/ops)
schema_version           short
```

### `system-decisions` - scoped human decisions (source of truth; lifecycle-stamped for time-travel)
1 doc per decision. **Immutable except `revoked_at`** (D39/H5-r2) - a scope/justification **or `expiry`** edit
is **revoke + create-new**, never an in-place rewrite (mutating `expiry` would rewrite past-T reconstruction).
`revoked_at` is the only post-hoc stamp and is forward-correct, so the role is not "create-only" but allows
only that one update, and time-travel stays correct. "Active at T" = `created_at ≤ T AND (revoked_at is null OR
revoked_at > T) AND (expiry is null OR expiry > T)`.
```
decision_id       keyword
type              keyword       risk_accepted|ignore_rule|not_affected
cve_id            keyword
scope             object        { namespaces: keyword[], images: keyword[] }  (empty = cluster-wide)
apply_both_scanners boolean     semantics pinned (D22)
scanner           keyword       required iff NOT apply-both — which scanner a scanner-specific decision is for (M5c/D22)
vex_justification keyword
justification     text
created_by        keyword       the accepting user (gated by can_accept_audit_final - SEC-2)
created_at        date          = effective_at for a create
expiry            date          nullable; IMMUTABLE after creation - change = revoke+create-new (D39/H5-r2)
revoked_at        date          nullable; the only post-hoc stamp (revocation is a forward event → time-travelable)
effective_at      date          edit (revoke+create) shares ONE effective_at: revoked_at(old)=created_at(new)=effective_at (D40/G-r3)
operation_id      keyword       ties the revoke+create pair; projection runs only after both land (D40/G-r3)
cluster_id        keyword
schema_version    short
```

### `system-users` / `system-roles` - identity + capability RBAC
```
# system-users
username          keyword
password_hash     keyword       argon2id (never logged); NULL for external (ldap|oidc) users
role              keyword       → resolves to a capability bundle in system-roles
capabilities      keyword[]     effective capabilities (denormalized for fast checks)
must_change       boolean       server-enforced first-login password change (SEC-6)
disabled          boolean
auth_source       keyword       local|ldap|oidc — the IdP seam (#27 kickoff design): external IdPs
                                replace credential verification/provisioning only, never sessions
external_id       keyword       IdP subject/DN; NULL for local users
created_at        date
# system-roles  (capability bundles - SEC-9)
role              keyword       e.g. viewer|triager|security_lead|admin
capabilities      keyword[]     e.g. can_triage, can_accept_audit_final, can_export, can_edit_dashboards,
                                can_manage_users, can_manage_retention, can_restore_snapshot,
                                can_drop_index, can_rebuild_state
```
*(Capability `can_accept_audit_final` gates risk-accept - SEC-2. Admin always holds all. Destructive caps
Admin-only + journaled.)*

### `system-tokens` - per-(cluster,scanner) ingest tokens (lifecycle + revocable)
```
token_hash        keyword       peppered SHA-256 of a 256-bit random token (compare_digest) - D38/M14
cluster_id        keyword       payload must match token scope (authz binding, SEC-3)
scanner           keyword       payload must match token scope (authz binding, SEC-3)
scope             keyword       what the token can push: "push:findings" (images, the default), "push:hosts", or "push:findings push:hosts" (issue 1458). The words have one space between them, and a check looks for one word (`token_can`). No scope = images
created_by        keyword
created_at        date
expiry            date          nullable
disabled          boolean
last_ingest_at    date          the last accepted scan of an image: scanner-down guard (freshness, staleness)
last_host_ingest_at date        the last accepted scan of a host, or the end of a scan cycle of hosts (issue 1458, mapping v28). A time of its own, because a push of a host must not hide an image scanner that stopped. The retirement takes the newer of the two times
```

### `system-mcp-tokens` - the tokens of the MCP endpoint (issue 1096)
Apart from `system-tokens`, so the ingest token check never reads an MCP token and the MCP check
never reads a scanner token. `_id` = `name`: the create-only write refuses a name in use, and a name
stays taken after a revoke, because the token is the principal `mcp:<name>`. A rotate rewrites
`token_hash` and `expiry` of the same doc. No `cluster_id`: a token reads every cluster (D4).
```
token_hash        keyword       peppered SHA-256 of a 256-bit random token (same rule as system-tokens)
name              keyword       = _id; the username rule (3-64 of a-z 0-9 . _ -)
level             keyword       read | write | write_risk_accept
created_by        keyword
created_at        date
expiry            date          required, at most 90 days out at make and at rotate
disabled          boolean       revoked
last_used_at      date          written by the MCP endpoint (step 2), at most once a minute
```

### `system-sessions` - server-side sessions (Auth & Session bolt - SEC-5)
```
session_id        keyword       httpOnly+Secure+SameSite cookie value (hashed)
user_id           keyword
created_at        date
expires_at        date          TTL
revoked           boolean       revoke-on-role-change / logout-all
```

### `system-config` · `system-tags` (planned) · `system-views` · `system-dashboards` · `system-notifications` · `system-reports` · `system-report-chunks` · `system-jobs`
```
# system-config        : SLA policy, rollover/retention/staleness settings, snapshot-repo ref (creds in OS keystore, not here), scan_scope:<cluster_id> (D43), cluster-registry (D-5/M8c),
#                        cluster-retirement:<cluster_id> (issue 765: one per cluster ever retired, {retired_at, by, mode: manual|auto, returned_at}; un-retire stamps returned_at and keeps the doc, so the sweep counts silence from the return)
#                        cluster-delete:<cluster_id> (issue 778: {started_at, by, finished_at, rechecked_at}, written by a cluster delete before its first step and stamped finished_at after its last; while unfinished the cluster cannot be un-retired and the listing says delete_started. Kept as a tombstone: the retirement sweep re-runs the delete's data steps for a cluster nothing names any more, journaling a `cluster_delete_recheck` audit row with the counts before it deletes, and drops it after a second clean pass, or at once when the cluster is onboarded again. Issue 833: a token minted for the id drops a finished tombstone, a mint for an unfinished one answers 409, and a new delete of the id replaces a finished tombstone with its own marker)
#                        retirement-warned:<cluster_id> (issue 765: {silent_since} of the silence the settings admins were told about, so a dismissed notice, or a settings change that moves the dates, sends nothing again; a new silence sends again; deleted with the cluster's notices when it scans again or a return from retirement starts a new silence (a settings change keeps both), kept while it is retired, deleted with the cluster)
#                        doc shape: { key (= _id), value (opaque, not indexed), updated_at, updated_by }; the per-cluster docs of issues 765/778 also carry cluster_id, unmapped (_source only)
# system-tags          : { tag, kind: team|app|org, ... }   (planned: not created by bootstrap yet)
# system-views         : { view_id, name, description, preset, workbench, owner, created_at,
#                          updated_at, schema_version }
#                          (schema v2, M9f slice 4: `workbench` = the findings-table capture —
#                          {columns, dense, sort, order, window_days} — cluster-agnostic by shape:
#                          no cluster_id / absolute t is representable; opaque in _source like
#                          `preset`, never queried by innards. v1 docs simply lack the key.)
#                          (M8e/C-6 ruling, 2026-07-07: renamed from the pre-ruling `system-saved-views`
#                          per-user sketch — views are visible to ALL authenticated users; mutations are
#                          owner-or-admin. `preset` = the SearchFilters mirror, {enabled:false} in _source
#                          — presets are fetched by _id/list, never queried by their innards; card counts
#                          come from /findings/facets at render time, never stored.)
# system-dashboards    : { dashboard_id, name, description, scanner: all|trivy|grype, panels,
#                          sharing: private|everyone|roles, roles[], owner, created_by, created_at,
#                          updated_by, updated_at, revision, schema_version }   (issue 440, mapping v19)
#                          `panels` is opaque in _source (enabled:false, like a view's `preset`):
#                          [{ panel, x: 0|1, y, w: 1|2, h: short|tall, scanner?: dashboard|trivy|grype,
#                             filters?: <a view's preset> }]. `filters` only on the panels that read
#                          findings counts (issue 999); opaque too, so no MAPPING_VERSION change.
#                          `cluster_id` (issue 1409, schema_version 2, unmapped: _source only, so no
#                          MAPPING_VERSION change): the cluster it opens with, or null. It is never
#                          queried. A dashboard holds no numbers: each panel reads at view time.
#                          Listed by who may see it (owner / sharing / roles terms), fetched by _id.
# system-notifications : { notification_id, user_id, type: sla_breach|assignment|report_ready|cluster_retiring, ref, cluster_id, created_at, read }
#                        cluster_retiring (issue 765): one per settings admin when a cluster enters its retirement warning window; ref = its retires_at; id derived from (cluster, user, silent_since)
# system-reports       : { report_id, kind: export|bulk_triage, status: pending|running|done|failed,
#                          params, requested_by, run_mode: now|offpeak, scheduled_for, cluster_id,
#                          bytes, chunk_count, expires_at, heartbeat_at, lease_expires_at, retry_count,
#                          attempt_id, worker, started_at, finished_at, as_of_t (export at a past T) }   job claim = optimistic concurrency (pending→running via
#                          seq_no/primary_term CAS) so replicas/retries can't double-run (D38/M17);
#                          attempt_id = fencing token - heartbeat + done CAS on it, so an expired-then-
#                          reclaimed slow worker can't double-publish (the bell reads only the done doc).
# system-report-chunks  : { report_id, attempt_id, seq, data }   the result BLOB, chunked (~5 MiB text
#                          slices) so a large export never exceeds http.max_content_length / bloats heap;
#                          `data` is an {enabled:false} un-indexed _source field (never analysed). Written
#                          under the drain's attempt_id; only the `done` attempt_id's chunks are canonical.
# system-jobs           : { kind: rebuild_state|staleness_sweep|lifecycle_sweep|findings_cleanup|
#                          cluster_retirement|session_sweep|report_sweep|report_drain|periods_sync
#                          (jobs/registry.py), status:
#                          idle|running|done|failed, requested_by, attempt_id, started_at,
#                          finished_at, heartbeat_at, result {enabled:false}, error }   the repair-
#                          actions surface (issue 406): _id = kind, so the index is bounded at #kinds
#                          docs by construction. Claim = seq_no CAS to running (a racing trigger 409s);
#                          attempt_id fences heartbeat/finalize like reports; a running doc whose
#                          heartbeat outlives JAVV_REPORT_LEASE_TTL_SECONDS reads as stale/reclaimable.
# -- M7 STORAGE DECISION (2026-07-07, #32): result blobs live IN OpenSearch (chunked), NOT an object
#    store. Fits the single-store / broker-free hard constraint; download via a backend endpoint
#    (`GET /api/v1/reports/{id}/download`) gated by the tenant read path + `expires_at` (410 once
#    expired) + a short-lived signed download token -- this SUPERSEDES SEC-10's S3/MinIO + presigned-URL
#    model for M7 (the token satisfies SEC-10's per-tenant + time-limited intent without object-store
#    creds). Retention = a `delete_by_query expires_at < now` sweep on these SMALL bounded ops indices
#    (the "drop whole indices, never delete_by_query" day-one rule targets the huge occurrence/images
#    time-series, not these). Orphan chunks (non-`done` attempt_id) swept alongside (D40/I-r3).
```

---

## Notes
- **Naming:** rollover (the M4 lifecycle sweep, a backend job on `JAVV_JOB_LIFECYCLE_SWEEP_CRON`,
  `_rollover`+`conditions` — not the ISM plugin; see
  PLAN D8) creates numbered backing indices behind a write-alias; the `-*` denotes the
  rolled series. Route append series on **immutable `cluster_id`**, never `cluster_name`.
- **A mutable index can be an alias.** After a breaking change, the name (for example `findings`) is
  an alias of a copy with the new mapping (`findings-v19`). Bootstrap reads the mapping of the index
  behind the alias. The steps are in `UPGRADES.md`, "A breaking change" (issue 261).
- **Every read carries a `cluster_id` filter** via one tenant-scoping repository helper (SEC-4) - including
  both steps of the point-in-time symmetric query and the export drain. **MVP tenant model (D38/H9):** all
  clusters are visible to any authenticated user - `cluster_id` is a **data filter applied on every
  read/agg/export** (guards accidental cross-cluster bleed), **not** a per-user auth boundary; per-user/role
  `allowed_cluster_ids` grants are **post-MVP** (would slot onto `system-users`/`system-roles`).
- **Snapshot/restore** (NFR-6): D36 plans two schedules, the small audit/decisions indices more often than
  the bulky append ones (DR RPO note). Only the first exists today: a snapshot (on demand, from
  **Settings › Data & OpenSearch**) holds `findings`, `javv-images-*` and `system-*`. The append series,
  `javv-scan-orders`, `javv-scan-watermarks` and `system-sessions` are in no snapshot: sign-out only
  sets `revoked`, so a restored copy would revive ended sessions (issue 892). Issue 664 holds the history of this
  choice and the open questions.
