---
paths:
  - "backend/src/**"
  - "frontend/src/**/*.ts"
  - "frontend/src/**/*.vue"
---

# Speed: the work does not grow with the data

Loaded when you touch backend or frontend source. Four slow reads at a past time (issues 1318, 1341,
1371 and 1429) had one cause: the backend loaded all rows of a cluster and counted them. The answers
were correct, so all tests passed. With about 228,000 findings in one cluster, a screen took up to
51 s.

**The rules (issue 1457)**
- **OpenSearch filters, sorts, counts and pages.** The backend never loads all rows of a cluster for
  a screen, and the browser never counts rows.
- **The number of requests does not grow** with the findings, the images, the hosts or the clusters.
  Do not send a request for each item of a list. When a read needs rows by their keys, send one
  search for each batch of keys. A search gives at most 10,000 rows, and a `terms` list takes at
  most 65,536 keys.
- **A repeated scan with no change writes as few rows as the design permits.** The plan gives the
  number. Today, a push writes two documents for each finding of the image: a history row, and an
  update of the current finding.
- **A change for speed starts with a probe of its cost:** time, CPU and memory. A worker thread
  made the stops of the event loop shorter, but the reads used 2 to 6 times the CPU (issue 1371).
- **Name the simplest option in the plan, and measure it too.** The plan of issue 1429 did not, so
  the work stopped after three slices for that test.

**The size table.** A plan that adds an index, a job or a read has one before the first code:
`development/standards/git-workflow.md`, "Tracking work".

**The test.** `backend/tests/test_work_does_not_grow.py` sends each GET route with a `cluster_id` to
clusters with more findings, more images and more triage. It also holds the number of documents of
a push. It does not measure more clusters or more scans. When it fails, change the read, not the
limit. `development/standards/testing.md` tells how to add a route, and what the test does not show.

**One exception.** All clusters sends requests for each cluster. The operator decided to keep this
(issue 903). Do not copy it to a new screen.

**The log.** A read or a job that can take more than about one second logs the time of its steps:
`.claude/rules/logging.md`.
