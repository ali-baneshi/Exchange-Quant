# Cycle-5 powered-soak pre-registration (frozen 2026-09-25, BEFORE any v9 number exists)

Successor to `2026-09-24_v8r2_preregistration.md` under the same discipline:
this document is written before the v9 dataset exists, before any fit runs,
before any smoke forecast is recorded, and before any powered-soak number is
observed. The cycle-4 live check (`btcusdt-cycle4-livecheck-20260925`) was a
4-row diagnostic-fixture run and is NOT an input to any decision herein. The
timing — frozen before `bootstrap-pipeline.sh` has ever run against v9 — is
what makes this a pre-registration.

## Corpus designation (fixed)

The development corpus is **`btcusdt-capture-dev-v9` only**, provided it
reaches a terminal state with integrity valid and **zero unresolved gaps**.
If v9 is disqualified (any unresolved gap, supervisor exit 3), the designation
carries to the next clean supervised attempt (v10+) exactly as the cycle-3
addendum describes — no selection among captures after seeing fit outcomes.
A repaired corpus (`ALLOW_REPAIRED_CAPTURE=1`) does NOT inherit this
designation: it requires its own successor pre-registration.

## Required gates before any soak (all pre-existing, none new, none weakened)

1. v3 adapter-revision branch merged and re-certification issued **under v3**
   (`2026-09-25_v3_landing_checklist.md` procedure) — the soak's live data
   must come from the same adapter revision as the certification.
2. `bootstrap-pipeline.sh ... v9 all`: dataset ≥500 certified rows → F1 fit
   (slope ≥1e-4, calibration_rows ≥50) → study manifest (cert <24 h) →
   doctor (holdout + connectivity) → n=11 smoke **terminal-status-gated**.
3. Calibrated-spread gate on the smoke: live forecasts show non-zero spread
   (yardstick: cycle-1 constant 0.4271). This is a **branch selector only**
   — it must never feed back into fit parameters.

## Decision tree (fixed in advance)

- **H-A (smoke spread non-zero):** proceed. Freeze the powered target with
  `exchange-q power` on the smoke paired-loss moments (negative expected mean
  difference required); write the 6 h study (`target_eligible` from `power`,
  minimum 360); doctor-gate it; run the soak **foreground, untouched, fixed
  stopping rule**. v8r1 + the v3 capture adapter (capture-integrity only, no
  model semantics) is the evaluated configuration.
- **H-B (smoke spread ≈ 0, F1 fit passed):** the v8r2 calibration-procedure
  scope activates as written in the cycle-2 pre-registration (walk-forward
  calibration split first). Raw-probability changes remain v8r3 territory
  with their own pre-registration. No soak until re-fit + re-smoke pass.
- **H-C (fit fails F1 on the v9 corpus):** stop. No refit, no smoke, no soak
  — infrastructure/corpus investigation first, fresh pre-registration after.

## Frozen for the soak (no post-hoc revision)

- Primary metric: per-trade binomial NLL. Primary comparator:
  `regularized_logistic_v1`. Secondary baselines: `development_prior_v1`,
  `flow_persistence_v1` (context only — the weakest observed comparator may
  never be re-designated after collection).
- Inference: paired HAC (Newey-West) with lag sensitivity + centered circular
  moving-block bootstrap (fixed seed), one-sided preregistered direction
  "model better (lower loss) than comparator".
- Stopping rule: `target_eligible` scoreable slots or operator abort — never
  interim significance peeking, never performance-based early stopping.
- One soak per this pre-registration. A failed/interrupted soak requires a
  successor document, not a parameter tweak.

## Claim boundary

A completed soak licenses exactly one statement: whether the preregistered
paired test rejects its null on the frozen corpus, with effect estimate, CI,
and sensitivity analyses. It does not establish profitability, execution
quality, or superiority beyond the tested configuration. Short of 360
scoreable slots or with any disqualification, the honest report is
"insufficient evidence," not a directional claim.

## H-D addendum (red-team closure, 2026-09-25, still before any v9 number)

Red-team review (`2026-09-25_preregistration_redteam.md`) found the tree
silent on one case: if the smoke's preregistered paired mean ΔNLL vs
`regularized_logistic_v1` is ≥ 0 (Born loses on the smoke), no powered
target is computable and H-A cannot complete. **Decision, frozen:** the
directional soak is NOT authorized in that case. The smoke result is
recorded as-is — honest, underpowered evidence — and the campaign stops. A
successor pre-registration may re-attempt only on new infrastructure grounds
(e.g. a materially longer corpus), never on "the direction might flip."
Not running is a valid, reportable outcome. Related hardening: the bootstrap
chain now pins the frozen timing policy (lookback 300 / horizon 60 /
cadence 60 / minimum 30) into the study, and the doctor + run gates
cross-check study-vs-runtime timing fields and refuse mismatches (R-1), so
window definitions cannot drift between dataset build and the soak.

## What this document is not

It does not authorize code changes, gate changes, or comparator changes. The
v3 adapter work is capture-integrity (gap visibility) per the cycle-4 audit's
identity note; it touches nothing a label sees on a gapless corpus.
