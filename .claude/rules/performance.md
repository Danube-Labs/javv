---
paths:
  - "backend/src/**"
  - "frontend/src/**/*.ts"
  - "frontend/src/**/*.vue"
---

# Speed: the work does not grow with the data

The reads at a past time took up to 51 s on a cluster with about 228,000 findings (issues 1318,
1341, 1371 and 1429). The backend loaded all rows of the cluster and counted them. The first
version also sent requests for each image. The answers were correct, so no test failed.

**The rules (issue 1457)**
- **OpenSearch filters, sorts, counts and pages.** The backend never loads all rows of a cluster
  for a screen, and the browser never counts rows. A read of findings at a past time uses the
  period rows (`query/as_of_periods.py`), not the scan history.
- **The number of requests of a screen does not grow** with the findings, the images, the hosts or
  the clusters. Do not send a request for each item of a list. When a read needs rows by their
  keys, send one search for each batch of keys. A search gives at most 10,000 rows, and a `terms`
  list takes at most 65,536 keys.
- **A repeated scan with no change writes as few rows as the design permits.** The plan gives the
  number. Today, a push writes two documents for each finding of the image: a history row, and an
  update of the current finding.
- **A change for speed starts with a probe of its cost:** time, CPU and memory. A worker thread
  made the stops of the event loop shorter, but two screens at one time used up to 6 times the CPU
  (issue 1371).
- **Name the simplest option in the plan, and measure it too.** The plan of issue 1429 did not, so
  the work stopped after three slices for that test.

**Exceptions.** An export, a sweep job and a walk of all pages read in batches, so their requests
grow with the data. A read that must grow has a line in `GROWS` of the test below, with the reason.
All clusters sends requests for each cluster (issue 903), and Saved views sends one for each view.
Do not copy these two to a new screen.

**The list of the hosts** (`query/host_list.py`, issue 1461) is an exception to the first rule. The
backend loads one small record for each host and scanner, about 240 bytes, and filters, sorts and
counts the hosts itself. For a host with no scan in the newest cycle, it also loads the last scan. A host can have two records that count, and a search finds the host by the
old one too. OpenSearch still counts and ranks the findings. Do not copy this to a list of findings.

**The size table.** A plan for a new index, job or read has one before the first code
(`development/standards/git-workflow.md`, "Tracking work").

**The test.** `backend/tests/test_work_does_not_grow.py` holds the rules for each GET route with a
`cluster_id`, and for a push. When it fails, change the read, not the limit. It does not measure
the requests of the browser, the jobs, or more hosts, clusters or scans
(`development/standards/testing.md`).
