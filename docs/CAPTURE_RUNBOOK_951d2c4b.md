# Overnight Capture Runbook — run 951d2c4b

**Historical archive notice, December 9, 2026:** This runbook records a
discontinued research capture and is not current operating guidance. Exchange-Q
is unsupported and unsuitable for production or trading use; the commands
below are not recommendations to restart collection. Referenced capture
databases are not included in the archived checkout, and preserving this
runbook does not revalidate its historical claims.

Operator checklist for the ~9.3 h supervised KuCoin diagnostic capture that
feeds the cycle-6 primary dataset gate. Research only: nothing here places,
queues, or prepares any order — all outcomes are paper results in SQLite/JSON
per schema v8.

## Run identity

- **Status: IDLE — no capture running.** Attempt 9h
  (`btcusdt-capture-dev-9h`) FAILED at 05:57:46 local Sep 27: the host
  SUSPENDED at 18:48:30 (journalctl: `ksmserver-logout` requested it) and
  resumed 05:56:44 — on resume the watchdog correctly failed the run
  (`provider_stalled`, 28/560 scoreable). Root-caused environmental (NWD-1,
  CLOSED): the code was never wrong. Superseded attempts: 951d2c4b (SSL
  reconnects), 5aef720f (clock skew), efd73a0d (`provider_stalled`),
  8fd9026d (`provider_stalled`). **Pre-flight for every unattended
  capture:** (1) confirm no suspend is pending (`systemctl status
  sleep.target`, KDE power settings); (2) launch the supervisor under the
  logind inhibitor: `systemd-inhibit --what=sleep:handle-suspend-key
  ./scripts/supervised_capture.sh 9i ...` (mode=block, held for the
  supervisor tree's lifetime; powerdevil honors block inhibitors; verify
  after launch with `systemd-inhibit --list`).
- **Attempt 9i watcher (launched 06:45 Sep 27):** transient user unit
  `exq-supervisor-9i` (`systemctl --user status exq-supervisor-9i`),
  supervisor wrapped in the suspend inhibitor, `MAX_GATE_RETRIES=16
  RETRY_GATE_S=600 MAX_ATTEMPTS=1`. Probe 4 PASSED 07:20 (worst 100; after
  refusals 06:42/06:50/07:05) and 9i launched — then died at ~07:22:02 on
  the runner's `host_clock_jump` detector (a ~64.5 s uncontrolled RTC
  lunge, no suspend involved; see NWD-2 in `ITERATION_LOG.md` and
  `docs/EVIDENCE_STATUS.md`). Supervisor correctly exited with no restart.
  **[Re-adjudicated ~17:00 Sep 27: the lunge attribution is UNVERIFIABLE —
  the corroborating journal died with the pre-reboot boot and supervisor-
  stamp reasoning is symmetric, so 9i is recorded as an unclassified
  +64.5 s in-process wall gap.]**
  The 06:33 setsid pass had already been wasted on two silent detachment
  deaths (teardown kill) — the transient-unit launch is the fix; use it
  for every future attempt.
- **⚠️ HOST CLOCK — SUPERSEDED ~17:00 Sep 27, see the re-adjudication block
  below (NWD-2, as of ~08:45 Sep 27):** 9i was killed by a proven ~60 s uncontrolled RTC
  lunge (no suspend). Two earlier fitness claims were RETRACTED: the
  "7 s/hour drift" was a unit misread of `timedatectl show-timesync`
  Frequency (it's scaled ×65536; real ≈ 30 ppm, normal), and the "+3.1 s
  skew" used KuCoin's stats payload clock, which itself wobbles ±1.5–3 s
  (use the HTTP `Date` header as reference). Local discipline measured
  −5 ppm (healthy). **Before relaunching:** run the drift monitor for a
  full window and require a clean verdict —
  `DURATION_S=7200 ./scripts/clock_drift_monitor.sh` (exit 0 = FIT,
  5 = drift/skew unfit, 6 = lunge observed, 3 = inconclusive; live unit
  `exq-clock-drift` logs to `logs/clock-drift.log`). The preflight gate's
  15 s host-clock check (exit 4) and the runner's `host_clock_jump`
  detector protect launch-time and in-run respectively. If lunges recur,
  options: reboot and re-characterize, investigate RTC/tsc hardware, or
  move hosts.
- **⚠️ Host REBOOTED 13:02:19 Sep 27** (after a DNS/network outage from
  ~11:37; no suspend involved). Both transient units died with the old
  session — relaunch anything you need. Post-reboot clock check PASSED
  (Date skew +605 ms, timesyncd ≈ −171 ppm); gate probe PASSED 15:41
  (worst 64, Date skew −768 ms). 9j watcher relaunched 15:41
  (`MAX_GATE_RETRIES=12 RETRY_GATE_S=600`, 2-hour horizon) plus a fresh
  4 h post-reboot drift characterization (`exq-clock-drift`, log
  `logs/clock-drift-postreboot.log`). Pre-reboot units/logs:
- **Attempt 9j watcher (pre-reboot, launched 09:06 Sep 27):** transient unit
  `exq-supervisor-9j` (inhibitor wrapped, `MAX_GATE_RETRIES=4
  RETRY_GATE_S=600 MAX_ATTEMPTS=1`), launched under the protected-launch
  calculus: the runner's `host_clock_jump` detector means a mid-run lunge
  costs one attempt and can never write poisoned evidence, so the
  relaunch did not wait for the drift monitor's full 4-hour verdict
  (`exq-clock-drift` keeps characterizing in parallel). Probes 1–2
  REFUSED (worst 18, 48 — burst/lull oscillation continues); supervisor
  log `logs/cycle9j-capture-20260927-090606.log` (marker
  `.cycle9j_log_path`); capture log `/tmp/exq_capture_9j.log`, DB
  `runs/btcusdt-capture-dev-9j.sqlite3` on pass.
- **9j watcher cycle 1 exhausted (exit 6, 10:06):** five probes in one
  hour — four flow refusals (worst 18, 48, 21, 16) and one SSL
  handshake-timeout probe error (treated as a refusal). Morning window
  never opened; every layer failed closed. **Watcher relaunched 10:10
  with a 6-hour horizon** (`MAX_GATE_RETRIES=36 RETRY_GATE_S=600` — the
  9h evening-watcher precedent): probes every 10 min until ~16:15,
  launch on first genuine pass, stop anytime with
  `systemctl --user stop exq-supervisor-9j`. The drift monitor's 4-hour
  verdict lands ~12:45 in `logs/clock-drift.log`.
- **9j final (post-reboot): gate PASS 16:16 → run killed in 62 s → the
  "third lunge" FAILED forensics and the detector was the bug
  (~17:00 Sep 27).** Gate PASS 16:16:55 (worst 94, Date skew +233 ms)
  → run started 16:16:56 → died 16:17:56 on `host_clock_jump: wall
  clock jumped 30.024s` (supervisor exit 7, correct; capture log
  `/tmp/exq_capture_9j.log`, DB `runs/btcusdt-capture-dev-9j.sqlite3` —
  single-run rule → **next attempt is tag 9k**). Forensic re-adjudication:
  journald wall stamps continuous through the death (max gap 0.569 s,
  no backward steps), drift monitor flat, NTP synced, capture hooks
  stamped until 16:17:26 while the main loop last processed at
  16:17:22, and the run experienced ~90 s in a true lifetime of 60.0 s.
  Root cause: the detector compared wall to its own previous reading
  (anchor refreshed only when the event loop reached it — monotonic was
  never read despite the message), so a ~30 s runner event-loop
  starvation (host at 12/15 GiB, 2.5 GiB swap) looked like a clock step.
  **9j = false positive; 9i = unverifiable; 9h suspend = the detector's
  only true catch; "reboot did not cure the host" RETRACTED.** Fix
  shipped failing-first (`test_loop_stall_with_healthy_clock_is_not_host_clock_jump`):
  the check now pairs wall against monotonic — `host_clock_jump` raises
  only on wall advance WITHOUT matching monotonic advance (suspends and
  genuine lunges still fail the run fast; both NWD-1/2 pins pass
  unchanged), while a paired-advance stall is  recorded as an `event_loop_stall` lifecycle note and the run survives.
  **217 passed,
  ruff clean.** Live host question reverts to open (one unverifiable
  9i event; post-reboot clock healthy). Drift monitor verdict (4 h,
  `logs/clock-drift-postreboot.log`, due ~19:45) still lands as
  post-hoc characterization; the in-run tripwire is the corrected
  detector.
- **Pressure gate added (9j hardening, ~17:50 Sep 27):** the preflight
  gate now also refuses (exit 5) when the launch window shows the 9j
  stall context — IO PSI some avg10 ≥ 25 % or swap used ≥ 4 GiB
  (9j launched into 12/15 GiB used + 2.5 GiB swap). Kernels without PSI
  degrade open with a logged note. 4 new pins
  (`test_gate_refuses_when_io_pressure_exceeds_limit`,
  `test_gate_refuses_when_swap_pressure_exceeds_limit`,
  `test_gate_passes_with_healthy_host_pressure`,
  `test_gate_skips_pressure_check_when_signals_unavailable`); **221
  passed, ruff clean.** 9k running under the corrected detector from
  17:32.
- **Supervisor concurrency rule (added 2026-09-27):** one supervisor per
  tag — a lifetime `flock` on `runs/.supervisor-<tag>.lock` makes a
  second instance refuse with exit 8 (`already supervised`), closing the
  TOCTOU race where two supervisors could both pass the DB-existence
  check and double-launch into one database. A stale lock file after a
  crash is harmless (the OS releases the lock when the holder dies).
- **Gate for the next attempt (9f), recorded 2026-09-26 before it runs:**
  the gate is now wired into the launcher — `./scripts/supervised_capture.sh 9f`
  runs `preflight_capture.sh` (EXIT=0 required: sustained flow, newest 2
  complete 60 s buckets each ≥ 60 trades = 2× the label minimum, advancing
  control plane, host clock within 15 s of the exchange Date clock, and
  host resource pressure under the ceilings — IO PSI some avg10 < 25 %,
  swap used < 4 GiB; exit 5 = pressure refusal, 9j hardening, seams
  `PREFLIGHT_PRESSURE_READER` / `MAX_IO_PSI_PCT` / `MAX_SWAP_USED_MB`, 0
disables a limit) before every attempt, and restarts after a failed run
  happen ONLY with `ALLOW_RESTART=1`. Gate alone:
  `EXQ_PREFLIGHT_LIVE=1 ./scripts/preflight_capture.sh BTC-USDT`.
  Test-pinned (`tests/test_v8_preflight_gate.py`,
  `tests/test_v8_supervisor_wiring.py`); live-validated at 15:51 on
  2026-09-26 — it correctly REFUSED the midday window (worst complete
  bucket 49 trades < 60). When relaunching, replace this block with the
  new run ID/DB/log (fresh single-run database, `setsid` per the restart
  procedure below) and use the new log-path marker file. Gate history on
  2026-09-26: REFUSED 15:51 (49), REFUSED 16:28 (24), PASSED 16:43 →
  9f launched then wrongly clean-stopped by the stream-blind gap poll
  (bug fixed, pinned by `test_books_only_gaps_do_not_disqualify`),
  PASSED 16:59-supervisor and 17:07 → REFUSED 17:12 (25). The tape is
  oscillating (bursts >150/min, lulls <25/min within half hours);
  re-check before any launch. **Operator note:** keep the spawning
  call alive (sleep) until the detached supervisor tree is confirmed
  running — one 9g launch died pre-flush in the tool teardown window.
- Target (unchanged): 560 scoreable slots (≈9.3 h at ~1/min); bound: 620
  terminal slots
- Exit contract: `FINAL status=completed` when the target is met

## Hourly check (2 commands)

```bash
LOG=$(cat .cycle9b_log_path); grep -E "PROVIDER" "$LOG" | tail -1; \
  grep -cE "awaiting_label -> resolved" "$LOG"; pgrep -f "exchange-q run" | head -1
```

```bash
./scripts/exchange-q status --database runs/btcusdt-diagnostic-20260926-085538-951d2c4b.sqlite3 \
  --run-id btcusdt-diagnostic-20260926-085538-951d2c4b --json | \
  python3 -c "import json,sys; d=json.load(sys.stdin); print(d['status'], d['integrity']['state'], d['stream'])"
```

## Healthy looks like

- `PROVIDER connected=True reconnects=0 gaps=0 drop_trades=0`
  (`queue_drop books=N` in detail is expected coalescing, harmless).
- Scoreable count growing ~1/minute; process PID alive.
- `status` → `running`, `integrity_state=valid`,
  `stream.unresolved_gap_reasons` containing **no `trades` key**
  (`books.queue_drop_book` accumulating is fine).

## Disqualification (corpus dead — do not repair, restart)

The capture is disqualified the moment ANY trades-stream unresolved gap
exists: `websocket_reconnect`, `queue_drop_trade`, `clock_skew`,
`unrecovered_trade_gap`, `late_event_crossed_boundary`,
`retroactive_label_trade`, `depth_sequence_gap` (on trades), or a
`provider_stalled` / `consumer_backpressure` run failure. Any of these makes
the corpus unusable for `fit --purpose primary` — by design; the fit gate
will refuse it.

## Launch watcher (2026-09-26 evening) — FIRED 18:03; 9h DEAD 05:57 Sep 27

The watcher found its window on probe 3 (worst bucket 146) and launched
**`btcusdt-capture-dev-9h`** (DB
`runs/btcusdt-capture-dev-9h.sqlite3`, log `/tmp/exq_capture_9h.log`,
supervisor log `logs/cycle9h-supervised-20260926-172834.log`). The run
failed at 05:57:46 Sep 27 (`provider_stalled`, 28/560 scoreable) with
the watchdog-dormancy anomaly NWD-1; the supervisor correctly exited
without a restart. Post-mortem: `docs/EVIDENCE_STATUS.md` Sep 27 entry,
`ITERATION_LOG.md` cycle-7 continuation.

## Restart procedure (after disqualification OR clean completion failure)

1. Confirm the old process is gone: `pgrep -f "exchange-q run"`.
2. Start a NEW single-run database (databases are single-run, never reuse),
   as a **transient systemd user unit** (survives tool teardown, unlike
   setsid+nohup — 9g and two 9i launch attempts died detached; note units
   start in $HOME, so absolute paths are mandatory):
   `ABS=$(pwd); LOG="$ABS/logs/cycle9i-capture-$(date +%Y%m%d-%H%M%S).log"; systemd-run --user --unit=exq-supervisor-9i --collect /bin/sh -c "exec systemd-inhibit --what=sleep:idle:handle-suspend-key:handle-hibernate-key:handle-lid-switch --mode=block $ABS/scripts/supervised_capture.sh 9i >> $LOG 2>&1"`
   (direct child run: drop the supervisor wrapper and call
   `./scripts/exchange-q run --profile diagnostic --provider kucoin-sequenced --display log --target-eligible 560 --max-terminal-slots 620` inside the unit instead).
3. Verify: `systemctl --user status exq-supervisor-9i`, then the inhibitor:
   `systemd-inhibit --list | grep block` (PowerDevil plus the unit). Update
   the run identity block above with the new ID/DB/log, then repeat the
   hourly check.

## When it completes (the primary chain, in order)

1. `status` → require `status=completed`, `integrity_state=valid`,
   no `trades` entries in `stream.unresolved_gap_reasons`.
2. `./scripts/exchange-q dataset build --capture-database runs/<db> \
   --provider kucoin-sequenced --symbol btcusdt --output datasets/primary-951d2c4b.json`
   → require ≥500 certified rows.
3. `./scripts/exchange-q fit datasets/primary-951d2c4b.json --purpose primary \
   --output artifacts/v8/btcusdt-primary.json`
   → gates: ≥500 rows, ≥50 calibration rows, F1 non-degenerate slope.
4. `./scripts/exchange-q provider-certify --provider kucoin-sequenced \
   --symbol btcusdt --output certifications/kucoin-btcusdt.json`
   (certification must be <24 h old for the run gate).
5. `./scripts/exchange-q doctor --profile primary --study studies/btcusdt-primary.json`
   → holdout gate must pass.
6. n=11 smoke with the non-zero-spread gate, per the v8r2 pre-registration
   (`code_audit_v2/2026-09-24_v8r2_preregistration.md`).

Every step fails closed; a refusal is a result, not an obstacle.
