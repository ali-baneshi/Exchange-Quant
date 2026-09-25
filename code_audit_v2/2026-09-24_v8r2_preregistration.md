# v8r2 pre-registration (written BEFORE the v8 refit — 2026-09-24)

Committed to this file before any v8 dataset exists, before the v8 refit
runs, and before any v8 number is observed. This timing is the point: under
STATISTICS.md (frozen comparator, no post-hoc selection, one preregistered
run), decisions written after seeing results are tuning by another name.

## Background (established facts, not hypotheses)

1. Cycle-1 live run (`btcusdt-primary-20260924-101557-2e7bc49c`): all 5
   calibrated forecasts were **exactly 0.4271, spread 0.0** — the frozen
   artifact's Platt slope was 1.46e-07 ("fitted"), collapsing every raw
   probability to the calibration intercept.
2. Cycle-2 diagnosis: over the **full** 500-row development corpus with
   frozen v8r1 parameters, raw probabilities span [0.238, 0.528] (std 0.059)
   and full-corpus Platt returns **slope 0.862 — healthy**. Train-row NLL:
   born 0.6557 < prior 0.6614 < flow 0.6704.
3. Therefore the degenerate artifact slope is currently understood as a
   **calibration-split artifact** (80/20 split straddling a regime shift),
   not a structural model defect. The F1 gate (`slope >= 1e-4` on the
   calibration split) now makes this failure mode loud at fit time.

## Hypotheses for what the v8 refit will show (explicit, falsifiable)

- **H-A (primary hypothesis):** On a fresh gapless corpus (v8, ≥500 rows),
  the 80/20 calibration split yields slope ≥ 1e-4 and `calibration_status =
  fitted` — i.e. cycle 1's degeneracy was corpus-adjacent (regime shift at
  the split boundary) and does not reproduce. **If H-A holds:** no v8r2
  identity bump is triggered by fit behavior; v8r1 + F1 gate proceeds to
  smoke and the calibrated-spread gate check.
- **H-B:** The fresh split still degenerates (slope < 1e-4) despite the
  healthy full-corpus slope — i.e. the model's raw-probability *diversity is
  regime-dependent*: probabilities cluster tightly within any single regime,
  so any within-regime calibration split maps them near-constantly.
- **H-C (not expected):** Even the full-corpus slope degenerates on v8 data.
  This would contradict the cycle-2 diagnosis and indicate the cycle-2
  corpus was itself unrepresentative.

## Decision tree (fixed in advance)

1. **v8 fit passes F1 (H-A)** → no semantic change, no bump. Proceed:
   doctor holdout gate → n=11 smoke → **calibrated-spread gate check**
   (non-zero spread across slots; yardstick: cycle-1 constant 0.4271) →
   preregister powered study from smoke moments → 6h soak. v8r2 remains
   unused.
2. **v8 fit fails F1 but full-corpus slope is healthy (H-B)** → **v8r2 is
   triggered**, scoped to *calibration procedure only*: candidate changes,
   in priority order:
   a. time-ordered (walk-forward) calibration split instead of random 80/20
      — calibration must never straddle a regime boundary it cannot see;
   b. two-parameters (slope+intercept) fit on a longer calibration tail
      (e.g. last 40% time-ordered) with the same Platt method;
   c. only if (a) and (b) demonstrably fail on real data: revisit
      `_raw_probability` parameterization **as a separate v8r3 proposal**
      with its own pre-registration — explicitly NOT bundled into v8r2.
   v8r2 scope boundary: the model's feature pipeline, raw probability
   function, label definition, and metric are frozen; only the mapping from
   raw probability to calibrated probability may change. Any change beyond
   that mapping voids this pre-registration.
3. **H-C observed** → stop, do not proceed to any primary evidence; treat as
   a corpus/infrastructure investigation (e.g. capture-path defect
   correlated with probability computation). No bump, no refit, no smoke.

## Statistical hygiene constraints (binding)

- The v8 development corpus is built from the v8 capture **only**. No
  selection among capture runs after seeing fit outcomes (that is what made
  the v5 12-row dry-run a rehearsal, not a corpus).
- The primary comparator stays `regularized_logistic_v1`; primary metric
  stays per-trade NLL; baselines stay prior / persistence / flow. None may
  be revisited after the 6h soak starts.
- The 6h powered soak runs at most **once** per preregistration. A failed or
  interrupted soak requires a fresh pre-registration document (this file's
  successor), not a parameter tweak.
- The calibrated-spread gate check on the smoke is **pass/fail evidence
  hygiene**, not a tuning signal: its outcome selects between branches of
  this tree; it must never feed back into fit parameters.
- All gates (F1 slope, ≥500 rows, 0 unresolved gaps, cert freshness, doctor
  holdout) are unchanged. If a gate fails, the cause is fixed — the gate is
  never weakened.

## Corpus designation addendum (2026-09-25, before any corpus fit ran)

The corpus named "v8" above was **disqualified pre-fit** (continuity gap,
supervisor clean-stop; no dataset, fit, or smoke was ever produced from
it). The pre-registered corpus designation therefore carries to the
first capture attempt that reaches `diagnostic_limit` with zero
unresolved gaps — `btcusdt-capture-dev-v9`, or its documented supervisor
successors — as recorded in NEXT_CYCLE.md at the time of designation.
This substitution happens entirely before any fit outcome is observed,
which is the only thing the no-selection rule below protects; nothing
else in this document changes. A capture that required
`ALLOW_REPAIRED_CAPTURE=1` does NOT inherit the designation: a repaired
corpus triggers a successor pre-registration, not a silent reuse.

## What this document is not

It does not authorize any code change today. The store-level coalescing fix,
the supervised capture wrapper, and the (unimplemented) repair-CLI design
are capture-integrity work, not model semantics — none requires v8r2. The
first semantic candidate is branch 2a, and only if H-B is observed on v8.
