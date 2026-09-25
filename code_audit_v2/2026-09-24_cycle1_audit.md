# Exchange-Q — Cycle 1 Audit (2026-09-24)

**Scope:** full `exchange_q/` package (domain, capture, store, scheduler, models,
artifacts, runner, monitor, analysis, certification, report, CLI, providers), test
suite, docs, and repo hygiene.

**Baseline:** 118 tests passed, `ruff` clean, `compileall` clean. Schema v8 /
revision **v8r1** (`exchange_q/__init__.py:4-5`).

**Identity note (WORKFLOW.md rule):** all fixes below are fail-closed gate/watchdog
hardening. No feature window, label window, provider semantics, eligibility, or
scoring semantics were changed → **no model/policy identity bump required**; prior
evidence remains valid.

---

## A. Requested hot-spot verification

### (a) 6h soak death — `provider_stalled` + silent trade drops → **FIXED & TESTED** (pre-existing fix, verified)

Evidence chain, current code:

1. `exchange_q/providers/kucoin_ws.py:349-377` (`_offer_trade_message`) — a full
   trade queue no longer drops trades silently: the drop increments
   `_queue_dropped_trades` **and** `_unresolved_gaps`, and buffers a pending gap
   `[watermark, trade_time]` which `_flush_pending_trade_gaps`
   (`kucoin_ws.py:379-397`) records as a `queue_drop_trade` continuity interval.
2. `exchange_q/runner.py:_resolve` — slot resolution fail-closes unless
   `interval_has_unresolved_gap(..., stream_kind="trades")` is false over
   `[slot_start - decision_lead - lookback, slot_end)`.
3. `exchange_q/runner.py:_check_stream_watchdog` — distinguishes
   `consumer_backpressure` (queue full / drops, consumer idle) from
   `provider_stalled` (no WS bytes); the prior conflation that killed the 2026-07-31
   soak is gone.

Regression tests present:
- `tests/test_v8_kucoin_provider.py::test_trade_queue_drop_records_pending_gap`
- `tests/test_v8_kucoin_provider.py::test_books_coalesce_instead_of_blocking_trades`
- `tests/test_v8_runner.py::test_backpressure_not_reported_as_provider_stall`
- `tests/test_v8_runner.py::test_event_poll_timeout_does_not_kill_async_generator`

**Residual defect found in this path → F2 below.**

### (b) Calibration slope ≈ 1.46e-07 marked `fitted` → **CONFIRMED DEFECT (major)** → F1

- `artifacts/v8/btcusdt-born.json`: `calibration_slope = 1.46e-07`,
  `calibration_status = "fitted"`, 100 calibration rows.
- With that slope the calibrated output is a constant
  `sigmoid(-0.2938 + 1.46e-07 · logit(raw))` ≈ **0.427 regardless of the feature
  window** — i.e. a development prior masquerading as a calibrated Born model.
  Every "Born" probability recorded by primary runs using this artifact is
  effectively feature-independent.
- Root cause: `exchange_q/models.py:59` (`calibration_slope <= 0` is the only
  guard), `exchange_q/cli.py:577-586` (`_fit_artifact` accepts any finite
  positive slope), `exchange_q/analysis.py:calibration_parameters` (same weak
  criterion for the *reported* diagnostic).
- Failure mode: L-BFGS-B converging to a flat slope (degenerate logistic
  recalibration) is accepted and then presented as "fitted" evidence.
- Policy decision: current artifact is **not** modified in place (it is the frozen
  artifact of past primary runs; silently rewriting it would violate the
  frozen-artifact rule). Instead: (i) `fit --purpose primary` now fails closed on
  degenerate slopes (F1), (ii) `doctor --profile primary` surfaces the slope, and
  (iii) the Phase 3 report of the live smoke must disclose this caveat.
  The next artifact refit is the Phase 4 next-cycle candidate.

### (c) 4275 book drops in 1h certification → **SAFE BY DESIGN (documented, no change)**

- Book events are top-of-book snapshots, coalesced in a single slot
  (`kucoin_ws.py:_offer_book`), on a **separate, sequence-checked** stream
  (`KucoinDepthBook.apply` raises on sequence gaps → resync or recorded gap).
- Labels are trade-count based (`store.build_label`), and continuity gating for
  resolution is trade-stream-scoped (`runner.py:_resolve`, `stream_kind="trades"`).
- Feature staleness is bounded independently by the `stale_book` skip
  (`runner.py:_create_or_skip`).
- Therefore book coalescing cannot contaminate label continuity. No code change.

### (d) Repo hygiene → **CONFIRMED** → F3

- Tracked junk: `ystemd-run --user --unit=exchange-q-primary-24h ` (a terminal
  transcript of a systemd-run primary soak — the exact thing the runbook forbids)
  and `.live_quantum_v5.lock` (the v3 lock is gitignored, the v5 one is not).
- Untracked root junk: `Freebuff-0.0.142-linux-x86_64.AppImage`, `.freebuff/`.
- Docs: no code-vs-doc drift found (README/ARCHITECTURE/RUNBOOK/SCHEMA_V8 match
  implementation; README.fa.md is a retired index pointing at current docs).

---

## B. Findings table

| ID | Severity | Location | Finding | Fix |
|----|----------|----------|---------|-----|
| F1 | MAJOR | `models.py:59`, `cli.py:577-586` | Degenerate calibration slope (≈0, e.g. 1.46e-07) accepted → artifact marked `fitted` while it emits a constant probability | `fit --purpose primary` requires `slope >= 1e-4`; doctor surfaces slope + degenerate flag; tests |
| F2 | MAJOR | `runner.py:305-308` (`_check_stream_watchdog`) | Backpressure branch triggers on **lifetime** `queue_dropped_trades > 0` even when the queue is empty and no new drop occurred → after one historical drop, a dead/silent websocket never raises `provider_stalled`; the run hangs until manual Ctrl-C | Treat backpressure as active only when `pending > 0` or the drop counter increased since the previous check; otherwise fall through to the stall check; regression test |
| F3 | MINOR | `.gitignore`, git index | Tracked junk (`ystemd-run --user --unit=exchange-q-primary-24h `, `.live_quantum_v5.lock`); untracked `Freebuff-*.AppImage`, `.freebuff/` | gitignore additions, untrack, archive transcript into audit notes |
| M1 | MINOR | `kucoin_ws.py:events` except-clause | `json.JSONDecodeError` is a subclass of `ValueError` — redundant entry | document only (no behavior change) |
| M2 | MINOR | `kucoin_ws.py:_pump` | Non-matching envelopes (e.g. server `pong`) go to `_offer_control` and consume trade-queue slots; under saturation they can displace trades | document only (backpressure path already fail-closes); candidate for next cycle |
| M3 | MINOR | `store.py:heartbeat/release_lease` | Bypass `_require_writable()` (legacy DBs throw sqlite errors instead of the clear read-only message) | document only |
| T1 | TEST GAP | tests | No test rejects a degenerate calibration; no test covers stall-after-historical-drop | added with F1/F2 |

## C. Verification of safe-by-design invariants (no change needed)

- Half-open window math: features `[t-lead-lookback, t-lead)` via
  `build_features` (`store.py`, `>= start AND < end`); labels
  `[t, t+horizon)` via `build_label` — correct, non-overlapping at cadence ≥ horizon
  (`domain.py` manifest check + `scheduler.py` guard).
- State machine: `ALLOWED_TRANSITIONS` + `_transition` raise on illegal/terminal
  transitions; terminal runs with open slots are quarantined by `run_integrity`;
  `cancel_open_slots` runs on every terminal exit path in `runner.run()` finally.
- Analysis: proper per-trade NLL; degenerate probabilities clipped at 1e-9
  everywhere (`_logit`, `PersistenceBaseline`, `score_rows` validation);
  `allow_nan=False` JSON exports.
- Primary evidence path: certification (24h freshness, adapter revision, live soak
  with replay+fault sections) → holdout gate for ≥360-slot soaks → watermark +
  settlement-delay resolution → interval-scoped trade continuity.
