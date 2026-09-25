#!/usr/bin/env sh
# Supervised artifact-grade capture with auto-restart (cycle 2, v6/v7 lesson).
#
#   setsid nohup ./scripts/supervised_capture.sh v8 > /tmp/supervised_v8.log 2>&1 &
#
# Policy (pre-registered in code_audit_v2/NEXT_CYCLE.md):
#   - Fresh DB + fresh run id per attempt (single-run rule; never reuse a DB).
#   - ANY unresolved continuity gap: clean-stop the run immediately (the run is
#     disqualified by the dataset acceptance criterion — do not burn 9h on it)
#     and exit 3. Operator decides what happens next.
#   - Run FAILS (watchdog stall, provider death): restart automatically from a
#     fresh DB, bumping the tag (v8 -> v9), up to MAX_ATTEMPTS total.
#   - Operator stop (status "stopped" without this script stopping it): exit 5,
#     never fight the operator.
#   - Run reaches its terminal slot limit with 0 unresolved gaps: exit 0.
set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

TAG="${1:?usage: supervised_capture.sh <tag> (e.g. v8)}"
MAX_ATTEMPTS="${MAX_ATTEMPTS:-3}"
POLL_S="${POLL_S:-60}"

attempt=1
while [ "$attempt" -le "$MAX_ATTEMPTS" ]; do
    DB="runs/btcusdt-capture-dev-${TAG}.sqlite3"
    RUN="btcusdt-capture-dev-${TAG}"
    LOG="/tmp/exq_capture_${TAG}.log"

    if [ -e "$DB" ]; then
        echo "$(date +%H:%M:%S) REFUSING: $DB already exists (single-run rule)"
        exit 2
    fi

    echo "$(date +%H:%M:%S) attempt $attempt/$MAX_ATTEMPTS: starting $RUN"
    ./scripts/exchange-q run --profile diagnostic --view detail \
        --provider kucoin-sequenced --max-terminal-slots 600 \
        --target-eligible 5000 --refresh-s 1 \
        --database "$DB" --run-id "$RUN" > "$LOG" 2>&1 &
    CAP_PID=$!

    GAP_STOP=0
    while kill -0 "$CAP_PID" 2>/dev/null; do
        sleep "$POLL_S"
        STATE=$(python3 - "$DB" <<'PYEOF'
import sqlite3, sys
try:
    c = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
except sqlite3.Error:
    print("no_db"); raise SystemExit
try:
    gaps = c.execute(
        "SELECT COUNT(*) FROM continuity_intervals WHERE complete=0").fetchone()[0]
    status = c.execute("SELECT status FROM runs").fetchone()[0]
except sqlite3.Error:
    print("no_tables"); raise SystemExit
print(f"{status} gaps={gaps}")
PYEOF
) || STATE="query_error"
        case "$STATE" in
            running\ gaps=0*|no_db|no_tables) ;;
            *" gaps=0")
                # Terminal status reached while we slept; let the child exit.
                ;;
            *)
                echo "$(date +%H:%M:%S) UNRESOLVED GAP ($STATE) -> clean-stopping $RUN"
                ./scripts/exchange-q stop --database "$DB" --run-id "$RUN" \
                    >/dev/null 2>&1
                GAP_STOP=1
                break
                ;;
        esac
    done

    wait "$CAP_PID" 2>/dev/null
    STATUS=$(python3 - "$DB" <<'PYEOF'
import sqlite3, sys
try:
    c = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
    print(c.execute("SELECT status FROM runs").fetchone()[0])
except Exception:
    print("unknown")
PYEOF
)
    echo "$(date +%H:%M:%S) $RUN ended with status=$STATUS"

    case "$STATUS" in
        completed|diagnostic_limit)
            echo "$(date +%H:%M:%S) capture completed: $RUN (status=$STATUS)"
            exit 0
            ;;
    esac
    if [ "$GAP_STOP" = "1" ]; then
        echo "$(date +%H:%M:%S) exiting: run disqualified by continuity gap"
        exit 3
    fi
    if [ "$STATUS" = "stopped" ]; then
        echo "$(date +%H:%M:%S) operator stop detected — not restarting"
        exit 5
    fi

    # failed / unknown -> restart from a fresh DB with the next tag.
    attempt=$((attempt + 1))
    TAG="v$(( ${TAG#v} + 1 ))"
    sleep 5
done

echo "$(date +%H:%M:%S) restart limit ($MAX_ATTEMPTS) reached — manual attention required"
exit 4
