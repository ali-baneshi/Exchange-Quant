# Exchange-Q

**Archived research record.** Development and support have stopped. Exchange-Q
is unsuitable for production or trading use.

The work stopped because the directly inspectable primary result is a
five-window smoke with almost constant forecasts, its raw capture cannot be
reconstructed from the export, and important evidence-integrity defects remain
unresolved. Further study would require new data and implementation work outside
this frozen record. See the [implementation audit](docs/IMPLEMENTATION_EVIDENCE.md)
and [evidence status](docs/EVIDENCE_STATUS.md).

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
and produces no scoreable labels. KuCoin and Binance have sequenced adapters.
The implemented certification gates have known override and timestamp defects,
and capture health is not guaranteed. A diagnostic run can use a sequenced
adapter and calculate scores, but its evidence status remains diagnostic. No
continuity mechanism proves that every upstream or implementation defect has
been detected.

See [Architecture](ARCHITECTURE.md) and the
[implementation and evidence audit](docs/IMPLEMENTATION_EVIDENCE.md) for
the data flow, gates, and limitations.

## Reproduce the historical smoke

The tracked export contains five scoreable windows and 482 trades. This check
recalculates descriptive scores from that export; the raw capture cannot be
reconstructed from the export alone. The result does not establish superiority,
calibration, or generalization, and is not a new prospective study.

Use Python 3.10 or newer with the dependencies declared in `pyproject.toml`
installed, for example with `python -m pip install .` in an environment of your
choice. Installation may require package-network access; the check itself is
offline and does not connect to an exchange. Run it from the repository root:

```sh
python - <<'PY'
import hashlib
import json
from pathlib import Path
from exchange_q.analysis import score_baselines, score_rows

path = Path("artifacts/v8/exports/btcusdt-primary-20260924-101557-2e7bc49c.json")
expected_hash = "f4a3f8ed0cb37ef2b22d11c85b9f00b5d7ca7e78d1c05baf8b9f4a31d3fd0291"
assert hashlib.sha256(path.read_bytes()).hexdigest() == expected_hash
payload = json.loads(path.read_text(encoding="utf-8"))
rows = [row for row in payload["forecast_slots"]
        if row["status"] == "resolved_scoreable"]
model = score_rows(rows)
baselines = score_baselines(rows)
assert len(rows) == 5 and model.total_trades == 482
assert abs(model.negative_log_likelihood - 0.683783) < 0.00001
assert abs(baselines["regularized_logistic_v1"].negative_log_likelihood
           - 0.767291) < 0.00001
assert abs(baselines["development_prior_v1"].negative_log_likelihood
           - 0.693371) < 0.00001
assert abs(baselines["flow_persistence_v1"].negative_log_likelihood
           - 1.026315) < 0.00001
probabilities = [row["forecast"]["probability_buy"] for row in rows]
print("windows:", len(rows), "trades:", model.total_trades)
print("Born NLL:", model.negative_log_likelihood)
for name, result in sorted(baselines.items()):
    print(name, "NLL:", result.negative_log_likelihood)
print("forecast spread:", max(probabilities) - min(probabilities))
PY
```

## Historical development checks

Python 3.10 or newer is required. Install dependencies in an environment of your
choice to run the historical checks. Tests can overwrite fixed paths under
`runs/` and `datasets/`; run them only in a disposable, isolated copy:

```bash
python3 -m pip install -e '.[dev]'
make test
make lint
make compile
```

The runtime uses NumPy, SciPy, statsmodels, and websockets; it is not limited to
the Python standard library.

## Historical run and inspect commands

These instructions are retained for historical context, not as recommendations
to operate the archived software. The following command connects to a live public feed, creates a single-run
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
