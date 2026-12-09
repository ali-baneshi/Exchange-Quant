# Evidence Status

## Verified snapshot — December 9, 2026

The tracked [September 24 primary smoke export](../artifacts/v8/exports/btcusdt-primary-20260924-101557-2e7bc49c.json)
contains five scoreable slots and 482 labeled trades, with recorded integrity
`valid` and evidence `scoreable`. Recomputing the tracked rows gives Born NLL
0.6838, logistic 0.7673, development prior 0.6934, and persistence 1.0263.
These five observations do **not** establish superiority or calibration. The
historical artifact's slope is about `1.46e-7`; its forecasts are effectively
constant, each rounding to 0.4271. Earlier text saying they were *exactly* equal
is rounded shorthand, not an assertion of bit-for-bit equality.

The [bundled primary artifact](../artifacts/v8/btcusdt-born.json) fails the
current `doctor` minimum slope of `1e-4`. The
[bundled development dataset](../datasets/btcusdt-development.json) contains
500 rows but lacks the current `stream_gap_veto` provenance declaration and is
refused for a new primary fit. The
[tracked KuCoin certification](../certifications/kucoin-btcusdt.json) was
issued in September 2026 and is now older than the 24-hour freshness limit.
These are historical inputs, not a ready-to-run primary study. A short primary
`run` does not itself enforce every `doctor` artifact gate, so do not bypass
preflight and infer readiness from startup alone.

The dated entries below are retained as historical observations, not live
process status. References to in-flight captures, current artifacts, old test
counts, and operator procedures describe their respective dates. In particular,
the older 2026-07-31 SQLite database is not tracked in a clean checkout, so its
historical report cannot be independently reconstructed from this repository
alone. For current implementation limits and the narrower meaning of export,
see the [audit](IMPLEMENTATION_EVIDENCE.md) and [runbook](RUNBOOK.md).

## Historical record — August 1, 2026

Exchange-Q now has a schema-v8 primary comparative corpus, but **no proven Born
superiority** on the pre-fix artifact.

## Latest powered soak (historical)

Run `btcusdt-primary-20260731-123411-03adade7` (target_eligible=360):

- wall-clock ≈ 8.5h, status=`failed` near the end (`provider_stalled` while the
  consumer queue was full — later diagnosed as consumer backpressure + silent
  trade drops)
- scoreable n=329 / 506 terminal slots
- integrity valid; capture marked certified at the time
- Born lost to all baselines on proper scores (flow_persistence best)
- calibration on that artifact was `uncalibrated` (14-row fit)

That run is comparative evidence that the previous primary artifact was not
competitive. It is **not** a clean training corpus for future fits because trade
queue drops were not recorded as continuity gaps in that revision.

## Current artifact gate (post-fix)

- development dataset rebuilt with ≥500 certified rows
- primary artifact must be `purpose=primary`, `calibration_status=fitted`,
  with ≥50 calibration rows
- `doctor --profile primary` (and six-hour runs) require a holdout gate where
  Born NLL beats `development_prior` and `flow_persistence`
- primary soaks are foreground-only; systemd units are forbidden by the runbook

Passing unit tests establish software invariants, not trading profitability.

## Update — September 24, 2026 (capture-integrity cycle)

No new primary evidence yet; this entry records integrity work and one live
smoke with an honest caveat.

**Cycle-1 live smoke** (`btcusdt-primary-20260924-101557-2e7bc49c`, n=5
scoreable, integrity valid, zero drops): Born NLL 0.6838 beat the logistic
comparator (0.7673), prior (0.6934), and persistence (1.0263); HAC p=0.051,
bootstrap p=0.0145. **Caveat that governs interpretation:** the frozen
artifact's calibration slope was degenerate (1.46e-07), so all five
calibrated forecasts were exactly 0.4271 — spread 0.0. The "win" is a
constant-prior effect, not model discrimination. That artifact is retired.

**Diagnosis:** the degenerate slope was a calibration-split artifact — over
the full 500-row development corpus the frozen parameters give healthy
behavior (raw-probability std 0.059, full-corpus Platt slope 0.862). An F1
gate (`PRIMARY_MIN_CALIBRATION_SLOPE = 1e-4` on the calibration split) now
makes this failure loud at fit time. The refit decision tree (including a
possible v8r2 calibration-procedure bump) is pre-registered in
`code_audit_v2/2026-09-24_v8r2_preregistration.md`, written before any v8
number exists.

**Capture-integrity hardening since this file was last updated:**

- trade queue drops are recorded as unresolved `queue_drop_trade` gaps
  (KuCoin and Binance), ending the silent-drop class that corrupted the
  2026-07-31 soak's corpus;
- reconnect episodes coalesce to one evidence row per outage (validated by
  replaying the real v6 gap rows: 5 rows → the true 2 outages);
- the stream watchdog (F2) fired correctly in production on 2026-09-24
  (`provider_stalled`, run v6) and the run failed closed as designed;
- two same-day KuCoin continuity events (v6 failure, v7 disqualifying gap)
  led to a supervised auto-restart wrapper and the standing rule that any
  unresolved gap disqualifies a capture corpus, no matter how far it ran.

**Awaiting:** the artifact-grade v8 capture (~9h, gapless so far) to feed
the ≥500-row dataset gate, the F1-gated refit, and the first genuinely
calibrated smoke (non-zero spread required vs the 0.4271 yardstick). Until
that completes, the evidence picture is unchanged: **no proven Born
superiority.**

## Update — September 25, 2026 (repair tooling + gate hardening cycle)

Still no new primary evidence: the corpus attempt is the story. **v8 was
disqualified at 17:48 on 2026-09-24** by a single 42.4s reconnect episode
(14:17:20–14:18:02 UTC) — the supervisor clean-stopped it ~3s after the
reconnect completed, exactly as designed, and the v6 post-mortem's
coalescing fix was validated in production (1 evidence row vs v6's 5 for
the same outage class). Three failed captures (v6/v7/v8) have each been
converted into permanent hardening; none reached the 600-slot corpus.

**New since the last entry — the repair evidence path now exists and is
live-validated:**

- Offline `continuity repair` recovers proven reconnect gaps into a
  read-only overlay (soundness: the histories response must reach back
  past the gap start; partial fetches fail closed). Its first live
  exercise against the v8 database **correctly refused** the ~11h-stale
  gap — and in doing so exposed two latent bugs (unbound REST callable;
  ns-scale REST timestamps) that the fail-closed coverage test caught
  before either could corrupt evidence.
- The dataset builder's overlay view deduplicates base/overlay overlap by
  trade PK (late-delivered trades exist in both tables); an end-to-end
  test pins exact label counts through the full gap → repair → dataset
  chain.
- `bootstrap-pipeline.sh` stage 1 now enforces the design's H6: captures
  with uncovered continuity gaps are refused, and repaired corpora require
  the explicit `ALLOW_REPAIRED_CAPTURE=1` opt-in with manifest
  provenance. All gate paths are exercised live and pinned by tests that
  run the real script.

**Current attempt:** `btcusdt-capture-dev-v9` under supervision, running
since 04:58:58 local with 0 gaps / 0 drops. On completion
(`diagnostic_limit`, exit 0): re-certify → bootstrap (≥500-row gate, F1
slope gate, doctor holdout) → n=11 smoke with the **non-zero-spread
gate** — the first decision point that can change the evidence picture.
The v8r2 pre-registration (H-A/H-B/H-C) governs every branch after that.
Until the smoke shows calibrated spread on a gapless corpus, the standing
verdict holds: **no proven Born superiority; the 2026-07-31 artifact
remains retired.**

## Update — September 26, 2026 (gating hardening cycle + in-flight corpus)

No primary evidence yet. This entry records gate work and one long capture
still in flight.

**Gate/visibility hardening (all test-pinned, 192 tests passing):**

- `coverage_certifiable` now fails closed on dropped trades or unresolved
  gaps (provider health), and `build_label` coverage completeness is
  intersection-scoped — a narrow complete row can no longer shadow a wide
  incomplete one;
- a timestamp-sanity guard refuses poisoned exchange clocks (cycle-1 live
  evidence: 63 s received-vs-exchange skew on HTX) into `clock_skew`
  continuity gaps in all three adapters; zero false refusals across ~2 h of
  live KuCoin runs (max observed skew 1.7 s vs 15 s tolerance);
- `dataset build` window exclusion is trades-scoped (books are snapshots,
  not counters) and every dataset now declares `stream_gap_veto`; the
  primary fit refuses any unresolved trades-stream gap class outright —
  `ALLOW_REPAIRED_CAPTURE` cannot bypass it;
- operators can see the guard: `status` JSON carries
  `stream.unresolved_gap_reasons`, the live dashboard/log line carries
  skew counters, and `doctor` reports free disk before multi-hour soaks.

**In-flight corpus (diagnostic capture, supervised):**
`btcusdt-diagnostic-20260926-085538-951d2c4b` (KuCoin btcusdt,
`--target-eligible 560` ≈ 9.3 h). At ~1.5 h: 91 scoreable slots, zero
reconnects, zero trades-stream gaps, zero dropped trades, max skew 1.7 s.
Interim verdict at n=48: Born NLL 0.5997 vs prior 0.6931 (ΔNLL −0.093) and
persistence 0.9786 (ΔNLL −0.379); logistic comparator 0.5931 (ΔNLL +0.007,
HAC p=0.853 — indistinguishable at this n); spread 0.24–0.76,
up-moves 24/48. **Interim numbers stay diagnostic-only, uncalibrated, and
non-preregistered** — the same numbers will be recomputed on the completed
corpus, and only the post-capture chain (dataset ≥500 rows → F1-gated fit →
certify → doctor holdout → n=11 non-zero-spread smoke) can change the
evidence picture under the v8r2 pre-registration.

## Update — September 26, 2026 (capture-disqualification day: four fail-closed kills, still no corpus)

No primary evidence yet — the story of the day is the fail-closed capture
machinery earning its keep. The supervised KuCoin corpus attempt went
through four disqualifications in ~7 h, every one a design-correct refusal,
none a code defect, none repaired or papered over:

| Run (suffix) | Class | Lifetime | Killing detail |
|---|---|---|---|
| 951d2c4b | `websocket_reconnect` ×2 | ~2.2 h / 130 scoreable | SSL handshake timeouts (the ~2 h session-uptime pattern) |
| 5aef720f | `clock_skew` ×2 | ~14 min | 20.9 s received-vs-exchange skew refused by the cycle-2 guard |
| efd73a0d | `provider_stalled` | 7m24s | no market events for 124.7 s; feed `connected=False` |
| 8fd9026d | `provider_stalled` | 12m | feed died gradually: trades ~0.15/s → 0 while books flowed; watchdog fired |

Each produced a loud, recorded refusal instead of silently corrupted
evidence — the exact contract the integrity cycles built. Operator
disposition (logged before the next attempt runs): relaunch only after a
connectivity probe shows **sustained** trade flow above the 30-trades/60 s
label minimum plus a stable books feed, with restarts as an explicit
operator decision. The ~9 h gapless-corpus requirement is network-bound on
this host/day, not code-bound.

Unchanged: the interim cycle-7 verdicts stay diagnostic-only; the primary
path remains dataset ≥500 rows → F1-gated fit → certify → doctor holdout →
n=11 non-zero-spread smoke under the v8r2 pre-registration. The v8r3
identity bump (LOG-2/LOG-3 plus the new opt-in in-provider reconnect
recovery) is implemented dark and test-pinned, awaiting a stable window to
generate its own fresh corpus. Baseline: 196 tests passing.

**Relaunch gate (added later the same day):** the standing condition above
is now executable — `scripts/preflight_capture.sh` measures sustained trade
flow (newest 2 complete 60 s buckets each ≥ 60 trades, 2× the label
minimum) plus an advancing control plane, fails closed on probe errors,
and refuses without an explicit `EXQ_PREFLIGHT_LIVE=1` opt-in. Test-pinned
by `tests/test_v8_preflight_gate.py` and
live-validated within the hour: it correctly **refused** the 15:46–15:51
midday window (worst complete bucket 49 < 60) — the first production
activation is a refusal, corroborating the lull that preceded 9e's stall.
The gate is wired into `scripts/supervised_capture.sh` (runs before every
attempt; restarts after a failed run require the explicit `ALLOW_RESTART=1`
opt-in — both pinned by `tests/test_v8_preflight_gate.py` and
`tests/test_v8_supervisor_wiring.py`; **206 tests passing** suite-wide).
The gate has refused three times (15:51: worst bucket 49; 16:28: 24;
17:12: 25) and passed twice (16:43, 16:59-supervisor) — the afternoon
tape oscillates between bursts >150 trades/min and lulls <25/min. The
16:43 pass launched 9f, which the supervisor's then stream-blind gap
poll wrongly clean-stopped 60 s in on books-only coalescing rows — the
F4/H6 trades-scoping bug class at the supervisor layer, found on the
wiring's first live exercise and fixed with a regression test (books
rows are informational `books_gaps=`, only trades-stream gaps veto;
207 tests passing). No capture is running; the wired pipeline refuses,
passes, and watches correctly. A fourth gate refusal (17:23, worst
bucket 24) led to adding bounded gate-retry-until-open to the
supervisor (`MAX_GATE_RETRIES`/`RETRY_GATE_S`, test-pinned; **209 tests
passing**). The 9h watcher refused twice more (17:33 worst 19, 17:48
worst 11 — the tape bursts to 213/min and lulls to 11/min within
minutes), **passed on probe 3 at 18:03 (worst 146) and launched
`btcusdt-capture-dev-9h`** — the first fully-gated launch of the day,
with the trades-scoped gap-watch already proven live (114 books
coalescing rows tolerated as informational; zero trades gaps). ETA for
the 560-row corpus ≈ 03:20 local Sep 27; only the post-capture chain
can change the evidence picture.

Operator runbook: `docs/CAPTURE_RUNBOOK_951d2c4b.md` (identity block now
points at the dead 8fd9026d attempt pending a 9f relaunch). Iteration
history: `ITERATION_LOG.md` (cycles 1–7, cycle-9 disposition entries
inline).

## Update — September 27, 2026 (fifth disqualification: 9h dormancy — the watchdog slept through an 11-hour stall)

No primary evidence. `btcusdt-capture-dev-9h` FAILED at 05:57:46 local
after 11h53m: `provider_stalled: no market events for 40122762ms`, final
tally **28/560 scoreable** (44 terminal, 15 `insufficient_label_trades`, 1
cancelled). Both KuCoin streams went silent together at 18:47:55 (2,368
trades / 3,320 books persisted; zero gaps, reconnects, or skew refusals
up to that point). The anomaly is not the stall but its detection: the
watchdog (120 s stall timeout on a 5 s poll) should have raised by ~18:50,
yet the error's own 40,122,762 ms figure implies the reference time was
correct while the check did not execute for ~11h10m — every link in the
runner loop (poll watchdog, flushes, heartbeats, reconnect machinery)
apparently froze at ~18:48 and released at once at ~05:56, when both
capture sessions flipped to `failed` and the run tore down. Pending sat
at exactly 2 all night; no restart (fail-closed); no corrupted evidence.
**Root cause CONFIRMED via journalctl: host suspend.** The system logged
`suspend requested from client PID 29443 ('ksmserver-logout')` at
18:48:29, entered s2idle at 18:48:30 — 34 s after the last captured
event — and exited suspend at 05:56:44. The watchdog math agrees to
within seconds (18:47:55 + 40,122.76 s ≈ 05:56:38): on resume every
pending timer fired at once, the watchdog correctly measured the ~11 h
missing-data window, and the run failed closed 62 s later. **NWD-1 is
closed as confirmed environmental — the watchdog is exonerated** (it
behaved exactly as designed once it could run). Corollary: 8fd9026d's
"trades died while books flowed" pattern cannot be suspend (nothing
flows during suspend), so the daytime stalls stand as genuine provider
failures; only 9h is suspend-attributed. Day total:
five fail-closed run disqualifications, zero corrupted evidence, zero
blind launches.

The n=28 verdict block (Born beats prior ΔNLL=−0.056 and persistence
ΔNLL=−0.105; tie with logistic ΔNLL=−0.004, HAC p=0.25) is diagnostic-only
and does not change the evidence picture. Countermeasure for all future
unattended captures: run the supervisor under `systemd-inhibit
--what=sleep` so the logind inhibitor lock blocks session-initiated
suspend for exactly the capture's lifetime (no root, no system-wide
change). The v8r3 candidate bundle
(LOG-2 + LOG-3 + identity bump; Binance LOG-3 explicitly deferred) is
built and green (**181 passed**, ruff clean) in the scratch worktree
`../.v8r3-worktree` (branch `v8r3-candidate`), uncommitted, landing
deferred per pre-registration rules 1/4 until a fresh corpus exists —
with one correction recorded: `adapter_revision` is NOT recorded-only,
it is cross-checked against the stored provider certification at run
start. Standing verdict unchanged: **no proven Born superiority; the
2026-07-31 artifact remains retired.**

The 9i relaunch is prepared: transient systemd user unit
`exq-supervisor-9i` with the supervisor wrapped in the suspend inhibitor
and gate-retry-until-open (`MAX_GATE_RETRIES=16 RETRY_GATE_S=600`, probes
every 10 min until ~09:20). The day's first gate pass (06:33, worst 110)
was wasted on two silent detachment deaths of the setsid launch — the 9g
tear-down-kill class, now fixed by the unit-based launch pattern recorded
in the runbook; the 06:42 re-probe refused (worst 43) and the watcher is
retrying.

**Update (morning, Sep 27): 9i launched 07:20 (probe 4 passed, worst 100)
and was killed 2 minutes in by a NEW root cause — NWD-2, host clock
instability.** The runner's new wall-vs-monotonic detector fired
(`wall clock jumped 64.553s`); journald's own timestamps corroborate an
uncontrolled ~60 s RTC lunge (jagged 14–16 s gaps in per-second journal
lines) with no suspend, no NTP step, and no timesyncd activity.
`timedatectl show-timesync` shows `Frequency=1,965,070 ppm` — the local
clock is drifting ~7 s/hour (~40× normal), a post-suspend timekeeping
pathology (two suspends: Sep 26 12:51→15:02 and 18:48→Sep 27 05:56).
The error class is finalized as `host_clock_jump` (reclassified from
`host_suspended`), with a preflight-gate host-clock check added (exit 4,
refuses when local-vs-exchange skew exceeds the provider's 15 s
tolerance; pinned by tests, **213 passing** suite-wide). The three
daytime stalls (5aef720f/efd73a0d/8fd9026d) are NOT reattributed — their
~2 m5 s stall figures rule out suspend overlap; only 9h is
suspend-proven. **Two initial host-fitness claims were subsequently
retracted on live evidence** (see ITERATION_LOG NWD-2 corrections): the
"~7 s/hour drift" was a unit misread of timesyncd's scaled Frequency
encoding (real value ≈ 30 ppm, normal), and the "+3.1 s skew" used
KuCoin's stats payload clock, proven to wobble ±1.5–3 s itself (the HTTP
`Date` header is the stable exchange reference). The local clock's
discipline measured −5 ppm (healthy) over a live window. **Standing
state: acute RTC-lunge risk (proven, the 9i killer), chronic drift NOT
established;** a drift monitor (`scripts/clock_drift_monitor.sh`, user
unit `exq-clock-drift`) is characterizing the host, and the capture
relaunch decision waits on a clean multi-hour window — with the gate's
15 s host-clock check and the runner's `host_clock_jump` detector as
launch-time and in-run protection either way. The relaunch decision was
subsequently taken: **9j launched 09:06 Sep 27** under the new protected-
launch calculus (a mid-run lunge now costs one attempt, never poisoned
evidence), with the gate's Date-header clock check hardened against the
payload wobble first (wobble-immunity pinned by tests; **215 passing**
 suite-wide). Probes 1–2 refused (worst 18, 48 — the tape's burst/lull
oscillation continues); the watcher re-probes every 10 min with two
retries left, and the drift monitor's 4-hour verdict lands in parallel.
Cycle 1 exhausted at 10:06 (exit 6: four flow refusals, worst 18/48/21/16,
plus one SSL-timeout probe error — morning window never opened, all
layers fail-closed, zero blind commits). **Relaunched 10:10 with a 6-hour
horizon** (the 9h evening-watcher precedent): probes every 10 min until
~16:15; the drift monitor crossed 76+ samples with no lunges while its
4-hour verdict cooks (due ~12:45).

**Afternoon continuation:** a DNS outage (~11:37–13:00, all probes
gaierror, watcher died closed at try 8/37, nothing launched) ended in a
host **reboot at 13:02:19** — the NWD-2 "reboot and re-measure" branch,
executed by circumstance. Post-reboot clock healthy (Date +605 ms,
Frequency ≈ −171 ppm), gate PASS 15:41, 9j watcher relaunched (2-hour
horizon) with a fresh 4 h post-reboot drift characterization running in
parallel. Probes refused at 15:46/16:01 (worst 16, 10), **PASS at
16:16 (worst 94, Date skew +233 ms) → 9j run started 16:16:56** — and
died 16:17:56 on the `host_clock_jump` detector ("wall clock jumped
30.024 s"). Taken at face value that was a third RTC lunge (post-reboot,
chronic); **forensics then overturned it.** journald wall stamps are
continuous through the death window (5,927 distinct stamps, max gap
0.569 s, zero backward steps — a real +30 s step must leave a hole;
there is none); the drift monitor's realtime-vs-monotonic signal is
flat through the same window; NTP was actively synced; and the run's
own capture hooks kept stamping `received_time_ms` until 16:17:26 while
the main loop last processed an event at 16:17:22 — the run experienced
~90 s inside a true lifetime of exactly 60.0 s. **Re-adjudication:**
9j was a FALSE POSITIVE — the detector compared `time.time()` to its
own previous reading (an anchor refreshed only when the event loop
reached it; monotonic was never actually read despite the message), so
a ~30 s event-loop starvation of the runner process (host under memory
pressure: 12/15 GiB used, 2.5 GiB swap, PSI elevated) presented exactly
as a clock step. Consequently **9i's lunge is downgraded to
unverifiable** (its corroborating journal died with the pre-reboot
boot; supervisor-stamp reasoning is symmetric and cancels), the
day's tally is ONE unprovable event plus one false positive — not
three lunges — and "reboot did not cure the host" is retracted: the
post-reboot clock measures healthy. 9h (suspend) remains the detector's
only confirmed-true catch. **Fix shipped failing-first**
(`test_loop_stall_with_healthy_clock_is_not_host_clock_jump`, red on
the old code): the check now pairs wall against monotonic and raises
`host_clock_jump` only on wall advance without matching monotonic
advance (a real suspend/lunge still fails the run fast — both original
NWD-1/2 pins pass unchanged); the paired-advance (stall) case is
recorded as an `event_loop_stall` lifecycle note and the run survives.
**217 passing, ruff clean.** 9j's DB exists (single-run rule) → next
attempt is tag **9k** under the runbook transient-unit pattern; the
live host question reverts to open (one unverifiable 9i event, clock
currently healthy), and the newly-known risk class — runner event-loop
starvation — is now bounded and recorded rather than run-fatal.
