# Exchange-Q — Cycle 1 Live Run Results (2026-09-24)

**Run:** `btcusdt-primary-20260924-101557-2e7bc49c`
**Database:** `runs/btcusdt-primary-20260924-101557-2e7bc49c.sqlite3`
**Export snapshot:** `artifacts/v8/exports/btcusdt-primary-20260924-101557-2e7bc49c.json`
**Mode:** primary, provider `kucoin-sequenced`, symbol `btcusdt`, study
`studies/btcusdt-primary.json` (target_eligible=5)

## Live conditions (zero mock data)

- Wall-clock **~6m20s** (10:15:57 → 10:22:17), foreground runner, `--view outcome
  --display log`, `--refresh-s 1`. No systemd unit; single KuCoin soak.
- Certification re-issued immediately before the run (previous file was >24h old):
  `certifications/kucoin-btcusdt.json` → `valid: true`; replay ✓, fault ✓,
  live_soak ✓ (300s, 267 trades / 1445 books, `unresolved_gaps=0`,
  `queue_dropped_trades=0`, clock uncertainty 316.5 ms).
- Preflight: `doctor --profile diagnostic --provider kucoin-sequenced
  --connectivity-test` → `reachable: true` (10 trades / 71 books in 20 s).
- Note: an earlier attempt (`btcusdt-primary-20260924-101234-e41b398a`) was killed
  by the shell wrapper's timeout (SIGKILL to the process group) after 2 slots; it
  is an abandoned, non-terminal-cleanup run and is excluded from evidence. The
  recorded run above was started fully detached (`setsid`).

## Run integrity

- `status=completed`, `terminal=5`; integrity `valid`, `error_codes={}`.
- Evidence axes: integrity `valid` · capture `certified` · evidence `scoreable`.
- Slot tally: 5 scheduled, 5 forecasted, **5 scoreable**, 0 skipped, 0
  unscoreable, 0 cancelled, 0 failed. Zero `queue_drop_trade` events; zero
  sequence gaps; zero reconnects.
- Raw capture: 864 trades / 2140 books persisted before use.

## Verdict: COMPARATIVE EVIDENCE AVAILABLE (n=5) — with a major caveat

| Model | NLL | Brier | MAE | ΔNLL vs Born |
|---|---|---|---|---|
| **Born (calibrated)** | **0.6838** | **0.0795** | 0.2620 | — |
| regularized_logistic_v1 (primary comparator) | 0.7673 | 0.1396 | 0.3584 | −0.0835 |
| development_prior_v1 | 0.6934 | 0.0972 | 0.2998 | −0.0096 |
| flow_persistence_v1 | 1.0263 | 0.2090 | 0.4334 | −0.3425 |

Paired vs primary comparator (`regularized_logistic_v1`), mean_Δ = Born −
comparator, negative favors Born:

- HAC (lags=1): mean_Δ = **−0.1382**, one-sided p = **0.0509**; CI95
  [−0.3037, +0.0274]; lag-2 sensitivity p = 0.0548.
- Block bootstrap (block=2, 4000 iter, seed 42): p = **0.0145**.

**Honest reading:** Born beat all three frozen baselines on proper scores in this
window, and the paired direction favors Born, but HAC misses conventional
significance at α=0.05 (p=0.051) and n=5 is a smoke sample. This is a
pipeline-validation result, **not** a scientific claim of Born superiority, and
**forecast accuracy is not trading profitability**.

## Caveat — the calibrated forecasts were degenerate (confirms audit F1)

From the export snapshot, the five recorded `probability_buy` values were:

```
[0.4271, 0.4271, 0.4271, 0.4271, 0.4271]   spread = 0.0
raw probabilities: [0.2208, 0.2838, 0.2959, 0.3299, 0.3276]   spread = 0.109
label buy ratios:  [0.6636, 0.8065, 0.6170, 0.5481, 0.0440]
```

The artifact's slope (1.46e-07) collapsed every calibrated forecast to the same
constant ≈ sigmoid(−0.294) = 0.4271 regardless of features. The "Born win" above
is therefore really **a constant-0.4271 prior beating a mis-calibrated logistic
baseline** on this particular window (labels were mostly buy-heavy, 0.55–0.81,
plus one 0.04 outlier that punished persistence). The F1 fix shipped in this
cycle (fit-time slope floor ≥ 1e-4 + doctor surfacing) prevents future artifacts
from claiming `fitted` with this defect; the current on-disk artifact was left
untouched (frozen-artifact rule) and is flagged here instead.

## Artifacts & reproducibility

- Status JSON: `/tmp/exq_status.json` (copy in run DB via `status --json`)
- Report + analysis JSON: `/tmp/exq_report.txt`
- Export: `artifacts/v8/exports/btcusdt-primary-20260924-101557-2e7bc49c.json`
- Runner log: `/tmp/exq_smoke2.log` (`START` 10:15:57 → `FINAL status=completed
  terminal=5`)

## What this cycle changed in the system

- F1: `fit --purpose primary` now fails closed on degenerate calibration slopes
  (`cli.PRIMARY_MIN_CALIBRATION_SLOPE = 1e-4`); `doctor --profile primary`
  surfaces `calibration_slope` + `calibration_degenerate` and blocks on it.
- F2: stall watchdog no longer disables itself after historical queue drops
  (`runner.py`); regression-tested.
- F3: repo hygiene (tracked junk removed, `.gitignore` additions).
- Suite: **120 passed** (was 118), lint clean.
