# v3 adapter-revision landing checklist (staged 2026-09-25, NOT yet landed)

**Branch:** `adapter-v3-gap-semantics` (tip `3bb6eee` = `hardening-19` A3+A2
adapter bump + `hardening-21` prompt-close A4 fix; staged via worktree
`.v3-worktree/`, which is excluded from `git status` via `.git/info/exclude`).
**State: 158 tests passed, ruff + compileall clean.** Contents: `hardening-19` —
audit A3 (reconnect-gap start bound to the TRADE watermark, book-anchor fallback
for pre-trade breaks preserved), audit A2 (`late_event_crossed_boundary` records
in both modes, late check kept first per the documented classification
decision), `adapter_revision = "kucoin-spot-sequenced-v3"`, and regressions
covering the thin-flow trade-watermark hazard, the fallback, one-episode
coalescing, and diagnostic-mode late-event recording.

## Pre-landing conditions (ALL must hold)

1. v9 (`btcusdt-capture-dev-v9`) — or its supervisor successor — has reached a
   terminal status (`diagnostic_limit` / `completed` / documented
   disqualification) and **no capture or primary soak is running**. Never land
   mid-campaign, never mid-bootstrap.
2. Main tree clean, tests green at the merge point.
3. No other writer has landed capture-semantics changes since this branch was
   cut; if they have, re-run the branch suite after rebasing.

## Landing procedure (in order)

1. `git merge adapter-v3-gap-semantics` in the main tree. UPDATED
   (pre-ETA de-risk): main was ALREADY merged into the branch (tip
   `6097602` = hardening-19/21 + both de-risk merges, combined suite 181 passed, lint+compile clean), so main is an
   ancestor of the branch tip — this landing is now a clean
   fast-forward-style merge with zero conflict surface.
2. `make test && make lint && make compile` (expect 181 passed — 177 main
   + 4 net-new branch tests, already validated in the worktree).
3. Re-certify UNDER V3: `./scripts/exchange-q provider-certify --provider
   kucoin-sequenced --symbol btcusdt --duration-s 3600 --output
   certifications/kucoin-btcusdt.json` — the certification records the adapter
   revision, and the run gate enforces cert↔runtime match, so this must happen
   before any new capture or primary run. (~1h10m budget, per the NEXT_CYCLE
   timing note.)
4. Only then resume the bootstrap chain (dataset → fit → study → doctor →
   smoke), exactly per the NEXT_CYCLE resume point.

## Evidence-semantics notes (verify at merge, do not re-derive)

- The A3 change is strictly fail-closed: every gap start is earlier-or-equal to
  the v2 start. Raw open-gap counting, supervisor disqualification, coalescing,
  and repair coverage semantics are all unchanged or stricter.
- **Repair eligibility for OLD v2 databases is unaffected**: `repair.py` reads
  gap windows already recorded in `continuity_intervals` (immutable evidence),
  never the live adapter constant — old DBs remain repairable under their
  recorded bounds.
- **`dataset build` on v3-captured databases**: the A2 change can newly add
  `late_event_crossed_boundary` gap rows to diagnostic captures. Any
  gap-overlapping label windows are then excluded (or repaired) by the existing
  coverage-aware gate — this is the intended stricter visibility, not a corpus
  regression.
- The certification fixture tests now pin `adapter_revision` to the live
  runtime constant, so future bumps update one fixture path, not four tests.

## Rollback

`git revert 3bb6eee debfbac` restores v2 semantics; no data migration exists or
is needed (gap rows are append-only evidence under either revision).

## Update (05:35 UTC): branch tip and invariant re-verified

Branch tip is `5d87fc5` (hardening-19 + hardening-21 + three de-risk merges
absorbing all of main through `baae722`). Combined suite 181 passed, lint
clean. `main` IS an ancestor of the branch tip — the landing is a clean
merge with zero conflict surface. Discipline note recorded: main-side
amends re-break the fast-forward invariant; if any further main commit is
needed before landing, re-absorb it into the branch (merge, never rebase a
shared branch).
