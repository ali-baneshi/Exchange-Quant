# Schema v8

The tracked writer uses schema `8` and implementation revision `v8r1`. The
per-run SQLite database is the authoritative record; the schema and policy IDs
identify compatibility, not independent proof of data completeness.

## Evidence axes

| Axis | Examples | Meaning |
|---|---|---|
| System integrity | `valid`, `valid_so_far`, `quarantined` | Recorded lifecycle and persistence consistency |
| Capture quality | `certified`, `uncertified`, `gapped` | Recorded continuity and provider health |
| Evidence status | `diagnostic`, `unscoreable`, `scoreable` | Mode and scoring eligibility |

These are distinct. HTX is diagnostic-only and reports continuity as
uncertifiable. A diagnostic run with a sequenced provider can have scoreable
slots and calculated scores, but remains diagnostic evidence.

## Lifecycle, timing, and policies

```text
scheduled -> forecasted -> awaiting_label -> resolved_scoreable | resolved_unscoreable
         -> skipped | cancelled | failed
```

Features use `[slot_start - decision_lead - lookback, slot_start - decision_lead)`;
labels use `[slot_start, slot_start + horizon)`. Cadence is at least the horizon.
Primary resolution also requires a connected, certifiable provider and a trade
watermark **at least** `slot_end + settlement_delay`. The primary defaults are
five seconds for both lead and settlement delay. The development dataset builder
currently uses zero lead and permits any nonempty label, unlike the primary
default of at least 30 label trades. These are train/evaluation differences.

Runs and artifacts carry capture, clock, eligibility, feature, and label policy
identities. Primary startup checks applicable identity, artifact, and
certification requirements. `doctor` checks additional artifact readiness;
short primary runs do not independently enforce every `doctor` gate. A
certification has a 24-hour freshness limit and must match the run and pass its
required sections. Neither the label `certified` nor a passing check proves all
possible feed or code failures absent.

## Capture ledger and coverage

Schema v8 persists `capture_sessions`, `capture_checkpoints`,
`recovery_attempts`, `continuity_intervals`, `clock_samples`, and
`provider_certifications`, as well as raw trade and book observations and
coverage records. The runner records exclusions and detected gaps. Provider
health and gap checks can reject data when continuity cannot be established.

For label coverage specifically, `build_label` requires at least one overlapping
coverage row and no overlapping incomplete row. It does **not** verify that the
union of complete rows covers the entire interval. Interpret coverage together
with the rest of the ledger and this implementation limitation.

## Artifacts and export

Artifacts carry purpose, dataset identity, development/calibration boundaries,
calibration status, and model/baseline parameters. The four-row artifact is a
diagnostic fixture. The bundled historical primary artifact has a nearly zero
calibration slope and fails the current `doctor` threshold; it is not ready for
another study.

`export` writes an atomic JSON snapshot with run status, slots, lifecycle
events, and capture-ledger information. Its raw-stream section contains row
counts and exchange-time bounds, **not individual raw trades or books**. It
cannot by itself reconstruct features and labels or independently establish
completeness; retain the SQLite database and any relevant overlay.

## Compatibility and recovery

V7 databases can be opened for supported read-only inspection/export; they
cannot be resumed as v8. Do not combine incompatible schemas or policy
revisions in a single analysis. Resume is available only for interrupted v8
diagnostic runs, not primary runs.

Continuity repair writes recovered trades to an overlay but also writes
`recovery_attempts` to the original database. The command's claim that the base
database is never mutated is incorrect. See the [runbook](RUNBOOK.md) before
using repair or constructing a new study.
