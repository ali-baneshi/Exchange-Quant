#!/usr/bin/env sh
# Supervised artifact-grade capture with gated, opt-in restarts
# (updated 2026-09-26 after the four same-day disqualifications).
#
#   setsid nohup ./scripts/supervised_capture.sh v8 > /tmp/supervised_v8.log 2>&1 &
#
# Policy (pre-registered in code_audit_v2/NEXT_CYCLE.md; restart rule from
# the 2026-09-26 standing condition in ITERATION_LOG.md):
#   - BEFORE EVERY ATTEMPT: scripts/preflight_capture.sh gates the launch on
#   - BEFORE EVERY ATTEMPT: scripts/preflight_capture.sh gates the launch on
#     SUSTAINED trade flow (newest complete 60s buckets above the label
#     minimum) and control-plane health. A gate refusal launches nothing —
#     exit 6 (the gate's own log lines show why). Live probes are implied
#     here; tests can still inject PREFLIGHT_FETCHER. With MAX_GATE_RETRIES=N
#     (default 0 = refuse immediately) the supervisor re-probes every
#     RETRY_GATE_S seconds (default 1800) up to N retries — gate-retry-until-
#     open, NOT restart-after-failure: a launch still happens only on a
#     genuine gate pass.
#   - Fresh DB + fresh run id per attempt (single-run rule; never reuse a DB).
#   - ANY unresolved TRADES-stream continuity gap: clean-stop the run
#     immediately (the run is disqualified by the dataset acceptance
#     criterion — do not burn 9h on it) and exit 3. Books-stream rows
#     (queue_drop_book coalescing, AF-2) are declared and non-vetoing —
#     caught live 2026-09-26 when the stream-blind poll killed a healthy
#     9f attempt 60s in. Operator decides what happens next.
#   - Run FAILS (watchdog stall, provider death): restart ONLY with
#     ALLOW_RESTART=1 — restarts are an explicit operator decision, never
#     automatic. Without it: exit 7. With it: bump the tag (v8 -> v9), re-run
#     the gate first, up to MAX_ATTEMPTS total (exit 4 when exhausted).
#   - Operator stop (status "stopped" without this script stopping it): exit 5,
#     never fight the operator.
#   - Single-supervisor coordination: an exclusive lifetime flock is held
#     on $RUNS_DIR/.supervisor-<tag>.lock; a second supervisor with the
#     same tag refuses (exit 8) instead of racing the DB-existence check
#     and double-launching into one database.
#   - Run reaches its terminal slot limit with 0 unresolved gaps: exit 0.
#
# Test seam: EXQ_BIN overrides the exchange-q binary (default
# ./scripts/exchange-q); RUNS_DIR overrides the runs directory (tests point
# it at a tmp_path); the preflight gate honors PREFLIGHT_FETCHER and its
# WATCH_S/SAMPLE_S/BUCKET_S/MIN_BUCKETS/MIN_TPM knobs via the environment.
set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

TAG="${1:?usage: supervised_capture.sh <tag> (e.g. v8)}"
MAX_ATTEMPTS="${MAX_ATTEMPTS:-3}"
POLL_S="${POLL_S:-60}"
MAX_GATE_RETRIES="${MAX_GATE_RETRIES:-0}"
RETRY_GATE_S="${RETRY_GATE_S:-1800}"
SYMBOL="${SYMBOL:-BTC-USDT}"
EXQ_BIN="${EXQ_BIN:-./scripts/exchange-q}"
RUNS_DIR="${RUNS_DIR:-runs}"
# Capture profile: runbook contract for the 9f-class corpus (560 scoreable,
# 620 terminal bound); overridable for dev captures.
TARGET_ELIGIBLE="${TARGET_ELIGIBLE:-560}"
MAX_TERMINAL_SLOTS="${MAX_TERMINAL_SLOTS:-620}"
mkdir -p "$RUNS_DIR"

# TOCTOU guard: the `[ -e "$DB" ]` check inside the loop races when two
# supervisors share a tag (both could pass it and both launch). Hold an
# exclusive lock for the supervisor's whole lifetime; a second instance
# refuses here before touching any gate or database.
SUPERVISOR_LOCK="$RUNS_DIR/.supervisor-${TAG}.lock"
exec 9>>"$SUPERVISOR_LOCK"
if ! flock -n 9; then
    echo "$(date +%H:%M:%S) REFUSING: tag '${TAG}' is already supervised (lock held: $SUPERVISOR_LOCK)"
    exit 8
fi

attempt=1
while [ "$attempt" -le "$MAX_ATTEMPTS" ]; do
    DB="$RUNS_DIR/btcusdt-capture-dev-${TAG}.sqlite3"
    RUN="btcusdt-capture-dev-${TAG}"
    LOG="/tmp/exq_capture_${TAG}.log"

    if [ -e "$DB" ]; then
        echo "$(date +%H:%M:%S) REFUSING: $DB already exists (single-run rule)"
        exit 2
    fi

    echo "$(date +%H:%M:%S) preflight gate ($SYMBOL) before attempt $attempt/$MAX_ATTEMPTS"
    gate_rc=1
    gate_tries=0
    while [ "$gate_rc" -ne 0 ]; do
        if [ -n "${PREFLIGHT_BIN:-}" ]; then
            "$PREFLIGHT_BIN" "$SYMBOL"
        else
            EXQ_PREFLIGHT_LIVE=1 sh "$ROOT/scripts/preflight_capture.sh" "$SYMBOL"
        fi
        gate_rc=$?
        gate_tries=$((gate_tries + 1))
        if [ "$gate_rc" -ne 0 ]; then
            if [ "$gate_tries" -le "$MAX_GATE_RETRIES" ]; then
                echo "$(date +%H:%M:%S) gate refused (try $gate_tries, worst-bucket detail above) — re-probing in ${RETRY_GATE_S}s"
                sleep "$RETRY_GATE_S"
            else
                echo "$(date +%H:%M:%S) PREFLIGHT GATE REFUSED (rc=$gate_rc) after $gate_tries probe(s) — not launching $RUN"
                exit 6
            fi
        fi
    done

    echo "$(date +%H:%M:%S) attempt $attempt/$MAX_ATTEMPTS: starting $RUN"
    # Deliberately unquoted: EXQ_BIN may be "python3 /path/stub.py" (test seam).
    $EXQ_BIN run --profile diagnostic --view detail \
        --provider kucoin-sequenced --max-terminal-slots "$MAX_TERMINAL_SLOTS" \
        --target-eligible "$TARGET_ELIGIBLE" --refresh-s 1 \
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
    # Trades-scoped (F4/H6 semantics, third layer): books are snapshots —
    # recorded queue_drop_book coalescing rows are declared, non-vetoing
    # evidence (AF-2), so only unresolved TRADES-stream gaps disqualify a
    # run. The dataset builder and bootstrap gate enforce the same rule.
    gaps = c.execute(
        "SELECT COUNT(*) FROM continuity_intervals "
        "WHERE complete=0 AND stream_kind='trades'").fetchone()[0]
    books = c.execute(
        "SELECT COUNT(*) FROM continuity_intervals "
        "WHERE complete=0 AND stream_kind='books'").fetchone()[0]
    status = c.execute("SELECT status FROM runs").fetchone()[0]
except sqlite3.Error:
    print("no_tables"); raise SystemExit
print(f"{status} gaps={gaps} books_gaps={books}")
PYEOF
) || STATE="query_error"
        case "$STATE" in
            running\ gaps=0*|no_db|no_tables) ;;
            *" gaps=0 "*|*" gaps=0")
                # Terminal status reached while we slept (gaps stays 0 in the
                # suffix even with books_gaps present); let the child exit.
                ;;
            *)
                echo "$(date +%H:%M:%S) UNRESOLVED GAP ($STATE) -> clean-stopping $RUN"
                $EXQ_BIN stop --database "$DB" --run-id "$RUN" \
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

    # failed / unknown -> restart ONLY with explicit operator opt-in
    # (2026-09-26 standing rule: restarts are an operator decision).
    if [ "${ALLOW_RESTART:-0}" != "1" ]; then
        echo "$(date +%H:%M:%S) exiting: run $STATUS and ALLOW_RESTART!=1 — no automatic restart"
        exit 7
    fi
    attempt=$((attempt + 1))
    TAG="v$(( ${TAG#v} + 1 ))"
    sleep 5
done

echo "$(date +%H:%M:%S) restart limit ($MAX_ATTEMPTS) reached — manual attention required"
exit 4
