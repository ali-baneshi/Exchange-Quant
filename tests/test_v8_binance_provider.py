import asyncio
import json

import pytest

from exchange_q.capture import CaptureHooks
from exchange_q.providers.binance_ws import BinanceDepthBook, BinanceSequencedProvider


def test_depth_book_resync_after_gap():
    book = BinanceDepthBook()
    book.load_snapshot({"lastUpdateId": 100, "bids": [["99", "1"]], "asks": [["101", "1"]]})
    first = {
        "U": 101,
        "u": 102,
        "E": 1000,
        "b": [["99", "2"]],
        "a": [],
    }
    assert book.apply(first) is True
    with pytest.raises(ValueError, match="depth sequence gap"):
        book.apply({"U": 200, "u": 201, "E": 1001, "b": [], "a": []})


def test_trade_gap_is_unrecovered_and_flagged_fail_closed():
    from exchange_q.capture import CaptureHooks

    recorded_gaps = []
    rest_calls = []

    def _rest_get(path, params):
        rest_calls.append(path)
        return {"serverTime": 1}

    provider = BinanceSequencedProvider(
        rest_get=_rest_get,
        capture_hooks=CaptureHooks(
            record_continuity_gap=lambda *args, **kwargs: recorded_gaps.append((args, kwargs))
        ),
    )
    provider._last_trade_id = 5
    provider._trade_watermark_ms = 105
    events = asyncio.run(
        provider._trade_events(
            {"t": 8, "T": 108, "m": True, "p": "100", "q": "1"},
            "btcusdt",
            109,
            "sess",
        )
    )
    assert [event.sequence for event in events] == [8]
    assert provider._last_trade_id == 8
    assert provider._unresolved_gaps == 1
    assert provider.health().trade_sequence_gaps == 1
    assert rest_calls == []
    assert len(recorded_gaps) == 1
    args, kwargs = recorded_gaps[0]
    assert args == ("trades", 105, 108)
    assert kwargs["complete"] is False
    assert kwargs["first_sequence"] == 6
    assert kwargs["last_sequence"] == 7
    assert kwargs["reasons"] == ("unrecovered_trade_gap",)


def test_duplicate_trade_id_is_ignored():
    provider = BinanceSequencedProvider(rest_get=lambda *_args, **_kwargs: {"serverTime": 1})
    provider._last_trade_id = 5
    events = asyncio.run(
        provider._trade_events(
            {"t": 5, "T": 100, "m": False, "p": "100", "q": "1"},
            "btcusdt",
            101,
            "sess",
        )
    )
    assert events == []


class _FullSocket:
    """Yields N JSON-encoded messages; the queue under test is full."""

    def __init__(self, messages):
        self._messages = [json.dumps(m) for m in messages]

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._messages:
            raise StopAsyncIteration
        return self._messages.pop(0)


def test_pump_records_gap_when_trade_queue_full():
    recorded_gaps = []

    def _record(stream_kind, start_ms, end_ms, *, complete, first_sequence, last_sequence, reasons):
        recorded_gaps.append(
            (stream_kind, start_ms, end_ms, complete, first_sequence, last_sequence, reasons)
        )

    provider = BinanceSequencedProvider(
        rest_get=lambda *_args, **_kwargs: {"serverTime": 1},
        capture_hooks=CaptureHooks(record_continuity_gap=_record),
    )
    provider._symbol = "btcusdt"
    provider._queue = asyncio.Queue(maxsize=1)
    provider._last_trade_id = 10
    provider._trade_watermark_ms = 500
    queue = provider._queue
    queue.put_nowait({"e": "trade", "t": 11, "T": 501, "m": False, "p": "100", "q": "1"})
    overflow = [
        {"stream": "btcusdt@trade", "data": {"e": "trade", "t": 12, "T": 502, "m": True, "p": "101", "q": "1"}},
        {"stream": "btcusdt@trade", "data": {"e": "trade", "t": 13, "T": 503, "m": False, "p": "102", "q": "1"}},
    ]
    asyncio.run(provider._pump(_FullSocket(overflow), queue))
    assert provider._queue_dropped_trades == 2
    assert provider._unresolved_gaps == 2
    assert provider.health().queue_dropped_trades == 2
    assert provider.health().last_ws_received_ms is not None
    assert len(recorded_gaps) == 2
    first, second = recorded_gaps
    assert first[0] == "trades"
    assert first[1] == 500
    assert first[3] is False
    assert first[4] == 11
    assert first[5] == 12
    assert first[6] == ("queue_drop_trade",)
    assert second[5] == 13
    assert provider._detail.startswith("queue_drop_trade")


def test_pump_counts_book_drop_without_gap():
    provider = BinanceSequencedProvider(rest_get=lambda *_args, **_kwargs: {"serverTime": 1})
    provider._symbol = "btcusdt"
    provider._queue = asyncio.Queue(maxsize=1)
    queue = provider._queue
    queue.put_nowait({"stream": "btcusdt@depth", "data": {"e": "depthUpdate", "U": 1, "u": 2}})
    overflow = [
        {"stream": "btcusdt@depth", "data": {"e": "depthUpdate", "U": 2, "u": 3, "E": 600}},
        {"stream": "btcusdt@depth", "data": {"e": "depthUpdate", "U": 3, "u": 4, "E": 601}},
    ]
    asyncio.run(provider._pump(_FullSocket(overflow), queue))
    assert provider._queue_dropped_books == 2
    assert provider._unresolved_gaps == 0
    assert provider.health().queue_dropped_books == 2
    assert provider._detail.startswith("queue_drop_book")


def test_health_reports_queue_and_watchdog_fields():
    provider = BinanceSequencedProvider(rest_get=lambda *_args, **_kwargs: {"serverTime": 1})
    provider._last_ws_received_ms = 1234
    provider._queue_dropped_trades = 1
    provider._queue_dropped_books = 2
    health = provider.health()
    assert health.last_ws_received_ms == 1234
    assert health.queue_dropped_trades == 1
    assert health.queue_dropped_books == 2


def test_session_break_records_websocket_reconnect_gap():
    """B1 (cycle-5 audit, adapter v2): a session break after trade activity
    records a websocket_reconnect trades gap — Binance captures must fail
    closed on reconnects exactly like KuCoin ones, instead of looking clean
    (unresolved_gaps == 0) while the stream was down."""
    recorded_gaps = []

    def _record(stream_kind, start_ms, end_ms, *, complete, first_sequence, last_sequence, reasons):
        recorded_gaps.append(
            (stream_kind, start_ms, end_ms, complete, first_sequence, last_sequence, reasons)
        )

    provider = BinanceSequencedProvider(
        rest_get=lambda *_args, **_kwargs: {"serverTime": 1},
        capture_hooks=CaptureHooks(record_continuity_gap=_record),
    )
    provider._symbol = "btcusdt"
    provider._trade_watermark_ms = 900
    provider._last_trade_id = 42

    class _ReconnectContext:
        async def __aenter__(self):
            provider._closed = True  # one attempt only; except handler still runs
            raise OSError("connection reset")

        async def __aexit__(self, *_args):
            return None

    def _connect(*_args, **_kwargs):
        return _ReconnectContext()

    import websockets as _websockets

    original_connect = _websockets.connect
    _websockets.connect = _connect
    try:
        async def _drive():
            generator = provider.events("btcusdt")
            try:
                await generator.__anext__()
            except (StopAsyncIteration, RuntimeError, OSError):
                pass

        asyncio.run(_drive())
    finally:
        _websockets.connect = original_connect

    assert provider._unresolved_gaps == 1
    trades_gaps = [gap for gap in recorded_gaps if gap[0] == "trades"]
    assert trades_gaps, "session break after trade activity must record a trades gap"
    _, start_ms, end_ms, complete, first_seq, last_seq, reasons = trades_gaps[0]
    assert start_ms == 900
    assert end_ms >= 900
    assert complete is False
    assert first_seq == 42 and last_seq == 42
    assert reasons == ("websocket_reconnect",)


def test_session_break_before_first_trade_records_nothing():
    """No trade activity yet -> no trade watermark -> no trades gap (there is
    no trade continuity to defect); reconnect counter still increments."""
    recorded_gaps = []
    provider = BinanceSequencedProvider(
        rest_get=lambda *_args, **_kwargs: {"serverTime": 1},
        capture_hooks=CaptureHooks(
            record_continuity_gap=lambda *a, **k: recorded_gaps.append((a, k))
        ),
    )
    provider._symbol = "btcusdt"

    class _ReconnectContext:
        async def __aenter__(self):
            provider._closed = True  # one attempt only
            raise OSError("connection reset")

        async def __aexit__(self, *_args):
            return None

    def _connect(*_args, **_kwargs):
        return _ReconnectContext()

    import websockets as _websockets

    original_connect = _websockets.connect
    _websockets.connect = _connect
    try:
        async def _drive():
            generator = provider.events("btcusdt")
            try:
                await generator.__anext__()
            except (StopAsyncIteration, RuntimeError, OSError):
                pass

        asyncio.run(_drive())
    finally:
        _websockets.connect = original_connect

    assert provider._reconnects == 1
    assert recorded_gaps == []
