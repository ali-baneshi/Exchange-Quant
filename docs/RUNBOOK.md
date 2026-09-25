# Schema-v8 Runbook

## Preflight

```bash
python3 -m pip install -e '.[dev]'
make test
make lint
make compile
./scripts/exchange-q doctor --profile diagnostic
```

## Diagnostic profile

Default diagnostic runs stop after **10 slots** (`max_terminal_slots=10`), about
10 minutes at one slot per minute.

```bash
./scripts/exchange-q run --profile diagnostic --view outcome
./scripts/exchange-q run --profile diagnostic --view detail
```

### Extended diagnostic (longer HTX pipeline test)

```bash
./scripts/exchange-q run --profile diagnostic --view outcome \
  --max-terminal-slots 60 \
  --refresh-s 1
```

Approximate duration: one slot per minute. Examples:

| `--max-terminal-slots` | Approximate duration |
|------------------------|----------------------|
| 60 | 1 hour |
| 180 | 3 hours |
| 360 | 6 hours |

Resume an interrupted run:

```bash
./scripts/exchange-q run --profile diagnostic --view outcome \
  --database runs/btcusdt-diagnostic-YYYYMMDD-HHMMSS-xxxxxxxx.sqlite3 \
  --run-id btcusdt-diagnostic-YYYYMMDD-HHMMSS-xxxxxxxx \
  --artifact artifacts/v8/diagnostic-born.json \
  --resume \
  --max-terminal-slots 60
```

Diagnostic runs use HTX and the bundled four-row
`artifacts/v8/diagnostic-born.json` fixture.The dashboard shows slot tallies (`SLOTS`, `EXCLUSIONS`) and labels captured buy-share as **diagnostic capture — not scored**.

### The warm-up slot (expected, not stuck)

Every fresh run schedules its first slot one cadence after the first captured
event, so that first slot's feature window covers only the sliver of stream
history available at scheduling time. On liquid symbols the sliver still yields
features and the slot forecasts normally; on thin flow it can resolve
`insufficient_feature_data` — that is the feature gate working, costing at most
one slot. Related: while a run is awaiting its first label resolution you will
see a single `awaiting_label` slot in `status`; that is the head slot in its
normal label window, not a stalled run (the provider watchdog, not the slot
tally, detects stalls).

Press `Ctrl-C` to stop. Open slots are cancelled atomically before the run
terminates.

## Inspect and analyze

Use the **exact** run ID and database path from the run summary (not placeholders):

```bash
./scripts/exchange-q status \
  --database runs/btcusdt-diagnostic-20260728-143448-99be3c8a.sqlite3 \
  --run-id btcusdt-diagnostic-20260728-143448-99be3c8a \
  --json

./scripts/exchange-q analyze \
  --database runs/btcusdt-diagnostic-20260728-143448-99be3c8a.sqlite3 \
  --run-id btcusdt-diagnostic-20260728-143448-99be3c8a

./scripts/exchange-q export \
  --database runs/btcusdt-diagnostic-20260728-143448-99be3c8a.sqlite3 \
  --run-id btcusdt-diagnostic-20260728-143448-99be3c8a \
  --output artifacts/export-diagnostic.json
```

HTX diagnostic runs typically report `analysis_available: false` with
`reason: no scoreable labels` — that is expected.

## Primary bootstrap pipeline

Primary/scoreable evidence requires KuCoin sequenced capture (default primary
provider), a primary artifact, live certification, and a study manifest. Binance
remains available where reachable but is blocked in some regions (e.g. Iran).

### Preflight connectivity

Before a long capture run, verify the provider from your network:

```bash
./scripts/exchange-q doctor --profile diagnostic \
  --provider kucoin-sequenced --connectivity-test
```

Expect `connectivity.reachable: true` with at least one trade and one book event
within the soak window.

```mermaid
flowchart LR
    preflight[doctor connectivity-test] --> capture[KuCoin capture run]
    capture --> dataset[dataset build]
    dataset --> fit[fit primary artifact]
    certify[provider-certify] --> study[study manifest]
    fit --> study
    study --> primary[primary run]
```

### Step 1 — KuCoin capture (diagnostic profile, provider override)

```bash
./scripts/exchange-q run --profile diagnostic --view detail \
  --provider kucoin-sequenced \
  --max-terminal-slots 120 \
  --target-eligible 1000 \
  --refresh-s 1 \
  --database runs/btcusdt-capture-dev.sqlite3 \
  --run-id btcusdt-capture-dev
```

About 120 minutes for 120 slots. Increase `--max-terminal-slots` for more history.
Set `--target-eligible` high (e.g. 1000): diagnostic profile defaults to
`target_eligible=1`, which stops the capture after the first scoreable slot.

The dashboard shows **GOALS** (run targets), **PROGRESS**, and **BLOCKER** when
no market events arrive (provider blocked or unreachable).

### Step 2 — Development dataset

```bash
./scripts/exchange-q dataset build \
  --capture-database runs/btcusdt-capture-dev.sqlite3 \
  --provider kucoin-sequenced \
  --symbol btcusdt \
  --output datasets/btcusdt-development.json
```

### Step 3 — Fit primary artifact

```bash
./scripts/exchange-q fit datasets/btcusdt-development.json \
  --purpose primary \
  --output artifacts/v8/btcusdt-born.json
```

### Step 4 — Provider certification (live soak)

```bash
./scripts/exchange-q provider-certify \
  --provider kucoin-sequenced \
  --symbol btcusdt \
  --duration-s 300 \
  --output certifications/kucoin-btcusdt.json
```

Use longer `--duration-s` (e.g. 3600) for production soak. Output must have
`valid: true` with `replay_results`, `fault_results`, and `live_soak` all passing.

### Step 5 — Study manifest and doctor

First live primary test uses [`studies/btcusdt-primary.json`](../studies/btcusdt-primary.json)
with `target_eligible: 5` (~5–15 minutes when most slots are scoreable).

After the n=5 smoke report, freeze a powered target with
[`studies/btcusdt-primary-powered.json`](../studies/btcusdt-primary-powered.json)
(`target_eligible: 11` from `exchange-q power` on the smoke paired-loss
moments; comparator remains `regularized_logistic_v1`):

```bash
./scripts/exchange-q doctor --profile primary --study studies/btcusdt-primary-powered.json
```

### Step 6 — Primary run

```bash
./scripts/exchange-q run --profile primary --view outcome \
  --study studies/btcusdt-primary-powered.json \
  --refresh-s 1
```

Primary runs continue until `target_eligible` scoreable slots are collected (no
diagnostic slot cap).

## Operator: foreground only

Primary soaks are foreground-only. One terminal runs the soak **and** shows the
live dashboard/log. There is no separate systemd unit and no need to hunt for a
`RUN_ID` just to monitor progress.

- Do **not** install or start systemd user units for soaks.
- Do **not** run two KuCoin primary soaks on the same symbol concurrently.
- Run `report` / `analyze` only after the run ends (the FINAL line prints the
  exact commands).
- `--hours N` sets `target_eligible = int(N * 60)` for 60s-cadence studies;
  an explicit `--target-eligible` always wins if both are passed.
- `--hours 6` is a **scoreable-slot budget** (360), not a wall-clock timer.
  Slots with fewer than `minimum_label_trades` (30) resolve as
  `insufficient_label_trades` and do **not** count toward the budget, so wall
  time can exceed six hours when trade flow is quiet.
- Expect roughly **8–10 hours wall-clock** for a 360-scoreable soak when the
  recent scoreable fraction is ~0.6–0.7 (see `doctor` →
  `expected_wall_clock_hours`).
- Red dashboard `PROVIDER GAPS DETECTED` / `QUEUE DROP TRADES` means
  **unresolved** continuity defects. A recovered depth resync at connect
  (`sequence_gaps` with `unresolved_gaps=0`) is not a red WARN.
- Preflight a long soak with:

```bash
./scripts/exchange-q doctor --profile primary \
  --study studies/btcusdt-primary-6h.json \
  --connectivity-test
```

Six-hour primary soak (foreground, live monitor in this terminal):

```bash
./scripts/exchange-q run --profile primary --view outcome \
  --study studies/btcusdt-primary-6h.json \
  --refresh-s 1
```

Equivalent using the powered study plus an hours override:

```bash
./scripts/exchange-q run --profile primary --view outcome \
  --study studies/btcusdt-primary-powered.json \
  --hours 6 \
  --refresh-s 1
```

Short smoke (few scoreable slots):

```bash
./scripts/exchange-q run --profile primary --view outcome \
  --study studies/btcusdt-primary-powered.json \
  --target-eligible 2 \
  --refresh-s 1
```

Press `Ctrl-C` to stop. Open slots are cancelled atomically before the run
terminates.

### Step 7 — Analyze

```bash
./scripts/exchange-q analyze \
  --database "$RUN_DATABASE" \
  --run-id "$RUN_ID"
```

## Iran / blocked exchanges

- **HTX** (`htx-ws`) works for extended diagnostic pipeline tests but cannot
  certify continuity for scoreable primary evidence.
- **Binance** (`binance-sequenced`) is blocked from some networks; use
  `kucoin-sequenced` instead.
- If capture shows `BLOCKER | NO MARKET EVENTS`, run the connectivity preflight
  above before retrying.

### WebSocket resilience and failed captures

`kucoin-sequenced` reconnects automatically when KuCoin closes the websocket.
Diagnostic capture runs may still end with `unscoreable` slots and exclusions
such as `provider_coverage_not_certifiable` — that is expected for capture-dev.

If a run ends with `status: failed` or `integrity: quarantined`, delete the
database and start a fresh capture. Do not `--resume` a quarantined run.
Before discarding, consider offline continuity repair (below).

### Offline continuity repair (2026-09-25)

A failed/disqualified capture with unresolved `websocket_reconnect` gaps
can sometimes be repaired **offline** — the base database is never mutated;
recovered trades go to a read-only overlay and repaired corpora stay
distinguishable in every dataset manifest.

```bash
# Inspect open reconnect gaps and overlay state:
./scripts/exchange-q continuity status --database runs/X.sqlite3 --run-id X

# Attempt repair of the oldest uncovered episode (fail-closed):
./scripts/exchange-q continuity repair --database runs/X.sqlite3 --run-id X
```

Decision procedure:

1. **Gap is stale** (KuCoin histories no longer reach past gap start):
   repair exits 2, `status=failed`, gap stays unresolved — delete/keep DB
   as audit evidence and relaunch a fresh capture.
2. **Gap is recent enough**: repair succeeds (`status=repaired`), gap rows
   stay open as provenance, recovered trades live in the overlay.
3. **Using a repaired corpus**: bootstrap refuses it by default; the
   explicit `ALLOW_REPAIRED_CAPTURE=1 bootstrap-pipeline.sh …` opt-in is
   required, and the dataset manifest carries `continuity_repair`
   provenance. For a FIRST calibrated refit, prefer a clean capture over a
   repaired one (see NEXT_CYCLE.md conditional plan).

Soundness rule: repair inserts trades only if the histories response's
oldest trade predates the gap start — partial fetches fail closed with no
insert. Multi-episode runs repair one episode per invocation. Reuse this
procedure when the supervised capture exits 3 (gap disqualification):

```bash
rm -f runs/btcusdt-capture-dev.sqlite3

./scripts/exchange-q run --profile diagnostic --view detail \
  --provider kucoin-sequenced --max-terminal-slots 120 \
  --target-eligible 1000 --refresh-s 1 \
  --database runs/btcusdt-capture-dev.sqlite3 --run-id btcusdt-capture-dev
```

If you change `--max-terminal-slots` or other manifest fields for an existing
run ID, use a new database path or remove the old file first.

## Primary profile (fail-closed)

Primary runs require:

- a frozen study manifest
- a non-synthetic `purpose: primary` artifact
- a valid provider certification with replay, fault, and live soak sections

See the bootstrap pipeline above. Example study template:
[`studies/btcusdt-primary.example.json`](../studies/btcusdt-primary.example.json)
(full study target 720 slots).

## Resume

Resume is diagnostic-only. Primary runs are single-session: `--resume` with
`--profile primary` is rejected.

```bash
./scripts/exchange-q run \
  --profile diagnostic \
  --database "$RUN_DATABASE" \
  --run-id "$RUN_ID" \
  --artifact artifacts/v8/diagnostic-born.json \
  --resume
```

Schema v7 databases are read-only under v8 and cannot be resumed. New schema-v8
databases are single-run; use a new database for every independent run.

## Reading results for researchers

After any finished run, print the researcher verdict:

```bash
./scripts/exchange-q report \
  --database "$RUN_DATABASE" \
  --run-id "$RUN_ID"
```

Or keep the machine-readable JSON and append the same verdict:

```bash
./scripts/exchange-q analyze \
  --database "$RUN_DATABASE" \
  --run-id "$RUN_ID" \
  --human
```

Interpretation:

- `VERDICT: NO COMPARATIVE EVIDENCE` — zero scoreable labels (typical for HTX
  diagnostic). Born vs classical scores are intentionally not computed.
- `VERDICT: COMPARATIVE EVIDENCE AVAILABLE (n=N)` — primary corpus with N
  scoreable slots. The report prints Born NLL/Brier against frozen baselines
  and paired HAC / block-bootstrap inference versus the primary comparator.

### Reading ΔNLL and paired inference

Sign convention in `exchange-q report` / `exchange-q analyze`:

- **ΔNLL** = Born NLL − baseline NLL. Negative means Born is better on NLL.
- **mean_Δ** (HAC / bootstrap) = mean(Born loss − comparator loss). Negative
  means Born is better than the frozen primary comparator.
- One-sided HAC / block-bootstrap tests the preregistered direction “model
  better than comparator” (lower loss).

The primary comparator is frozen in the study (default
`regularized_logistic_v1`). Secondary baselines (`development_prior_v1`,
`flow_persistence_v1`) are reported for context only. Do **not** re-designate
the weakest observed baseline as the primary comparator after collection
([STATISTICS.md](STATISTICS.md)).

### Worked example — smoke primary `n=5`

Run `btcusdt-primary-20260731-045724-ce2611b9` unlocked comparative evidence:

| Comparator | Role | ΔNLL vs Born | Reading |
|---|---|---|---|
| `regularized_logistic_v1` | primary | negative | Born beat frozen logistic on this sample |
| `development_prior_v1` | secondary | positive | Prior slightly better than Born |
| `flow_persistence_v1` | secondary | positive | Persistence much better than Born |

That record proves the pipeline can score Born vs classical under certified
KuCoin continuity. It does **not** authorize a scientific claim that Born is
best overall: `n=5` is a smoke target, calibration was `uncalibrated`, and
persistence/prior beat Born on raw NLL. Forecast accuracy is not trading PnL.

Platt calibration on `fit --purpose primary` requires an independent calibration
split of **at least 10 rows** (`calibration_parameters` floor). With a 14-row
development set (11 fit / 3 calib) the artifact stays
`calibration_status: uncalibrated`; grow the capture until the dataset yields
≥50 rows before expecting `fitted`.

HTX diagnostic runs (including one-hour `--max-terminal-slots 60` soaks) prove
pipeline operability only. Comparative model evidence requires the primary
bootstrap pipeline above.

## References

- [docs/SCHEMA_V8.md](SCHEMA_V8.md)
- [ARCHITECTURE.md](../ARCHITECTURE.md)
