# Implementation and Evidence Audit

This audit describes the tracked repository as inspected on December 9, 2026.
It maps claims to implementation, representative tests, and limits; test names
show exercised cases, not exhaustive coverage or proof of production behavior.
At the time of inspection, it did not include untracked local files or ignored
SQLite databases. No new live capture or certification was performed for this
audit. Some formerly untracked historical files have since been preserved in
the local repository; their inclusion does not expand the scope of this audit.

## What is implemented

| Area | Implementation and representative tests | Scope and limit |
|---|---|---|
| Identity and model | [`__init__.py`](../exchange_q/__init__.py), [`models.py`](../exchange_q/models.py), [`test_v7_models.py`](../tests/test_v7_models.py) | Schema 8 / revision v8r1; classical complex-amplitude arithmetic and frozen model/baselines. No quantum hardware, trading, returns, or order execution. |
| Market capture | [`providers/`](../exchange_q/providers/), [`test_v8_provider_contract.py`](../tests/test_v8_provider_contract.py), [`test_v8_kucoin_provider.py`](../tests/test_v8_kucoin_provider.py), [`test_v8_binance_provider.py`](../tests/test_v8_binance_provider.py) | HTX cannot certify continuity. Sequenced adapters expose health, gap, and recovery mechanisms; network and exchange behavior remain external. |
| Persistence and scheduling | [`store.py`](../exchange_q/store.py), [`runner.py`](../exchange_q/runner.py), [`test_v8_store.py`](../tests/test_v8_store.py), [`test_v8_runner.py`](../tests/test_v8_runner.py) | Raw observations, one-run SQLite, lifecycle, watermark, and ledger checks. Coverage-row overlap is not a complete-interval union proof. |
| Certification and preflight | [`cli.py`](../exchange_q/cli.py), [`certification.py`](../exchange_q/certification.py), [`test_v8_cert_gate_parity.py`](../tests/test_v8_cert_gate_parity.py), [`test_v8_doctor_cert_gate.py`](../tests/test_v8_doctor_cert_gate.py) | Provider/symbol/revision, timing/policies, freshness, replay/fault results, and live-soak checks are conditional gates, not a guarantee of later continuity. |
| Fit and dataset | [`cli.py`](../exchange_q/cli.py), [`test_v8_cycle4_hardening.py`](../tests/test_v8_cycle4_hardening.py), [`test_v8_repair.py`](../tests/test_v8_repair.py) | Primary fitting checks declared provenance and trade gaps, at least 500 rows, an 80/20 split in input order, at least 50 calibration rows, and slope >= `1e-4`. Builder output is chronological. Development features use zero lead; default primary features use five seconds. |
| Recovery | [`repair.py`](../exchange_q/repair.py), [`test_v8_repair.py`](../tests/test_v8_repair.py) | Recovered trade rows go into an overlay, while recovery-attempt records are written to the base database. The test named `test_base_database_untouched_after_repair` checks base trade and interval rows, not every table or database bytes. |
| Analysis | [`analysis.py`](../exchange_q/analysis.py), [`report.py`](../exchange_q/report.py), [`test_v8_analysis.py`](../tests/test_v8_analysis.py), [`test_v8_report.py`](../tests/test_v8_report.py) | Scores and paired inference describe eligible rows; the presence of a verdict does not establish primary mode, preregistration, sufficient power, multiplicity control, or profitability. |
| Compatibility and operations | [`test_v8_compat.py`](../tests/test_v8_compat.py), [`test_v8_bootstrap_gates.py`](../tests/test_v8_bootstrap_gates.py), [`test_v8_cli.py`](../tests/test_v8_cli.py) | V7 inspection is read-only; v8 diagnostic resume and bootstrap gates have tests. Live capture and operational reliability are not established by unit tests. |

## Confirmed integrity gaps

- **Certification and command-line overrides:** [`run`](../exchange_q/cli.py#L380)
  validates the certification against the study and profile before it applies
  the provider, symbol, and timing overrides to the
  [manifest](../exchange_q/cli.py#L409). In an isolated in-memory harness with
  a fake runner and store, a KuCoin/BTC certification was accepted while the
  resulting manifest specified Binance/ETH and a 120-second horizon. This
  demonstrates a gate defect in the harness; no live run was checked.
- **Future-dated certifications:** The
  [freshness check](../exchange_q/cli.py#L908) rejects nonpositive and older
  timestamps but has no future-time bound. An otherwise valid certificate
  dated one year in the future produced an empty defect list in an isolated
  in-memory check. No live certification or exchange interaction was tested.
- **Partial coverage:** [`build_label`](../exchange_q/store.py#L538) requires
  an overlapping complete row and no overlapping incomplete row; it does not
  prove coverage of the entire label interval. An in-memory store reported a
  `[100, 200)` label complete with only `[100, 110)` marked complete. This is
  a label-check finding, not proof that any specific live label was affected.
- **Repair changes the base database:** Static inspection shows that
  [`repair_gap`](../exchange_q/repair.py#L292) records the recovery attempt in
  the base database while returning `base_database_modified: false`. The
  [base-untouched test](../tests/test_v8_repair.py#L515) compares trade and
  interval rows, not all tables or database bytes. No live repair was run.
- **Historical clean-checkout preflight gap:** At the December 9, 2026 audit,
  the tracked [`supervised_capture.sh`](../scripts/supervised_capture.sh#L90)
  invoked `scripts/preflight_capture.sh` by default, but the latter was not
  tracked. A clean checkout of `archive-v8r1` therefore lacks that gate;
  supplying a `PREFLIGHT_BIN` override follows a different path. The formerly
  untracked [`preflight_capture.sh`](../scripts/preflight_capture.sh) was
  subsequently preserved locally with its offline tests. This finding is based
  on tracked-file and script inspection, not a live supervisor test or an
  endorsement of capture use.

## Material limitations

1. `build_label` considers coverage complete when an overlapping coverage row
   exists and no overlapping row is incomplete. It does not check whether the
   union of complete rows spans the full label interval. In an isolated
   in-memory check, coverage `[100, 110)` was reported complete for a label
   spanning `[100, 200)`.
2. The dataset builder uses features ending at the target start and requires
   only a nonempty label. Primary runs default to a five-second decision lead
   and at least 30 label trades. A dataset can pass implemented provenance gates
   while still having these train/evaluation differences.
3. Primary `run` checks purpose, fitted status, calibration row count, and
   certification; `doctor` additionally checks development rows and minimum
   calibration slope. Targets of at least 360 also require a holdout check in
   `run`. A shorter run can start with an artifact `doctor` rejects.
4. The `doctor` holdout evaluates the final 20% of the supplied dataset. When
   the fit dataset is supplied, those are the same rows used for calibration,
   so this is not an independent post-calibration evaluation.
5. Continuity repair calls the KuCoin histories endpoint and writes recovery
   records to the original database. CLI help, the returned
   `base_database_modified: false` field, and some historical comments claim
   otherwise. The overlay and the original database must be retained together.
6. Export contains raw-stream counts and bounds, not raw event rows. A JSON
   export alone is insufficient to reproduce all features, labels, or feed
   completeness. Retain the source database.
7. `report` can calculate scores for a diagnostic run with scoreable slots and
   print comparative wording. Such output does not change its diagnostic
   evidence status. Automated inference starts at three rows and cannot verify
   the scientific protocol or correct unrecorded multiple comparisons.

## Available results and readiness

The tracked [five-slot primary export](../artifacts/v8/exports/btcusdt-primary-20260924-101557-2e7bc49c.json)
is the directly inspectable smoke result. Its five almost-constant forecasts
and 482 labeled trades do not demonstrate discrimination or superiority. The
bundled primary artifact fails the current slope gate, the bundled development
dataset lacks the current trade-gap declaration, and the September 2026
certification is stale. The dated [evidence log](EVIDENCE_STATUS.md) preserves
other historical reports; the older large capture database is not tracked, so
those claims are not independently reproducible from a clean checkout.

## Validation scope

CI installs the project and development dependencies on Python 3.10 and 3.12,
then checks dependencies, runs the tracked pytest suite, Ruff, source
compilation, and shell syntax. Tests include fixtures and synthetic/replay
inputs; passing them is evidence about exercised software behavior, not about
live market availability, future capture, or a model's economic value.
