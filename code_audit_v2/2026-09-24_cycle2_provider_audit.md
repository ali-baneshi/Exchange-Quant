# Provider audit — cycle 2 addendum (2026-09-24)

Scope: `exchange_q/providers/binance_ws.py` and `exchange_q/providers/htx_ws.py` audited
at the same depth as the KuCoin audit from cycle 1. Reference behavior: KuCoin
`_offer_trade_message` (queue-drop → `queue_drop_trade` gap) fixed in cycle 1 and
covered by `test_trade_queue_drop_records_pending_gap`.

## Severity table

| # | Component | Finding | Severity | Disposition |
|---|-----------|---------|----------|-------------|
| P1 | binance `_pump` | On `asyncio.QueueFull` the message was silently discarded (`continue`) — no gap recorded, no counter bumped, `unresolved_gaps` unchanged. Certifiable coverage could look intact while trades were dropped under backpressure. **Fail-open.** | HIGH | **FIXED this cycle**: `_note_queue_drop` now mirrors KuCoin — trade drops increment `_queue_dropped_trades` + `_unresolved_gaps` and record a `queue_drop_trade` continuity gap (interval = watermark→drop time, sequences = last_trade_id+1 → dropped t); book drops increment `_queue_dropped_books` + set detail only (book snapshots are coalescible, same rationale as KuCoin). Tests: `test_pump_records_gap_when_trade_queue_full`, `test_pump_counts_book_drop_without_gap`. |
| P2 | binance `health()` | Missing `last_ws_received_ms`, `queue_dropped_trades`, `queue_dropped_books` — the watchdog fields the runner consumes on KuCoin were absent, so a Binance run could not surface queue-drop backpressure through `ProviderHealth`. | MEDIUM | **FIXED this cycle**: fields populated in `health()`; `_pump` maintains `_last_ws_received_ms` on every WS frame received (WS-level liveness, independent of consumer). Test: `test_health_reports_queue_and_watchdog_fields`. |
| P3 | binance trade IDs | Raw-trade ID gaps (`t` sequence) are always unrecovered — the historicalTrades endpoint requires authentication. Already flagged fail-closed: `unrecovered_trade_gap` + failed `record_recovery` + `unresolved_gaps` increment. | DOCUMENTED (by design) | Correct fail-closed behavior; no change. Cycle-1 KuCoin lesson does NOT apply here because there is no recovery path to attempt. |
| P4 | binance `_trade_events` | Duplicate/out-of-order `t` (≤ last_trade_id) returns `[]` without counting — correct (Binance can duplicate on reconnect; counting would create false gaps). | OK | No change. |
| P5 | binance depth | Depth gap → resync via REST snapshot (3 attempts); only failed resync records a gap. `_depth.apply` rejects `u <= last_update_id` and raises on sequence holes. | OK | Matches documented Binance spot sync algorithm. |
| P6 | htx | `coverage_certifiable=False` always — public stream has no continuity token proving no missed trades across reconnects. Diagnostic-only adapter, captured runs never use it as primary evidence. | BY DESIGN | No change. Any work here is cosmetic while it stays diagnostic. |
| P7 | htx | `except Exception` around the whole session → reconnect on anything (broad); no queue, no watchdog fields in `health()`. | LOW (contained) | Accepted: diagnostic-only (P6). Revisit only if HTX is ever promoted. |
| P8 | replay | `coverage_certifiable=True`, gapless by construction. | OK | No change. |

## Net effect

- Fail-open surface removed: both production WS adapters (KuCoin since cycle 1, Binance
  as of this cycle) now turn backpressure trade drops into visible, cert-gating gaps.
- All three `ProviderHealth` producers (kucoin, binance, replay) now expose the
  watchdog fields; htx remains minimal and diagnostic.
- No model semantics touched → no identity bump required (still v8r1 planning base;
  v8r2 reserved for the calibrated-spread change after v6 data lands).

## Verification

- `make test`: **131 passed** (128 prior + 3 new Binance tests; suite grew 128 → 131).
- `make lint`: ruff clean. `py_compile` clean.
- Note: `tests/test_v8_binance_provider.py` `_FullSocket` yields JSON strings because
  `_pump` decodes+parses raw WS frames; queue passed explicitly (socket, queue).
