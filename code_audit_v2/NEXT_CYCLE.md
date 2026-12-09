# NEXT CYCLE — Plan (written at end of Cycle 1, 2026-09-24)

> **Historical plan, not current operating instructions.** The run state,
> artifact, and proposed next steps below are from September 2026. See the
> [current runbook](../docs/RUNBOOK.md) and [evidence status](../docs/EVIDENCE_STATUS.md).

## What the live run revealed

The pipeline itself is healthy end-to-end: certified capture, valid integrity,
5/5 scoreable slots, zero drops/gaps in ~6m20s of live KuCoin flow. The blocker
for *meaningful* evidence is now unambiguously the **frozen primary artifact**:
its calibration slope (1.46e-07) collapses every forecast to a constant 0.4271
(spread 0.0), so any comparative verdict measured through it reduces to "a
constant prior vs the baselines" — exactly what the Cycle 1 export demonstrated.

## Chosen next step (one, highest-leverage)

**Rebuild the development corpus from a fresh certified capture and refit the
primary artifact under the new F1 gate — then unlock the powered soak.**

## Plan

1. **Capture** (diagnostic profile, provider override, ~2h):
   `./scripts/exchange-q run --profile diagnostic --view detail
   --provider kucoin-sequenced --max-terminal-slots 120 --target-eligible 1000
   --refresh-s 1 --database runs/btcusdt-capture-dev-v5.sqlite3
   --run-id btcusdt-capture-dev-v5`
2. **Dataset:** `exchange-q dataset build --capture-database
   runs/btcusdt-capture-dev-v5.sqlite3 --provider kucoin-sequenced --symbol
   btcusdt --output datasets/btcusdt-development-v5.json` (need ≥500 rows).
3. **Refit under F1:** `exchange-q fit datasets/btcusdt-development-v5.json
   --purpose primary --output artifacts/v8/btcusdt-born-v5.json`.
   The new gate must hold: `calibration_slope ≥ 1e-4` on the 20% calibration
   split, `calibration_rows ≥ 50`.
4. **Doctor + holdout:** `doctor --profile primary --study
   studies/btcusdt-primary-v5.json --connectivity-test` (new study manifest
   pointing at the v5 artifact + fresh certification; holdout gate must pass).
5. **Powered smoke n=11** (existing powered study pattern), then the 6h/360-slot
   budget soak only if the smoke is clean.

## Acceptance criteria

- New artifact `purpose=primary`, `calibration_status=fitted`, slope ≥ 1e-4,
  calibration_rows ≥ 50, dataset ≥ 500 certified rows.
- Live forecasts from the new artifact show **non-zero calibrated spread**
  across slots (the F1 acceptance check in practice).
- Doctor `ready: true` including the Born-vs-prior/flow holdout gate.
- n=11 smoke completes with integrity valid and evidence scoreable.

## Risks / fallbacks

- **Calibration still degenerates** (raw probabilities cluster on real data):
  then the defect is in the model's raw-probability diversity, not the Platt
  step — investigate `_raw_probability` parameterization/regularization *before*
  touching it; any semantic change requires a new model identity (v8r2 policy),
  a fresh corpus, and pre-registered comparator (STATISTICS.md rule).
- **Capture continuity defects** during the 2h soak: per RUNBOOK, delete the DB
  and restart capture; never `--resume` a quarantined run.
- **Certification freshness**: certify (`--duration-s 3600` for the soak) within
  24h of the primary run start, else the run is rejected.
- Do not stop the soak early on interim performance; fixed stopping rule only.

## Stretch (only if the artifact work completes early)

- M2: route non-matching WS envelopes (pong) off the trade queue.
- M3: `_require_writable()` on `heartbeat`/`release_lease` for clean legacy-DB
  errors.

## Cycle 1 status for the record

Audit (F1/F2/F3 shipped, 120 tests green) → live smoke (n=5 scoreable,
completed, honest verdict recorded with degenerate-calibration disclosure) →
this plan. The cycle after the artifact rebuild should target the 360-slot
powered soak and the first genuinely calibrated comparative analysis.

---

# Cycle 2 addendum (2026-09-24, later same day)

## Shipped this cycle

- **M2:** KuCoin `pong`/`error` envelopes are dropped in `_pump` instead of
  entering the trade queue (`providers/kucoin_ws.py`) — they can no longer
  displace trades under saturation. Regression:
  `tests/test_v8_hardening_m2_m3.py::test_pump_drops_pong_and_error_envelopes`.
- **M3:** `heartbeat` / `release_lease` now call `_require_writable()`, so a
  legacy schema-v7 database fails with the clear read-only message instead of
  raw sqlite errors. Regressions: `test_lease_operations_fail_cleanly_on_legacy_database`,
  `test_lease_operations_work_on_v8_database`.
- Suite: **123 passed**, lint clean.

## Degeneracy diagnosis (real corpus, no mock)

Ran the frozen v8 parameters over all 500 rows of
`datasets/btcusdt-development.json`: raw probabilities span [0.238, 0.528]
(std 0.059) and a **full-corpus** Platt calibration returns slope **0.862** —
healthy. Train-row NLL: born 0.6557 < prior 0.6614 < flow 0.6704.
Conclusion: the 1.46e-07 slope of the 2026-07-31 artifact was a **calibration
split artifact** (80/20 split straddling a regime shift), not a structural
defect of the model. F1 now makes exactly that failure loud. The refit in step
3 above should be re-run if the fresh split still degenerates — with the added
diagnostic that a healthy full-corpus slope confirms the model, not the gate.

## Capture started + planning correction

`btcusdt-capture-dev-v5` (diagnostic profile, KuCoin) is running detached:
at ~12 min it had 1,432 trades over 11.5 min of exchange time, **0 unresolved
gaps, 0 trade drops, 0 reconnects**, and the last slot scheduled 47 s prior —
nominal 1 slot/min. Planning correction: with
`--max-terminal-slots 120` this run terminates after ~2h; dataset rows will
come from scoreable slots (~1/min, less early-session exclusions), so expect
**~115 rows — far below the 500-row primary floor**. It is therefore a
pipeline validation + dataset-build rehearsal. The artifact-grade corpus needs
one continuous ~9h capture in a fresh database (single-run rule):

```bash
./scripts/exchange-q run --profile diagnostic --view detail \
  --provider kucoin-sequenced --max-terminal-slots 600 \
  --target-eligible 5000 --refresh-s 1 \
  --database runs/btcusdt-capture-dev-v6.sqlite3 \
  --run-id btcusdt-capture-dev-v6
```

Then continue at step 2 of the plan above (dataset build → refit under F1 →
doctor with holdout gate → n=11 smoke → powered soak). Certification must be
re-issued within 24h of the primary run start.

## Bootstrap pipeline automation (shipped)

`scripts/bootstrap-pipeline.sh <capture.sqlite3> <tag> [stage]` now chains the
post-capture stages behind explicit gates so no stage can be skipped by
accident:

1. `dataset build` → fails if the built dataset has < 500 rows.
2. `fit --purpose primary` → the F1 slope gate runs inside fit; the script
   re-verifies `calibration_status == fitted` and `slope >= 1e-4`.
3. study manifest generation → rejects a missing/invalid/stale (>24h)
   certification and writes `studies/btcusdt-primary-<tag>.json` (n=11 smoke,
   frozen policies, development_dataset reference).
4. `doctor --profile primary --study … --connectivity-test` → full gate set.
5. `run --profile primary` → foreground n=11 smoke; Ctrl-C is the operator stop.

Every stage can be run independently (`dataset|fit|study|doctor|smoke|all`),
which lets an operator re-run a failing stage without repeating the pipeline.
All gates run locally and fail closed; nothing places orders.

## Gate dry-run against the live v5 capture (all gates verified)

Executed the real pipeline stages against `btcusdt-capture-dev-v5` while it
ran (18 scoreable slots, 0 unresolved gaps):

| Stage | Result |
|---|---|
| `dataset` | built 12 rows (9 fit + 3 calibration) from live capture, then **failed with exit 2** on the 500-row floor, message names the remedy (`--max-terminal-slots 600`) — correct fail-closed behavior |
| `study` | generated `studies/btcusdt-primary-v5.json` (n=11, frozen policies, fresh-cert check passed: age < 24h) |
| `doctor` | exit 2, `ready: false` with `artifact_exists: false` — correct: the dataset gate had stopped the chain before `fit`, so no artifact exists; `certification_exists: true`, connectivity `reachable: true` (6 trades / 103 books live) |

Dry-run artifacts (12-row dataset + study manifest) were deleted after the test
so they cannot be mistaken for real bootstrap outputs.

## v5 capture end state

`btcusdt-capture-dev-v5` was stopped cleanly with `exchange-q stop` once its
dual purpose (pipeline rehearsal + gate dry-run) was fulfilled — a clean stop
cancels open slots atomically and keeps integrity valid, and freeing the KuCoin
soak slot is required before the artifact-grade v6 capture can start
(one soak per symbol).

**Final v5 state:** `status=stopped`, integrity `valid`, 20 scoreable + 1
cancelled slot, 2,913 trades, 0 unresolved gaps.

## v6 capture launched (artifact-grade, in progress)

`btcusdt-capture-dev-v6` started detached immediately after v5 stopped
(`--max-terminal-slots 600 --target-eligible 5000`, fresh DB, connected with
0 gaps / 0 drops). Expected duration ~9–10h at ~1 slot/min. When it completes:

```bash
./scripts/bootstrap-pipeline.sh runs/btcusdt-capture-dev-v6.sqlite3 v6 all
```

> **[2026-09-24 later] DO NOT run the above against v6: that capture FAILED
> (5 unresolved gaps, watchdog stall) — see the v6-failure section below.
> Bootstrap v7 when it completes.**

The chained gates then enforce everything: ≥500 rows, F1 slope floor, fresh
certification (re-run `provider-certify --duration-s 3600` if the current one
is >24h old at run time), doctor holdout gate, and the n=11 smoke. If any gate
fails, fix the stage's cause — never weaken a gate to pass it.

---

# SUPERSEDED SECTION MARKER (see v6-failure section at end of file)

# v6 capture FAILURE + v7 relaunch (2026-09-24 ~15:35)

**What happened (discovered during the cycle-2 provider audit's health check):**

- `btcusdt-capture-dev-v6` **failed at 11:28:25** (~4h undetected — the v6
  watcher had been written but never started; that omission is itself a
  process lesson: always launch the watcher in the same command as the
  capture).
- Timeline: healthy at ~1 slot/min until 11:23:25, when a single-trade
  unresolved gap appeared (first `unrecovered` gap of the whole campaign —
  and the first exercise of the cycle-1 F2 watchdog chain in production).
  Events then trickled in degraded for ~5 min while KuCoin handshakes timed
  out repeatedly; at 11:26:55 the stream went silent, and at 11:28:25 the
  runner raised `provider_stalled: no market events for 120115ms` —
  **exactly the fail-closed behavior the F2 watchdog was built for.**
- Final v6 state: `status=failed`, integrity otherwise valid, **26 scoreable +
  4 unscoreable + 1 cancelled** slots, 7,342 trades, **5 unresolved trade
  gaps** (one real drop at 11:23:25; four overlapping re-reports during the
  degraded window 11:26:25–11:27:52 as each silent interval was re-flagged).
  Per RUNBOOK: failed run is quarantined, **never resumed**, DB kept for
  post-mortem evidence.
- `doctor --profile diagnostic --connectivity-test` at 15:33 confirmed the
  outage was transient KuCoin-side (reachable again, 18 trades / 82 books).
  The v6 DB stays on disk; `bootstrap-pipeline.sh` must **never** be pointed
  at it (5 unresolved gaps → dataset stage would refuse it anyway, but do not
  try).

**v7 relaunch (fresh DB, fresh run id — single-run rule respected):**

```bash
setsid nohup ./scripts/exchange-q run --profile diagnostic --view detail \
  --provider kucoin-sequenced --max-terminal-slots 600 \
  --target-eligible 5000 --refresh-s 1 \
  --database runs/btcusdt-capture-dev-v7.sqlite3 \
  --run-id btcusdt-capture-dev-v7 > /tmp/exq_capture_v7.log 2>&1 &
setsid nohup ./scripts/watch_capture_v6.sh \
  runs/btcusdt-capture-dev-v7.sqlite3 btcusdt-capture-dev-v7 \
  > /tmp/v7_watch.log 2>&1 &
```

Started 15:35:xx; first minute: connected, 0 gaps, 0 drops, first slot
awaiting label; watcher alive and reporting (`/tmp/v7_watch.log`). Watcher
script is now parameterized (`watch_capture_v6.sh <db> <run_id>`); v6 name
kept for continuity.

**v7 contingency (pre-registered) — TRIGGERED and SHIPPED:** v7 itself
disqualified at 15:47–15:48 by a 51 s unresolved `websocket_reconnect` gap
(single reconnect, stream self-recovered; 11 scoreable slots at clean stop).
Two continuity events in one day ⇒ the supervised auto-restart wrapper now
exists (`scripts/supervised_capture.sh <tag>`): fresh DB + run id per
attempt, auto-restart only on run FAILURE (max 3 attempts), immediate
clean-stop + exit 3 on ANY unresolved gap (run is disqualified — never burn
9 h on a run the dataset gate will reject), never fights an operator stop,
refuses pre-existing DBs, exits 0 on `completed`/`diagnostic_limit`.

---

# v7 disqualified; supervised v8 capture running (2026-09-24 ~15:54)

- v7 stopped cleanly (`exchange-q stop`): 11 scoreable + 4 unscoreable + 1
  cancelled, 2,901 trades, 1 unresolved 51 s reconnect gap. DB kept.
- Post-mortem for v6 (gap duplication mechanism, dead `_recover_trades`,
  watchdog success) in `2026-09-24_v6_failure_postmortem.md`.
- Store fix shipped: `websocket_reconnect` gaps now coalesce per outage
  episode (end only extends; drop-type gaps untouched). Suite 131 → **134
  passed**, lint clean.
- **Live capture now:** `btcusdt-capture-dev-v8` under
  `./scripts/supervised_capture.sh v8` (log `/tmp/supervised_v8.log`, capture
  log `/tmp/exq_capture_v8.log`), started 15:54:45, connected with 0 gaps /
  0 drops. Expected ~9–10 h. On success (`diagnostic_limit`, 0 gaps) go
  straight to the Cycle-3 order of operations with `v8` in place of `v6`.

## Adapter-revision decision + standing bump policy (2026-09-24)

Full analysis: `2026-09-24_adapter_revision_notes.md`. Conclusion: **no
KuCoin adapter bump needed** — M2 (protocol envelopes off the trade queue)
and `last_ws_received_ms` are visibility-only changes; the one
`continuity`-kind change since v1 (queue-drop gap recording) already produced
the v1→v2 bump and makes certification stricter, never looser. Standing rule
recorded: bump `adapter_revision` iff gap meaning, captured content, label
visibility, or the soak procedure itself changes. Next expected bump rides
with v8r2 if calibrated-spread work touches capture-visible semantics.

v8 health at ~40 min: 2,111 trades, 6 slots resolved (5 scoreable), 0 gaps,
0 drops, 0 reconnects across all 13 provider reports.

## Backfill activation design (2026-09-24, post-mortem Defect 3 follow-up)

`2026-09-24_backfill_activation_design.md` now specifies how the dead
`_recover_trades` path could be activated **safely**: offline-only
`continuity repair` CLI, oldest-trade coverage test (the only sound
completeness criterion for sparse snowflake sequences), slot demotion before
any insert, idempotent inserts, full lifecycle provenance, and an explicit
`allow_repaired_capture` dataset flag so a repaired corpus is always
distinguishable from a gapless one. Stage 2 (live reconnect backfill) is
identity-gated: adapter v3 + v8r2 per the standing revision rule.
**Not implemented — needs operator approval + the 7 listed acceptance tests
before any code lands.** Do not let v8's success prompt skipping the design
review: repair semantics are exactly where quiet evidence corruption hides.

## v8r2 pre-registration written before any v8 number exists (2026-09-24)

`2026-09-24_v8r2_preregistration.md` fixes the decision tree in advance:
H-A (fresh split healthy → no bump, proceed to smoke + spread gate check),
H-B (split degenerates but full-corpus slope healthy → v8r2 scoped to the
calibration procedure only, walk-forward split first; raw-probability
changes are a separate v8r3), H-C (full-corpus degeneracy → stop entirely).
Comparator/metric/baselines unchanged; one soak per pre-registration; the
spread check is a branch selector, never a tuning signal. Written before
the v8 refit on purpose — that timing is what makes it a pre-registration.

---

# Cycle 3 kickoff (resume point for the next agent)

**Session state at handoff (2026-09-24, late — updated after v6 failure):**

- ~~`btcusdt-capture-dev-v6` running detached (~1.7h in)~~ **SUPERSEDED: v6
  FAILED at 11:28 (watchdog `provider_stalled`, 5 unresolved gaps) — see the
  v6-failure section at the end of this file. v7 capture is the live run.**
- Suite: **128 passed**, lint + compileall clean. Suite delta across cycles:
  118 → 128 (→ **131** after the cycle-2 provider audit, see addendum below).
- Every gate in `scripts/bootstrap-pipeline.sh` was executed live (dry-run
  table above) — the pipeline is verified end-to-end up to the smoke stage.
- Nothing is committed: all work is in the working tree (see git status).

**Cycle 3 order of operations:**

1. Confirm v6 reached `diagnostic_limit` (600 terminal slots) with integrity
   valid and 0 unresolved gaps (`status --json` on the run).
2. Re-certify: `./scripts/exchange-q provider-certify --provider
   kucoin-sequenced --symbol btcusdt --duration-s 3600 --output
   certifications/kucoin-btcusdt.json` (the cycle-1 cert will be >12h old;
   fresh 1h soak keeps the whole powered soak inside the 24h window).
3. `./scripts/bootstrap-pipeline.sh runs/btcusdt-capture-dev-v6.sqlite3 v6 all`
   — dataset (≥500 rows gate) → fit (F1 slope gate) → study → doctor (holdout
   + cert gates) → n=11 smoke.
4. **Gate check on the smoke:** the new artifact's live forecasts must show
   non-zero calibrated spread (compare against the cycle-1 constant-0.4271
   failure in `2026-09-24_cycle1_live_results.md`). If spread is still ~0, the
   raw-probability diversity is the problem — stop, diagnose, and require a
   model-identity bump (v8r2) per STATISTICS.md before touching semantics.
5. If the smoke is clean: preregister the powered target (`exchange-q power`
   on the smoke paired-loss moments), write `studies/btcusdt-primary-v6-6h.json`
   (target_eligible 360), doctor-gate it, then run the ~6h soak **foreground,
   untouched, fixed stopping rule**.
6. Analyze with `report`/`analyze --human`; append honest results to
   `code_audit_v2/`; update `docs/EVIDENCE_STATUS.md` if the corpus materially
   changes the evidence picture.

**Standing rules for the next agent:** all hard guardrails from the session
prompt remain; no orders ever; never tune against primary results; never
weaken a gate; docs move with code; every cycle ends with an updated
NEXT_CYCLE.md and a greener, more anti-fragile suite.

## Doctor certification preflight (shipped)

Gap found while wiring the bootstrap: `doctor --profile primary` checked only
`certification_exists` — an invalid or >24h-old certification still yielded
`ready: true`, and the operator would only discover the failure when the run
command rejected it at startup. Fixed (`cli.py`): doctor now parses the
certification document and reports `certification_valid`,
`certification_age_hours`, and a `certification_expiring_within_4h` warn flag
(age > 20h), and blocks `ready` on invalid/missing/stale certifications —
matching the run command's gates exactly.

Regressions: `tests/test_v8_doctor_cert_gate.py` (5 tests: invalid blocks,
stale blocks with age surfaced, **corrupted JSON fails closed with
`certification_parse_error`**, 21h-old flags expiring but stays ready, fresh
healthy path passes with exit 0). Suite: **128 passed**, lint clean.

## v6 capture status at handoff

`btcusdt-capture-dev-v6`: connected, 1,627 trades in the first ~4 minutes,
0 unresolved gaps, 0 trade drops. Remaining: ~9.5h. The certification issued
cycle 1 will be ~10h old when v6 ends — still valid (<24h), but the bootstrap
study gate will surface the age and the expiring-within-4h flag as it
approaches expiry; re-running `provider-certify` right before the primary
smoke remains the recommended default.

## Acceptance criteria (unchanged) + capture-specific additions

- Capture run ends with integrity valid and 0 unresolved trade gaps
  (`status --json` → `integrity.valid`, `unresolved_gap_count == 0`).
- `dataset build` succeeds with ≥500 rows; refit passes the F1 slope floor;
  live forecasts from the new artifact show non-zero calibrated spread.

---

# Cycle 2 provider-audit addendum (2026-09-24, late)

## Provider audit complete (Binance + HTX at KuCoin audit depth)

Full findings and dispositions in `2026-09-24_cycle2_provider_audit.md`.
Summary:

- **P1 (HIGH, fixed):** Binance `_pump` silently dropped events on
  `asyncio.QueueFull` — fail-open. Now mirrors the KuCoin fix: trade drops
  record a `queue_drop_trade` continuity gap + `_unresolved_gaps`/`_queue_dropped_trades`
  counters; book drops count + detail only (coalescible snapshots).
- **P2 (MEDIUM, fixed):** Binance `health()` was missing the watchdog fields
  (`last_ws_received_ms`, `queue_dropped_trades`, `queue_dropped_books`);
  populated now, so runner watchdogs behave identically on both production
  adapters. `_last_ws_received_ms` is maintained per WS frame in `_pump`.
- **P3–P8:** documented/by-design (unrecoverable Binance raw-trade IDs are
  already flagged fail-closed; HTX stays diagnostic-only with
  `coverage_certifiable=False`; replay gapless). No changes.

Regressions: `tests/test_v8_binance_provider.py` grew 3 tests
(queue-full trade gap, book-drop count-without-gap, health watchdog fields).
**Suite: 131 passed**, ruff clean.

No model semantics changed → no identity bump (v8r2 still reserved for the
calibrated-spread work after v6 data lands).

**Session state update:** v6 capture ~2h in, healthy (verify with
`./scripts/exchange-q status --run-id btcusdt-capture-dev-v6 --json` before
any bootstrap attempt). Cycle-3 order of operations unchanged — resume at
step 1 of the kickoff section above.

---

# v8 disqualified; repair tooling shipped + live-validated (2026-09-25 morning)

## What happened to v8

`btcusdt-capture-dev-v8` ran clean from 15:54:45 to 17:48 (~1h53m, ~50 MB,
110 scoreable + 2 unscoreable + 1 cancelled slots, integrity valid) until a
single `websocket_reconnect` episode at **14:17:20–14:18:02 UTC (42.4s)**.
The supervisor detected the open gap ~3s after the reconnect completed,
clean-stopped the run, and exited 3 (disqualification path — by design it
never burns 9h on a run the dataset gate will reject). The coalescing fix
from the v6 post-mortem is validated in production: v6's identical outage
produced 5 unresolved rows; v8's produced exactly 1. Per RUNBOOK the run is
quarantined; never bootstrap from it, never resume it.

## Repair tooling shipped (stage 1 of the backfill design)

`exchange_q/repair.py` + `continuity status|repair` CLI are implemented and
were **live-exercised against the v8 database**:

- Offline-only, refuses schema < 8, refuses while a writer lease is held,
  refuses a running primary. Base DB never mutated except `recovery_attempts`
  provenance rows; recovered trades go to a read-only overlay
  (`<db>.overlay.sqlite3`) that `dataset build` ATTACHes via a TEMP VIEW
  union (see the addendum in the design doc for why the original
  in-place/slot-demotion plan was dropped).
- Soundness: oldest-fetched-trade-must-predate-gap-start coverage test;
  partial fetch ⇒ fail closed (no insert, gap unresolved, failed
  `recovery_attempt` recorded).
- Live result on v8: `status=failed` (histories no longer reach back ~11h),
  exit 2, no overlay created. **Fail-closed behaved exactly as designed.**
- The exercise caught two real bugs before they could corrupt evidence:
  (1) CLI passed the *unbound* `_http_get_json` (TypeError at fetch time);
  (2) REST history timestamps are **nanosecond-scale** — the coverage test
  caught the mismatch only because fail-closed compares scales. Both fixed,
  both pinned by regression tests (`test_cli_repair_passes_bound_rest_get`,
  `test_history_nanosecond_timestamps_normalized`).

Suite: **144 passed** (134 → 144: 8 repair acceptance tests + 2 regression
tests), lint + compileall clean. Later the same morning: an end-to-end
test (gap → repair → overlay → `dataset build`) caught a real
**double-count bug** — a late-delivered base trade inside the gap exists
in BOTH tables and `UNION ALL` counted it twice per label; the dataset
view is now an anti-join preferring the overlay copy per PK (design doc
addendum has the details). Suite: **145 passed**. v9 status at that
point: connected, 0 gaps, 0 drops, first slot awaiting label.

## Next actions (cycle 3, in order)

1. **Relaunch the capture campaign as v9** (fresh DB + run id, single-run
   rule):
   ```bash
   setsid nohup ./scripts/supervised_capture.sh v9 > /tmp/supervised_v9.log 2>&1 &
   ```
   The supervisor does the watching; do not edit it while it executes.
2. When a v9 attempt reaches `diagnostic_limit` with 0 unresolved gaps
   (exit 0), run the Cycle-3 order of operations with `v9` in place of
   `v6` (re-certify 1h → bootstrap-pipeline all → spread gate check on the
   smoke → preregistered powered soak).
3. If a v9 attempt hits a *fresh* reconnect gap (gap end still within
   KuCoin's histories horizon), `continuity repair` can now genuinely
   recover it offline; the repaired corpus stays distinguishable via the
   dataset manifest's `continuity_repair` block.
4. v8's DB stays on disk as audit evidence + the reference example of
   fail-closed repair; delete nothing.

Standing rules unchanged: no orders ever, never tune against primary
results, never weaken a gate, docs move with code, identity bump (v8r2)
required for semantic model changes.

## H6 gate closed: bootstrap now refuses gapped/repaired captures (2026-09-25)

Re-reading `scripts/bootstrap-pipeline.sh` before the v9 bootstrap exposed a
gap in the defense-in-depth: stage 1 had **no unresolved-gap check** —
`dataset build` only refuses on *integrity* codes and silently SKIPS
gap-overlapping windows, so the only thing that ever stopped a gapped
capture at bootstrap was supervisor discipline (process control, not a
gate). The earlier v6 note "dataset stage would refuse it anyway" was
wrong, and H6's "explicitly added bootstrap rule" for repaired captures
was never wired. Fixed in stage 1 of `bootstrap-pipeline.sh`:

- **Gap gate:** count open `continuity_intervals` read-only; non-zero →
  fail closed with the remedy (`continuity repair` for proven reconnect
  gaps, or a clean capture). v8 (1 gap) is refused as intended.
- **Repaired-capture gate:** overlay file present and
  `ALLOW_REPAIRED_CAPTURE=1` not set → refuse, pointing at the opt-in;
  the dataset manifest records overlay provenance either way, so an
  accepted repaired corpus stays distinguishable from a gapless one.
- All three paths exercised live (v8 refusal, simulated-overlay refusal,
  v5-copy pass-through to the 500-row floor); the 15-row dry-run artifact
  was deleted immediately, per the cycle-2 dry-run hygiene rule.
- **Refinement found by the pinning tests:** the gap gate must count only
  UNCOVERED gaps (open rows with no successful covering
  `recovery_attempt`). A completed repair keeps its interval row open as
  provenance by design, so counting raw open rows made the
  `ALLOW_REPAIRED_CAPTURE=1` opt-in unreachable — the gate chain would
  always refuse first. With coverage-aware counting, the full repaired-
  corpus path (real repair → provenance kept → opt-in → dataset built →
  500-row floor) passes, pinned end-to-end by
  `tests/test_v8_bootstrap_gates.py` (runs the REAL script against
  fixture captures; also covers corrupt-overlay refusal added to
  `dataset build` via `repair.overlay_is_valid`).

These are new gates, not weakened ones. The `v9` bootstrap procedure is
unchanged: `./scripts/bootstrap-pipeline.sh runs/btcusdt-capture-dev-v9.sqlite3 v9 all`.
Suite: **149 passed**, lint + compileall clean.

## Coverage-semantics audit (2026-09-25, after the gate work)

Checked every consumer of `continuity_intervals` and every unqualified
`trades` query for consistency with the new gate semantics. Verdict: the
two counting flavors are both correct for their contexts and must NOT be
unified. **Raw open-gap counting** is the capture-time rule (supervisor
disqualification, `unresolved_gap_count`, `continuity status` display):
any open gap disqualifies a live run regardless of later repairability —
strictest possible, by design. **Coverage-aware counting** is the
post-hoc eligibility rule (bootstrap gap gate, `window_fully_repaired`,
`repair_gap` episode selection): a gap covered by a successful
recovery_attempt no longer blocks, because the repair provably restored
it. `run_integrity` is unaffected on both fronts: it never reads
continuity_intervals, and in `dataset build` it runs BEFORE the overlay
ATTACH, so its `label_trade_count_mismatch` recount always compares
live-recorded labels against base-only trades — repairs cannot create
false mismatches (base trades are never mutated; only provenance rows are
added). TEMP-VIEW shadowing is confined to `_build_dataset` (created
after the integrity loop, on its own connection); the monitor, export,
status, and the pre-run scoreable-fraction estimate all run view-less
and see base evidence only. No action items.

## Certification timing constraint + conditional cycle-4 plan (2026-09-25)

**Timing:** the current certification went stale-bound at ~19.3h age
(expiry ~4.7h before v9's expected `diagnostic_limit`). Re-certification
CANNOT be pre-done — the 1h `provider-certify --duration-s 3600` soak must
run **immediately at v9 completion**, or the study stage will refuse the
manifest. Budget ~1h10m between v9 exit 0 and the bootstrap `all` run.

**Conditional cycle-4 plan (written before v9 numbers exist; the v8r2
pre-registration governs):**

- **If v9 hits a gap** (supervisor exit 3): check gap age vs KuCoin
  histories horizon. If recent enough that repair can prove coverage, run
  `continuity repair` for real; if it succeeds, the corpus is eligible
  ONLY via `ALLOW_REPAIRED_CAPTURE=1` and carries manifest provenance —
  decide explicitly whether a repaired corpus is acceptable for the FIRST
  calibrated refit (lean: no; prefer v10 attempt, use the repaired one
  only as a secondary sanity corpus). If repair fails closed, relaunch as
  v10 and log the attempt.
- **H-A (fresh split healthy):** proceed exactly per the pre-registration:
  smoke → spread gate → preregistered powered soak (foreground, fixed
  stopping rule). Cycle 4's *analysis* deliverable is the first honest
  comparative verdict through a non-degenerate artifact.
- **H-B (split degenerates, full-corpus healthy):** v8r2 scoped to
  calibration procedure only (walk-forward split first); raw-probability
  changes remain v8r3 territory. Re-fit, re-smoke, then soak.
- **H-C (full-corpus degeneracy):** stop everything; the model's raw
  probability diversity is structurally broken — diagnose
  `_raw_probability` parameterization with a fresh pre-registration
  before ANY further soak spend.
- In all branches: one soak per pre-registration; the spread check is a
  branch selector, never a tuning signal; primary results are never a
  tuning input.

## Operational note: provider queue-depth oscillation is benign (2026-09-25)

`PROVIDER ... pending=N` in the capture log oscillates between 0 and ~70-80
around slot-resolution bursts. The queue is 4096 slots, drops stay 0, gaps
stay 0, and DB trade inflow is continuous — this is traffic texture between
log snapshots, NOT saturation. Concern threshold: `drop_trades>0` or a
sustained pending climb toward 4096. Even at saturation the design fails
closed (gap recorded, supervisor disqualifies).

---

# Cycle 4 completed (2026-09-25, ~03:30 UTC) — audit + hardening + live-check

## What shipped this cycle

- **Audit:** `2026-09-25_cycle4_audit.md` — full-package re-audit (A1–A12,
  ranked), statistical-hygiene review (no violations), gate inventory
  re-verified, no execution capability confirmed.
- **hardening-18 (code, all fail-closed additions, zero gate weakened):**
  - A5 `runner.stop()` keeps a strong reference to the provider-close task
    (`self._close_task`) — CPython only weakly references tasks, so the
    unreferenced close task could be GC'd before completion.
  - A7 `run` against a database holding a DIFFERENT run id now fails with a
    clean CLI error instead of a raw `RuntimeError` traceback (single-run
    rule surfaced properly; refusal unchanged).
  - A8 bootstrap stage 5: refuses a pre-existing smoke database, fails on a
    non-zero run exit, and gates on terminal status ∈ {completed,
    `diagnostic_limit`} — an operator-interrupted smoke can no longer report
    bootstrap success. Stage 3 pins `database: runs/btcusdt-primary-<tag>-smoke.sqlite3`
    in the generated study (passed as argv; quoted-heredoc `${TAG}` pitfall avoided).
  - A1 doc: RUNBOOK "warm-up slot" section (first-slot geometry, benign
    `awaiting_label: 1` head slot).
- **Tests:** +5 (stop-ref retention, stop-without-loop no-op, full-loop
  stop→double-idempotent-close sanity, clean single-run CLI refusal,
  smoke-DB gate via the real script). Suite 149 → **154**, ruff + compileall clean.
- **Live run (fully real, ≥5 min):** `btcusdt-cycle4-livecheck-20260925`,
  6.9 min KuCoin diagnostic capture, 718 trades / 1,281 books, **0 gaps /
  0 drops / 0 reconnects**, 4 scoreable + 2 unscoreable slots, integrity
  valid, terminal `diagnostic_limit`. Honest numbers + boundaries in
  `2026-09-25_live_results.md` (plumbing verification only; no edge claims).

## What broke / what was learned

- Nothing in production broke. My own new tests needed three iterations
  (LiveRunner wants a real ModelArtifact, not a hash string; `stop()` without
  a running loop is the no-op path by design; the run/auto-artifact path is
  repo-root-relative, so the A7 test builds a tmp fixture artifact
  explicitly) — recorded so the next agent doesn't relearn them.
- The provider close path intentionally runs TWICE on an operator stop
  (stop()'s task + run()'s finally); `close()` is idempotent — this is
  correct, do not "fix" it into a single call.
- The v8r2 bump policy generalizes: **any change to gap recording semantics
  (start bounds, which modes record which gap kinds, check ordering) is an
  adapter-revision event**, even when the direction is strictly fail-closed.
- An executing `sh` script reads lazily — never edit `supervised_capture.sh`
  (or any running wrapper) while an attempt is live.

## The ONE highest-leverage next step (cycle 5)

**The A3+A2 adapter-revision event** (`kucoin-spot-sequenced-v2` → `-v3`),
as sequenced in `2026-09-25_cycle4_audit.md`: reconnect-gap start bound to
the TRADE watermark (today it can start later than the last seen trade,
understating the true hole and compromising future repair soundness) +
late-event recording unified across modes with an explicit
retroactive-vs-late classification decision. Land ONLY between campaigns
(v9 terminal → land bump → `provider-certify --duration-s 3600` under v3 →
then bootstrap). It beats the alternatives because it is the only finding
touching repair soundness — the evidence-corruption class the whole
architecture exists to prevent; live reconnect backfill (stage 2 of the
backfill design) and monitor polish rank lower.

## Resume point for the next agent (unchanged chain, one insert)

1. Confirm v9 reached `diagnostic_limit` with 0 unresolved gaps
   (`status --json`; it was at 140 scoreable / 0 gaps / valid ~03:15 UTC,
   ~2.5h in).
2. **Insert: land the A3+A2 v3 adapter-revision event + its regressions
   (see the audit's sequenced plan) BEFORE re-certifying**, so the fresh
   certification is issued under v3.
3. Re-certify 1 h → `bootstrap-pipeline.sh runs/btcusdt-capture-dev-v9.sqlite3 v9 all`
   → spread-gate check on the n=11 smoke (now terminal-status-gated) →
   preregistered powered soak per `2026-09-24_v8r2_preregistration.md`
   (H-A/H-B/H-C tree unchanged).

## New standing rules

- Gap-meaning/recording changes are adapter-revision events (v2→v3 pattern),
  even when strictly fail-closed; land only between campaigns; re-certify
  after any adapter bump (cert↔runtime revision match is already enforced).
- The bootstrap smoke is terminal-status-gated; an interrupted smoke is a
  failed bootstrap, not a success.
- Never edit a shell script that is currently executing as a supervisor.

---

# Addendum (2026-09-25, post-cycle-4): v3 branch staged + certification gate parity

- **v3 adapter-revision event STAGED, not landed:** branch
  `adapter-v3-gap-semantics` (worktree `.v3-worktree/`, tip `debfbac`,
  `hardening-19`, 157 tests green at cut) implements audit A3 (reconnect-gap
  start = trade watermark, book-anchor fallback preserved — every v2 gap
  still records) + A2 (late-event recording in both modes, late check kept
  first) + `adapter_revision = kucoin-spot-sequenced-v3`. Landing is
  operator-gated BETWEEN campaigns; procedure + evidence-semantics notes in
  `2026-09-25_v3_landing_checklist.md`. Old v2 DBs stay repairable under
  their recorded gap bounds (repair reads recorded intervals, not the
  adapter constant).
- **hardening-20 (landed on main): certification gate parity.** Doctor
  `--profile primary` previously checked only validity/age/parse of the
  certification while the run command enforced the FULL gate set
  (provider/symbol, adapter revision, policy declarations, section passes,
  60s soak floor) — `ready: true` could bless a document the run would
  refuse. Both paths now share one `_certification_defects()` list; doctor
  reports `certification_defects` and blocks ready; run aggregates the same
  list. Corrupt cert JSON and non-dict section reports now fail closed with
  clean CLI errors on BOTH paths (run previously tracebacks). Suite
  154 → **164**, lint + compile clean.
- Standing rule reinforced: `ready` must never bless anything the run
  command would refuse — when adding a run gate, add it to the shared
  defect list, not to one caller.
- Cycle-4 audit finding A4 (`provider_stream_end` dropped while
  `_trade_queue is None` mid-reconnect → 120s watchdog exit instead of
  prompt exit) remains the last open item; candidate to fold into the v3
  landing if desired, otherwise cycle 6.
- v9 health at addendum time: running, 160 scoreable, 0 errors, ~3.2h in.

## Addendum 2 (2026-09-25 ~04:40 UTC): A4 closed on the v3 branch

- `hardening-21` (branch `adapter-v3-gap-semantics`, tip now `3bb6eee`):
  prompt close during pre-connection and welcome phases. `_next_envelope`'s
  no-queue wait loop and `_wait_for_welcome` both honor `close()` now —
  previously a stop during the pre-connection window exited only via the
  ~120 s stall watchdog, and a hung welcome kept the generator alive for
  the full 10 s handshake timeout. Shutdown promptness only; no gap,
  capture, or label semantics change. Branch suite: 158 passed
  (164 + 4 net-new expected post-merge).
- **The cycle-4 audit is now fully dispositioned**: A3/A2 staged (hardening-19),
  A4 staged (hardening-21), A5/A7/A8 landed (hardening-18), A1 documented,
  certification-gate parity landed (hardening-20); remaining items are
  documented no-changes.
- The v3 landing checklist (`2026-09-25_v3_landing_checklist.md`) is updated
  for the new tip, the 168-expected post-merge count, and the two-revert
  rollback path.
- v9 at addendum time: running, 166 scoreable, 0 errors, ~4.5h in. Landing
  the branch remains gated on v9 reaching a terminal state.

## Addendum 3 (2026-09-25 ~05:10 UTC): soak pre-registration frozen

- `2026-09-25_v9_preregistration.md` is now FROZEN — written and committed
  before the v9 dataset exists, before any fit, before any smoke forecast,
  before any soak number. It supersedes
  `2026-09-24_v8r2_preregistration.md` as the governing document for the
  first powered soak: v9-only clean corpus designation, mandatory v3 merge +
  recert-under-v3 before the soak, H-A/H-B/H-C tree, frozen metric/
  comparator/inference/stopping rule, one soak per registration, explicit
  claim boundary. The spread gate on the smoke is a branch selector and can
  never feed parameters.
- The handoff note's queue (step 6) now points at this document.
- v9 at freeze time: running, 173 scoreable, 0 errors, ~5h in.

## Addendum 4 (2026-09-25): pre-registration red-teamed and hardened BEFORE any v9 number

- `2026-09-25_preregistration_redteam.md`: six attack vectors against the
  frozen controls. Two closed in `hardening-22` (still pre-number):
  R-1 timing-policy cross-check (doctor + run refuse study/runtime
  lookback/horizon/cadence/minimum drift; bootstrap pins frozen flags),
  R-2/H-D — if Born LOSES the smoke (paired mean ΔNLL ≥ 0), the directional
  soak is NOT authorized; record the underpowered result and stop. The
  remaining exposures require deliberate operator fraud and are named for
  pattern audits.
- Standing rule added: when a decision tree is silent on an outcome, the
  default MUST be "stop and record" — silence is where direction-shopping
  hides.
- Suite 164 → 166. v9: still running, healthy, ~5.2h in at last check.

## Addendum 5 (2026-09-25): R-4 closed — fit-side provenance gate (hardening-23)

- `fit --purpose primary` now requires dataset provenance:
  `source.integrity_validated: true`, sequenced `source.provider`, non-empty
  `source.runs`, and `integrity_fully_valid: true` on any run declaring
  `mode=primary` (dataset build now records the flag per run). Bare JSON
  lists are refused outright for primary purpose; diagnostic_fixture fits
  are unchanged. The last "hand-crafted corpus enters the primary path"
  route from red-team finding R-4 is closed.
- Suite 166 → **167**. Red-team report updated to CLOSED for R-4.
- v9 at addendum time: running, 184 scoreable, 0 errors, ~5.8h in.

## Addendum 6 (2026-09-25): cycle-5 audit of the least-touched modules

- `2026-09-25_cycle5_audit.md`: analysis.py / certification.py / HTX +
  Binance adapters. Two fixes landed in `hardening-24`:
  **B1 (HIGH)** — Binance reconnects recorded no session-break gap, so a
  broken Binance capture failed OPEN (looked clean while the stream was
  down); now records `websocket_reconnect` like KuCoin,
  `binance-spot-sequenced-v1 -> v2` (cert-gated: fresh Binance cert required
  before the next Binance capture). **B4** — HTX close bounded to 5 s.
- Verified-correct, no-change: one-sided HAC/bootstrap p directions,
  positive-slope calibration fallback layering, HTX counter-only malformed
  events (uncertifiable by design), Binance pump error handling
  (watchdog-covered).
- Standing note: KuCoin's audited status came from surviving three campaign
  failures; Binance had never been through one. Any provider that will ever
  carry primary data needs the same reconnect-gap contract — verified by
  cross-adapter contract table in the audit.
- Suite 167 → 169. v9: running, 187 scoreable, 0 errors at audit start.

## Addendum 7 (2026-09-25): continuity contract is now enforced per adapter

- `tests/test_v8_provider_contract.py` (`hardening-25`): the reconnect-gap /
  queue-drop / watchdog-fields contract is parametrized over every sequenced
  provider (KuCoin + Binance), with a registry check tying
  SEQUENCED_PROVIDERS to the suite — an adapter cannot be added without
  passing the contract. HTX pinned diagnostic-only. This is the structural
  answer to B1: the contract no longer depends on one audited
  implementation being copied correctly. Suite 169 → **177**.
