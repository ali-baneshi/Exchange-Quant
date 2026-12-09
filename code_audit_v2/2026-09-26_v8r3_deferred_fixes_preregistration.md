# v8r2 Pre-Registration Addendum — Deferred Fixes (LOG-2, LOG-3)

Written 2026-09-26, BEFORE the completed 951d2c4b corpus produces any
fit/holdout numbers, so the bundle below cannot be accused of being tuned
against them. This addendum extends (does not replace)
`code_audit_v2/2026-09-24_v8r2_preregistration.md`.

## Rationale

`WORKFLOW.md` requires a new model/policy identity for changes to
eligibility, labeling windows, or provider semantics. Two cycle-1 audit
findings were therefore deferred rather than patched mid-corpus:

- **LOG-2 (diagnostic settle race, `runner.py`)** — `_capture_is_settled()`
  for diagnostic mode requires `pending_events == 0`; a provider that
  records a gap AFTER the last event in the same drain tick can resolve a
  slot before the gap row lands. Window: one event-flush tick. Six live
  runs (~11 h capture) never hit it. Fix direction: settle on
  `pending_events == 0 AND no pending gap flushes`, recorded under a new
  `label_policy` revision.
- **LOG-3 (over-broad queue-drop gap start, `kucoin_ws.py`)** — a
  queue-drop gap starts at the previous trade watermark, overlapping
  already-persisted trades. Conservative-only: it can exclude more rows
  than strictly necessary, never admit a bad one. Fix direction: gap
  start = `max(persisted_max_exchange_time, watermark) + 1`, recorded
  under a new `capture_policy` revision.

## Bundle rules (binding)

1. LOG-2 and LOG-3 ship TOGETHER in one policy-identity bump
   (`v8r3-candidate`), after the 951d2c4b chain completes and its numbers
   are logged, so the two corpora are never mixed.
2. Each fix lands with a regression test that fails on the pre-fix
   behavior (LOG-2: inject a post-drain gap; LOG-3: assert the narrowed
   gap start while a persisted trade sits at the watermark).
3. The first capture under the new identity is treated as fresh evidence:
   no comparison against pre-bump corpora for any accept/reject decision.
4. If the 951d2c4b chain passes all gates, the v8r3 bump does not gate on
   it — the bump is a correctness release, evaluated on its own corpus.
5. Any deviation from this addendum must be logged in `ITERATION_LOG.md`
   with the reason, before the changed code runs live.
