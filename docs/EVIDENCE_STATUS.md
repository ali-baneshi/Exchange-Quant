# Evidence Status — August 1, 2026

Exchange-Q now has a schema-v8 primary comparative corpus, but **no proven Born
superiority** on the pre-fix artifact.

## Latest powered soak (historical)

Run `btcusdt-primary-20260731-123411-03adade7` (target_eligible=360):

- wall-clock ≈ 8.5h, status=`failed` near the end (`provider_stalled` while the
  consumer queue was full — later diagnosed as consumer backpressure + silent
  trade drops)
- scoreable n=329 / 506 terminal slots
- integrity valid; capture marked certified at the time
- Born lost to all baselines on proper scores (flow_persistence best)
- calibration on that artifact was `uncalibrated` (14-row fit)

That run is comparative evidence that the previous primary artifact was not
competitive. It is **not** a clean training corpus for future fits because trade
queue drops were not recorded as continuity gaps in that revision.

## Current artifact gate (post-fix)

- development dataset rebuilt with ≥500 certified rows
- primary artifact must be `purpose=primary`, `calibration_status=fitted`,
  with ≥50 calibration rows
- `doctor --profile primary` (and six-hour runs) require a holdout gate where
  Born NLL beats `development_prior` and `flow_persistence`
- primary soaks are foreground-only; systemd units are forbidden by the runbook

Passing unit tests establish software invariants, not trading profitability.

## Update — September 24, 2026 (capture-integrity cycle)

No new primary evidence yet; this entry records integrity work and one live
smoke with an honest caveat.

**Cycle-1 live smoke** (`btcusdt-primary-20260924-101557-2e7bc49c`, n=5
scoreable, integrity valid, zero drops): Born NLL 0.6838 beat the logistic
comparator (0.7673), prior (0.6934), and persistence (1.0263); HAC p=0.051,
bootstrap p=0.0145. **Caveat that governs interpretation:** the frozen
artifact's calibration slope was degenerate (1.46e-07), so all five
calibrated forecasts were exactly 0.4271 — spread 0.0. The "win" is a
constant-prior effect, not model discrimination. That artifact is retired.

**Diagnosis:** the degenerate slope was a calibration-split artifact — over
the full 500-row development corpus the frozen parameters give healthy
behavior (raw-probability std 0.059, full-corpus Platt slope 0.862). An F1
gate (`PRIMARY_MIN_CALIBRATION_SLOPE = 1e-4` on the calibration split) now
makes this failure loud at fit time. The refit decision tree (including a
possible v8r2 calibration-procedure bump) is pre-registered in
`code_audit_v2/2026-09-24_v8r2_preregistration.md`, written before any v8
number exists.

**Capture-integrity hardening since this file was last updated:**

- trade queue drops are recorded as unresolved `queue_drop_trade` gaps
  (KuCoin and Binance), ending the silent-drop class that corrupted the
  2026-07-31 soak's corpus;
- reconnect episodes coalesce to one evidence row per outage (validated by
  replaying the real v6 gap rows: 5 rows → the true 2 outages);
- the stream watchdog (F2) fired correctly in production on 2026-09-24
  (`provider_stalled`, run v6) and the run failed closed as designed;
- two same-day KuCoin continuity events (v6 failure, v7 disqualifying gap)
  led to a supervised auto-restart wrapper and the standing rule that any
  unresolved gap disqualifies a capture corpus, no matter how far it ran.

**Awaiting:** the artifact-grade v8 capture (~9h, gapless so far) to feed
the ≥500-row dataset gate, the F1-gated refit, and the first genuinely
calibrated smoke (non-zero spread required vs the 0.4271 yardstick). Until
that completes, the evidence picture is unchanged: **no proven Born
superiority.**

## Update — September 25, 2026 (repair tooling + gate hardening cycle)

Still no new primary evidence: the corpus attempt is the story. **v8 was
disqualified at 17:48 on 2026-09-24** by a single 42.4s reconnect episode
(14:17:20–14:18:02 UTC) — the supervisor clean-stopped it ~3s after the
reconnect completed, exactly as designed, and the v6 post-mortem's
coalescing fix was validated in production (1 evidence row vs v6's 5 for
the same outage class). Three failed captures (v6/v7/v8) have each been
converted into permanent hardening; none reached the 600-slot corpus.

**New since the last entry — the repair evidence path now exists and is
live-validated:**

- Offline `continuity repair` recovers proven reconnect gaps into a
  read-only overlay (soundness: the histories response must reach back
  past the gap start; partial fetches fail closed). Its first live
  exercise against the v8 database **correctly refused** the ~11h-stale
  gap — and in doing so exposed two latent bugs (unbound REST callable;
  ns-scale REST timestamps) that the fail-closed coverage test caught
  before either could corrupt evidence.
- The dataset builder's overlay view deduplicates base/overlay overlap by
  trade PK (late-delivered trades exist in both tables); an end-to-end
  test pins exact label counts through the full gap → repair → dataset
  chain.
- `bootstrap-pipeline.sh` stage 1 now enforces the design's H6: captures
  with uncovered continuity gaps are refused, and repaired corpora require
  the explicit `ALLOW_REPAIRED_CAPTURE=1` opt-in with manifest
  provenance. All gate paths are exercised live and pinned by tests that
  run the real script.

**Current attempt:** `btcusdt-capture-dev-v9` under supervision, running
since 04:58:58 local with 0 gaps / 0 drops. On completion
(`diagnostic_limit`, exit 0): re-certify → bootstrap (≥500-row gate, F1
slope gate, doctor holdout) → n=11 smoke with the **non-zero-spread
gate** — the first decision point that can change the evidence picture.
The v8r2 pre-registration (H-A/H-B/H-C) governs every branch after that.
Until the smoke shows calibrated spread on a gapless corpus, the standing
verdict holds: **no proven Born superiority; the 2026-07-31 artifact
remains retired.**
