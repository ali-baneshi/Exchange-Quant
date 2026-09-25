#!/usr/bin/env sh
# Capture watcher (parameterized: DB path and run id as args 1 and 2).
#
# Polls the artifact-grade capture run and exits when it completes, fails, or
# records an unresolved continuity gap. Intended for a background terminal:
#
#   setsid nohup ./scripts/watch_capture_v6.sh \
#       runs/btcusdt-capture-dev-v7.sqlite3 btcusdt-capture-dev-v7 \
#       > /tmp/v7_watch.log 2>&1 &
#
# Poll interval 120s keeps SQLite reads negligible while the capture runs.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
DB="${1:-runs/btcusdt-capture-dev-v6.sqlite3}"
RUN_ID="${2:-btcusdt-capture-dev-v6}"

while :; do
    STATE=$(python3 - "$DB" <<'EOF'
import sqlite3, sys
try:
    c = sqlite3.connect(sys.argv[1])
    c.row_factory = sqlite3.Row
except sqlite3.Error:
    print("no_db")
    raise SystemExit
run = c.execute("SELECT status FROM runs").fetchone()
if run is None:
    print("no_run")
    raise SystemExit
status = run["status"]
slots = {r["status"]: r["n"] for r in c.execute(
    "SELECT status, COUNT(*) n FROM forecast_slots GROUP BY status")}
gaps = c.execute(
    "SELECT COUNT(*) FROM continuity_intervals WHERE complete=0").fetchone()[0]
trades = c.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
print(f"{status} scoreable={slots.get('resolved_scoreable', 0)} "
      f"trades={trades} gaps={gaps}")
EOF
)
    echo "$(date +%H:%M:%S) capture: $STATE"
    case "$STATE" in
        *gaps=0*) ;;
        *)
            echo "WATCHER ALERT: unresolved continuity gap detected"
            exit 3
            ;;
    esac
    case "$STATE" in
        running*|no_db*|no_run*) sleep 120 ;;
        *)
            echo "WATCHER: capture reached terminal state — run bootstrap when ready"
            exit 0
            ;;
    esac
done
