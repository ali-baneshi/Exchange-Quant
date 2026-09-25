# Cycle 3 summary — 2026-09-25

Arc: three consecutive capture failures (v6/v7/v8) were each converted into
permanent hardening, culminating in a fully live-validated offline repair
tool, an overlay-aware dataset builder with exact-count semantics, and
bootstrap gates that close the design's H6 for real. Suite went 118 → 149.
v9 is running under supervision as the artifact-grade corpus attempt.

## Failures and their permanent responses

| Run | Outcome | What it produced |
|---|---|---|
| v6 | FAILED 11:28 (watchdog `provider_stalled`, 5 unresolved gap rows) | Post-mortem; reconnect-gap **coalescing** in `record_continuity_gap` (v6's outage would have been 1 row); dead `_recover_trades` documented |
| v7 | Disqualified (51s reconnect gap; clean-stopped) | `scripts/supervised_capture.sh`: fresh DB per attempt, auto-restart only on FAILURE, exit 3 on ANY unresolved gap, never fights operator stop |
| v8 | Disqualified 17:48 (single 42.4s reconnect at 14:17:20Z; coalescing produced exactly 1 row vs v6's 5) | Full **continuity repair** tooling, live-exercised against v8's DB |

## Shipped (code)

- `exchange_q/repair.py` — offline repair: oldest-trade coverage test
  (fail-closed on partial fetch), read-only overlay DB, one episode per
  invocation skipping already-covered ones, provenance via
  `recovery_attempts` (base DB never mutated except provenance).
- `continuity status|repair` CLI — schema/lease/running-primary refusals;
  passes a **bound** `_http_get_json` (regression: unbound function raised
  TypeError at fetch time, invisible to fake-`rest_get` unit tests).
- REST-history **nanosecond normalization** — KuCoin `/market/histories`
  `time` is ns-scale; the first live repair attempt failed the coverage
  test on exactly this (fail-closed caught it; fix makes repair correct).
- Dataset overlay integration — plain ATTACH + TEMP VIEW that unions the
  overlay **with PK anti-join dedup**: a late-delivered base trade inside
  a gap exists in BOTH tables and `UNION ALL` would double-count it in
  every count-based label (found by the end-to-end test before any real
  corpus was affected). Manifest records `continuity_repair` provenance.
- H6 wired into `bootstrap-pipeline.sh` stage 1 — refuses captures with
  UNCOVERED gaps (open rows without a successful covering
  recovery_attempt; interval rows stay open as provenance by design, so
  raw counting made the opt-in unreachable — caught by the pinning tests)
  and refuses repaired corpora without `ALLOW_REPAIRED_CAPTURE=1`.
- `repair.overlay_is_valid` — `dataset build` fails closed on a
  corrupt/truncated overlay instead of a raw mid-ATTACH error.
- Store: `run_manifest`, `window_fully_repaired` (gap-bounds coverage
  semantics), coalescing. Provider audit P1/P2 (Binance QueueFull
  fail-open → gap recording; health watchdog fields).

## Tests pinning the invariants

`test_v8_repair.py` (12: acceptance, ns regression, bound-rest_get
regression, end-to-end gap→repair→overlay→dataset with exact counts),
`test_v8_bootstrap_gates.py` (4: runs the REAL script — gap refusal,
overlay opt-in refusal, full repaired-corpus path to the 500-row floor,
usage fail-closed), plus coalescing, provider-audit, and doctor-gate
regressions. **149 passed**, ruff + compileall clean.

## Coverage-semantics audit (closed)

Raw open-gap counting = capture-time rule (supervisor, `unresolved_gap_count`):
strictest, never repaired away. Coverage-aware counting = post-hoc
eligibility (bootstrap gate, `window_fully_repaired`). Both correct; do
not unify. `run_integrity` never reads `continuity_intervals` and runs
before the overlay ATTACH; TEMP-VIEW shadowing is confined to
`_build_dataset`'s connection. Monitor/export/status/estimate are
view-less and see base evidence only.

## Live state at summary time

- **v9 running** under `supervised_capture.sh v9` (attempt 1, started
  04:58:58 local): 10.5k+ trades, 0 gaps, 0 drops, ~25/600 terminal slots.
  On completion (`diagnostic_limit`, exit 0): re-certify 1h →
  `bootstrap-pipeline.sh runs/btcusdt-capture-dev-v9.sqlite3 v9 all` →
  spread-gate check on the n=11 smoke → preregistered powered soak
  (see `2026-09-24_v8r2_preregistration.md` — H-A/H-B/H-C decision tree).
- v6/v7/v8 DBs retained as audit evidence; v8 is the reference example of
  fail-closed repair (failed attempt provenance + no overlay created).

Standing rules unchanged: no orders ever; never tune against primary
results; never weaken a gate; identity bump (v8r2) required for semantic
model changes; docs move with code.

## Identity audit (2026-09-25, post-commit)

Checked the session's changes against the bump policy: `repair.py` (new
module), `window_fully_repaired`/`run_manifest` accessors, the overlay
TEMP VIEW, and bootstrap gates alter **nothing a label sees on a gapless
corpus** — the overlay view exists only when a repair overlay is
explicitly attached, which is exactly the provenance-recorded
repaired-corpus path. `IMPLEMENTATION_REVISION` stays `v8r1`, the adapter
stays `kucoin-spot-sequenced-v2`, and the v8r2 pre-registration's own
"what this document is not" section already classifies this work as
capture-integrity, not model semantics. No bump.
