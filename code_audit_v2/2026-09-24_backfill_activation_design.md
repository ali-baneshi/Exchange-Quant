# Design: activating KuCoin trade backfill (post-mortem Defect 3)

> **Historical design snapshot.** The status below reflects September 2026;
> see the [current implementation audit](../docs/IMPLEMENTATION_EVIDENCE.md)
> before drawing conclusions about recovery behavior.

Status: **DESIGN — not implemented.** `_recover_trades` remains dead code
until this design is approved and its tests exist. No live-path changes are
proposed in this document; v8 capture is running untouched.

## Ground truth this design relies on (verified today)

- `trades` PK = `(provider, symbol, exchange_trade_id)`, and `save_trade`
  uses `INSERT OR IGNORE` → replaying a backfilled trade is idempotent.
- `trades.session_id` is `NOT NULL` → backfilled rows need a synthetic
  session id (they did not arrive on any live WS session).
- Labels are **count-based** (`build_label`, `minimum_label_trades=30`): the
  ledger records *that* trades happened, never *which* — so a retroactive
  insert cannot invalidate a computed label's arithmetic, but it **can**
  retroactively make a previously-thin window look thick (hazard H1 below).
- Schema v8 is **frozen**: gap resolution must not add columns.
- `record_recovery` hook chain (provider → runner → store) already exists.
- KuCoin `histories` returns recent trades newest-first, size-capped —
  **never assume a fetch covers an arbitrary window**.

## Core soundness result: a completeness test exists

A gap window `[start, end]` is provably fully covered by a histories fetch
iff the response's **oldest trade is older than `start`**. Then every
exchange trade in the window is in the response, and the set difference
against stored sequences is exact. If the response's oldest trade is newer
than `start`, coverage is partial → **the gap cannot be repaired** and stays
unresolved (fail-closed). No density assumptions about snowflake IDs are
needed. (KuCoin raw-match sequences are sparse — cycle-1 verified — so
"count matches expectation" is *not* a valid criterion; only window-covering
is.)

## Hazards and their controls

| # | Hazard | Control |
|---|---|---|
| H1 | Backfill thickens a thin window whose label already resolved with < 30 trades | Any slot overlapping the gap window is **demoted to unscoreable** (exclusion `repaired_capture_gap`) *before* insert. Labels are never recalculated. Count-based labels stay honest. |
| H2 | Feature drift: live feature vectors computed without backfilled trades | Repair is **offline only**, post-run; features are never recomputed. Datasets built after repair see the same features that were recorded live (features are persisted in `forecast_slots.features_json`). |
| H3 | Partial fetch silently treated as complete | The oldest-trade coverage test above; failure ⇒ no insert, gap stays unresolved, `record_recovery(status="failed")`. |
| H4 | Double-insert / cross-run contamination | PK idempotence + repair is scoped to one run's DB; refuses to run while a lease is held (post-run only). |
| H5 | Silent mutation | Every step writes `lifecycle_events` (`gap_repair_*`); the recovery_attempt row carries `missing_from/missing_to/status/recovered_count/detail` provenance. `reasons_json` on the interval stays as the original defect record; `complete=1` is the resolution marker (no schema change). |
| H6 | Weakened gates | Repair can only ever *widen evidence coverage* or *demote scoreability*. It cannot promote a slot to scoreable. The 0-unresolved-gap acceptance criterion still applies to the **original** run: a repaired run is eligible for dataset building only via an explicitly added bootstrap rule (`allow_repaired_capture: true` recorded in the dataset manifest), so a repaired corpus is always distinguishable from a gapless one. |

## Proposed shape (stage 1: offline CLI)

```
exchange-q continuity repair --database runs/X.sqlite3 --run-id X
```

Per unresolved `websocket_reconnect` trades gap:

1. Refuse if lease held / run status = running.
2. Compute overlapping slots; demote per H1; log.
3. REST fetch (`_get("/api/v1/market/histories", ...)` — injectable, tests
   never hit the network).
4. Coverage test (oldest trade < start). Fail → record + leave unresolved.
5. Insert recovered rows via `save_trade` with `session_id = "backfill-<run>"`
   and their true `tradeId`s (idempotent under H4).
6. `record_recovery(... "success", recovered_count, detail)`; mark interval
   `complete = 1` **only if** the inserted set plus already-stored trades
   provably covers the window (the coverage test guarantees this).
7. Lifecycle + summary output; exit non-zero if any gap remains unresolved.

Explicitly out of scope for stage 1: live-path backfill on reconnect (the
reconnect handler touching REST mid-stream re-opens the exact backpressure
coupling F2 warns about); Binance (no public backfill); auto-repair inside
the runner.

## Stage 2 (identity-gated, only if stage 1 proves out)

Live reconnect backfill would change what the *runner* does after a stall —
a capture-semantics change requiring **adapter revision v3 + v8r2 model
identity**, pre-registration, and its own soak. The standing rule in
`2026-09-24_adapter_revision_notes.md` already covers the trigger.

## Acceptance tests before any implementation lands

1. Coverage test passes → rows inserted once (re-run is a no-op, idempotent).
2. Coverage test fails (truncated response) → no insert, gap unresolved,
   recovery recorded as failed.
3. Slot demotion: overlapping resolved_scoreable slot becomes unscoreable
   with `repaired_capture_gap`; its label untouched; integrity stays valid.
4. Lease/running-run refusal.
5. Gap in inter-slot dead zone repairs cleanly; no slots affected.
6. Dataset manifest records `repaired_gaps > 0` when any repair occurred.
7. Full suite stays green; no gate weakened; no existing test's
   expectations on gap counts change (coalescing tests already pin
   `websocket_reconnect` behavior at the store level).

---

## Implementation addendum (2026-09-25, after first live exercise)

Stage 1 is now **implemented and live-validated** (`exchange_q/repair.py`,
`continuity status|repair` CLI). Two architectural revisions were forced by
re-review; both are recorded here because they change the design text above:

1. **Read-only overlay instead of in-place repair (H1/H5 revision).**
   AUDIT_REPORT.md's standing principle — capture databases are immutable
   audit evidence, never repaired in place — makes steps 2/5/6 above
   (slot demotion, `save_trade` into the base, `complete=1`) invalid as
   written. `RESOLVED_*` slot statuses are terminal under
   `ALLOWED_TRANSITIONS`, so demotion is impossible anyway. Instead:
   recovered trades go to `<db>.overlay.sqlite3`; `dataset build` ATTACHes
   it and shadows `trades` with a TEMP VIEW union (count-based
   `build_label`/`build_features` see the repaired view; `main.trades`
   queries see base evidence only); the dataset manifest records
   `continuity_repair.overlay_used/overlay_path`. Interval rows stay
   open forever (provenance), so the dataset skip condition is
   `interval_has_unresolved_gap AND NOT window_fully_repaired`, where the
   flag is True iff every overlapping unresolved gap is a
   `websocket_reconnect` episode covered by a successful
   `recovery_attempt` (attempt bounds may exceed the final coalesced
   episode bounds — the oldest-trade coverage proof covers the gap, hence
   any window's gap-overlap). Design-acceptance item 3 (slot demotion) is
   dropped as impossible *and* unnecessary: the dataset builder ignores
   persisted slot labels entirely and recomputes rows from trades.
2. **Nanosecond normalization of REST history rows.** KuCoin
   `/market/histories` returns `time` at ns scale (the WS match stream is
   ms). `_history_row_to_event` now applies the same `_kucoin_timestamp_ms`
   normalization as the live adapter. Found the honest way: the first live
   repair attempt (v8's 42s gap at 14:17:20Z, ~11h stale) failed the
   coverage test with `oldest_history_ms=1790299431097000000` — fail-closed
   caught the scale mismatch; the fix makes repair *correct*, not just
   safe.

Also fixed against the v8 database live: the CLI now passes a **bound**
`_http_get_json` (the unbound function raised TypeError at fetch time —
unit tests with fake `rest_get` could not see it), and episode selection
skips episodes already covered by a successful recovery_attempt so
multi-episode runs advance one per invocation with correct
`remaining_open_gaps` accounting. Suite: 144 passed, lint clean.

**Overlay view dedup (H4 refinement, found by the end-to-end test).** A
trade can exist in BOTH the base and the overlay: delayed delivery means
the base ledger can receive a trade executed inside the outage window
after the reconnect, and the histories-based repair recovers the same
tradeId. A plain `UNION ALL` view would double-count it in every count-
based label. The dataset view is therefore an anti-join: base rows whose
`(provider, symbol, exchange_trade_id)` the overlay also holds are
dropped in favor of the overlay copy; every trade counts exactly once.
Pinned by `test_dataset_includes_repaired_windows_without_double_counting`,
which exercises the full gap → repair → overlay → dataset chain
(without it, the first real repaired corpus would have carried inflated
labels). Suite: 145 passed.

**H6 wired into the bootstrap (2026-09-25).** Stage 1 of
`scripts/bootstrap-pipeline.sh` now refuses a capture with uncovered
continuity gaps (open rows lacking a successful covering
recovery_attempt) and refuses a repaired corpus (overlay present) unless
`ALLOW_REPAIRED_CAPTURE=1` is set explicitly — making the design's
"explicitly added bootstrap rule" real. Corrupt/truncated overlay files
are refused by `dataset build` (`repair.overlay_is_valid`) instead of
failing mid-ATTACH. The whole chain — including the provenance-kept
repaired-corpus opt-in path — is pinned by
`tests/test_v8_bootstrap_gates.py`, which runs the real script against
fixture captures. Note the counting subtlety the tests caught: interval
rows stay open forever as provenance, so "unresolved" for gate purposes
means "not covered by a successful repair attempt", not merely
"complete=0".

## Live validation against v8 (2026-09-25)

`continuity repair` on `btcusdt-capture-dev-v8` (one 42.4s reconnect
episode, ~11h stale): histories oldest trade did not reach past gap start →
`status=failed`, `exit 2`, **no overlay created, gap stays unresolved,
failed recovery_attempt recorded with provenance**. This is the designed
fail-closed outcome; v8 remains quarantined for repair purposes until a
fresh capture (v9) succeeds gap-free.
