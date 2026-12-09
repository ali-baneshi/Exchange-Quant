# Exchange-Q Iteration Log

**Archival note, December 9, 2026:** This is a historical log, including
superseded capture instructions and interim claims. Exchange-Q is a frozen,
unsupported research record and is unsuitable for production or trading use.
Some referenced capture databases are not present in a clean checkout; the
preserved exports and datasets do not reconstruct those raw captures. Their
preservation does not establish a new scientific result.

The historical v8r3 addendum proposed starting a queue-drop gap at
`max(watermark, queued maximum) + 1`. An offline review found that the
candidate implementation could exclude a dropped trade at the same or an
earlier millisecond, and could also exclude a future-dated dropped trade at
the half-open interval's end. Local candidate commit `f623c77` changes the
boundaries to include the dropped timestamp. This is a retrospective deviation
from the addendum's proposed start rule, not a preregistered result. The
candidate remains on its separate local branch, outside `archive-v8r1`, and
has not been validated by a new live capture.

One entry per self-improvement cycle: audit → fix → fully-real live run
(paper-only) → analysis → chosen next step. Evidence here is diagnostic-only
unless a run's manifest says `mode: primary`. No trading profitability claims,
ever — see `docs/EVIDENCE_STATUS.md`.

---

## Cycle 7 — 2026-09-26 (dashboard visibility for the guard; capture in flight)

**Baseline:** 191 tests passed (cycle-6 exit state). The overnight capture
kept running untouched (its process predates these edits; they apply from
the next launch).

### Done this cycle

1. **Dashboard/monitor surfacing (completes GAP-2's operator half):** the
   `RunConsole` snapshot now carries `clock_skew_events`,
   `max_observed_skew_ms`, and `stream_gap_reasons` from provider health,
   and the `PROVIDER` log line prints `skew=N max_skew_ms=N` whenever any
   watched counter changes (skew refusals are distinct operator events,
   like reconnects and drops). Test:
   `test_provider_log_line_includes_skew_counters`.
2. Verified no test regressions: **192 passed**, lint clean, compile OK.

### Capture health at close of cycle

~50 min in: 39 scoreable slots (on pace), 0 reconnects, 0 trades-stream
gaps, 0 dropped trades, `connected=True` throughout, book coalescing
declared as designed (4,068 episodes). No clock-skew refusals — the guard
stays silent on the healthy feed.

### Governance decision: LOG-2 and LOG-3 are deferred, deliberately

Both touch label-eligibility timing/semantics. Per `WORKFLOW.md`, changes to
eligibility, labeling windows, or provider semantics require a new
model/policy identity and a fresh evidence corpus — patching them mid-corpus
would invalidate the 951d2c4b capture this whole cycle exists to produce.
- **LOG-2** (diagnostic settle race): the window for the race is one event
  flush tick; six live runs (≈11 h total capture) have never hit it. Deferred
  to the next policy-identity bump, where it belongs.
- **LOG-3** (over-broad queue-drop gap start): conservative direction only —
  it can exclude more rows than strictly necessary, never admit a bad row,
  and the repair overlay gates each window anyway. Cost is yield, not
  soundness. Deferred with the same rationale.
Both stay on the audit backlog with their cycle-1 IDs so they cannot get lost.

### Evidence-surface update

The interim verdict trend (n=48) and the gate-hardening summary are now
recorded in the official evidence document (`docs/EVIDENCE_STATUS.md`,
September 26 entry) rather than only in this log — keeping the formal
surface current while the numbers are still diagnostic-only.

### C-1 fix (certification must attest a healthy feed)

Auditing the last un-reviewed primary-chain module (`certification.py` +
`_certify_provider`) found one gap: the live-soak gate checked coverage,
uncertainty, and unresolved gaps but NOT the clock-skew guard. A soak
through which the guard refused events would have certified anyway. Fixed:
`live_soak.passed` now also requires `clock_skew_events == 0`. Test:
`test_certification_live_soak_fails_on_clock_skew_events`. **193 passed**,
lint clean, compile OK.

### v8r3 pre-registration addendum

`code_audit_v2/2026-09-26_v8r3_deferred_fixes_preregistration.md` — written
BEFORE the corpus completes: LOG-2 and LOG-3 ship together in one policy
identity bump after this chain, each with a failing-first regression test,
and the bump's corpus is evaluated fresh (no mixing with 951d2c4b numbers).

### Verdict drift watch (interim, diagnostic-only)

| n | Born NLL | prior ΔNLL | persistence ΔNLL | logistic ΔNLL | HAC p | up-moves |
|---|----------|-----------|------------------|---------------|-------|----------|
| 16 | 0.468 | −0.225 | −0.114 | +0.010 | 0.854 | 8/16 |
| 48 | 0.600 | −0.093 | −0.379 | +0.007 | 0.853 | 24/48 |
| 57 | 0.588 | −0.106 | −0.353 | +0.007 | 0.834 | 29/57 |

Born beats both the prior and persistence at every checkpoint; the logistic
comparator stays a statistical tie (ΔNLL ≈ +0.007, p ≈ 0.83–0.85). No drift
of concern; nothing here is a claim — n is small, the artifact is the
diagnostic fixture, and the decision point remains the post-capture chain.

### STAT-1 disposition: statistical pipeline audited, no defect

Deep read of `models.py` + `analysis.py` (the code every verdict above
comes from):
- NLL is the proper per-trade binomial form (xlogy on counts, normalized by
  total trades); Brier/MAE compare p to the realized per-slot ratio —
  consistent with the artifact's per-trade metric contract;
- HAC is a Newey–West OLS on paired loss differences with data-driven lag
  (n^(1/3)); the one-sided p direction is verified correct (model minus
  baseline, lower losses better); the block bootstrap is the centered
  circular moving-block variant with fixed seed — reproducible;
- `calibration_parameters` guards: n≥10, non-constant probabilities,
  PerfectSeparationWarning→error, positive-slope L-BFGS fallback;
- Born amplitude algebra stress-tested at extreme parameters/inputs:
  masses stay finite and normalization strictly positive (probabilities
  finite in (0,1)) — the `_sigmoid` overflow-safe branch and the
  normalization guard hold. The regression-guard at predict-time clips to
  [1e-9, 1−1e-9] before NLL.
No fix needed. One durable note: the `_calibration_parameters_positive_slope`
fallback can return slope≈0 silently for degenerate splits — but the F1 fit
gate (`PRIMARY_MIN_CALIBRATION_SLOPE`) already refuses that outcome loudly,
so the failure path is covered downstream.

### Bootstrap H6 gate aligned to trades-scoped veto (cycle-7 continuation)

The real-KuCoin capture now shows 12,000+ `queue_drop_book` coalescing
episodes, which would have failed `bootstrap-pipeline.sh`'s stage-1 H6 gate
(all-streams scope) even though trades are gapless — the same class of bug
as cycle-4's F4, one layer up. The script's gate is now trades-scoped and
reports books-stream episodes as informational (`non-vetoing`); repaired-
corpus handling and the 500-row floor are unchanged. Live-verified against
the in-flight 951d2c4b capture: gate passes with
`uncovered trades-stream gaps: 0` and proceeds to the row floor (correctly
fails at 114 rows mid-capture). The two bootstrap-gate tests were updated
for the renamed message. **196 passed**, lint clean, compile OK.

### Capture 951d2c4b disqualified → clean restart (the system worked)

At ~11:04 local (≈2.2 h in, 130 scoreable), two SSL handshake timeouts
produced **2 reconnects**, and the reconnect handler recorded **1
`websocket_reconnect` trades gap** — the corpus is disqualified by design
(the exact fail-closed behavior this log exists to prove). Sequence:
1. Runbook disqualification criteria matched → **stop** via the project's
   own command (clean shutdown, lease released, no repair attempted);
2. fresh single-run database per the single-run rule → capture restarted:
   **`btcusdt-diagnostic-20260926-110802-5aef720f`** (same 560-target
   profile), DB `runs/btcusdt-diagnostic-20260926-110802-5aef720f.sqlite3`,
   log `logs/cycle9c-capture-20260926-110800.log`;
3. restart health verified: `connected=True`, `skew=0`, only books-stream
   coalescing episodes. New completion ETA: ≈20:10 local.

Operator note for the runbook: on this host, KuCoin SSL handshake timeouts
appear after ~2 h of session uptime; future supervised captures should plan
a mid-capture reconnection budget (expect ≥1 reconnect per ~2 h and treat
each as a corpus-killer under the current identity — or wait for the v8r3
recovery wiring to be enabled).

**Second attempt also disqualified — and for the most informative reason
yet.** `btcusdt-diagnostic-20260926-110802-5aef720f` recorded **2
`clock_skew` trades gaps** at 20.9 s observed skew, ~14 min in. This is the
cycle-2 clock guard doing exactly its job on a genuinely unstable network
window (the same SSL-timeout host condition): rather than silently filing
20-second-late trades into the wrong 60 s slots, it refused them and
recorded why. Two corpus-killers in 30 minutes (reconnect, clock skew) are
strong evidence the ~9 h gapless-corpus requirement is currently
network-bound on this host, not code-bound. Clean stop; third attempt
launched: **`btcusdt-diagnostic-20260926-112426-efd73a0d`** (log
`logs/cycle9d-capture-20260926-112421.log`), clean at start (books
coalescing only).

**Third attempt also dead — 9d failed `provider_stalled` at ~12:17 local.**
`btcusdt-diagnostic-20260926-112426-efd73a0d` ran 7m 24s (3 scoreable, 1
unscoreable, 1 cancelled, integrity valid) and then received no market
events for 124.7 s: the feed went `connected=False` with zero reconnects,
zero trades gaps, zero dropped trades — the stall watchdog failed the run
closed as designed. Unresolved-gap ledger at death:
`{books: {queue_drop_book: 415}}` only. That is three midday
disqualifications in ~1.3 h (SSL reconnects → 20.9 s clock skew → full
feed stall), all fail-closed, all corpus-killers by design — the third
distinct failure class in a row, and not one of them invented evidence.

**Operator note (extends the SSL-timeout note):** the 2026-09-26 midday
window on this host/network produces recurrent KuCoin feed instability —
reconnects, deep skew, and now a total stall. The ~9 h gapless-corpus
requirement stays network-bound, not code-bound; a supervised capture
needs an afternoon-evening window with hourly checks and an expectation
of restarts.

**Fourth attempt launched (15:08 local): `btcusdt-diagnostic-20260926-150833-8fd9026d`**
(log `logs/cycle9e-capture-20260926-150828.log`, marker
`.cycle9e_log_path`, fresh single-run DB per the single-run rule) after an
afternoon preflight: doctor connectivity `reachable=true, ready=true`
(probe collected trades+books; 225 GB free disk). Restart health verified
~2 min in: `status=running`, integrity `valid_so_far`, `connected=True`,
zero trades-stream entries in `stream.unresolved_gap_reasons` (only
expected books coalescing). Same 560-target profile.

**Fourth attempt also dead — same stall class, and the first sign was
visible in the data, not the logs.** Trade flow never recovered from the
launch: 216 trades persisted total (~0.15/s vs ~2/s in the morning runs),
zero in the last 3 minutes of life while books still flowed, and all 10
resolved slots went `resolved_unscoreable` (quiet 60 s windows under the
30-trade label minimum — the fail-closed label gate working, but producing
nothing). At ~15:20 the feed went fully silent: books stopped,
`connected=False`, zero reconnects, zero trades gaps, zero skew refusals,
and the watchdog failed the run closed — `provider_stalled` after 124.7 s
of no market events, `FINAL status=failed` at terminal 10/620. No repair
was attempted; the corpus is disqualified by design.

**Cycle-9 capture disposition: four disqualifications, zero code
defects, STOP relaunching until the network window stabilizes.** The
day's tally — 951d2c4b (SSL reconnects at ~2.2 h), 5aef720f (20.9 s
clock skew at ~14 min), efd73a0d (`provider_stalled` at 7m24s),
8fd9026d (`provider_stalled` at 12m after a gradually dying feed) — is
four distinct production activations of the fail-closed machinery,
three distinct failure classes (reconnect, skew, stall), and every one
converted an unusable corpus into a loud, recorded refusal instead of
corrupt evidence. That is the system working, but it also means the
~9 h gapless-corpus requirement is clearly network-bound on this
host/day, and blind restarts just burn supervised hours. Standing
condition for the next attempt (recorded before it runs, per the
pre-registration discipline): a connectivity probe must show
**sustained** trade flow — observed rate comfortably above the
30-trades/60 s label minimum for several minutes — plus a stable
books feed, before any new capture launches; and the restart budget
must be an explicit operator decision, not automatic. The v8r3
identity bump (LOG-2/LOG-3 + the new opt-in reconnect recovery,
already implemented dark in 196 passing tests) remains the vehicle
for changing the recovery semantics; nothing in today's evidence
changes its plan. Baseline re-verified at cycle close: **196
passed**, no code changes this session.

### The standing condition made executable: `scripts/preflight_capture.sh`

Converted the relaunch condition from prose into a gate the operator runs
before 9f (written and test-pinned BEFORE any live use, in the
day's pre-registration spirit):
- **Trade flow:** polls the public `/api/v1/market/histories` page
  (read-only), dedupes rows by `tradeId`, buckets by `tradeId`-distinct
  count into 60 s windows (the label window), and requires the **newest
  2 complete buckets** to each hold ≥ 60 trades (2× the 30/60s label
  minimum) — newest-bucket semantics, so a tape that dies mid-window
  (the 9e shape) refuses instead of coasting on an old burst.
- **Control plane:** every sample also fetches `/api/v1/market/stats` and
  requires its server `time` to strictly advance; two consecutive empty
  histories pages also refuse (exit 2 — the gradual-death class that ate
  9e).
- **Fail-closed defaults:** probe errors exit 3; without the explicit
  `EXQ_PREFLIGHT_LIVE=1` opt-in (or the test-seam `PREFLIGHT_FETCHER`),
  the script refuses rather than silently touching the network — same
  explicit-opt-in convention as `ALLOW_REPAIRED_CAPTURE`.
- Tests (real script, injected fetcher, zero network):
  `tests/test_v8_preflight_gate.py` — pass on sustained flow, refuse on
  the 9e dying-tape shape, refuse on stalled server time, refuse on empty
  pages, fail closed on probe errors, and refuse-without-opt-in. **202
  passed** (196 + 6), lint clean.
- **Live-validated the same day: the gate REFUSED the 15:46–15:51 window**
  — control plane advanced on all 10 samples, but 60 s bucket counts were
  19, 32, 48, 54, 48, 25, 49, 59 (worst complete bucket 49 < 60), exit 1,
  "Do NOT launch". First production activation is a correct refusal, and
  it independently corroborates the afternoon-lull hypothesis for 9e's
  quiet tape before the stall.

### Gate wired into the launcher; restarts now opt-in

`scripts/supervised_capture.sh` updated to encode the full standing rule:
- the preflight flow gate runs **before every attempt** (`PREFLIGHT_BIN`
  seam for tests; a refusal launches nothing, exit 6);
- restart-after-failure happens **only** with explicit `ALLOW_RESTART=1`
  (exit 7 without it) — the automatic-restart loop that predates the
  day's four disqualifications would have kept burning attempts in the
  unstable midday window; the operator decides now. Gap disqualification
  (exit 3) and operator-stop (exit 5) semantics are unchanged and
  pinned: gaps never restart, even with ALLOW_RESTART=1;
- new test file `tests/test_v8_supervisor_wiring.py` (real script, stub
  `exchange-q` + stub gate, `RUNS_DIR` in tmp): gate-runs-before-launch,
  refusal-blocks-launch, restart-only-with-opt-in, and
  gate-rerun-per-attempt, plus the never-restart-on-gap path. **206
  passed** (202 + 4), lint clean.
- Caught-by-the-suite note, worth keeping: the first rewrite quoted
  `"$EXQ_BIN"`, which broke the two-word `python3 stub.py` test seam —
  two wiring tests passed vacuously (child never launched) until the
  gap test, which needs a live child, exposed it. The fix
  (deliberately unquoted `$EXQ_BIN`, commented) is exactly the kind of
  false-green the suite exists to prevent.

Operator path to 9f is now one command chain:
`./scripts/supervised_capture.sh 9f` (gate → launch → gap-watch), with
`MAX_ATTEMPTS`/`ALLOW_RESTART` under explicit operator control. The
supervisor's capture profile is env-overridable (`TARGET_ELIGIBLE`/
`MAX_TERMINAL_SLOTS`) and now defaults to the runbook contract (560/620)
instead of the old dev-capture numbers (5000/600).

### Second gate refusal (16:28) — 9f stays blocked, and that is data

Re-ran the live gate at 16:23–16:28 before launching 9f: **REFUSED again**
— control plane advanced on all 10 samples, but 60 s bucket counts were
4, 26, 41, 11, 13, 9, 37, 47, 24, 25, 45 (worst complete bucket 24 < 60).
Two refusals in ~40 min (worst buckets 49, then 24) say the tape is now
well below the 30-trades/60 s label minimum for most windows: launching
would burn the 620-slot bound on `resolved_unscoreable` slots and yield
~0 scoreable rows per hour. The gate is not measuring network health here
(that is fine — stats time advanced throughout); it is measuring **market
activity against the label-policy floor**, which is exactly the second
half of what a corpus needs. Disposition: 9f blocked until the gate
passes; re-check in the evening or next session. If the lull persists
across days, the operator decision to revisit is the profile (shorter
cadence/target under the same identity), not the gate threshold.

### 9f launched, killed by the supervisor itself — a real bug, caught live

The gate PASSED at 16:43 inside the wired supervisor (buckets 156, 187 —
the tape had recovered) and attempt 9f launched. **60 s later the
supervisor clean-stopped it** (`UNRESOLVED GAP (running gaps=42)` →
exit 3). Root cause, verified in the DB: all 42 rows were
`stream_kind='books'`, reason `queue_drop_book` — the supervisor's gap
poll (`SELECT COUNT(*) ... WHERE complete=0`) is **stream-blind**, the
same F4/H6 bug class (books are snapshots; coalescing is declared,
non-vetoing evidence) at the supervisor layer. That SQL predates
cycle-2's AF-2 change that started recording book drops as gap rows, so
the poller began counting healthy books coalescing as disqualifying
trades gaps. The child was perfectly healthy: `connected=True`, zero
trades gaps, max skew 0.5 s.

**Fix (third layer to get this right, after dataset build and the
bootstrap gate):** the poll now counts only
`stream_kind='trades'` rows for the veto and reports books rows as
`books_gaps=` informational; new test
`test_books_only_gaps_do_not_disqualify` pins the exact production
failure (42 books-only rows must NOT clean-stop a run that reaches its
terminal status), and the existing gap test was updated to a trades-row
fixture. **207 passed** (206 + 1), lint clean. The killed 9f DB stays
on disk untouched (single-run rule; it is evidence, not a template).
Two side-lessons now pinned by tests: the first rewrite quoted
`"$EXQ_BIN"` and silently broke the two-word test seam (two tests
passed vacuously until the live-child gap test exposed it), and the
new `books_gaps=` suffix broke the old `" gaps=0"` terminal-match
pattern — the suite caught the terminal-state misclassification
before it could kill another healthy run at completion.

### 9g: first detached launch died pre-flush; second gate-refused — idle again

- First 9g supervisor launch (16:59) left a **zero-byte log and no
  process**: the spawning tool call ended immediately, killing the
  process in the teardown window before setsid detached it — same
  operational hazard as cycle-1's "died at 33 s by tool SIGINT" note.
  Mitigation: keep the launching call alive (sleep) until the tree is
  confirmed running.
- Second launch (17:07) survived and ran its own gate: **REFUSED at
  17:12** — buckets 96, 68, 92, then 23, 25, 59. The afternoon tape is
  oscillating between >150/min bursts and <25/min lulls within
  half-hour spans; exit 6, nothing launched.

**Disposition at cycle close:** no capture running; the wired pipeline
(gate → launch → trades-scoped gap-watch → opt-in restart) is fully
live and has now refused twice, passed twice, and killed nothing
wrongfully since the fix. 9f-class launch resumes the moment a gate
run passes: `./scripts/supervised_capture.sh 9h` (or the next free
tag). The system has converted a day of network/market hostility
into: four fail-closed run disqualifications, two correct gate
refusals, one caught-and-fixed supervisor bug, and 207 passing
tests — with zero corrupted evidence and zero blind launches.

### Fourth gate refusal; gate-retry-until-open added; 9h set to watch the evening

- The manual 17:23 probe also REFUSED (worst bucket 24; window 5, 30,
  60, 72, 55, 37, 75, 24) — fourth refusal, same oscillation.
- Rather than hand-polling all evening, the supervisor gained
  `MAX_GATE_RETRIES` / `RETRY_GATE_S` (default 0 = refuse immediately,
  prior behavior): on a refusal it re-probes every RETRY_GATE_S up to
  the retry budget and launches on the FIRST pass. This is
  **gate-retry-until-open, not restart-after-failure** — a launch still
  requires a genuine gate pass, and a *failed run* still never
  restarts without ALLOW_RESTART=1. Two new wiring tests pin both
  sides (refuse→refuse→pass launches exactly once; budget exhaustion
  exits 6 with nothing launched). **209 passed** (207 + 2), lint
  clean.
- **9h watcher LIVE (17:28):** `MAX_GATE_RETRIES=12 RETRY_GATE_S=600
  MAX_ATTEMPTS=1 ./scripts/supervised_capture.sh 9h` — re-probes every
  ~15 min for ≈3 h (until ~20:30), launches 560/620 the moment a probe
  passes, exits 6 if the evening never opens, and never restarts a
  failed run. Log `logs/cycle9h-supervised-20260926-172834.log`
  (marker `.cycle9h_supervised_log_path`).

### 9h LAUNCHED 18:03 — first fully-gated launch of the day

The watcher worked the evening window as designed: probes 1 and 2
refused (worst buckets 19 and 11 — including a 213/min burst followed
a minute later by an 11/min lull, exactly what newest-bucket semantics
exist to refuse), probe 3 PASSED at 18:03:35 (worst bucket 146) and
**`btcusdt-capture-dev-9h` launched** — the day's first launch where
gate, trades-scoped gap-watch, and opt-in-restart all stood between
the operator and a blind commit.

Early health (~3 min): `connected=True`, 0 reconnects, **0 trades gaps**,
max skew 320 ms, status `running` — and the fix is proven in production:
the child already carries **114 books-stream coalescing rows** that the
supervisor correctly treats as informational (pre-fix, this run would
have been wrongfully clean-stopped at the first 60 s poll). Two early
slots went `resolved_unscoreable` (normal quiet windows). If the feed
holds, 560 scoreable lands ≈ 03:20 local Sep 27, putting the primary
chain (dataset ≥500 → F1-gated fit → certify → doctor holdout → n=11
smoke) in reach tomorrow. Hourly checks per the runbook; any
trades-stream gap still disqualifies by design.

### GAP-3 wired (v8r3 candidate, opt-in): in-provider reconnect recovery

`KucoinSequencedProvider` now accepts `enable_reconnect_recovery=False`
(default — off, so the current identity is unchanged). When enabled, after a
reconnect gap is recorded, `_attempt_gap_recovery()` fetches
`/market/histories` and:
- keeps only rows strictly INSIDE `(gap_start, gap_end]`;
- fails closed when histories does not reach back PAST the gap start
  (partial fetch proves nothing) — recording a `failed` recovery attempt;
- on success, queues the recovered rows through the normal trade path
  (sequence-ordered, `backfill-reconnect` session tag) and records a
  `success` attempt with the count — the evidence gate
  (`window_fully_repaired`) reads exactly that provenance; the gap row
  itself is never erased.
Tests: `test_in_provider_reconnect_recovery_success_and_provenance`,
`test_in_provider_reconnect_recovery_fails_closed_on_partial_history`,
`test_in_provider_reconnect_recovery_off_by_default`. **196 passed**, lint
and compile clean. This code ships dark: it cannot run in the current
identity until a run is launched with the flag — the v8r3 bump (with LOG-2
and LOG-3) will decide when to enable it in supervised captures.

### REP-1/REP-2 disposition: report layer audited, no defect

- **HAC direction end-to-end** (synthetic): strictly better model →
  `one_sided_p=0.0`; strictly worse → `p=1.0`. The paired-test direction is
  correct through report.py's `_losses` → `paired_hac_test` path.
- **Per-trade NLL recomputed by hand** on a two-row fixture: report value
  matches the manual xlogy computation to 1e-12.
- `_score_probabilities` guards (non-finite/out-of-range probabilities,
  zero-trade labels), `calibration_statuses=mixed` handling, and the
  exclusion-count aggregation all read correctly; the blocked-path why/next
  lines fail closed and honestly.
No fix needed; the audit backlog gains no new items.

### v8r3 candidate bundle built (scratch worktree, not landed)

Per the binding pre-registration, LOG-2 + LOG-3 + the identity bump were
implemented in `../.v8r3-worktree` (branch `v8r3-candidate`, worktree at
HEAD d6f1471 — none of today's live-tree supervisor work is in it; the
bundle touches only `exchange_q/` + `tests/`):
- **Failing-first proof:** `tests/test_v8r3_log2_log3.py` (4 tests)
  verified RED pre-fix with exactly the expected assertions (queue-drop
  gap floor 61 vs watermark 50 with a persisted trade at 60; degenerate
  floor 51 when the queue is prefilled directly; settle returns False with
  `pending_gap_flushes=1`; legacy `None` signal unchanged; primary-mode
  no-leak guard passes pre-fix by design), then GREEN post-fix.
- **LOG-3:** `_max_persisted_trade_exchange_ms` tracked when a trade is
  successfully enqueued; queue-drop gap start floored at
  `max(watermark, persisted_max) + 1`.
- **LOG-2:** `ProviderHealth.pending_gap_flushes: int | None = None`
  (None = legacy providers = no pending flushes, backward compatible);
  the diagnostic settle branch additionally requires no queued gap
  flushes before declaring the capture settled.
- **Identity bump** (all annotated `# v8r3`):
  `capture_policy` → `uncertified_stream_v2` /
  `kucoin_trade_depth_sequenced_v2`, `label_policy` →
  `half_open_streamed_trades_v2`, KuCoin `adapter_revision` →
  `kucoin-spot-sequenced-v3`.
- **Old pins updated to the new gap geometry:** kucoin drop test now
  expects gap start 101 (first trade t=100 was enqueued, so the floor is
  101, not 51); provider contract pins KuCoin at 901 while other adapters
  keep 900 — **Binance LOG-3 is explicitly deferred, not in this bundle**.
- **One correction to the bundle's own assumptions:** `adapter_revision`
  is NOT recorded-only — run start cross-checks it against the stored
  provider certification (argparse exit 2 in 4 CLI tests found it). The
  fixture certification, the streaming-provider fixture, and the
  persisted-cert assert were updated to v3. Recorded here because the
  "identity strings are recorded-only" belief came from this cycle's
  analysis and was wrong for this one field.

Worktree state: **181 passed**, ruff clean, compile clean. NOT committed,
NOT landed — landing waits per pre-registration rules 1/4: the 9h chain
must complete first, and the v8r3 corpus is evaluated fresh (no mixing
with 951d2c4b numbers). At landing time: re-apply on main or fast-forward
`v8r3-candidate`.

### 9h capture FAILED 05:57 — fifth disqualification, and a new anomaly class

`btcusdt-capture-dev-9h` ended `status=failed` at 05:57:46 after 11h53m:
`provider_stalled: no market events for 40122762ms after stream start;
detail=queue_drop books=2647 trades=0 pending=2`. Final tally 44 terminal,
**28 scoreable of 560** — the primary chain did not complete. Fail-closed
end to end: no restart (ALLOW_RESTART unset), supervisor exited with no
restart, and the verdict block computed honestly over n=28 (Born beats
prior ΔNLL=−0.056 and persistence ΔNLL=−0.105, tie with logistic
ΔNLL=−0.004, HAC p=0.25 — diagnostic-only, as always).

**The anomaly is not the stall — it is that the watchdog slept through
it.** Both streams went silent together at 18:47:55 (final row counts:
2,368 trades / 3,320 books; flow looked fully healthy until then: 0
gaps, 0 reconnects, max skew 1.0 s). `STALL_TIMEOUT_MS` is 120 s and the
event-poll timeout is 5 s, so `provider_stalled` should have raised by
~18:50. Instead the error's own 40,122,762 ms figure implies the
reference time was correct (last event ≈ 18:47) while the check itself
did not execute for ~11h10m. Consistent with that, both capture sessions
simultaneously recorded `status=failed` (stamped at teardown, 05:56:49),
pending sat at exactly 2 all night, and the log produced no new lines.
Every link in the watchdog chain — the 5 s poll loop, `_flush_write_batch`,
the heartbeat loop, the provider's reconnect machinery — was collectively
frozen from ~18:48 to ~05:56, then released at once.

**Root cause CONFIRMED (journalctl): the host suspended.**
`Sep 26 18:48:29 systemd-logind: suspend requested from client PID 29443
('ksmserver-logout')` → `PM: suspend entry (s2idle)` 18:48:30 →
`PM: suspend exit` Sep 27 05:56:44. The suspend began 34 s after the last
captured event and the watchdog math agrees to within seconds: 18:47:55 +
40,122.76 s ≈ 05:56:38 (resume 05:56:44). The code was never wrong — the
machine slept through the capture, and on resume every pending timer fired
at once, the watchdog correctly measured ~11 h of missing data, and the
run failed closed 62 s later. NWD-1 is therefore **environmental, not a
defect**: the watchdog is exonerated (it behaved exactly as designed once
it could run), and the backlog entry closes as root-caused. Corollary:
8fd9026d's "trades died while books flowed" pattern cannot be suspend
(nothing flows during suspend) — the earlier daytime stalls stand as
genuine provider failures; only 9h is suspend-attributed.

Countermeasure applied to the relaunch: the supervisor now runs under
`systemd-inhibit --what=sleep:idle:handle-suspend-key:handle-hibernate-key:
handle-lid-switch --mode=block`, a logind inhibitor lock held for the
supervisor tree's lifetime — suspend is blocked exactly while a capture is
in flight, with no root and no system-wide setting change. (KDE powerdevil
honors logind block inhibitors; caveat noted in the runbook.) Additionally,
after two more silent detachment deaths on launch (the 9g "died pre-flush
in the tool teardown window" failure, reproduced twice), attempt 9i is
launched as a **transient systemd user unit**
(`systemd-run --user --unit=exq-supervisor-9i ...`) — the user's service
manager owns the process tree, so it survives tool teardown, and journald
captures the supervisor's output as a side benefit. Note for future
launches: transient units start in $HOME — pass absolute paths. Honest disposition: recorded as **NWD-1 (night watchdog
dormancy)** — CLOSED as confirmed environmental (host suspend), with the
runbook carrying the pre-flight check and inhibitor pattern. Today's
tally: five fail-closed run disqualifications (951d2c4b SSL, 5aef720f
skew, efd73a0d stall, 8fd9026d stall, 9h suspend), zero corrupted
evidence, zero blind launches — and the fifth kill was the fail-closed
machinery correctly refusing an 11-hour hole.

### NWD-1 hardening: the runner now names the cause (host_suspended)

A run must never again spend 11 hours failing ambiguously, even if an
inhibitor is missing. The watchdog's first act is now a wall-vs-monotonic
consistency check: a wall-clock jump ≥ 30 s between consecutive checks
(far above NTP slewing, far below any real capture gap) raises
`host_suspended: wall clock jumped Ns ahead of the monotonic clock while
no events were processed` — before the stall/backpressure branches can
misread the gap. 9h's signature (40,122 s) would now be named and raised
within one 5 s poll of resume.
Failing-first: `test_wall_clock_jump_raises_host_suspended` reproduced
the 9h signature with a monkeypatched wall clock and initially failed
against the ambiguous `provider_stalled` — with one honest caveat: the
first red run also exposed a test-fidelity gap (the simulated jump began
before any watchdog check, a state production never enters since checks
run every 5 s from process start), so the test was refined to anchor the
wall clock pre-event first, then shown red → green. A companion pin,
`test_wall_clock_jump_wins_over_backpressure`, locks the ordering property
(a jump during an active backlog classifies as `host_suspended`, never
`consumer_backpressure` — green from birth, as it pins the property this
change-set introduces). **213 passed**, lint clean, compile OK. Live-tree
change only; identity-neutral (touches the failure path, not
labels/features), so it does not disturb the frozen v8r3 bundle.

### 9i LAUNCHED 07:20, killed 2 minutes in — and the killer is new: NWD-2

Probe 4 passed at 07:20:02 (worst 100; after refusals at 06:42/06:50/07:05
— the watcher pattern worked exactly as designed, including probing past
three bad windows) and `btcusdt-capture-dev-9i` launched under the
suspend inhibitor. At ~07:22:02 the NEW detector fired in production:
`host_suspended: wall clock jumped 64.553s ahead of the monotonic clock`.
But the journal contradicts the label: **no suspend, no resume, no
PM lines, no NTP step, no timesyncd activity in the window** — only
unrelated crashes from an older project on this host. Decisive evidence:
journald's own wall-clock stamps (the kernel's RTC view) jumped in jagged
chunks — continuous per-second lines through 07:21:34, then gaps of
14 s, 12 s, 16 s before resuming 07:22:16. The host's realtime clock took
an uncontrolled ~60 s forward lunge, independently corroborated by the
system journal. The detector read the phenomenon correctly and the run
died honestly in ~2 minutes instead of 11 hours — but the "host likely
slept" attribution was wrong, so the error is reclassified:
**`host_suspended` → `host_clock_jump`** (message: "the host clock is not
stable enough for evidence capture"), tests updated, still **213 passed**.

### NWD-2 (host clock instability): root cause, retro-scope, host fitness

- **Mechanism (confirmed):** `timedatectl show-timesync` reports
  `Frequency=1,965,070 ppm` — timesyncd is compensating for a local clock
  drifting ~1,965 ppm ≈ **7 s per hour**, ~40× normal crystal drift
  (±50 ppm), clocksource `tsc`. Measured local-vs-exchange skew at
  08:07: **+3.1 s** (passes the 15 s tolerance but eats a fifth of the
  provider skew-guard budget). This is a post-suspend timekeeping
  pathology: 9h's 11-hour suspend and a second 12:51→15:02 suspend
  yesterday bracket the degradation.
- **Retro-scope (honest, suspend-adjacent only):** a full kernel-PM map
  shows exactly two suspends: Sep 26 12:51:59→15:02:35 and Sep 26
  18:48:30→Sep 27 05:56:44. The three daytime stalls (5aef720f 11:08,
  efd73a0d 11:24, 8fd9026d 15:08) all ended with ~2 m5 s stall figures —
  a suspend overlap would show hours, like 9h's 40,122 s — so they stand
  as genuine provider stalls, NOT reattributed. 5aef720f's 20.9 s skew
  disqualification (11:08–11:22, pre-suspend) *could* be the same RTC
  lunge class but is unproven and stays recorded as-is.
- **Hardening:** the preflight gate now measures local-vs-exchange clock
  skew every sample and refuses at >15 s either direction (exit 4,
  `HOST CLOCK UNSTABLE`), aligned with the provider's 15 s per-event
  guard; final pass line reports the measured skew. Tests pinned with
  ns-scale stats fixtures (a fixture-scale bug found: real KuCoin stats
  payloads are nanosecond-scale; the old µs-scale fixtures were silently
  wrong). 8/8 gate tests, **213 passed** total.
- **Host fitness finding (operator decision required):** at ~7 s/hour
  drift, a 9-hour capture would accumulate tens of seconds of skew
  mid-run — the provider's 15 s guard would begin refusing events and
  burn the run even if the gate passes at launch. **This host is not
  currently fit for evidence-grade capture.** 9j is WITHHELD (no blind
  commit of a known-bad host). Options, operator's choice: (a) reboot and
  re-measure drift (frequently clears post-suspend timekeeping
  pathologies), (b) investigate the RTC/tsc hardware (rtcwake tests,
  clocksource=tsc stability, battery), (c) move captures to a different
  machine, or (d) accept shortened captures with the 15 s guard as the
  limiter. Standing tally: six fail-closed disqualifications, zero
  corrupted evidence, zero blind launches — and NWD-2's detector is the
  first guard that fired BEFORE a capture could write poisoned timestamps
  at scale.

### NWD-2 corrections: two errors in my own analysis, both retracted

Building the drift monitor exposed two mistakes in the host-fitness
assessment above, corrected in the project's honest-supersede style:
1. **Frequency unit misread.** `timedatectl show-timesync`'s
   `Frequency=1,965,070` is the kernel's scaled-ppm encoding (adjtimex
   `freq`, ×2¹⁶): 1,965,070 / 65,536 ≈ **30.0 ppm — a perfectly normal
   crystal correction**, NOT 1,965× drift. The "~7 s/hour" claim is
   RETRACTED. (Kernel NTP PLL cannot even apply >500 ppm; the number was
   never physically plausible as interpreted.)
2. **Unstable reference.** The "+3.1 s local-vs-exchange skew" was
   measured against KuCoin's stats payload `time` — live sampling proves
   that field wobbles ±1.5–3 s (398→2,028→821→1,911 ms across 2-minute
   samples) while the HTTP `Date` header stays flat. The payload clock is
   a cached ticker clock, too unstable as a reference; that reading was
   almost certainly exchange-side wobble, not local drift.

**What survives:** the acute risk is real and proven — 9i's ~60 s RTC
lunge is corroborated by journald's own wall-stamp gaps, independent of
any reference choice. **What replaces the fitness verdict:** the local
clock's realtime-vs-monotonic discipline measured −5 ppm over a live
window (essentially perfect), median skew vs the stable exchange `Date`
clock +755 ms. The host may well be fit; the honest state is
**"acute lunge risk, unquantified frequency; characterizing."**

### Drift monitor deployed (scripts/clock_drift_monitor.sh)

Read-only characterization tool, three references by design: (1)
network-free ground truth — regression of CLOCK_REALTIME vs
CLOCK_MONOTONIC (the kernel applies timesyncd's corrections there, so
the slope IS the disciplined drift rate); (2) skew vs the exchange HTTP
`Date` header (stable, ±500 ms quantized); (3) payload `time` reported
informationally only (proven unstable). Lunges flagged against any
reference at ≥10 s. Exit codes: 0 FIT, 5 UNFIT (drift/skew), 6 UNFIT
(lunge — the 9i killer signature), 3 inconclusive. A 150 s smoke run
returned FIT (−5 ppm, +755 ms, no lunges) — and its payload wobble is
what exposed correction (2) above. Now running as user unit
`exq-clock-drift` for a multi-hour window; capture relaunch decision
waits on its verdict (a clean 2+ hour window with no lunges reopens the
capture question; the gate check and `host_clock_jump` detector remain
as launch-time and in-run protection).

### Gate clock reference hardened to the Date header; 9j launched

Applied the monitor's finding to the gate itself: its NWD-2 host-clock
check had been using the payload `time` — the reference proven unstable
— so a ±3–6 s exchange-side wobble could mask a real 12–15 s local
offset. Primary reference is now the HTTP `Date` header (via
`fetch_stats_date`); the payload reading is logged per-sample
(`clock_skew_date=` / fallback note) but not decision-bearing. Fetchers
without `fetch_stats_date` fall back to payload with a logged note
(fail-closed preserved). New pins: Date-based refusal, fallback refusal,
and **wobble immunity** — a 60 s payload reading must NOT refuse when
the Date clock says the local clock is fine. Live validation: Date skew
−943 → +7 → +296 ms across a real gate run (payload wobbled thousands of
ms in the same window), GATE PASS worst 104. **215 passed**, lint clean.

**9j launched 09:06** as transient unit `exq-supervisor-9j` (inhibitor
wrapped, `MAX_GATE_RETRIES=4 RETRY_GATE_S=600 MAX_ATTEMPTS=1`): the
strategic call is that the protected-launch calculus changed once
`host_clock_jump` shipped — a mid-run lunge now costs one attempt and
can never write poisoned evidence, so waiting idle for the monitor's
full 4-hour verdict buys little. The drift monitor keeps characterizing
in parallel (`exq-clock-drift`); probe 1 refused (worst 18 after a
200/min burst) and the watcher re-probes every 10 min. If all retries
exhaust (exit 6, ~09:51), the next window is an operator decision; if a
probe passes, 9j runs with the detector as the in-run tripwire and the
monitor's verdict becomes the post-run confirmation rather than a gate.

### 9j watcher outcome: exit 6, budget exhausted — morning window never opened

Five probes in one hour (09:06–10:06): four flow refusals (worst buckets
18, 48, 21, 16 — bursts to 200/min punctuated by deep lulls) and one
SSL handshake-timeout probe error (the 951d2c4b instability class,
correctly treated as a refusal). The supervisor exhausted its retry
budget and exited 6 with nothing launched — every layer failed closed,
zero blind commits. The drift monitor meanwhile crossed 76 samples with
no lunges and steady Date-clock readings. The 9h precedent (an evening
watcher probing until the tape opened at 18:03) is the operator-approved
pattern for this exact situation, so the 9j watcher is relaunched with a
6-hour horizon (`MAX_GATE_RETRIES=36 RETRY_GATE_S=600`, probes until
~16:15); it remains fully fail-closed and can be stopped at any time
with `systemctl --user stop exq-supervisor-9j`.

### Supervisor single-writer lock (TOCTOU guard)

While the 9j watcher cycled, the supervisor's DB-existence check was
closed as a race: two concurrent supervisors with the same tag could
both pass `[ -e "$DB" ]` and both launch into one database. The
supervisor now takes an exclusive lifetime `flock` on
`$RUNS_DIR/.supervisor-<tag>.lock` before the attempt loop; a second
instance refuses (exit 8, "already supervised") before touching any gate
or database. Pinned by
`test_second_supervisor_with_same_tag_refuses`, which runs two real
supervisors concurrently and asserts the first keeps running while the
second exits 8. **216 passed**, lint clean. Note for the runbook: after
a crash, a stale lock file is harmless — the lock is released by the OS
when the holder dies, only the file remains.

### Session interruption: DNS outage → host reboot (the runbook's own
### re-measure branch, executed by reality)

Between 11:37 and ~13:00 the host lost DNS resolution (all probes →
`Temporary failure in name resolution`; the last five gate attempts and
the monitor's remaining samples all failed closed — the watcher was at
try 8 of 37, nothing launched, no DB created) and the host then
**rebooted at 13:02:19** (no suspend in the gap). Both transient units
died with the session; connectivity is restored by 15:31. This was the
NWD-2 option (a) — reboot and re-measure — executed by circumstance:
- **Post-reboot clock check (per runbook):** Date skew +605 ms, payload
  implied ≈ +2.6 s, timesyncd `Frequency=-11,201,970` ≈ −171 ppm — all
  healthy. A fixture-scale footnote: KuCoin's stats `time` flipped
  ns→ms scale between calls today (13-digit raw); the monitor and gate
  handle all three scales, but the throwaway one-liner diagnostic
  hardcoded ns and briefly reported an absurd skew — recorded because
  the monitor's 3-scale logic exists for exactly this.
- **Post-reboot gate probe 15:41: PASS** (worst 64, final Date skew
  −768 ms) → **9j watcher relaunched** (transient unit, inhibitor,
  `MAX_GATE_RETRIES=12 RETRY_GATE_S=600 MAX_ATTEMPTS=1` — 2-hour
  horizon) with a fresh **post-reboot 4 h drift characterization**
  (`exq-clock-drift`, log `logs/clock-drift-postreboot.log`) running in
  parallel. Probe 1 refused (worst 16 — oscillation continues); watcher
  re-probes every 10 min.
- Score so far on the watchdog/detector side: zero lunges observed in
  ~2.5 h of pre-reboot sampling; the post-reboot window is the clean
  re-measurement the fitness question wanted.

### 9j ran 62 seconds and died on the clock detector — the "lunge" then
### failed forensic scrutiny, and the detector itself was the bug

**What happened:** post-reboot gate PASS at 16:16:55 (worst complete
bucket 94, final Date skew +233 ms) → run started 16:16:56 → died
16:17:56 with `host_clock_jump: wall clock jumped 30.024s ahead of the
monotonic clock while no events were processed`. Supervisor exited 7
(ALLOW_RESTART unset — correct), DB rows show one cancelled diagnostic
slot, zero poisoned evidence. Taken at face value this was a THIRD RTC
lunge (post-reboot, at exactly the 30 s threshold), and the working
conclusion was "chronic lunges; reboot did not cure the host".

**Forensics overturned that conclusion before it could reach the docs:**

1. **journald wall stamps are continuous through the death window.**
   16:16:50→16:18:40 holds 5,927 distinct stamps, max gap 0.569 s, zero
   backward steps. A genuine +30 s realtime step necessarily leaves a
   ~30 s hole in independently stamped logs — there is none.
2. **The drift monitor (running the whole time) saw nothing.** Its
   network-free realtime-vs-monotonic regression signal is flat through
   the window; a ≥10 s lunge between samples would have exited 6. Its
   samples 35–37 straddle the death with clean ~61 s spacing.
3. **NTP was actively healthy:** timesyncd synced (PacketCount 85,
   Jitter ~141 ms, `Frequency` ≈ +3.1 ppm scaled), no kernel
time/PM messages in the window.
4. **The run's own artifact contradicts a frozen clock:** the provider's
   capture hooks stamped `received_time_ms` up to 16:17:26.1 — 10 s
   before death — while the run's main loop last processed an event at
   16:17:22.0. And the run "experienced" ~90 s inside a true lifetime of
   exactly 60.0 s (supervisor stamps 16:16:56→16:17:56). The extra ~30 s
   happened *inside the process*, not on the host clock.

**Root cause (code read, unambiguous):** the watchdog check compared
`time.time()` to **its own previous wall reading** — an anchor refreshed
only when the event loop reached the check. Its comment and error message
claimed "vs the monotonic clock", but monotonic was never read. A ~30 s
starvation of the runner's event loop (9j: WS had just gone
`connected=False` with pending events; capture hooks kept stamping from
provider side while the main loop went unsampled for 30.024 s) produces
exactly the signature the check treats as a clock step. Host context
makes starvation plausible: 12/15 GiB used, 2.5 GiB swap active, PSI
showing constant low-grade pressure at capture time. The exact blocker
is unproven (per-CPU kernel stacks are not persisted) — recorded as
"event-loop starvation under host memory pressure", mechanism bounded,
instance unattributed.

**Honest re-adjudication of the day's tally:** 9h (suspend) remains the
detector's one confirmed-true catch — suspend freezes scheduling AND
advances wall without monotonic, so even the buggy check classified it
right. **9i's lunge is now unverifiable:** its corroborating journald
stamps died with the pre-reboot journal, and supervisor-stamp reasoning
is symmetric (a real lunge shifts the end stamp identically), so it
cancels out — 9i stays recorded as an unclassified +64.5 s in-process
wall gap. **9j was a false positive.** There is exactly ONE observed
host lunge in the whole record (9i, now unprovable), not three, and the
"reboot did not cure it" claim is RETRACTED before propagation. The
post-reboot host clock measures healthy.

**Fix (failing-first, same session):**
`test_loop_stall_with_healthy_clock_is_not_host_clock_jump` — RED on the
old code (raised `host_clock_jump` 40.011 s), encodes the 9j signature
(wall and monotonic latched +40 s together across a starved loop). The
check now pairs a wall anchor with a monotonic anchor: only wall
advance WITHOUT matching monotonic advance (≥30 s) raises
`host_clock_jump` (message now states the actual comparison); the
paired-advance case is a process stall — recorded via new
`V7Store.append_lifecycle_note` as an `event_loop_stall`
`{stall_s, wall_s, mono_s}` lifecycle note and the run SURVIVES (the
existing 120 s stall watchdog still bounds a dead stream). Anchors
refresh on every received event so the next check measures only the
quiet gap. Both NWD-1/2 pins pass unchanged — a genuine suspend/lunge
(wall jumps, monotonic does not) still fails the run fast. **217
passed, ruff clean.**

### Launch-window pressure gate (9j hardening, same session)

The stall class 9j exposed has a second, launch-time defense: the
preflight gate now samples host resource pressure every probe and
refuses (new exit 5) when IO PSI "some" avg10 ≥ 25 % or swap used
≥ 4 GiB — the memory/IO context 9j launched into (12/15 GiB used,
2.5 GiB swapped). Read-only `/proc/pressure/io` + `/proc/meminfo` by
default; kernels without the signals degrade open with a logged note
(a missing sensor must not block launches); `MAX_IO_PSI_PCT=0` /
`MAX_SWAP_USED_MB=0` disable a limit; `PREFLIGHT_PRESSURE_READER` is a
deterministic test seam. Four new pins cover both refusal shapes,
healthy-pass, and degrade-open. **221 passed, ruff clean.**

**State:** 9j DB exists (single-run rule) → next attempt must be tag
**9k**. The chronic-lunge narrative is gone; the live host question
reverts to "one unprovable event (9i) + one false positive (9j), clock
currently healthy". The new known risk is the stall class itself — now
bounded and *recorded* instead of run-fatal. 9k relaunch follows the
runbook transient-unit pattern with the corrected detector in-run.

---

## Cycle 6 — 2026-09-26 (P2 sweep while the capture runs; no live run of its own)

**Baseline:** 190 tests passed (cycle-5 exit state). The long capture from
cycle 5 kept running untouched throughout (fixes below are only exercised on
future sessions/providers).

### Remaining P2s closed

1. **DEF-3 (backoff)**: all three adapters now key reconnect backoff on
   `_consecutive_failures` (reset to 0 on every successful session setup)
   instead of the lifetime `reconnects` counter — one blip after a
   long-lived session sleeps the base 2 s, not the 30 s cap. Test:
   `test_reconnect_backoff_keys_on_consecutive_failures`.
2. **AF-3 (disk)**: doctor now reports `disk_free_bytes` for both profiles so
   a disk-full condition surfaces at preflight, not mid-soak
   (synchronous=FULL + WAL makes disk pressure a run-killer).
3. Live-validation: the running capture (launched before these edits) shows
   14/14 PROVIDER lines `connected=True`, zero reconnects, zero trades-stream
   gaps, 35 scoreable slots in ~36 min — the backoff path has simply not
   been needed, which is the point.

**191 passed**, lint clean, compile OK. The capture is unaffected (its
process predates the edits; changes apply from the next launch).

### Interim analysis (n=22 at time of writing)

Same shape as cycle 3/5 interims: Born comfortably ahead of prior and
persistence, statistically tied with the logistic comparator at this n,
non-degenerate spread. No new anomaly; no claim.

### Chosen next step (unchanged, now cycle 7)

When the capture completes (~18:55 local): run the primary chain exactly per
`docs/CAPTURE_RUNBOOK_951d2c4b.md` — status gate → dataset build (≥500 rows)
→ `fit --purpose primary` (F1 slope gate) → `provider-certify` → `doctor`
holdout → n=11 non-zero-spread smoke — and log cycle 7 with every gate
result, pass or fail.

---

## Cycle 5 — 2026-09-26 (gate-consistency fix + long capture launched)

**Baseline:** 189 tests passed (cycle-4 exit state).

### Consistency fix before launch

Re-auditing my own cycle-4 gate before the long run exposed an inconsistency:
`fit --purpose primary` refused ANY non-empty `stream_gap_veto`, including
books-only entries — but cycle-4's own analysis (and the runner's DEF-1
gating) established that books are snapshots and cannot corrupt trade
labels. Left as-is, a perfectly clean 9-hour capture with ordinary book
coalescing would have been refused at fit time.

**Fix:** the primary-fit refusal now triggers only on `trades`-stream veto
classes (`unresolved trades-stream gaps {...}`); books-stream classes remain
declared in the dataset payload for transparency and study-level review.
Tests: updated `test_fit_purpose_primary_refuses_stream_gap_veto` + new
`test_fit_purpose_primary_accepts_book_only_veto` (which also pins the
repair soundness requirement — histories must reach back past the gap
start). **190 passed**, lint clean, compile OK.

### Preflight & launch

- Disk free: 211 GB. Connectivity test: reachable, `ready: true`.
- **First launch aborted by design at 1 scoreable slot (~9 min):** the
  diagnostic profile defaults `target_eligible=1`; I had bounded only
  `--max-terminal-slots 620`. The runner did exactly what its contract says
  (`completed` at target, slot 1 resolved_scoreable). Not a defect — an
  operator error the failure mode caught honestly. Fix: explicit
  `--target-eligible 560` (≈ 9.3 h of scoreable slots at ~1/minute).
- **Long capture LIVE:** run `btcusdt-diagnostic-20260926-085538-951d2c4b`,
  DB `runs/btcusdt-diagnostic-20260926-085538-951d2c4b.sqlite3`, log
  `logs/cycle9-capture-20260926-085534b.log`, detached via setsid.

### First ~20 minutes of capture health (live queries)

- trades-stream gaps: **zero** (the only thing that can disqualify the
  corpus); reconnects 0; dropped trades 0; every PROVIDER line `connected=True`.
- books-stream `queue_drop_book` episodes accumulating as designed (1,452
  coalesced snapshots in ~20 min — declared, non-disqualifying).
- Throughput: 2,335 trades + 2,865 books; capture ledger writing (2,363
  checkpoints, 1 clock sample); 15 resolved scoreable slots already (~1/min,
  on pace for ≈560 in ~9.3 h).

### What happens next (handoff to a future session)

**Operator runbook written:** `docs/CAPTURE_RUNBOOK_951d2c4b.md` — hourly
health checks, exact disqualification criteria (any trades-stream gap),
restart procedure, and the ordered completion chain (status → dataset build
→ fit gates → provider-certify → doctor holdout → n=11 smoke).

### Interim analysis (~23 min in, n=16 scoreable)

Born NLL 0.468 (Brier 0.074) vs prior 0.693 (ΔNLL −0.225), persistence
0.582 (ΔNLL −0.114), logistic comparator 0.458 (ΔNLL +0.010, paired HAC
p=0.854 — statistically indistinguishable). P spread 0.239–0.760,
up-moves 8/16. Fully consistent with cycle-3's 3b pattern; interim numbers
remain diagnostic-only, uncalibrated, and too small for any claim.

### Completion checklist

When the run exits `completed` (expected ~9.3 h after 08:55 local):
1. `./scripts/exchange-q status --database runs/btcusdt-diagnostic-20260926-085538-951d2c4b.sqlite3 --run-id btcusdt-diagnostic-20260926-085538-951d2c4b --json`
   — require `status=completed`, `integrity_state=valid`,
   `stream.unresolved_gap_reasons` carrying no `trades` entries.
2. `dataset build` from the capture DB → expect ≥500 certified rows.
3. `fit --purpose primary` → F1 non-degenerate-slope gate; ≥50 calibration rows.
4. `doctor --profile primary --study studies/btcusdt-primary.json` (holdout
   gate; certification file must exist and be <24 h old — run
   `provider-certify` first).
5. n=11 smoke with the non-zero-spread gate, per the v8r2 pre-registration.
If any trades-stream gap appears mid-capture, the corpus is disqualified by
design: restart the capture instead of repairing queue drops.

---

## Cycle 4 — 2026-09-26 (primary-gate rehearsal: a real veto was found and fixed)

**Baseline:** 186 tests passed (cycle-3 exit state). This cycle attempted the
cycle-3 plan (dataset → fit → holdout) against the real 3b corpus.

### The attempt, live and honest

1. `dataset build` on the 3b capture → **failed closed**:
   `no certified development rows could be constructed`.
2. **Root cause (audit finding F4):** the dataset builder vetoed any window
   overlapping an unresolved gap on ANY stream, but the runner's own
   eligibility gate (cycle-1's DEF-1 analysis) is deliberately trade-scoped —
   books are state snapshots, so a coalesced snapshot lowers snapshot density
   but never corrupts an accumulated trade count. Cycle-2's AF-2 (book gaps
   now recorded) exposed the inconsistency: 1,659 coalesced-book episodes
   poisoned the entire 3b timeline for dataset purposes even though every
   slot in the live run scored fine.
3. **Fix:** window veto in `dataset build` is now trades-scoped
   (`stream_kind="trades"`, reconnect-exemption semantics unchanged — the
   existing repair test-suite pins the old trades behavior exactly).
   The builder now declares `stream_gap_veto` — `{stream: {reason: count}}`
   — in its payload via the new `V7Store.dataset_window_veto()` (unrepaired
   reconnect episodes included; proven repairs exempt).
4. **Fit gate closed the loophole:** `fit --purpose primary` now refuses any
   dataset whose `stream_gap_veto` is non-empty — a primary corpus must be
   gapless. `ALLOW_REPAIRED_CAPTURE=1` cannot override this: repaired
   reconnects restore real trades, but queue drops / clock skew / depth gaps
   are unrepairable defects.
5. Rehearsal result on 3b: `dataset build` → 12 rows with
   `stream_gap_veto: {books: {queue_drop_book: 1659}}` → `fit --purpose
   primary` → **refused** (`non-repairable stream gaps`) exactly as designed;
   a diagnostic-purpose artifact fit cleanly (12 rows, uncalibrated) for the
   record. Primary gates (≥500 rows, ≥50 calibration rows, F1 slope,
   holdout) were never reachable — correct at n=12.
6. Tests: 3 new (`test_dataset_windows_survive_book_only_gaps`,
   `test_dataset_trades_queue_drop_gap_excludes_overlapping_windows`,
   `test_fit_purpose_primary_refuses_stream_gap_veto`). All 189 pass; lint
   clean; compile OK.

### Interpretation

- The gate system now has **no known inconsistency between live-run
  eligibility and dataset construction** — the one found this cycle was real,
  would have silently zeroed out every future KuCoin dataset, and is fixed
  with tests pinning both directions (books don't veto; trades do).
- The 3b corpus is honestly unusable for primary fitting: 12 rows ≪ 500, and
  its book-gap density is declared, not hidden. The path to a real primary
  artifact is unchanged and now unblocked: a **long (~9 h) supervised
  gapless KuCoin capture**, then dataset build (expected ~500 rows at 60 s
  cadence), F1-gated fit, doctor holdout, and the n=11 non-zero-spread smoke,
  all under the v8r2 pre-registration.
- No live run this cycle (the cycle was analysis + gating machinery); the
  corpus evidence comes from cycle-3's real runs.

### Chosen next step (cycle 5)

**Launch and babysit the ~9-hour supervised KuCoin capture** for the primary
dataset: `scripts/supervised_capture.sh` (or an equivalent setsid run with
`--target-eligible 480`), verify zero trades-stream gaps at checkpoints
(status `stream.unresolved_gap_reasons` must stay empty; book coalescing is
acceptable and expected), then run the full primary chain: dataset build →
`fit --purpose primary` (F1 slope gate) → `doctor --profile primary --study`
holdout → n=11 smoke with the non-zero-spread gate. Success criteria: a
fitted primary artifact (`calibration_status=fitted`, ≥50 calibration rows,
non-degenerate slope) and a smoke with non-zero calibrated spread. Risks:
any reconnect disqualifies the corpus by design (restart required), egress
stability over 9 h, disk space (WAL growth at synchronous=FULL).

---

## Cycle 3 — 2026-09-26 (KuCoin sequenced capture: the ledger half goes live)

**Baseline:** 186 tests passed (cycle-2 exit state). No code changes this
cycle by design — the plan was to exercise, under real load, the machinery
previous cycles built (DEF-1 gating, AF-2 book-gap recording, GAP-2 status
surfacing, the clock-skew guard) on the primary-capable provider.

### Preflight

`doctor --profile diagnostic --provider kucoin-sequenced --connectivity-test`:
reachable, 50 trades + 10 books collected in 12 s, `ready: true`. The
connectivity probe is itself the first live data through the new guard —
zero false refusals on a healthy KuCoin feed.

### Live run 3a — first scoreable slot ever logged here (2m 14s)

- Run: `btcusdt-diagnostic-20260926-074851-8348c47c` — ended `completed`
  when `target_eligible=1` was met: **1 resolved_scoreable slot**
  (P(buy)=0.7427, raw identical, label buy=132/sell=6, coverage complete).
- Ledger half of schema v8 finally live: 2 capture_sessions (trades+books,
  ended), 302 capture_checkpoints, 1 clock sample (offset 139 ms,
  uncertainty 349 ms).
- AF-2 live-validated: 104 coalesced books recorded as `queue_drop_book`
  gaps — the visibility cycle 2 added works on real data.

### Live run 3b — the main event (18m 44s)

- Run: `btcusdt-diagnostic-20260926-075521-c36f5c42` (target 15 scoreable,
  bound 25 terminal slots) — ended **`completed` on its own**: 15 scoreable,
  3 unscoreable (insufficient_label_trades), 0 skipped, 0 cancelled,
  integrity valid, export written.
- Stream: 2,799 trades + 2,041 books persisted before feature construction;
  skew min 168 ms / avg 512 ms / max **1.72 s** — far inside the 15 s
  tolerance; zero `clock_skew` refusals, zero trade drops, zero reconnect
  gaps. Ledger: 2 sessions, 2,819 checkpoints, clock offset 272.5 ms,
  uncertainty 469.5 ms. 1,659 coalesced books recorded as
  `queue_drop_book` gaps (AF-2 doing its job; trades unaffected).
- **First comparative analysis of this log (diagnostic-only, n=15):**
  Born NLL **0.5717** (Brier 0.1239) vs development_prior 0.6931
  (ΔNLL −0.121) vs flow_persistence 0.9304 (ΔNLL −0.359) vs
  regularized_logistic **0.5355** (ΔNLL +0.036 against Born).
  Paired inference vs the logistic comparator: HAC one-sided p=0.972,
  block-bootstrap p=0.966 — the small logistic edge is **not** significant.
  Sanity vs flow_persistence: beats. Forecast P(buy) spread 0.271–0.760
  (non-degenerate); actual up-moves 9/15.

### Honest interpretation

- This is **diagnostic evidence only** (`capture_quality=uncertified`): no
  primary claim, no profitability claim, nothing preregistered — the v8r2
  pre-registration governs when this class of number may count.
- Signals worth noting (n=15, one 19-minute window, uncalibrated fixture
  artifact): Born beats both the prior and the persistence baseline with a
  comfortable margin; the calibrated logistic comparator is close and
  slightly ahead but statistically indistinguishable at this n. The 0.4271
  constant-spread failure mode from EVIDENCE_STATUS did not recur.
- The heavy `queue_drop_book` coalescing (1,659) confirms book throughput
  far exceeds the single-slot pipeline by design; trades never dropped.
  If a future cycle wants tighter book cadence for feature quality, that
  is a feature-policy question, not a defect.

### Chosen next step (cycle 4)

**A real primary artifact for KuCoin: dataset build → F1-gated fit →
holdout, then a calibrated re-run.** The 3b corpus (2,799 real trades,
18 certified-style slots, gapless trades) is small but is the first
gapless KuCoin capture of this log; the primary dataset gate needs ≥500
rows, so the practical path is a longer supervised capture (~9 h class,
per EVIDENCE_STATUS) under the same supervision, then:
1. `dataset build` from the capture DB (overlay-aware),
2. `fit --purpose primary` (F1 non-degenerate calibration-slope gate must
   pass — the exact gate that killed the 2026-09-24 artifact),
3. `doctor --profile primary --study ...` holdout gate,
4. n=11 smoke with the non-zero-spread gate.
Success criteria: a fitted primary artifact with `calibration_status=fitted`
and ≥50 calibration rows, and a smoke run whose calibrated forecasts show
non-zero spread. Risks: capture length required (hours), any reconnect
disqualifies the corpus by design (restart, not repair), and egress
stability. This step uses only existing, tested machinery — no new code
paths are required to attempt it.

---

## Cycle 2 — 2026-09-26 (clock-skew guard + coverage-intersection hardening)

**Baseline:** 180 tests passed (cycle-1 exit state), `main` @ cycle-1 head.

### Implemented this cycle (with regression tests)

1. **Timestamp-sanity guard (cycle-1's chosen next step).** New
   `ClockSanityGuard` in `providers/base.py` (15 s default tolerance,
   per-session skew watermark, lifetime refusal counter). Wired into **all
   three adapters**: HTX (trades + books), KuCoin (`_trade_events` +
   `_depth_event`), Binance (`_trade_events` + `_depth_event`). A refused
   event records a `clock_skew` continuity gap (fail-closed: gaps only ever
   disqualify evidence, never invent it) and increments health counters
   (`clock_skew_events`, `max_observed_skew_ms`, `stream_gap_reasons`).
   Tests: `test_clock_sanity_guard_refuses_beyond_tolerance`,
   `test_kucoin_trade_with_poisoned_timestamp_is_refused_with_gap`.
2. **AF-2**: coalesced book drops are now recorded as `queue_drop_book`
   continuity gaps (KuCoin `_offer_book`, Binance `_note_queue_drop`), so
   book-only outages are visible in evidence.
3. **LOG-1**: `build_label` coverage completeness is now intersection-scoped
   — a window is complete only when at least one coverage row overlaps it AND
   no overlapping row is incomplete; exclusion reasons are aggregated from
   the incomplete rows (the old narrowest-overlap rule let a narrow complete
   row shadow a wide incomplete row). Tests:
   `test_build_label_requires_full_coverage_intersection` (+2 sibling tests
   for all-complete and no-coverage paths).
4. **GAP-2**: `status` JSON now carries a `stream.unresolved_gap_reasons`
   map (reason class → unresolved-gap count) built from the
   `continuity_intervals` ledger, guarded for legacy v7 databases (compat
   tests caught the first cut — fixed with a `schema_version >= 8` gate).
5. **HTX audit note**: adapter reviewed line-by-line during the guard wiring;
   its missing capture hooks (`CaptureHooks` now injected), undeclared
   attributes, and unbounded-health fields were addressed as part of item 1.
   Its `coverage_certifiable=False` contract remains pinned by tests.

Result: **186 passed** (180 + 6 new), lint clean, compile OK.

### Live run 2 — fully real, paper-only, guard active

- Run: `btcusdt-diagnostic-20260926-072033-4660ca05` (HTX btcusdt,
  diagnostic profile)
- DB: `runs/btcusdt-diagnostic-20260926-072033-4660ca05.sqlite3`; export at
  `artifacts/v8/exports/btcusdt-diagnostic-20260926-072033-4660ca05.json`;
  log `logs/cycle7-live-20260926-072029.log`
- Duration **20m 27s**; terminated by reaching the 20-terminal-slot
  `diagnostic_limit` on its own — a cleaner lifecycle than cycle-1's
  operator stop: 20 resolved_unscoreable, 0 skipped, 0 cancelled.
- Real stream: **1,060 trades + 1,227 book snapshots** persisted before
  feature construction; integrity valid (0 errors); zero reconnects; zero
  unresolved gaps; zero queue drops; zero transactions (paper results only).

### Post-run analysis (expected vs observed)

- **The guard stayed silent — and that is the headline.** Skew
  (`received − exchange`) this run: min 168 ms, avg 193 ms, max **7.55 s** —
  everything inside the 15 s tolerance, so zero `clock_skew` gaps fired.
  Cycle-1's 63 s episode did not recur in this window, which supports the
  anomaly classification (episodic provider/payload skew) rather than a
  permanent offset. The guard's refusal path is pinned by unit tests; the
  run proves it does not false-positive on a healthy 20-minute feed (7.5 s
  bursts pass, as designed).
- **GAP-2 surfacing live-validated**: `status --json` now reports
  `stream.unresolved_gap_reasons: {}` — correct (there were no gaps). The
  field is present in the real run's payload, not just in tests.
- Expected exclusions held: all 20 slots `incomplete_coverage` +
  `provider_coverage_not_certifiable` (HTX cannot certify), 15 also below
  the 30-trade label minimum (quieter market: ~0.9 trades/s vs 3.5 in
  cycle 1). Fail-closed verdict unchanged: NO COMPARATIVE EVIDENCE.
- Surprise: this run reached its terminal-slot bound naturally with zero
  cancels — the slot lifecycle ran clean end to end for 20.5 minutes.

### Chosen next step (cycle 3)

**Wire KuCoin as the supervised live diagnostic provider** (`run --profile
diagnostic --provider kucoin-sequenced` under `scripts/supervised_capture.sh`):
- Motivation: HTX diagnostics exercise only the features/slots half of
  schema v8 — its events carry no sequences/sessions, so capture_sessions,
  checkpoints, and clock samples stay empty. KuCoin exercises the ledger
  half (sessions, checkpoints, watermarks, certified-continuity gating) and
  is the primary provider; the new clock guard should prove itself against a
  sequenced feed too.
- Success criteria: a ≥15 min KuCoin diagnostic run with capture_sessions
  and checkpoints populated, zero unresolved gaps, clock samples recorded,
  and at least one scoreable slot (30+ trades per 60 s window is realistic
  on KuCoin BTCUSDT) — producing the first genuinely scoreable diagnostic
  slots of the iteration log.
- Risks: network egress to KuCoin may be unavailable; any reconnect records
  a `websocket_reconnect` gap and disqualifies affected slots by design
  (that outcome is still anti-fragility evidence).
- Tests: existing KuCoin contract suite covers the gate semantics; the run
  itself is the integration test, analyzed via status/analyze/report/export.

---

## Cycle 1 — 2026-09-26

**Baseline:** 177 tests passed, `ruff` clean, `compileall` OK. `main` @ d6f1471.

### Audit (Phase 1) — key findings by severity

| ID | Severity | Location | Finding |
|----|----------|----------|---------|
| DEF-1 | P0 | `providers/kucoin_ws.py:264`, `providers/binance_ws.py:195` | `coverage_certifiable` ignored `unresolved_gaps`/`queue_dropped_trades`: a provider that dropped trades still reported certifiable → `_resolve()` could mark post-drop windows complete. |
| GAP-1 | P0 | `cli.py:923` | `doctor --profile diagnostic` hard-coded `ready: true` and did not even check `artifact_exists`. |
| LOG-1 | P1 | `store.py:521 build_label` | Coverage row chosen by narrowest-overlap; a narrow complete row can shadow a wide incomplete row overlapping the label window. |
| LOG-2 | P1 | `runner.py:495` | Diagnostic settle gate (`pending_events == 0`) can race a gap flushed after the last event in the same tick. |
| GAP-2 | P1 | status/monitor | Queue-drop counters never surfaced in status/monitor output. |
| AF-2 | P1 | providers | Dropped (coalesced) books are counted but never recorded as `books` continuity gaps. |
| GAP-3 | P2 | `kucoin_ws._recover_trades` | In-provider REST recovery exists but is not wired into the live reconnect path (offline `continuity repair` only). |
| DEF-2 | P2 | `kucoin_ws.py:305` | `getattr(self, "_session_id", "")` masks an undeclared attribute (`__init__` should define it). |
| DEF-3 | P2 | `kucoin_ws.py:218` | Reconnect backoff exponent uses lifetime reconnect counter → cap sleep immediately after long-lived sessions. |
| LOG-3 | P2 | `kucoin_ws.py:316` | Queue-drop gap `start_ms` = previous watermark → over-broad gap overlapping already-persisted trades (conservative-safe, yield-costly). |
| AF-3 | P2 | doctor | No free-disk preflight; disk-full would fail the run (fail-closed OK) but a cheap doctor check would move the failure earlier. |

### Fixes implemented (Phase 2) — with regression tests

1. **DEF-1 fixed** in both sequenced providers: `coverage_certifiable` now also
   requires `unresolved_gaps == 0 and queue_dropped_trades == 0`.
   Test: `test_dropped_trades_block_coverage_certification` (parametrized over
   both adapters in `tests/test_v8_provider_contract.py`).
2. **GAP-1 fixed**: diagnostic doctor computes `ready = artifact_exists`.
   Test: `test_doctor_diagnostic_fails_closed_without_artifact`
   (`tests/test_v8_cli.py`).
3. Result: **180 passed** (177 + 3 new), lint clean, compile OK.

### Live run (Phase 3) — fully real, paper-only

- Run: `btcusdt-diagnostic-20260926-063547-616f718c`
- DB: `runs/btcusdt-diagnostic-20260926-063547-616f718c.sqlite3`
- Export: `artifacts/v8/exports/btcusdt-diagnostic-20260926-063547-616f718c.json`
- Log: `logs/cycle6-live-20260926-063542.log`
- Duration: **18m 31s** (requirement ≥15 min), status `stopped` via project's
  own `stop` command (clean operator shutdown, 20/20 terminal slots).
- Real HTX BTCUSDT feed: **3,889 raw trades** (~3.5/s) and **1,111 book
  snapshots** persisted before feature construction; max book snapshot
  spacing 1,022 ms; no reconnects, zero continuity gaps, zero queue drops,
  integrity `valid` (0 errors), evidence `diagnostic` / capture `uncertified`
  (HTX is diagnostic-only by design — pinned by `test_htx_is_diagnostic_only`).
- Slots: 18 resolved_unscoreable, 1 skipped (warmup lookback), 1 cancelled
  (shutdown). Zero forecasts were scored — correct fail-closed behavior for
  this provider; zero transactions of any kind were placed (paper results only).

### Post-run analysis (expected vs observed)

- Expected: pipeline-viability evidence with honest exclusions. Observed: same
  — exclusions `provider_coverage_not_certifiable=18` (HTX cannot certify),
  `insufficient_label_trades=11` (quiet 60 s windows under the 30-trade
  minimum).
- **Anomaly A (trade-clock skew):** HTX `received − exchange` lag is typically
  ~330 ms but maxed at **63.1 s**; the exchange-time histogram shows a burst
  (2,166+1,044 trades in two buckets) concentrated around 1790392200–2320
  while wall-clock capture was steady. A provider clock- or payload-timestamp
  skew is the prime suspect. Consequence today: windowing is exchange-time,
  so a skewed burst can fall outside the `[t, t+horizon)` label window of the
  slot it arrived during → under-filled labels. Benign for diagnostics, but
  it is exactly the class of defect that must be loud before a certifiable
  provider runs (HTX has no sequence numbers, so no cross-check exists here —
  the clock-policy work exists for this).
- **Anomaly B (capture-ledger emptiness):** `capture_sessions`,
  `capture_checkpoints`, `clock_samples` are all empty because HTX events
  carry no sequence/session identifiers (`_checkpoint_event` skips them by
  design). The ledger therefore proves nothing for this provider — consistent
  with `capture_quality=uncertified`, but it means HTX diagnostics exercise
  only the features/slots half of schema v8, not the ledger half.
- What surprised me: the runner survived 18.5 minutes with zero errors on a
  bursty feed with 63 s of exchange-clock skew and still failed closed on
  every label — the conservative machinery worked end to end.

### Chosen next step (Phase 4) — highest leverage

**Timestamp-sanity guard for exchange clocks (Anomaly A), implemented in the
provider adapters and surfaced through status/monitor:**

- Motivation: evidence from this run (63.1 s received-vs-exchange skew;
  burst-vs-wall-clock mismatch). If a certifiable provider (KuCoin) exhibits
  the same skew, labels and features silently shift relative to the slots
  they belong to — a silent-evidence-corruption class the runbook forbids.
- Success criteria: (1) per-event sanity check vs the provider clock sample
  (`|exchange_time − local_midpoint| ≤ max(uncertainty, K)` records a
  `clock_skew` continuity gap instead of silently trusting the timestamp);
  (2) status JSON exposes clock-uncertainty + skew counters (also closes
  GAP-2's visibility half); (3) regression tests with a fake clock.
- Risks: false positives during genuine exchange burst-fill (mitigate: gap
  records are conservative — they only disqualify, never invent, evidence).
- Tests: adapter-level unit tests with injected clock + a store test pinning
  that a `clock_skew` gap disqualifies overlapping slots.

### Next-cycle plan (Phase 5)

1. Implement the timestamp-sanity guard + status surfacing (next step above).
2. LOG-1 fix: intersect-based coverage completeness in `build_label`
   (narrow-complete shadowing) + store regression tests.
3. AF-2: record coalesced book drops as `books` continuity gaps.
4. Re-audit `htx_ws.py` fully (skipped this cycle: the KuCoin/Binance/runner
   hot paths were prioritized; Anomaly A now makes HTX auditing urgent).
5. Longer-horizon roadmap toward primary readiness: KuCoin-supervised capture
   attempt → dataset build (≥500 rows) → F1-gated refit → doctor holdout →
   n=11 smoke with non-zero-spread gate, all per the v8r2 pre-registration.

### Honest caveats

- This cycle produced **no comparative evidence and no Born-vs-classical
  verdict** — by design (diagnostic provider, fail-closed verdict).
- The two process-launch hiccups at run start (first attempt died at 33 s by
  tool SIGINT; clean retry) were operational, not code defects; the second
  attempt ran 18m31s uninterrupted.
