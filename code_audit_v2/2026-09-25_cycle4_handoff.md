# Cycle 4 handoff — one page (2026-09-25, ~05:00 UTC)

## State

- **Main:** `hardening-18` (stop-ref, single-run CLI error, status-gated
  bootstrap smoke, RUNBOOK warm-up note) → `hardening-20` (certification gate
  parity) → docs. Suite **164 passed**, lint + compileall clean, tree clean.
- **Branch `adapter-v3-gap-semantics`** (worktree `.v3-worktree/`, tip
  `3bb6eee`, STAGED NOT LANDED): `hardening-19` (A3 trade-watermark reconnect
  gap start + A2 unified late-event recording + `adapter_revision`
  `kucoin-spot-sequenced-v3`) and `hardening-21` (A4 prompt close in
  pre-connection/welcome). Suite **158 passed** on its 154-base. Landing
  procedure, evidence-semantics notes, and two-revert rollback in
  `2026-09-25_v3_landing_checklist.md`.
- **Live:** v9 (`btcusdt-capture-dev-v9`) running under
  `supervised_capture.sh`, 172 scoreable / 15 unscoreable, integrity
  `valid_so_far`, 0 errors, ~5 h into a ~10 h 600-slot campaign. It is the
  pre-registered artifact-grade corpus (`2026-09-24_v8r2_preregistration.md`
  corpus-designation addendum).
- Cycle-4 deliverables: audit `2026-09-25_cycle4_audit.md` (A1–A12, all
  dispositioned), live-check results `2026-09-25_live_results.md` (6.9 min,
  fully real, 0 gaps/drops/reconnects — plumbing verification only).

## The next agent's queue, in order

1. **When v9 terminates** (`status --json` → `diagnostic_limit`/`completed`,
   integrity valid, 0 unresolved gaps): verify acceptance, then
2. **Merge the v3 branch** per the landing checklist (merge commit expected;
   post-merge suite = 168), then
3. **Re-certify 1 h under v3** (`provider-certify --duration-s 3600`) — the
   cert↔runtime revision gate makes this mandatory before any run, then
4. `./scripts/bootstrap-pipeline.sh runs/btcusdt-capture-dev-v9.sqlite3 v9 all`
   (dataset ≥500 rows → F1 fit → study → doctor → terminal-status-gated
   n=11 smoke), then
5. **Spread-gate check on the smoke** (non-zero calibrated spread; yardstick:
   cycle-1 constant 0.4271) — branch selector, never a tuning signal — then
6. Preregister the powered target from the smoke paired-loss moments and run
   the ~6 h soak **foreground, untouched, fixed stopping rule**. The
   pre-registration is ALREADY FROZEN —
   `2026-09-25_v9_preregistration.md` (written before any v9 number)
   governs: H-A/H-B/H-C tree, frozen metric/comparator/stopping rule, one
   soak per registration. Only the numeric `target_eligible` from `power`
   remains to be filled into the study manifest at smoke time.

If v9 hits a gap instead: supervisor exits 3; consult the conditional plan
section of the pre-registration + the repair tooling (v2 DBs stay repairable
under their recorded bounds; a repaired corpus triggers a successor
pre-registration, not silent reuse).

## Gotchas that cost me time this cycle

- Custom `rest_post`/`rest_get` fakes must be **sync** functions (provider
  wraps them in `to_thread` only when non-custom).
- `LiveRunner` validates `artifact.artifact_hash == manifest.model_artifact_hash`
  — build a real `ModelArtifact` in tests, never a hash string.
- `run` auto-fits the diagnostic artifact from repo-relative fixture paths —
  build an explicit artifact for CLI tests instead of chdir'ing to tmp.
- Provider `close()` intentionally runs twice on an operator stop (stop-task +
  finally); it is idempotent — do not "fix".
- `stop()` without a running loop is a no-op by design (finally-close covers
  it). Quoted heredocs (`<<'EOF'`) never expand `${VAR}` — pass as argv.
- Never edit a shell script while it executes as a supervisor (lazy read).
- Commits use `-c commit.gpgsign=false` (repo convention is unsigned; the
  configured key/passphrase prompt hangs non-interactive sessions).

## Standing rules (unchanged, binding)

No orders ever. No mock/simulated data in any live path. Fail closed always.
Never tune against primary results; never weaken a gate. Docs move with code.
Gap-semantics changes are adapter-revision events, landed only between
campaigns. Databases in `runs/` are immutable evidence. Every cycle ends with
updated docs and a greener suite.
