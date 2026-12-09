"""Cross-adapter sequenced-provider continuity contract (cycle-5 audit).

KuCoin earned its continuity contract by surviving three failed campaigns;
Binance's missing reconnect gap (cycle-5 audit B1) proved that contract must
be TESTED per adapter, not assumed from one implementation. Every sequenced
provider is parametrized through the same three checks here — a new adapter
fails loudly until it implements the contract. HTX is pinned separately as
diagnostic-only (never certifiable, excluded from the sequenced contract).
"""

import asyncio

import pytest
import websockets

from exchange_q.capture import CaptureHooks
from exchange_q.cli import _PROVIDER_CLASSES, SEQUENCED_PROVIDERS
from exchange_q.providers.base import ClockSanityGuard
from exchange_q.providers.binance_ws import BinanceSequencedProvider
from exchange_q.providers.htx_ws import HtxWebSocketProvider
from exchange_q.providers.kucoin_ws import KucoinSequencedProvider


class _BreakOnceContext:
    """Fails the session on entry after flagging the provider closed, so the
    reconnect handler runs (recording the gap) and the loop exits."""

    def __init__(self, provider):
        self._provider = provider

    async def __aenter__(self):
        self._provider._closed = True
        raise OSError("connection reset")

    async def __aexit__(self, *_args):
        return None


class _KucoinAdapter:
    name = "kucoin-sequenced"

    @staticmethod
    def make(hooks):
        return KucoinSequencedProvider(
            reconnect_backoff_cap_s=0,
            rest_post=lambda *_a, **_k: {
                "token": "t",
                "instanceServers": [{"endpoint": "wss://example.test", "pingInterval": 18000}],
            },
            rest_get=lambda *_a, **_k: 1,
            capture_hooks=hooks,
        )

    @staticmethod
    def arm(provider):
        provider._symbol = "btcusdt"
        provider._trade_watermark_ms = 900
        provider._last_trade_sequence = 42
        provider._last_ws_received_ms = 960

    @staticmethod
    def drive_break(provider):
        original = websockets.connect
        websockets.connect = lambda *_a, **_k: _BreakOnceContext(provider)
        try:

            async def _go():
                generator = provider.events("btcusdt")
                try:
                    await generator.__anext__()
                except StopAsyncIteration:
                    pass

            asyncio.run(_go())
        finally:
            websockets.connect = original

    @staticmethod
    def drop_trade(provider):
        provider._trade_queue = asyncio.Queue(maxsize=1)
        provider._trade_queue.put_nowait(
            {"topic": "/market/match:btcusdt", "data": {"time": 901, "sequence": 43}}
        )
        provider._offer_trade_message(
            {"topic": "/market/match:btcusdt", "data": {"time": 950, "sequence": 44}}
        )
        provider._flush_pending_trade_gaps()


class _BinanceAdapter:
    name = "binance-sequenced"

    @staticmethod
    def make(hooks):
        return BinanceSequencedProvider(
            rest_get=lambda *_a, **_k: {"serverTime": 1}, capture_hooks=hooks
        )

    @staticmethod
    def arm(provider):
        provider._symbol = "btcusdt"
        provider._trade_watermark_ms = 900
        provider._last_trade_id = 42
        provider._last_ws_received_ms = 960

    @staticmethod
    def drive_break(provider):
        original = websockets.connect
        websockets.connect = lambda *_a, **_k: _BreakOnceContext(provider)
        try:

            async def _go():
                generator = provider.events("btcusdt")
                try:
                    await generator.__anext__()
                except StopAsyncIteration:
                    pass

            asyncio.run(_go())
        finally:
            websockets.connect = original

    @staticmethod
    def drop_trade(provider):
        provider._queue = asyncio.Queue(maxsize=1)
        provider._note_queue_drop(
            {
                "stream": "btcusdt@trade",
                "data": {"e": "trade", "t": 43, "T": 950, "m": True, "p": "100", "q": "1"},
            }
        )


ADAPTERS = {
    "kucoin-sequenced": _KucoinAdapter,
    "binance-sequenced": _BinanceAdapter,
}


def _recorder(gaps):
    def _record(stream_kind, start_ms, end_ms, *, complete, first_sequence, last_sequence, reasons):
        gaps.append((stream_kind, start_ms, end_ms, complete, first_sequence, last_sequence, reasons))

    return _record


@pytest.mark.parametrize("provider_name", sorted(ADAPTERS))
def test_reconnect_gap_contract(provider_name):
    """A session break after trade activity must record a websocket_reconnect
    trades gap — the run must FAIL CLOSED on reconnects, never look clean."""
    adapter = ADAPTERS[provider_name]
    gaps = []
    provider = adapter.make(CaptureHooks(record_continuity_gap=_recorder(gaps)))
    adapter.arm(provider)
    adapter.drive_break(provider)

    assert provider.health().reconnects == 1
    assert provider.health().unresolved_gaps == 1
    trades_gaps = [gap for gap in gaps if gap[0] == "trades"]
    assert trades_gaps, f"{provider_name}: session break must record a trades gap"
    _, start_ms, end_ms, complete, first_seq, last_seq, reasons = trades_gaps[0]
    assert start_ms == 900  # the trade watermark
    assert end_ms >= 900
    assert complete is False
    assert first_seq == 42 and last_seq == 42
    assert reasons == ("websocket_reconnect",)


@pytest.mark.parametrize("provider_name", sorted(ADAPTERS))
def test_queue_drop_trade_contract(provider_name):
    """A trade dropped on a full queue must record a queue_drop_trade gap and
    increment the drop + unresolved counters — never a silent discard."""
    adapter = ADAPTERS[provider_name]
    gaps = []
    provider = adapter.make(CaptureHooks(record_continuity_gap=_recorder(gaps)))
    adapter.arm(provider)
    adapter.drop_trade(provider)

    assert provider.health().queue_dropped_trades == 1
    assert provider.health().unresolved_gaps == 1
    trades_gaps = [gap for gap in gaps if gap[0] == "trades"]
    assert trades_gaps, f"{provider_name}: trade queue drop must record a gap"
    _, start_ms, _end_ms, complete, _first, _last, reasons = trades_gaps[0]
    assert start_ms == 900
    assert complete is False
    assert reasons == ("queue_drop_trade",)


@pytest.mark.parametrize("provider_name", sorted(ADAPTERS))
def test_watchdog_health_fields_contract(provider_name):
    """health() must always expose the watchdog/visibility fields the runner
    reads (with getattr fallbacks) — a missing field is a silent watchdog
    behavioral difference between adapters."""
    adapter = ADAPTERS[provider_name]
    provider = adapter.make(CaptureHooks())
    adapter.arm(provider)
    health = provider.health()
    assert health.last_ws_received_ms == 960
    assert health.trade_watermark_ms == 900
    assert health.pending_events is not None
    assert health.queue_dropped_trades == 0
    assert health.queue_dropped_books == 0
    assert health.unresolved_gaps == 0


def test_htx_is_diagnostic_only():
    """HTX cannot certify capture continuity — pinned so it can never drift
    into producing scoreable primary labels."""
    health = HtxWebSocketProvider().health()
    assert health.coverage_certifiable is False


def test_every_sequenced_provider_is_under_contract():
    """A new sequenced provider must be added to the contract suite — the
    registry check makes forgetting it a visible test failure."""
    for name in SEQUENCED_PROVIDERS:
        assert name in ADAPTERS, f"{name} is not covered by the provider contract tests"
        assert getattr(_PROVIDER_CLASSES[name], "adapter_revision", None), (
            f"{name} must declare an adapter_revision"
        )


@pytest.mark.parametrize("provider_name", sorted(ADAPTERS))
def test_dropped_trades_block_coverage_certification(provider_name):
    """DEF-1 (cycle-6 audit): a provider that dropped queued trades must NOT
    report coverage_certifiable — eligibility gating reads this flag, so a
    dropped-trade provider that still looks healthy would let _resolve()
    mark post-drop windows complete."""
    adapter = ADAPTERS[provider_name]
    gaps = []
    provider = adapter.make(CaptureHooks(record_continuity_gap=_recorder(gaps)))
    adapter.arm(provider)
    # Simulate a fully healthy base state so only the drop counters differ.
    provider._connected = True
    provider._depth.synchronized = True
    provider._clock_uncertainty_ms = 10.0
    assert provider.health().coverage_certifiable is True

    adapter.drop_trade(provider)

    health = provider.health()
    assert health.queue_dropped_trades >= 1
    assert health.unresolved_gaps >= 1
    assert health.coverage_certifiable is False


def test_clock_sanity_guard_refuses_beyond_tolerance():
    """Cycle-2: the guard accepts sane timestamps, refuses poisoned ones, and
    tracks the observed-skew watermark + refusal counter for health surfacing."""
    guard = ClockSanityGuard(tolerance_ms=1_000)
    assert guard.check(exchange_time_ms=10_000, received_ms=10_500) is True
    assert guard.check(exchange_time_ms=10_000, received_ms=62_000) is False
    assert guard.skew_events == 1
    assert guard.max_observed_skew_ms == 52_000.0
    assert "clock_skew" in guard.last_skew_detail
    guard.reset_session()
    assert guard.max_observed_skew_ms == 0.0
    assert guard.skew_events == 1  # lifetime refusals survive the reset


def test_kucoin_trade_with_poisoned_timestamp_is_refused_with_gap():
    """Cycle-2 Anomaly A: a trade whose exchange timestamp skews beyond the
    tolerance is refused and recorded as a clock_skew gap — never silently
    trusted into the wrong slot window."""
    gaps = []
    provider = KucoinSequencedProvider(
        rest_get=lambda *_a, **_k: 1,
        capture_hooks=CaptureHooks(record_continuity_gap=_recorder(gaps)),
    )
    provider._clock = ClockSanityGuard(tolerance_ms=1_000)
    events = asyncio.run(
        provider._trade_events(
            {
                "sequence": "7",
                "tradeId": "7",
                "side": "buy",
                "price": "100",
                "size": "1",
                "time": 1_000,  # received at 60_000 → 59 s skew
            },
            "btcusdt",
            60_000,
            "sess",
        )
    )
    assert events == []
    assert provider._clock.skew_events == 1
    trades_gaps = [gap for gap in gaps if gap[0] == "trades"]
    assert trades_gaps and trades_gaps[0][-1] == ("clock_skew",)
    health = provider.health()
    assert health.clock_skew_events == 1
    assert health.max_observed_skew_ms == 59_000.0
    assert health.stream_gap_reasons == ("clock_skew",)


def test_binance_first_book_queue_drop_records_no_zero_length_gap():
    """Adversarial review D3 (Binance branch): coalescing the FIRST book of a
    session (book watermark still None) must not fabricate a zero-length
    books gap row — the counter and detail still fire."""
    gaps = []
    provider = BinanceSequencedProvider(
        capture_hooks=CaptureHooks(record_continuity_gap=_recorder(gaps))
    )
    provider._symbol = "btcusdt"
    provider._book_watermark_ms = None
    provider._queue = asyncio.Queue(maxsize=1)
    provider._note_queue_drop(
        {"stream": "btcusdt@depth", "data": {"e": "depthUpdate", "E": 5, "U": 1, "u": 2}}
    )
    assert provider._queue_dropped_books == 1
    assert gaps == []
    assert "queue_drop" in provider._detail


def test_htx_book_skew_refusal_records_books_stream_gap():
    """Adversarial review D2: a refused BOOK timestamp must land on the
    books stream — the old hard-coded 'trades' stream_kind wrote the wrong
    evidence row (harmless only while HTX is non-certifying)."""
    gaps = []
    provider = HtxWebSocketProvider(
        capture_hooks=CaptureHooks(record_continuity_gap=_recorder(gaps))
    )
    provider._clock = ClockSanityGuard(tolerance_ms=1_000)
    assert provider._refuse_skewed(1_000, 60_000, "books") is True
    assert provider._refuse_skewed(1_000, 60_000) is True  # default stays trades
    kinds = [(gap[0], gap[-1]) for gap in gaps]
    assert ("books", ("clock_skew",)) in kinds
    assert ("trades", ("clock_skew",)) in kinds
