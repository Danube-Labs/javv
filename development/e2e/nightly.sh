#!/usr/bin/env bash
# The nightly test (issue 1457). It makes a store with 30 days of made-up scans, and then it
# compares two versions on it: the newest release and this working copy. The release writes the
# data. Then the two versions start on the same store, as after an upgrade.
#
#   development/e2e/nightly.sh <run folder> <working copy of the release>
#
# The two working copies need their packages (`uv sync` in backend/). The machine needs docker, yq
# and libfaketime, and the ports 9211 and 8111 to 8113. A full run took 50 minutes on a runner of
# GitHub, and its store needs 3 GB of disk. For a trial on a dev machine, set NIGHTLY_SCALE=0.03 and
# NIGHTLY_HEAP=768m. The script never uses the dev store: its store is a container of its own,
# which it removes at the end. nightly.py writes report.md and results.json to the run folder.
set -euo pipefail
cd "$(dirname "$0")/../.."
MAIN=$PWD
mkdir -p "$1"
RUN=$(cd "$1" && pwd)
[ -z "$(ls -A "$RUN")" ] || { echo "the run folder is not empty: $RUN"; exit 1; }
RELEASE=$(cd "$2" && pwd)
STORE=javv-nightly-store

stop() {
  # each command can fail, for example when a backend is dead, and the next one must still run
  for pid in "$RUN"/*.pid; do
    if [ -f "$pid" ]; then kill "$(cat "$pid")" 2>/dev/null || true; rm "$pid"; fi
  done
  docker rm -f "$STORE" > /dev/null 2>&1 || true
}
trap stop EXIT

docker run -d --name "$STORE" -p 127.0.0.1:9211:9200 -e discovery.type=single-node \
  -e DISABLE_SECURITY_PLUGIN=true \
  -e "OPENSEARCH_JAVA_OPTS=-Xms${NIGHTLY_HEAP:-2g} -Xmx${NIGHTLY_HEAP:-2g}" \
  "opensearchproject/opensearch:$(yq -r .datastore.opensearch versions.yaml)" > /dev/null
for _ in $(seq 60); do curl -sf 127.0.0.1:9211/_cluster/health > /dev/null && break; sleep 2; done

# the scheduler stays off: a job of one version would change the numbers of the other one
export JAVV_ENV=dev JAVV_OPENSEARCH_URL=http://127.0.0.1:9211 JAVV_SECRET_KEY=nightly \
  JAVV_BOOTSTRAP_ADMIN_USERNAME=admin JAVV_BOOTSTRAP_ADMIN_PASSWORD=smoke-admin-pw \
  JAVV_SCHEDULER_ENABLED=false JAVV_INGEST_RATE_LIMIT_PER_MINUTE=1000000 \
  JAVV_MAX_CONCURRENT_PITS_PER_PRINCIPAL=100

start() { # <name> <working copy> <port> [variable for the process]...
  local name=$1 copy=$2 port=$3
  shift 3
  (cd "$copy/backend" && exec env "$@" .venv/bin/uvicorn backend.main:app --host 127.0.0.1 \
    --port "$port") > "$RUN/$name.log" 2>&1 &
  echo $! > "$RUN/$name.pid"
  for _ in $(seq 120); do curl -sf "127.0.0.1:$port/readyz" > /dev/null && return 0; sleep 1; done
  echo "the backend $name did not start:"
  tail -n 20 "$RUN/$name.log"
  return 1
}

echo "+0" > "$RUN/clock"
start seed "$RELEASE" 8111 "FAKETIME_TIMESTAMP_FILE=$RUN/clock" FAKETIME_CACHE_DURATION=1 \
  DONT_FAKE_MONOTONIC=1 LD_PRELOAD=/usr/lib/x86_64-linux-gnu/faketime/libfaketimeMT.so.1
"$MAIN/backend/.venv/bin/python" development/e2e/nightly_seed.py http://127.0.0.1:8111 "$RUN/clock" \
  "$JAVV_OPENSEARCH_URL"
kill "$(cat "$RUN/seed.pid")"
rm "$RUN/seed.pid"

jq -n --arg release "$(git -C "$RELEASE" describe --tags)" \
  --arg main "$(git rev-parse --short HEAD)" '{release: $release, main: $main}' > "$RUN/versions.json"
start release "$RELEASE" 8112
start main "$MAIN" 8113
"$MAIN/backend/.venv/bin/python" development/e2e/nightly.py "$RUN" "$STORE" 8112 8113
