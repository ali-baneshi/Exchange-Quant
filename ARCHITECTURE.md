# Exchange-Q Schema-v8 Architecture

The tracked writer reports schema `8` and implementation revision `v8r1`.
An adapter revision such as `kucoin-spot-sequenced-v2` identifies a different
thing and does not change the system revision.

## Data flow and trust boundary

```text
public trades + book updates
  -> provider normalization and health/continuity tracking
  -> single-run SQLite raw observations and capture ledger
  -> fixed scheduler + historical features + frozen artifact
  -> future trade-count label and eligibility decision
  -> status / per-window scores / optional paired inference / JSON export
```

This is a classical, public-data research evaluator. It has no authenticated
trading, order placement, position management, or return accounting. The
normalized Born-style model combines squared complex amplitudes in software;
its label does not imply quantum execution or quantum advantage.

| Component | Role |
|---|---|
| `exchange_q/domain.py`, `capture.py` | Event, window, manifest, and capture contracts |
| `exchange_q/providers/` | HTX, KuCoin, Binance, and replay adapters |
| `exchange_q/store.py` | Per-run SQLite, raw observations, slots, ledger, and export |
| `exchange_q/runner.py` | Scheduling, forecast/label lifecycle, timing, and shutdown |
| `exchange_q/models.py`, `artifacts.py` | Classical fitted model, calibration, baselines, frozen artifacts |
| `exchange_q/cli.py`, `monitor.py` | Fit, preflight, dataset, run, inspect, and operator display |
| `exchange_q/analysis.py`, `report.py` | Scores, calibration diagnostics, and paired inference |

Raw events are persisted before the runner advances its evaluation. Slots
progress through scheduled, forecasted, awaiting label, and a terminal state;
skips, exclusions, cancellation, and failure are recorded. A SQLite database
belongs to one run. V7 databases have read-only compatibility for inspection;
v7 and v8 results are not a single comparable corpus.

## Providers and evidence

| Provider/profile | Implemented behavior | Boundary |
|---|---|---|
| HTX, default diagnostic | Public WebSocket observations | Adapter reports continuity as uncertifiable; no scoreable labels |
| KuCoin, default primary provider | Sequenced adapter and capture ledger | Primary-capable only with matching fresh certification and healthy run |
| Binance, optional | Sequenced adapter and capture ledger | Same conditional requirements; endpoint availability varies by environment |
| Sequenced provider in diagnostic mode | Can resolve scoreable slots and calculate scores | Run evidence remains diagnostic, regardless of the printed scores |
| Replay | Deterministic local adapter for tests | Replay is not proof of live exchange continuity |

The default diagnostic profile uses `btcusdt`, 300-second lookback, 60-second
horizon and cadence, at least 30 label trades, zero lead and settlement delay,
target one, and at most ten terminal slots. Network connections and market
availability are external dependencies.

Run status reports three distinct axes: lifecycle **integrity**, capture
**quality**, and **evidence status**. A valid run need not be scoreable, and a
scoreable slot in diagnostic mode does not make a primary study. Primary
certification is checked against provider, symbol, adapter and policies, age,
replay and fault checks, and a live soak. During a run, watermarks, health,
recorded gaps, and timing remain relevant; certification alone is not a
guarantee of complete capture.

## Timing and data limitations

For a slot starting at `t`, the runner constructs features over
`[t - decision_lead - lookback, t - decision_lead)` and labels over
`[t, t + horizon)`, with cadence at least the horizon. In primary mode the
default decision lead and settlement delay are both five seconds. Resolution
requires a trade watermark at least as late as the label end plus settlement
delay, together with other health and continuity conditions.

The dataset builder instead ends its feature window at `t` with zero lead and
requires only a nonempty label, whereas the default primary run requires at
least 30 trades. Its training examples therefore differ from default primary
evaluation; there is no automatic correction for those mismatches. Also,
`store.build_label` checks that at least one coverage row overlaps the label
and none of the overlapping rows is incomplete; it does not prove that the
union of coverage rows spans the entire label interval. Other gates do not turn
that particular check into a formal completeness proof.

The `doctor` comparison called a holdout uses the last 20% of the supplied
dataset. When that is the fitting dataset, the same rows were used to fit the
artifact's calibration, so this is not an independent post-calibration test.

Offline continuity repair puts recovered trades into a separate overlay, but it
also records recovery attempts in the base database. Its help text and result
field claiming the base is unchanged are misleading. Preserve an independent
copy before considering repair; it supports only particular reconnect gaps and
does not validate arbitrary missing data. The JSON export contains the capture
ledger and raw-stream counts/time bounds, not the raw events needed to
reconstruct all features and labels.

See [schema and persistence](docs/SCHEMA_V8.md),
[statistics](docs/STATISTICS.md), [runbook](docs/RUNBOOK.md), and the
[audit matrix](docs/IMPLEMENTATION_EVIDENCE.md).
