# Schema-v8 Runbook

**Archived research record.** Development and support have stopped. The
software is unsuitable for production or trading use. The work stopped with
only a five-window smoke result, an export that cannot reconstruct the raw
capture, and unresolved evidence-integrity defects.

This document describes historical operations of the tracked `v8r1`
implementation. Its commands are retained as a record, not as current
recommendations. Live capture, connectivity tests, certification, and repair
access external exchange services. The system never places orders. See
[evidence status](EVIDENCE_STATUS.md) and the
[implementation audit](IMPLEMENTATION_EVIDENCE.md) for the evidence boundary.

## Offline archive validation

On December 9, 2026, the tracked suite ran in a disposable snapshot with a
private temporary directory and no network. With Python 3.14.7, NumPy 2.5.5,
SciPy 1.18.1, statsmodels 0.15.0, websockets 16.1.1, pytest 9.0.3, Ruff
0.17.6, setuptools 84.2.1, and wheel 0.48.0, `python -m pytest -q -ra`
reported **208 passed, one failed, and no skips**. The failure was
[`test_diagnostic_profile_builds_artifact_and_runs_with_generated_defaults`](../tests/test_v7_cli.py#L183):
it patches a provider class name after the
[provider registry](../exchange_q/cli.py#L838) has retained the original class,
so it attempts to use the live provider and fails in the network-isolated
sandbox. No exchange connection or live capture occurred.

In the same baseline, `pip check`, Ruff, source compilation, tracked shell
syntax checks, a wheel build, the weekly power command, and the
[offline smoke reproduction](../README.md#reproduce-the-historical-smoke)
passed. This is an environment-specific validation record, not a claim that
the CI matrix or live behavior passed. Tests can overwrite fixed paths under
`runs/`, `datasets/`, and `/tmp`; run them only in a disposable sandbox with
private temporary storage and no network. Keep GitHub Actions workflows disabled
for the archive so the existing test cannot initiate an online capture.

## Local setup

```bash
python3 -m pip install -e '.[dev]'
make test
make lint
make compile
./scripts/exchange-q doctor --profile diagnostic
```

The diagnostic doctor checks local readiness and free disk; without
`--connectivity-test`, it does not establish live connectivity. It requires the
default diagnostic artifact to exist, whereas `run` can generate that fixture
if it is missing. The runtime needs Python 3.10+ and the dependencies declared
in `pyproject.toml`.

## Diagnostic capture

When a live public-data diagnostic is intended:

```bash
./scripts/exchange-q run --profile diagnostic --view outcome
```

The default HTX profile has a 60-second horizon and cadence, a 300-second
lookback, a target of one scoreable slot, and a cap of ten terminal slots.
HTX cannot certify continuity, so its labels are unscoreable; the cap normally
ends the diagnostic. A different sequenced provider can resolve scoreable slots
in diagnostic mode, but its run evidence remains diagnostic. `Ctrl-C` requests
shutdown; inspect the terminal status and exclusions afterward.

The dashboard prints the actual run ID and database path. Keep both: each
database is single-run, and choosing the newest `runs/*.sqlite3` can select an
unrelated database or repair overlay. Resume requires the same diagnostic run
ID, database, and artifact with `--resume`; primary runs cannot resume.

To check a sequenced provider's reachability before a long capture, this command
opens network connections and is not a certification:

```bash
./scripts/exchange-q doctor --profile diagnostic \
  --provider kucoin-sequenced --connectivity-test
```

## Inspect, report, and preserve

Set these variables to the **actual** values printed for the intended run; the
strings here are placeholders and must be replaced:

```bash
RUN_DATABASE='runs/replace-with-actual-database.sqlite3'
RUN_ID='replace-with-actual-run-id'
EXPORT='artifacts/v8/exports/replace-with-new-export.json'
```

Choose an export path that does not already exist: export replaces its output.
Then inspect:

```bash
./scripts/exchange-q status --database "$RUN_DATABASE" --run-id "$RUN_ID" --json
./scripts/exchange-q analyze --database "$RUN_DATABASE" --run-id "$RUN_ID"
./scripts/exchange-q report --database "$RUN_DATABASE" --run-id "$RUN_ID"
./scripts/exchange-q export --database "$RUN_DATABASE" --run-id "$RUN_ID" --output "$EXPORT"
```

Check integrity, capture quality, evidence status, eligible and excluded counts,
and exclusion reasons together. A report can print scores for a diagnostic
sequenced run; that does not make the run primary evidence. The export contains
the ledger and raw-stream summaries, not raw trades or books. Preserve the
original SQLite database and, if applicable, its overlay for reconstruction.

## Preparing a new primary study

The tracked primary artifact is degenerate, the tracked development dataset
predates the trade-gap veto, and the tracked certification is stale. The bundled
studies are templates or historical configurations, not ready-to-use studies.
Do not overwrite them or reuse a database from another run.

Before collection, specify and record the provider, symbol, windows, comparator,
sample-size assumptions, stopping rule, and planned statistical analysis. Use
[`power`](STATISTICS.md) only with defensible assumptions. A passing preflight
is an operational gate, not evidence of valid preregistration or a result.

1. **Capture suitable development data.** Use a sequenced provider and a new
   database. A diagnostic provider override can collect observations, but the
   resulting run remains diagnostic. At the default target of one it may stop
   after its first scoreable slot; set explicit target and terminal limits when
   a longer capture is deliberately planned. Inspect gaps, integrity, and capture
   history; a long run alone does not make a suitable dataset.
2. **Build and fit to new paths.** Set `CAPTURE_DATABASE`, `DATASET`, and
   `ARTIFACT` to the actual input and new, unused output paths. For example:

   ```bash
   ./scripts/exchange-q dataset build --capture-database "$CAPTURE_DATABASE" \
     --provider kucoin-sequenced --symbol btcusdt --output "$DATASET"
   ./scripts/exchange-q fit "$DATASET" --purpose primary --output "$ARTIFACT"
   ```

   Primary fitting requires provenance from a sequenced capture, a declared
   trade-gap veto with no disallowed trade gaps, at least 500 rows, an 80/20
   split in input order, at least 50 calibration rows, and fitted calibration
   slope at least `1e-4`. The builder's zero lead and nonempty-label requirement
   differ from the primary defaults of five seconds and 30 trades; address this
   limitation in the study design and interpretation. Passing these gates does
   not establish generalization.
3. **Certify the intended adapter.** Set `CERTIFICATION` to a new, unused path.
   This example performs a live soak and writes a certification document:

   ```bash
   ./scripts/exchange-q provider-certify --provider kucoin-sequenced \
     --symbol btcusdt --duration-s 60 --output "$CERTIFICATION"
   ```

   A valid document must match provider, symbol and adapter revision, pass the
   replay, fault, and live-soak sections, and be fresh. The run checks a
   24-hour maximum age; connectivity and health can still change afterward.
4. **Create and review a new study file.** Copy
   [`btcusdt-primary.example.json`](../studies/btcusdt-primary.example.json)
   to a new, unused path and edit its `artifact`, `provider_certification`,
   `provider`, `symbol`, `target_eligible`, and policies to match the actual
   study. Set `development_dataset` when using the dataset for the `doctor`
   holdout gate; it is required by `run` for targets of at least 360. Choose a
   target from the study protocol, not simply from the template.
5. **Preflight.** Set `STUDY` to that file, then run:

   ```bash
   ./scripts/exchange-q doctor --profile primary --study "$STUDY" \
     --holdout-dataset "$DATASET"
   ```

   Review all checks and resolve failures. `doctor` checks the artifact's
   development/calibration counts and slope; short primary `run` commands do
   not enforce all those checks themselves. The gate called a holdout evaluates
   the last 20% of its dataset; when that is the fitting dataset, those same
   rows fitted calibration, so it is not an independent post-calibration test.
6. **Run only when the study is ready.** Set `PRIMARY_DATABASE` to a new,
   unused path and run in the foreground:

   ```bash
   ./scripts/exchange-q run --profile primary --study "$STUDY" \
     --database "$PRIMARY_DATABASE" --view outcome
   ```

   Record the generated run ID, monitor health and exclusions, and preserve
   failed and stopped runs as evidence. A primary run is single-session.
   Foreground operation is the documented operator policy; the presence of a
   `systemd_forbidden` field in doctor output is not itself enforcement by the
   operating system.

KuCoin is the default sequenced provider. Binance is another implemented
option, conditional on endpoint reachability and a matching study and
certification. Neither adapter promises availability from every network.

## Gaps and continuity repair

Treat a failed, gapped, stalled, or incomplete capture as evidence of its actual
state, not as a successful run. Do not delete or overwrite its database to
reuse a name. Investigate status and the capture ledger before deciding what
data is usable.

`continuity repair` supports particular KuCoin reconnect gaps by querying recent
exchange history and writing recovered trades to a separate overlay. Despite
the command's help text and returned `base_database_modified: false` field, it
also writes recovery-attempt records to the base database. Make and retain an
independent SQLite-consistent backup before any repair. A history response that
does not reach the gap start is refused; the mechanism is not a general proof
that all missing events were recovered. Do not repair while a writer lease is
held. Preserve both database and overlay, and document the repair in any study.

The bootstrap script additionally refuses an overlay by default; its explicit
`ALLOW_REPAIRED_CAPTURE=1` opt-in does not bypass the primary fit's separate
trade-gap veto. Repaired rows must still satisfy the applicable gates.

## Bootstrap script

[`bootstrap-pipeline.sh`](../scripts/bootstrap-pipeline.sh) can build a dataset,
fit, generate a study, run doctor, and start a live smoke. Its default `all`
stage reaches the live run. It uses the fixed path
`certifications/kucoin-btcusdt.json`, writes tag-derived outputs that can be
overwritten if a tag is reused, and suggests selecting the newest database in
its final output. Review the script and existing paths before using it; select
the actual run ID and database from the run itself. A small smoke is an
operational check, not a powered or independent superiority demonstration.
