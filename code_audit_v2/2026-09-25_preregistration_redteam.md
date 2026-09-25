# Red-team review of the frozen v9 pre-registration (2026-09-25)

Attacker model: a future operator (or agent) under schedule pressure who wants
the soak to run and a favorable verdict to appear — without telling lies that
grep can catch. Every control in
`2026-09-25_v9_preregistration.md` + `bootstrap-pipeline.sh` + the run gates
was attacked. Findings ranked; two hardened immediately, the rest are
documented defenses.

## R-1 — Timing-parameter drift defeats the wall-clock plan and the doctor
estimate (MEDIUM, HARDENED)

`dataset build` accepts free `--lookback-s/--horizon-s/--cadence-s`, and `run`
consumes free `--horizon-s/--lookback-s/--cadence-s` (study-overrideable via
CLI args). Nothing pins them to the frozen 300/60/60 policy. Consequences:
(a) windows larger than the runbook's policy change every label's definition
across the corpus; (b) `_estimate_scoreable_fraction` hardcodes
`cadence_ms = 60_000`, so the doctor's `expected_wall_clock_hours` silently
lies if cadence ever drifts; (c) a longer lookback makes more windows
`insufficient_feature_data`-free, quietly manufacturing rows.

**Hardening now:** stage 3 of `bootstrap-pipeline.sh` pins
`lookback_s/horizon_s/cadence_s: 300/60/60` into the generated study, and the
doctor + run cross-check study-vs-runtime timing fields and refuse a mismatch
(study may declare them, never change them — same pattern as
`clock_policy`/`eligibility_policy`). Dataset build is NOT parameter-gated in
code (it is a research tool), but the bootstrap chain now runs it with
explicit flags matching the study.

## R-2 — Direction-shopping hole: the tree is silent when Born loses the
smoke (HIGH, HARDENED)

`required_sample_size` refuses `mean_difference >= 0` — so if the smoke's
paired mean ΔNLL vs `regularized_logistic_v1` is Born-UNfavorable, no powered
target can be computed and H-A cannot complete. The pre-registration never
said what happens then. The dangerous reading: "the smoke was tiny; run the
soak anyway and hope" — which converts an underpowered null result into a
direction-shopping laundering machine (soak only when the tiny sample points
your way).

**Hardening now (addendum to the frozen document):** **H-D** — if the smoke's
preregistered paired mean ΔNLL ≥ 0, the directional soak is NOT authorized.
The smoke result is recorded as-is (it is honest, underpowered evidence), and
the campaign stops. A successor pre-registration may re-attempt ONLY on new
infrastructure grounds (e.g. a materially longer corpus), never on "the
direction might flip." Not running is a valid, reportable outcome.

## R-3 — Certification mid-soak expiry (LOW, accepted by design)

A soak starting at hour 23 of the cert window runs ~20+ h past expiry. The
cert is a PRE-condition (capture continuity competence at start), not a
continuity guarantee (the run's own gap gates cover that). Accepted; the
run-time fail-closed machinery is the actual in-soak defense.

## R-4 — "no certified development rows" fallback abuse (MEDIUM, CLOSED
in hardening-23)

A gapped/degenerate capture yields `parser.error` from dataset build. The
only in-code escape is a repaired corpus with `ALLOW_REPAIRED_CAPTURE=1`,
which the pre-registration excludes. The remaining escape was operator
discipline: **an operator hand-crafting a dataset JSON from a quarantined
capture and pointing `fit` at it was outside every gate.** CLOSED: `fit
--purpose primary` now requires `source.integrity_validated is true`,
`source.provider` ∈ sequenced providers, and every `source.runs[].mode` to
declare its truth (mode=primary rows are refused unless every integrity
code including `label_trade_count_mismatch` was valid at build time);
bootstrap-produced datasets carry all three and pass unchanged, while a
bare JSON list — the only format a hand-rolled file could silently use
before — is refused outright. Regression:
`test_primary_fit_refuses_undocumented_dataset`.

## R-5 — Spread-gate gaming (LOW, defended)

The spread check is pass/fail on non-constant live forecasts. Gaming vectors:
(a) tune calibration to widen spread — blocked: spread never feeds
parameters, and fit inputs are frozen before the smoke; (b) declare
"non-zero" on floating-point noise — the yardstick (cycle-1 constant 0.4271,
spread exactly 0.0) plus the natural scale of calibrated outputs makes noise
a non-argument; a threshold refinement can only be set from infrastructure
knowledge, not from which branch is preferred.

## R-6 — Interim peeking via `analyze`/`report` during the soak (MEDIUM,
defended by process)

Nothing stops an operator from running `report` mid-soak; the protection is
the frozen stopping rule + the rule that interim results are never a stopping
or tuning input. The v8r2 doc's prohibition is inherited by the new
pre-registration. A future hardening could lock the run DB read-only during
soaks; flagged, not implemented.

## Verdict

The control set survives adversarial reading with one real decision-tree hole
(R-2, closed by H-D), one genuine parameter-freedom hole (R-1, closed by
bootstrap pinning + doctor/run cross-check), and one corpus-provenance hole
(R-4, closed by fit-side manifest verification). Remaining exposures require
deliberate operator fraud rather than drift — named here so that future
audits check for them by pattern, not by memory.
