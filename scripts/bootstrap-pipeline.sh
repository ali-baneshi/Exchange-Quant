#!/usr/bin/env sh
# Guarded bootstrap pipeline (cycle 2, from code_audit_v2/NEXT_CYCLE.md).
#
# Chains the post-capture primary bootstrap behind explicit gates:
#   stage 1: dataset build   (>= PRIMARY_MIN_ROWS certified rows required)
#   stage 2: fit             (F1 gate inside fit: calibration slope >= 1e-4)
#   stage 3: study manifest  (fresh certification must exist)
#   stage 4: doctor          (artifact + certification + holdout gates)
#   stage 5: n=11 smoke run  (foreground; Ctrl-C is the operator stop)
#
# Usage:
#   scripts/bootstrap-pipeline.sh <capture.sqlite3> <tag> <stage>
#     <tag>   short suffix, e.g. v6 (outputs named *-<tag>)
#     <stage> dataset | fit | study | doctor | smoke | all   (default: all)
#
# Nothing here places orders; the system has no execution capability.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

CAPTURE_DB=${1:?usage: bootstrap-pipeline.sh <capture.sqlite3> <tag> [stage]}
TAG=${2:?usage: bootstrap-pipeline.sh <capture.sqlite3> <tag> [stage]}
STAGE=${3:-all}

case "$STAGE" in
    dataset|fit|study|doctor|smoke|all) ;;
    *)
        printf 'unknown stage: %s (dataset|fit|study|doctor|smoke|all)\n' "$STAGE" >&2
        exit 2
        ;;
esac

DATASET="datasets/btcusdt-development-${TAG}.json"
ARTIFACT="artifacts/v8/btcusdt-born-${TAG}.json"
STUDY="studies/btcusdt-primary-${TAG}.json"
CERT="certifications/kucoin-btcusdt.json"
SMOKE_DB="runs/btcusdt-primary-${TAG}-smoke.sqlite3"

gate() {
    printf '\n[bootstrap] FAIL at gate: %s\n' "$1" >&2
    exit 2
}

run_stage() {
    # run_stage <name> <current> <wanted...>: run body when stage matches
    case "$STAGE" in
        all|$1) return 0 ;;
        *) return 1 ;;
    esac
}

if run_stage dataset dataset; then
    echo "[bootstrap] stage 1/5: dataset build from $CAPTURE_DB"
    # R-1: the chain always builds the corpus with the FROZEN timing policy —
    # window definitions are part of the pre-registration, not a per-invocation
    # choice.
    DATASET_FLAGS="--lookback-s 300 --horizon-s 60 --cadence-s 60"
    # H6 control: a capture with UNCOVERED continuity gaps must never enter
    # the primary pipeline silently — 'dataset build' merely SKIPS gap-
    # overlapping windows, so only this gate stops a gapped corpus here.
    # An open gap covered by a successful recovery_attempt (a completed
    # offline repair; interval rows stay open as provenance by design) does
    # not count — that is exactly the repaired-corpus path, which is gated
    # separately by the explicit ALLOW_REPAIRED_CAPTURE=1 opt-in below.
    GAPS=$(python3 - "$CAPTURE_DB" <<'EOF'
import json, sqlite3, sys
try:
    c = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
    # Cycle-7: the bootstrap's H6 gate is TRADES-scoped, matching the
    # runner's eligibility gate and the fit gate's stream_gap_veto check.
    # Books are state snapshots — coalesced snapshots (queue_drop_book)
    # lower snapshot density but cannot corrupt an accumulated trade count,
    # so they are reported for transparency, not treated as a veto.
    n = c.execute(
        """
        SELECT COUNT(*) FROM continuity_intervals ci
        WHERE ci.complete = 0 AND ci.stream_kind = 'trades'
          AND NOT EXISTS (
              SELECT 1 FROM recovery_attempts r
              WHERE r.provider = ci.provider AND r.symbol = ci.symbol
                AND r.stream_kind = ci.stream_kind AND r.status = 'success'
                AND r.missing_from <= ci.start_ms
                AND r.missing_to >= ci.end_ms
          )
        """
    ).fetchone()[0]
    try:
        books = c.execute(
            "SELECT COUNT(*) FROM continuity_intervals"
            " WHERE complete = 0 AND stream_kind = 'books'"
        ).fetchone()[0]
    except sqlite3.OperationalError:
        books = 0
    c.close()
    print(json.dumps({"trades": int(n), "books": int(books)}))
except sqlite3.OperationalError:
    print(json.dumps({"trades": 0, "books": 0}))  # pre-v8 schema; dataset build refuses those
EOF
)
    TRADE_GAPS=$(printf '%s' "$GAPS" | python3 -c "import json,sys; print(json.load(sys.stdin)['trades'])")
    BOOK_GAPS=$(printf '%s' "$GAPS" | python3 -c "import json,sys; print(json.load(sys.stdin)['books'])")
    echo "[bootstrap] uncovered trades-stream gaps: $TRADE_GAPS (books-stream coalesced episodes: $BOOK_GAPS — non-vetoing)"
    [ "$TRADE_GAPS" -eq 0 ] || gate "capture has $TRADE_GAPS uncovered trades-stream gap(s); repair proven reconnect gaps via 'continuity repair' or use a clean capture"
    if [ -f "$CAPTURE_DB.overlay.sqlite3" ] && [ "${ALLOW_REPAIRED_CAPTURE:-0}" != "1" ]; then
        gate "repaired capture detected (overlay present); re-run with ALLOW_REPAIRED_CAPTURE=1 to accept a repaired corpus (provenance is recorded in the dataset manifest)"
    fi
    ./scripts/exchange-q dataset build \
        --capture-database "$CAPTURE_DB" \
        --provider kucoin-sequenced \
        --symbol btcusdt \
        $DATASET_FLAGS \
        --output "$DATASET"
    ROWS=$(python3 - "$DATASET" <<'EOF'
import json, sys
payload = json.load(open(sys.argv[1]))
rows = payload["rows"] if isinstance(payload, dict) and "rows" in payload else payload
print(len(rows))
EOF
)
    echo "[bootstrap] dataset rows: $ROWS (floor 500)"
    [ "$ROWS" -ge 500 ] || gate "dataset has $ROWS rows; need >= 500 — capture longer (--max-terminal-slots 600)"
fi

if run_stage fit fit study doctor smoke; then
    echo "[bootstrap] stage 2/5: fit primary artifact (F1 slope gate enforced by fit)"
    python3 -m exchange_q fit "$DATASET" --purpose primary --output "$ARTIFACT"
    python3 - "$ARTIFACT" <<'EOF'
import json, sys
artifact = json.load(open(sys.argv[1]))
slope = artifact["calibration_slope"]
status = artifact["calibration_status"]
assert status == "fitted", f"calibration_status={status}"
assert slope >= 1e-4, f"degenerate calibration slope {slope} (F1)"
print(f"[bootstrap] artifact slope {slope:.4f} — non-degenerate")
EOF
fi

if run_stage study study doctor smoke; then
    echo "[bootstrap] stage 3/5: study manifest $STUDY"
    python3 - "$STUDY" "$ARTIFACT" "$CERT" "$SMOKE_DB" <<'EOF'
import json, sys, time
study_path, artifact, cert, smoke_db = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
cert_doc = json.load(open(cert))
age_h = (time.time() * 1000 - cert_doc["issued_at_ms"]) / 3600000
assert cert_doc.get("valid") is True, "certification is not valid; re-run provider-certify"
assert age_h < 24, f"certification is {age_h:.1f}h old; re-run provider-certify before the run"
study = {
    "artifact": artifact,
    "provider": "kucoin-sequenced",
    "provider_certification": cert,
    "symbol": "btcusdt",
    "database": smoke_db,
    "target_eligible": 11,
    # R-1 (pre-registration red team): pin the frozen timing policy so no
    # later stage can drift window definitions. The doctor and run gates
    # cross-check these against the runtime and refuse a mismatch.
    "lookback_s": 300,
    "horizon_s": 60,
    "cadence_s": 60,
    "primary_comparator": "regularized_logistic_v1",
    "capture_policy": "kucoin_trade_depth_sequenced_v1",
    "clock_policy": "exchange_clock_watermark_v1",
    "eligibility_policy": "certified_continuity_v1",
    "development_dataset": sys.argv[2].replace("artifacts/v8", "datasets").replace("btcusdt-born", "btcusdt-development"),
}
with open(study_path, "w") as handle:
    json.dump(study, handle, indent=2, sort_keys=True)
print(f"[bootstrap] certification age {age_h:.1f}h — OK; study written")
EOF
fi

if run_stage doctor doctor smoke; then
    echo "[bootstrap] stage 4/5: doctor gates (artifact, certification, holdout, connectivity)"
    ./scripts/exchange-q doctor --profile primary \
        --study "$STUDY" \
        --connectivity-test --connectivity-timeout-s 20
fi

if run_stage smoke smoke; then
    echo "[bootstrap] stage 5/5: n=11 live primary smoke (foreground; Ctrl-C stops cleanly)"
    if [ -e "$SMOKE_DB" ]; then
        gate "smoke database $SMOKE_DB already exists (single-run rule); use a new tag or remove the previous smoke database"
    fi
    set +e
    ./scripts/exchange-q run --profile primary \
        --view outcome \
        --study "$STUDY" \
        --refresh-s 1
    SMOKE_EXIT=$?
    set -e
    if [ "$SMOKE_EXIT" -ne 0 ]; then
        gate "smoke run exited with status $SMOKE_EXIT (2 = run failed; see the run summary above)"
    fi
    # An operator Ctrl-C produces a clean 'stopped' run — but an interrupted
    # smoke is NOT a completed bootstrap. Gate on the terminal status so the
    # pipeline only reports success when the smoke actually finished its
    # scoreable-slot budget (A8, cycle-4 audit).
    SMOKE_STATUS=$(python3 - "$SMOKE_DB" <<'EOF'
import sqlite3, sys
try:
    c = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
    print(c.execute("SELECT status FROM runs").fetchone()[0])
except Exception:
    print("unknown")
EOF
)
    echo "[bootstrap] smoke terminal status: $SMOKE_STATUS"
    case "$SMOKE_STATUS" in
        completed|diagnostic_limit) ;;
        *) gate "smoke ended with status '$SMOKE_STATUS' — only completed/diagnostic_limit counts (an interrupted smoke must not report bootstrap success)" ;;
    esac
fi

printf '\n[bootstrap] done (stage=%s). Analyze with:\n' "$STAGE"
echo "  RUN_DATABASE=\$(ls -t runs/*.sqlite3 | head -n 1); RUN_ID=\$(basename \"\$RUN_DATABASE\" .sqlite3)"
echo "  ./scripts/exchange-q report --database \"\$RUN_DATABASE\" --run-id \"\$RUN_ID\""
