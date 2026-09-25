# v6 capture failure post-mortem (2026-09-24)

Written during cycle 2 after the failure was discovered ~4h after the fact.
DB evidence: `runs/btcusdt-capture-dev-v6.sqlite3` (kept, quarantined).
Companion evidence: `/tmp/exq_capture_v6.log` tail (run-ended error line).

## Timeline (all times local, 2026-09-24)

| Time | Event |
|---|---|
| 10:55–11:22 | v6 healthy: ~1 slot/min, 0 gaps, 0 drops (7,300+ trades by end) |
| 11:23:25.022–.269 | **First real defect**: 247 ms trade-stream break — single unresolved `websocket_reconnect` gap (first of the whole campaign; the F1-era code had never exercised this path live) |
| 11:23:25→11:26:19 | Stream recovers on its own; slots keep resolving (2 unscoreable in this window, scoreable cadence resumes) |
| 11:26:25 | KuCoin connectivity degrades again: second gap row opens; books stop updating (trade books gap: last book checkpoint trails) |
| 11:26:55 | Last trade persisted (checkpoint `24530184370012160` @ 11:26:19 exchange time) |
| 11:26:55–11:28:25 | **115 s of silence.** Four consecutive reconnect attempts each fail with `TimeoutError: timed out during opening handshake`; each failed attempt records its own `websocket_reconnect` gap row (same start 11:26:25.182, ends 11:26:55 / 11:27:19 / 11:27:52) |
| 11:28:25 | Runner watchdog fires exactly as designed: `provider_stalled: no market events for 120115ms after stream start; detail=TimeoutError: timed out during opening handshake`. Run → `failed`, open slot → `cancelled` |

Final v6: 26 scoreable + 4 unscoreable + 1 cancelled, 7,342 trades, 5 unresolved
gap rows, no active lease. Root cause of the outage itself: KuCoin-side
connectivity degradation (handshake timeouts; confirmed transient — a doctor
connectivity probe at 15:33 reached KuCoin normally).

## Defect 1 (process): failure ran undetected for ~4 h

The v6 watcher script existed but was never launched as a background process.
Nothing else on the box notices a terminal run status. Lesson: the watcher
must be started in the same launch step as the capture, every time.

## Defect 2 (evidence): one outage → four duplicate gap rows

Every reconnect attempt through the `except (ConnectionClosed, OSError, ...)`
loop records a fresh `websocket_reconnect` gap (start = watermark, end = now)
*before* backing off. On the v6 failure each of the four handshake attempts
stacked one row: identical start (11:26:25.182), growing ends, identical
sequence bounds. Evidence inflation, not evidence corruption — every row is
individually truthful — but `unresolved_gap_count` counts one outage four
times and any future per-gap report/repair bookkeeping would see duplicates.

**Fixed (store level):** `record_continuity_gap` now coalesces an incoming
open `websocket_reconnect` gap into an existing open one for the same
provider/symbol/stream when the intervals overlap: `end_ms` extends (never
clips), `first_sequence`/`last_sequence` fill from whichever side carries
values. Only `websocket_reconnect` coalesces; drop-type gaps (queue drops,
late/retroactive events) keep per-event granularity because they identify a
specific defect, not an interval. Fail-closed direction preserved: rows can
only widen; `interval_has_unresolved_gap` coverage is a superset of the
uncoalesced behavior. Regression tests: `test_websocket_reconnect_gaps_coalesce_per_episode`,
`test_distinct_outages_and_other_reasons_do_not_coalesce`,
`test_coalesced_episode_never_reduces_unresolved_window`.

**Validated against the real v6 evidence:** replaying v6's five gap rows
through the fixed `record_continuity_gap` into a scratch database produces
**2 episodes** — the 247 ms break (11:23:25.022→.269) and the full outage
(11:26:25.182→11:27:52.162, end exactly at the last failed handshake) —
with `unresolved_gap_count` = 2, the true number of outages, and union
coverage preserved. The fix is validated on the production data that
motivated it, not only on synthetic tests.

## Defect 3 (dead code): `_recover_trades` is never called

`KucoinSequencedProvider._recover_trades` (REST `/api/v1/market/histories`
backfill by sequence range) is fully implemented but has **zero call sites**
— the only recovery attempt recorded in v6's entire run is a book
depth-resync. Trade gaps therefore can never transition to complete, by
construction. `unresolved_gaps` is correspondingly conservative (correct,
fail-closed), and gaps 2–5 in v6 shared identical sequence bounds precisely
because no recovery path exists to narrow them.

Disposition this cycle: **documented, not activated.** Wiring the backfill
into the reconnect path changes capture semantics (recovered trades would
enter the stream post-hoc) and requires its own careful design + tests +
honesty about whether backfilled trades participate in labels/features. It
must not be flipped on casually in a live capture. Tracked in NEXT_CYCLE as a
cycle-3+ work item.

## What worked (worth recording)

- The F2 watchdog (cycle 1) failed the run loudly on the 120 s stall instead
  of silently hanging a "running" capture.
- `exchange-q stop` / store cleanup left the DB consistent: run status
  terminal, lease released, open slots cancelled atomically.
- Continuity evidence kept enough structure (reasons, sequence bounds,
  timestamps) to reconstruct the whole failure from the DB alone.

## Net outcome

v6 quarantined (never resumed, never bootstrapped — the ≥500-row dataset
gate would also refuse its 5-gap ledger). v7 launched fresh per RUNBOOK.
