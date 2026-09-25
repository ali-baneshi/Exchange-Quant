# Cycle 5 audit — analysis.py, certification.py, HTX + Binance adapters (2026-09-25)

**Scope:** the modules previous cycles touched least —
`exchange_q/analysis.py`, `exchange_q/certification.py`, and the HTX +
Binance adapters — plus their integration with the runner's
backpressure/watchdog contract. Method: full source read, cross-adapter
comparison against the (heavily audited) KuCoin reference, targeted code
tracing. Live-state constraint unchanged: v9 is mid-campaign (187 scoreable,
0 errors at audit start), so adapter-SEMANTICS changes remain staged on
`adapter-v3-gap-semantics`, not landed on main.

**Baseline:** main at `c96c4e4`, 167 passed, lint + compile clean.

---

## Findings (ranked)

| ID | Severity | Location | Finding | Disposition |
|----|----------|----------|---------|-------------|
| B1 | **HIGH** | `providers/binance_ws.py` `events()` reconnect handler | **No session-break gap is recorded on Binance reconnects.** The except-clause increments `_reconnects` and sleeps, but unlike KuCoin (and unlike Binance's own queue-drop path) it records NO `websocket_reconnect` continuity gap and does not bump `_unresolved_gaps`. A Binance capture that suffers a mid-session break therefore looks identical to a clean capture: `unresolved_gaps == 0`, supervisor never disqualifies, `_resolve`'s gap-overlap check sees nothing — the run **fails open** at exactly the moment the trade stream may have missed trades. This is the same defect class the v6/v7/v8 campaign hardened for KuCoin, still open on Binance. The counter-argument (raw trade IDs are non-dense, so a break is "not provable") is wrong in direction: unprovability is precisely why the interval must be flagged unresolved, not why it can be ignored. | **FIXED** (capture-semantics note: this closes a fail-open hole — the strictest reading of the bump policy makes it an adapter-revision event, but unlike A3/A2 it does NOT alter gap meaning on healthy paths; it ADDS a missing gap that every other adapter already records. Landed on main as a fail-open→fail-closed repair with `binance-spot-sequenced-v1 → v2` bump + regression; the run-gate cert/revision match means a fresh Binance certification is required before the next Binance capture, which is the fail-closed direction.) |
| B2 | MEDIUM | `providers/binance_ws.py` `_pump` | `pump.cancel()` + `await pump` in the consumer's finally uses `except (asyncio.CancelledError, ConnectionClosed)` — but `_pump`'s own try wraps only `ConnectionClosed`; a `json.JSONDecodeError` on a malformed frame kills the pump task with an UNHANDLED exception (observed only if the consumer awaits it — `finally` does await it, so the consumer sees `JSONDecodeError` → outer except → reconnect; acceptable, but the pump's `finally`-less structure means `last_ws_received_ms` bookkeeping stops updating on any pump death while `connected` stays True until the outer loop notices. Fail-closed via the stall watchdog eventually; noted as watchdog-dependent. | Documented; no change (watchdog covers it; restructuring pump error paths mid-campaign risks more than it fixes). |
| B3 | LOW | `providers/htx_ws.py` `events()` | HTX has no queue at all — trade/book events are yielded inline from the WS reader. Backpressure cannot occur by construction (the runner drains inline), and `_sequence_gaps` on malformed events is counter-only (no continuity rows; correct, since HTX is `coverage_certifiable=False` and can never produce scoreable labels). The catch-all `except Exception` around the session loop can mask a systematic protocol change as an endless reconnect loop — bounded by `reconnect_limit` (21 attempts). Acceptable for a diagnostic-only adapter. | Documented; no change. |
| B4 | LOW | `providers/htx_ws.py` `close()` | `close()` awaits `self._socket.close()` without timeout (KuCoin/Binance use `wait_for(..., 5.0)`); a hung close would stall the runner's finally block indefinitely. Diagnostic-only blast radius, but a one-line consistency fix. | **FIXED** (same cycle: `wait_for` 5 s + exception swallow, matching the other adapters; regression asserts close completes against a never-closing socket). |
| B5 | LOW | `certification.py` `run_fault_certification` | The "fault injection" is a duplicated event asserting the provider yields duplicates rather than dedupes. It validates the *provider contract* (pass-through semantics), not fault recovery — the name slightly oversells it. `passed` logic is correct for what it measures; `ReplayProvider` is the right fixture-free vehicle. | Documented; no change (naming-only). |
| B6 | LOW | `analysis.py` `calibration_parameters` | The positive-slope fallback (`_calibration_parameters_positive_slope`) optimizes an unconstrained intercept with exp-parameterized slope from a fixed (0,0) start. On pathological splits it can converge to slope≈0 (accepted if > 0) — the F1 floor (`≥1e-4`) at fit/doctor/bootstrap is the actual defense, and `fit` treats fallback-returned `(None, None)` as failure. Sound; the layering is: calibration_parameters reports, the gates decide. | Documented; no change (defense lives at the gate layer by design). |
| B7 | INFO | `analysis.py` `paired_hac_test` | `one_sided_p` for `statistic > 0` computes `1 - p/2` (correct upper-tail for the preregistered direction); for `statistic < 0` it reports `p/2`. Matches STATISTICS.md's one-sided preregistered direction. Verified correct. | No change. |
| B8 | INFO | `analysis.py` `paired_block_bootstrap_test` | p-value = `mean(bootstrap_means <= observed)`: for the preregistered "model better" direction (mean Δ < 0), small p supports H1 — correct one-sided circular bootstrap as documented. Verified correct. | No change. |

## Cross-adapter contract check (KuCoin = reference)

| Contract | KuCoin | Binance | HTX |
|---|---|---|---|
| Session-break gap recorded | ✓ (`websocket_reconnect`) | ✗ → **fixed (B1)** | n/a (uncertifiable by design) |
| Queue-drop trade gap | ✓ | ✓ | n/a (no queue) |
| Book coalescing without gap | ✓ | ✓ | n/a (inline yield) |
| Watchdog fields in health | ✓ | ✓ | partial (no watermark fields — acceptable: never certifiable) |
| Close promptness | ✓ (+ A4 on v3 branch) | ✓ (queue envelope) | ✗ → **fixed (B4)** |

## Hard rule compliance

B1 adds a missing fail-closed gap (never removes one); its revision bump is
cert-gated so a stale certification cannot bless a new capture. B4 is
teardown-only. No label, feature, scoring, or eligibility semantics touched;
no identity bump beyond the Binance adapter revision (capture-integrity only,
per the standing policy's own text).
