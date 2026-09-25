# Exchange-Q — Cycle 4 Audit (2026-09-25)

**Scope:** full `exchange_q/` package, `scripts/` (exchange-q, bootstrap-pipeline.sh,
supervised_capture.sh, watch_capture_v6.sh), test suite, docs, and the running v9
capture campaign. Method: full source read, live-state inspection, cross-module
semantics comparison, re-derivation of every candidate fix before patching.

**Baseline at audit start:** 149 passed, ruff clean, compileall clean. Schema v8 /
revision **v8r1**; adapter `kucoin-spot-sequenced-v2`. Live state: v9
(btcusdt-capture-dev-v9) running under `supervised_capture.sh` (~80 min in, 75
scoreable slots, 0 unresolved gaps, integrity valid) — the pre-registered
artifact-grade corpus attempt. Constraints taken from that fact: Python modules
are already imported by the long-running capture process (editing them is safe);
`supervised_capture.sh` itself is EXECUTING and must not be edited (POSIX sh reads
scripts lazily); nothing in `runs/` is touched.

**Identity note:** everything patched this cycle is capture-tooling hardening with
zero change to feature windows, label windows, the raw-probability function, gap
recording semantics, eligibility, or scoring → **no model/policy identity bump**;
v8r2 stays reserved for the calibrated-spread branch per the 2026-09-24
pre-registration.

---

## Findings (ranked by severity)

| ID | Severity | Location | Finding | Disposition this cycle |
|----|----------|----------|---------|------------------------|
| A3 | HIGH (planned) | `providers/kucoin_ws.py` `events()` reconnect handler | On session break the trades gap is recorded with `start = max(trade_watermark, book_watermark)`. Books advance faster than trades on thin flow, so the recorded gap start can be LATER than the last seen trade — the interval `[last_trade, gap_start)` is implicitly asserted complete even though no trade was observed there. For a later offline repair this understates the true hole: a repair proving coverage of `[gap_start, end)` would leave `[last_trade, gap_start)` unverifiable. Fail-closed direction preserved today (gap stays unresolved; run still disqualified; coalescing unaffected), but repair soundness is compromised. **Fix requires the start to be the trade watermark — a gap-meaning change, which per the standing bump policy (NEXT_CYCLE 2026-09-24) requires `adapter_revision` v2→v3 + fresh certification.** Not patched mid-campaign: v9 is mid-flight under v2 semantics and the pre-registered corpus designation must not become mixed-revision. | Written as a ready-to-land sequenced plan (below); the single highest-leverage next step. |
| A2 | HIGH (planned) | `runner.py` `_is_late_event` | `late_event_crossed_boundary` is recorded for `mode=="primary"` only. A late trade crossing an ACTIVE slot's feature boundary in a diagnostic capture is silently persisted with no gap row. Dataset correctness is unaffected (labels are re-derived from raw trades; `label_trade_count_mismatch` is deliberately non-blocking for dataset recount), so this is an evidence-visibility gap, not a scoring bug. **Not patched because every obvious fix reclassifies existing gap evidence:** the check runs before `_is_retroactive_label_trade`, so removing the mode gate reclassifies the diagnostic retroactive-trade scenario (pinned by `test_retroactive_label_trade_is_persisted_and_flags_integrity`) from `retroactive_label_trade` to `late_event_crossed_boundary`; reordering the checks instead changes primary-mode classification for the overlap case. Either route is a gap-meaning change → same bump policy as A3. | Sequenced plan (below), to land together with the A3 bump as one adapter-revision event. |
| A5 | MEDIUM | `runner.py` `stop()` | `stop()` creates `provider.close()` via `asyncio.get_running_loop().create_task(...)` without keeping a reference — CPython keeps only weak refs to tasks, so the close task can be garbage-collected before completion; teardown then relies solely on the `finally` close in `run()`. | **FIXED:** strong reference `self._close_task`; regression `test_stop_keeps_strong_reference_to_provider_close_task`. |
| A7 | MEDIUM | `cli.py` `_run_command` | `create_run` signals "database already holds a different run" via `RuntimeError` (single-run check), but only `sqlite3.IntegrityError` is caught — the operator gets a raw traceback instead of a clean CLI error. | **FIXED:** `RuntimeError` caught → `parser.error` with the message; `sqlite3.IntegrityError` path unchanged. Regression `test_run_against_database_of_different_run_fails_cleanly`. |
| A8 | MEDIUM | `bootstrap-pipeline.sh` stage 5 | The n=11 smoke runs in the operator's foreground terminal. An operator Ctrl-C produces a clean `stopped` run and stage 5 returns 0 — bootstrap reports success for an interrupted smoke with no gate noticing. Also nothing refused a pre-existing smoke database (single-run rule unenforced at this stage). | **FIXED:** stage 3 pins `database: runs/btcusdt-primary-<tag>-smoke.sqlite3` in the generated study; stage 5 refuses a pre-existing smoke DB, fails on a non-zero run exit, and gates on terminal status ∈ {completed, diagnostic_limit}. Regression `test_bootstrap_smoke_database_gate`. |
| A1 | LOW (verified) | `runner.py` `_advance` first-slot seeding | Initial draft claimed the first slot is "always skipped". Re-derivation: the first scheduled slot S+1 starts at or after the first event, so its feature window contains the post-stream-start sliver; on liquid symbols that sliver yields features and the slot forecasts normally. The slot can legitimately resolve `insufficient_feature_data` when the sliver is empty (thin flow / unlucky timing) — that is the feature gate working, costing at most one slot per run. Not a defect. | Documented + RUNBOOK note added so operators do not misread the warm-up slot or a permanent-looking `awaiting_label: 1` head slot. |
| A4 | MEDIUM | `kucoin_ws.py` `_offer_control` | A `provider_stream_end` arriving while `_trade_queue is None` (mid-reconnect window) is dropped after waking a possibly-unbound consumer; the runner then exits via the 120 s stall watchdog instead of promptly. Fail-closed, no evidence loss; touching reconnect control flow mid-campaign is the risk the standing rules forbid. | Documented; candidate to fold into the A3 adapter-revision event. |
| A6 | — | `store.py` `record_continuity_gap` | Reconnect coalescing matches only `reasons_json == ["websocket_reconnect"]`; drop-type gaps keep per-event granularity. Verified correct against the v6 post-mortem. | Pinned here; no change. |
| A9 | LOW | `supervised_capture.sh` | `TAG="v$(( ${TAG#v} + 1 ))"` assumes `v<digits>` tags; a mangled tag is possible for exotic names. Attempt numbering only. | Document only — the script is currently executing as the v9 supervisor. |
| A10 | LOW | `monitor.py` `_render_log` | `pending_events` in the PROVIDER line makes log lines fire on every refresh during queue-depth oscillation (documented benign, NEXT_CYCLE 2026-09-25). | No change. |
| A11 | LOW | `cli.py` `dataset build` | Per-window gap queries are O(windows × gaps) in SQLite; fine at 600-slot scale. | No change. |
| A12 | INFO | `certification.py` | Replay/fault certification uses a fixed in-module event list — clearly named, never in the live run path. Compliant with the no-mock rule. | No change. |

## Statistical-hygiene review (no violations found)

- `eligible_rows` re-validates probability bounds, artifact hash, coverage
  completeness, count additivity, and minimum trades per row; analysis fails
  closed on integrity-invalid runs (`analysis_available: false`).
- Frozen comparator comes from the run manifest; the report refuses inference
  rather than re-designating when the comparator is absent.
- HAC + circular moving-block bootstrap, fixed seed, lag sensitivity, one-sided
  preregistered direction — matches STATISTICS.md.
- F1 slope floor enforced at fit, doctor, and bootstrap; the cycle-1 degenerate
  artifact cannot recur.
- Gate inventory re-verified: ≥500 rows, calibration rows ≥50, cert freshness
  24 h + adapter-revision match + policy declarations, holdout gate for ≥360
  targets, coverage-aware gap gate, `ALLOW_REPAIRED_CAPTURE` opt-in, resume
  diagnostic-only, single-writer lease, terminal-run open-slot quarantine.
- No order-execution capability exists anywhere in the codebase (market-data
  endpoints only; verified by inspection).

## Test gaps

- T-GAP-1..4 map to A2/A3/A5/A8; the A5 and A8 regressions ship this cycle, the
  A2/A3 regressions ship with their sequenced adapter-revision event.
- T-GAP-5: RUNBOOK warm-up note — shipped this cycle.

## Sequenced plan for A3 + A2 (one adapter-revision event, next cycle)

1. Land `adapter_revision = "kucoin-spot-sequenced-v3"` in
   `providers/kucoin_ws.py` together with: reconnect-gap start bound moved to the
   trade watermark (A3) and the mode-gate removal / check-order decision for
   `_is_late_event` (A2, with the retroactive-vs-late classification fixed
   explicitly in the commit message).
2. Add regressions: `test_reconnect_gap_starts_at_trade_watermark`,
   `test_late_event_recorded_in_diagnostic_mode`; update the retroactive
   classification test if the order decision changes it (documented in the
   commit, never silently).
3. Re-certify (`provider-certify --duration-s 3600`) under v3 — the certification
   records the adapter revision and the run gate enforces cert↔runtime match, so
   a v2 certification cannot bless a v3 run (and vice versa).
4. Land ONLY between campaigns: after v9 (or its supervisor successor) reaches a
   terminal state, before the next capture starts — never while a capture or
   primary soak is running, never mid-bootstrap.
5. No weakening anywhere: the new gap start is strictly earlier-or-equal; every
   previously-recorded gap remains what it was.

## Hard rule compliance

No gate weakened (A8 adds two gates). No model semantics touched. No database in
`runs/` modified; no repair attempted; v9 observed read-only throughout.
