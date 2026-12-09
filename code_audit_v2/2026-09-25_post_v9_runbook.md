# Post-v9 runbook — ready to paste (2026-09-25)

> **Historical runbook; do not paste these commands.** The data paths, artifacts,
> certification, and assumptions describe September 2026. Use the
> [current runbook](../docs/RUNBOOK.md) and [evidence status](../docs/EVIDENCE_STATUS.md).

Every command below is verified against the current tree. Run from the repo
root. Do not skip the verification steps; each one is a gate, not ceremony.

## 0. Acceptance check (v9 must have TERMINATED on its own)

```bash
./scripts/exchange-q status --database runs/btcusdt-capture-dev-v9.sqlite3 \
  --run-id btcusdt-capture-dev-v9 --json | python3 -c "
import json,sys; d=json.load(sys.stdin)
fc=d['forecast_counts']; terminal=sum(fc.values())
print('status:', d['status'])
print('terminal slots:', terminal, fc)
print('integrity:', d['integrity']['state'], '| errors:', d['integrity']['error_count'])
"
tail -2 /tmp/supervised_v9.log   # expect: "capture completed: btcusdt-capture-dev-v9 (status=diagnostic_limit)" and exit 0
```

**Acceptance:** `status` ∈ {`diagnostic_limit`, `completed`}, integrity
`valid`, errors 0, supervisor exit 0. If instead the supervisor exited 3
(gap disqualification): STOP — follow the conditional plan in
`2026-09-24_v8r2_preregistration.md` (repair assessment / v10 relaunch).
The DB is immutable evidence either way; delete nothing.

## 1. Land the staged v3 branch (only after v9 is terminal)

```bash
git merge adapter-v3-gap-semantics          # merge commit expected, no conflicts anticipated
make test && make lint && make compile      # expect 168 passed (167 main + 4 branch − 3 shared-fixture refactors)
```

If conflicts appear (they should not — the branch touches `kucoin_ws.py`,
`runner.py::_is_late_event`, and test fixtures; main's post-branch commits
touch `cli.py` and other tests), resolve per the checklist's evidence-notes
section and re-run everything.

## 2. Re-certify UNDER v3 (~1h10m budget; do not skip or shorten)

```bash
./scripts/exchange-q provider-certify --provider kucoin-sequenced \
  --symbol btcusdt --duration-s 3600 --output certifications/kucoin-btcusdt.json
python3 -c "import json; d=json.load(open('certifications/kucoin-btcusdt.json')); print('valid:', d['valid'], '| revision:', d['adapter_revision'])"
```

**Acceptance:** `valid: True` and `adapter_revision: kucoin-spot-sequenced-v3`.
A v2 cert cannot bless a v3 run (and vice versa) — that gate is the point.

## 3. Bootstrap chain (dataset → fit → study → doctor → smoke)

```bash
./scripts/bootstrap-pipeline.sh runs/btcusdt-capture-dev-v9.sqlite3 v9 all
```

Gates in order: uncovered-gap check → dataset build (frozen 300/60/60 flags,
≥500 rows) → F1 fit (slope ≥1e-4, calib rows ≥50, provenance envelope) →
study manifest (cert <24 h, timing policy pinned) → doctor (holdout +
connectivity) → n=11 smoke (pre-existing-DB refusal, terminal-status gate).
The smoke runs FOREGROUND; Ctrl-C = failed bootstrap (by design).

## 4. Spread gate + H-D decision (after the smoke)

```bash
RUN_DB=runs/btcusdt-primary-v9-smoke.sqlite3
./scripts/exchange-q report --database "$RUN_DB" --run-id btcusdt-primary-v9-smoke
python3 - "$RUN_DB" <<'EOF'
import json, sqlite3, statistics
c = sqlite3.connect(f"file:{__import__('sys').argv[1]}?mode=ro", uri=True)
probs = [json.loads(r[0])["probability_buy"] for r in c.execute(
    "SELECT forecast_json FROM forecast_slots WHERE status='resolved_scoreable' AND forecast_json IS NOT NULL")]
print("n:", len(probs), "| spread:", max(probs)-min(probs) if probs else None, "| probs:", [round(p,4) for p in probs])
EOF
```

- **Spread ≈ 0** (yardstick: cycle-1 constant 0.4271, spread exactly 0.0) →
  H-B territory: stop, diagnose calibration diversity per the v8r2 scope.
- **Spread non-zero but smoke paired mean ΔNLL ≥ 0 (Born loses) → H-D: the
  directional soak is NOT authorized.** Record the result; campaign stops;
  successor pre-registration required for any re-attempt.
- **Spread non-zero AND mean ΔNLL < 0 → H-A:** proceed to step 5.

## 5. Freeze the powered target and launch the soak (H-A only)

```bash
./scripts/exchange-q power \
  --mean-difference <SMOKE_MEAN_DELTA__NEGATIVE> \
  --standard-deviation <SMOKE_PAired_SD> \
  --autocorrelation <SMOKE_ESTIMATE>
# -> N; write studies/btcusdt-primary-v9-6h.json with target_eligible = max(N, 360)
#    (copy studies/btcusdt-primary-powered.json and update artifact/cert/database)
./scripts/exchange-q doctor --profile primary --study studies/btcusdt-primary-v9-6h.json --connectivity-test
./scripts/exchange-q run --profile primary --view outcome \
  --study studies/btcusdt-primary-v9-6h.json --refresh-s 1
```

The soak runs **foreground, untouched, fixed stopping rule**. Interim
`report`/`analyze` output is never a stopping or tuning input. One soak per
the frozen pre-registration (`2026-09-25_v9_preregistration.md`).

## After the soak

`analyze --human` + `report`; honest write-up into `code_audit_v2/`; update
`NEXT_CYCLE.md`; conventional commit (`docs:`). Claim boundary per the
pre-registration: the result is one preregistered statement, nothing more.
