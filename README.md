# Exchange-Q

Exchange-Q is research infrastructure for forecasting the fraction of future
trades initiated by buyers on a public market-data feed. The current tracked
implementation writes schema v8 and identifies itself as revision `v8r1`.

The forecast is a probability for an individual trade's aggressor side; the
observed window outcome is **buy trades / all trades**, not traded volume or
price direction. The normalized Born-style model uses classical complex-number
arithmetic and a frozen fitted artifact. It is not quantum hardware, a quantum
advantage demonstration, an autonomous trading agent, an order executor, or
evidence of profitable trading.

## How it works

Adapters consume public trade and book events, the runner persists observations
and schedules forecasts, and a per-run SQLite database records capture health,
forecasts, labels, and lifecycle events. A primary slot starting at `t` uses
features from `[t - decision_lead - lookback, t - decision_lead)` and a label
from `[t, t + horizon)`. The default primary lead and settlement delay are each
five seconds. The dataset builder currently uses zero lead, so development and
primary-run feature timing differ; assess this mismatch before making a claim.

The default diagnostic profile uses HTX, which cannot certify trade continuity
and produces no scoreable labels. KuCoin and Binance have sequenced adapters;
scoreability depends on a matching, fresh certification and actual capture
health. A diagnostic run can use a sequenced adapter and calculate scores, but
its evidence status remains diagnostic. No continuity mechanism proves that
every possible upstream or implementation defect has been detected.

See [Architecture](ARCHITECTURE.md) and the
[implementation and evidence audit](docs/IMPLEMENTATION_EVIDENCE.md) for
the data flow, gates, and limitations.

## Install and check

Python 3.10 or newer is required. Install dependencies in an environment of your
choice and run the local checks:

```bash
python3 -m pip install -e '.[dev]'
make test
make lint
make compile
```

The runtime uses NumPy, SciPy, statsmodels, and websockets; it is not limited to
the Python standard library.

## Run and inspect

The following command connects to a live public feed, creates a single-run
database and, if needed, a diagnostic fixture artifact, and displays a bounded
foreground diagnostic. It does not place orders.

```bash
./scripts/exchange-q run --profile diagnostic
```

Record the **exact** database path and run ID printed by the dashboard. Use them
with `status`, `analyze`, `report`, and `export`; do not infer a run from the
newest database, which may be unrelated. A stopped diagnostic may be resumed
with `--resume`; primary runs are single-session and cannot be resumed. The
[runbook](docs/RUNBOOK.md) covers inspection, preflight, and primary gates.

`fit` accepts a list of feature/count records for a diagnostic fixture. A primary
fit additionally requires a provenance-bearing dataset, sufficient development
and calibration rows, and the current gap and calibration gates.

## Evidence boundary

The tracked five-slot primary smoke export is a small historical observation,
not proof of superiority. Its artifact produces almost constant probabilities,
and the bundled primary artifact and certification are not ready for a new study.
The tracked development dataset predates the current trade-gap veto. Read the
[evidence status](docs/EVIDENCE_STATUS.md) before drawing conclusions or using
bundled study templates.

[Documentation index](docs/README.md) · [Statistical protocol](docs/STATISTICS.md)
· [Persian overview](README.fa.md)
