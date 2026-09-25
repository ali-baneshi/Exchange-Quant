# Cycle 4 live run results — 2026-09-25 (UTC)

## What ran

- Run id / database: `btcusdt-cycle4-livecheck-20260925` /
  `runs/btcusdt-cycle4-livecheck-20260925.sqlite3` (fresh DB + fresh run id,
  single-run rule; DB now immutable audit evidence).
- Command (exactly the RUNBOOK diagnostic-capture shape, sized for a cycle
  live-check): `./scripts/exchange-q run --profile diagnostic --view detail
  --provider kucoin-sequenced --max-terminal-slots 6 --target-eligible 1000
  --refresh-s 1`.
- Wall clock: **6.9 minutes** (run created_at → updated_at), satisfying the
  ≥5-minute acceptance floor.
- Everything was real: live KuCoin websocket trades + level-2 books
  (`kucoin-sequenced`, adapter `kucoin-spot-sequenced-v2`), real feature
  construction, real forecasts recorded to the store, real slot resolution,
  real certification-style clock sample. Zero mock data, zero fixtures, zero
  replay, zero simulated providers anywhere in the run path. No order
  execution exists in the system and none was added; recorded
  forecasts/labels are the entire output (paper trading by construction).

## Capture health

| Metric | Value |
|---|---|
| Trades captured | 718 |
| Book events captured | 1,281 |
| Unresolved continuity gaps | **0** (total gap rows: 0) |
| Trade queue drops (`drop_trades`) | 0 |
| Reconnects | 0 (all 5 PROVIDER log lines `reconnects=0`) |
| Clock samples | 1 (REST-based offset sample at connect) |
| Integrity | **valid**, 6 slots checked, 0 errors |
| Terminal status | `diagnostic_limit` (6 terminal slots) |

Slot counts: **4 resolved_scoreable, 2 resolved_unscoreable**
(both unscoreable with `insufficient_label_trades` — quiet minutes with <30
label trades), 0 skipped, 0 cancelled, 0 failed. Zero unresolved gaps means
nothing was disqualified.

Pre-run `doctor --profile diagnostic --provider kucoin-sequenced
--connectivity-test`: `ready: true`, `reachable: true` (56 trades / 71 books
in a 15 s soak). Post-run cross-check: the concurrently running v9
artifact-grade capture was undisturbed (still `running`, 140 scoreable at
final check, integrity `valid_so_far`).

## The numbers (diagnostic fixture artifact — plumbing verification only)

`report` verdict: `COMPARATIVE EVIDENCE AVAILABLE (n=4)`.

| Model | NLL | Brier | ΔNLL vs Born |
|---|---|---|---|
| Born (diagnostic fixture) | 1.00223 | 0.264376 | — |
| development_prior_v1 | 0.693147 | 0.133049 | +0.309082 |
| flow_persistence_v1 | 1.10378 | 0.29357 | **−0.101553** |
| regularized_logistic_v1 (primary comparator) | 1.00027 | 0.265594 | +0.00196014 |

Paired inference vs the frozen primary comparator: HAC one-sided
p=0.410176, mean_Δ=−0.0032576; block bootstrap p=0.3095 (block length 2).
Calibration: `uncalibrated` (the diagnostic fixture artifact is
deliberately uncalibrated; live forecasts show healthy non-degenerate
spread, e.g. p=0.4608/0.6437/0.7252 — the cycle-1 constant-0.4271 failure
mode is not present here).

## What these numbers DO and DO NOT show

- **DO:** the end-to-end live pipeline works against real KuCoin flow after
  this cycle's hardening — capture continuity (0 gaps, 0 drops, 0
  reconnects), fail-closed slot gating, forecast recording, integrity
  validation, and the analysis/report path all function on a fresh
  database. That is exactly what this run was sized to verify.
- **DO NOT:** support any claim of model quality or edge. n=4 scoreable
  slots over 6.9 minutes is plumbing-verification sample size; the
  diagnostic artifact is a four-row fixture fit, not the frozen primary
  artifact; the prior baseline's NLL advantage here reflects one extremely
  one-sided label window (4 buys / 180 sells), which is a single slot's
  texture, not signal. Per STATISTICS.md, no performance-based inference of
  any kind is drawn; the v9 corpus → F1 refit → preregistered smoke →
  powered soak sequence remains the only path to a comparative verdict.

## Failures

None. The run required no disqualification, no repair, and no operator
intervention, and it terminated on its own fixed stopping rule
(`diagnostic_limit`).
