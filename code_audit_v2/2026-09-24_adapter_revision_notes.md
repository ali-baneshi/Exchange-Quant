# Capture adapter revisions (2026-09-24, cycle 2)

Question on the table: KuCoin has seen four changes since its certification
soak methodology was established — do any require a revision bump?

## The changes, audited

| Change | When | Kinds | Continuity effect | Health effect |
|---|---|---|---|---|
| `pong`/`error` envelopes dropped in `_pump` (M2) | cycle 2 | `protocol` | None — non-market envelopes no longer occupy trade-queue slots. Only matters when the queue is saturated, and saturation was already fail-closed via `queue_drop_trade`. | None (fields unchanged) |
| `queue_drop_trade` gap recording in `_offer_trade_message` | cycle 1 | `continuity` | More gaps: previously invisible trade drops now surface as unresolved `queue_drop_trade` intervals (fail-closed direction) | New `queue_dropped_trades` counter; `unresolved_gaps` can rise |
| Book coalescing under pressure (`_offer_book`) | pre-existing (documented cycle 1) | `continuity` (books only) | Book snapshots coalesce; labels are trade-count-based and book gating is trade-stream-scoped, so certifiable trade coverage is unaffected | `queue_dropped_books` counter |
| `last_ws_received_ms` maintained per WS frame | cycle 2 | `diagnostic` | None — liveness signal only; changes watchdog inputs (F2 accuracy), not what is captured | New `last_ws_received_ms` field |

Current declared revision: `kucoin-spot-sequenced-v2` (bumped when the
queue-drop gap recording was added). All fields above are already reflected
in `ProviderHealth` and exercised by tests.

## Finding

**No additional bump is required.** Rationale:

1. **Certification soak properties are unchanged.** The soak proves the
   adapter reaches KuCoin, maintains depth sync + clock bounds, and delivers
   a trade stream whose continuity can be evidenced. None of the four changes
   alters what a soak measures; two of them only *add* failure visibility
   (more gaps, more counters) — the opposite of masking.
2. **Bump policy in this repo keys on semantic capture changes** — what
   counts as a gap, what a label sees, how continuity is computed. The only
   `continuity`-kind change since v1 (queue-drop gap recording) already got
   its bump to v2, and it makes certification *stricter*, not looser: an
   adapter under the new behavior reports strictly more defects than the old
   one would on identical input. Re-certification under a stricter reporter
   cannot validate a weaker adapter.
3. The `protocol`/`diagnostic` changes touch only saturation behavior and
   watchdog inputs, both covered by regression tests
   (`test_pump_drops_pong_and_error_envelopes`, F2 watchdog tests, queue-drop
   provider tests).

## Standing rule adopted

An adapter revision bump (`v2 → v3`) is required when any of these changes:

- the **meaning** of a recorded gap (reasons vocabulary, interval semantics),
- what trades/books reach the store (filters, backfill, recovery),
- continuity computation or eligibility gating (anything a label can see),
- the certification soak procedure itself.

Visibility-only changes (new counters, new liveness fields, protocol
housekeeping, watchdog accuracy) do **not** require a bump, but must ship
with regression tests and a note in this file. Next expected bump: v8r2 /
adapter-v3 territory, when (and only when) calibrated-spread work touches
capture-visible semantics.
