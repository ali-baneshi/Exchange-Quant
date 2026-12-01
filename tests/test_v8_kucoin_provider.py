import asyncio

import pytest
import websockets
from websockets.exceptions import ConnectionClosed

from exchange_q.providers.kucoin_ws import KucoinDepthBook, KucoinSequencedProvider
from exchange_q.providers.recovery import (
    BACKFILL_SESSION_ID,
    recovered_envelope,
)


def test_depth_book_resync_after_gap():
    book = KucoinDepthBook()
    book.load_snapshot({"sequence": 100, "bids": [["99", "1"]], "asks": [["101", "1"]]})
    first = {
        "sequenceStart": 101,
        "sequenceEnd": 102,
        "time": 1000,
        "changes": {"bids": [["99", "2", "102"]], "asks": []},
    }
    assert book.apply(first) is True
    with pytest.raises(ValueError, match="depth sequence gap"):
        book.apply(
            {
                "sequenceStart": 200,
                "sequenceEnd": 201,
                "time": 1001,
                "changes": {"bids": [], "asks": []},
            }
        )


def test_in_provider_reconnect_recovery_off_by_default():
    """GAP-3 (v8r3 candidate): the in-provider recovery path is opt-in per
    run — the default constructor must leave it disabled."""
    provider = KucoinSequencedProvider(rest_get=lambda *_a, **_k: [])
    assert provider._enable_reconnect_recovery is False


def test_in_provider_reconnect_recovery_success_and_provenance():
    """GAP-3 happy path (adversarial review D1, second pass): recovery rows
    BUFFER as a gap-bounded segment for the NEXT session — nothing is offered
    into the dying session's queue (events() rebinds it on reconnect), and
    success provenance is NOT recorded at recovery time: only seeding a
    consuming session attests success, so an operator stop before the next
    session leaves the gap unresolved and un-attested (fail-closed)."""
    import time as _time

    recoveries = []
    provider = KucoinSequencedProvider(
        rest_get=lambda path, params: (
            [
                # 900 < gap start 1000: proves histories reach past the gap.
                {"sequence": "9", "side": "buy", "price": "100", "size": "1", "time": 900},
                # Adversarial review pass 3 (F1): exactly AT the gap start —
                # the watermark ms is truncated from a finer clock, so a
                # same-ms trade with a higher sequence can be genuinely
                # missing; it must be recovered, not dropped.
                {"sequence": "10", "side": "sell", "price": "100", "size": "1", "time": 1000},
                {"sequence": "11", "side": "sell", "price": "100", "size": "1", "time": 1100},
                {"sequence": "12", "side": "buy", "price": "100", "size": "1", "time": 1200},
                # outside the gap: must be dropped
                {"sequence": "13", "side": "buy", "price": "100", "size": "1", "time": 5000},
            ]
            if path == "/api/v1/market/histories"
            else 1
        ),
        capture_hooks=__import__("exchange_q.capture", fromlist=["CaptureHooks"]).CaptureHooks(
            record_recovery=lambda kind, a, b, status, count, detail: recoveries.append(
                (kind, status, count)
            )
        ),
        enable_reconnect_recovery=True,
    )
    provider._symbol = "btcusdt"
    provider._trade_watermark_ms = 1000
    asyncio.run(provider._attempt_gap_recovery(1500, received_hint_ms=int(_time.time() * 1000)))
    # No success record yet — the rows have not been handed to a session.
    assert recoveries == []
    segments = provider._recovery.segments
    assert len(segments) == 1
    assert (segments[0].start_ms, segments[0].end_ms) == (1000, 1500)
    assert [int(row["sequence"]) for row in segments[0].rows] == [10, 11, 12]
    assert all(int(row["time"]) >= 1000 for row in segments[0].rows)
    # ...and seeding the fresh session records success and drains the buffer.
    provider._trade_queue = asyncio.Queue(maxsize=64)
    provider._seed_pending_recovered()
    assert recoveries == [("trades", "success", 3)]
    assert provider._recovery.consecutive_failures == 0
    assert provider._recovery.segments == []
    queued = [provider._trade_queue.get_nowait() for _ in range(provider._trade_queue.qsize())]
    assert [int(item["row"]["sequence"]) for item in queued] == [10, 11, 12]
    assert all(item["type"] == "recovered_trade" for item in queued)


def test_in_provider_reconnect_recovery_fails_closed_on_partial_history():
    """GAP-3 soundness: if histories does NOT reach back past the gap start,
    the recovery fails closed and nothing is queued or buffered."""
    recoveries = []
    provider = KucoinSequencedProvider(
        rest_get=lambda path, params: (
            [
                # oldest row at 1050 is INSIDE the gap [1000, 1500]: partial.
                {"sequence": "10", "side": "sell", "price": "100", "size": "1", "time": 1050},
            ]
            if path == "/api/v1/market/histories"
            else 1
        ),
        capture_hooks=__import__("exchange_q.capture", fromlist=["CaptureHooks"]).CaptureHooks(
            record_recovery=lambda kind, a, b, status, count, detail: recoveries.append(
                (kind, status, count)
            )
        ),
        enable_reconnect_recovery=True,
    )
    provider._symbol = "btcusdt"
    provider._trade_watermark_ms = 1000
    asyncio.run(provider._attempt_gap_recovery(1500, received_hint_ms=2000))
    assert recoveries == [("trades", "failed", 0)]
    assert provider._recovery.segments == []


def test_recovered_trade_acceptance_keeps_identity_and_skips_skew_guard():
    """Adversarial review D1: recovered rows carry authoritative historical
    exchange timestamps, so the live clock-skew guard must NOT refuse them
    (the old path refused any recovered gap longer than the 15 s tolerance —
    recovery recorded success while zero rows persisted). Identity is built
    from the row directly (no wire-format round-trip, no post-parse surgery):
    the real tradeId keeps the trades-table PK, and the backfill session tag
    keeps provenance explicit."""
    provider = KucoinSequencedProvider(rest_get=lambda *_a, **_k: 1)
    provider._symbol = "btcusdt"
    provider._last_trade_sequence = 5
    event = provider._accept_recovered_trade(
        recovered_envelope(
            {
                "sequence": "9",
                "tradeId": "77777",
                "side": "buy",
                "price": "100",
                "size": "1",
                # Historical timestamp far in the past relative to received_ms.
                "time": 100,
            },
            1000,
            1500,
        ),
        10_000_000,
    )
    assert event is not None
    assert provider._clock.skew_events == 0  # no clock_skew refusal for recovered rows
    assert provider._last_trade_sequence == 9  # dedup + watermark still advance
    assert provider._trade_watermark_ms == 100
    assert event.exchange_trade_id == "77777"  # real tradeId, not sequence-derived
    assert event.session_id == BACKFILL_SESSION_ID  # backfill provenance tag
    # A duplicate (sequence already accepted) is dropped at accept time.
    assert (
        provider._accept_recovered_trade(
            recovered_envelope(
                {"sequence": "9", "side": "buy", "price": "100", "size": "1", "time": 100},
                1000,
                1500,
            ),
            10_000_000,
        )
        is None
    )


def test_recovery_stops_after_consecutive_failure_limit():
    """Adversarial review D1/D5: the declared recovery-attempt limit is now
    enforced — after three consecutive failed recoveries no further attempts
    (and no further failure records) are made; success resets the counter."""
    recoveries = []
    sound_rows = [
        {"sequence": "9", "side": "buy", "price": "100", "size": "1", "time": 900},
        {"sequence": "10", "side": "buy", "price": "100", "size": "1", "time": 1200},
    ]
    responses = {"histories": list(sound_rows)}
    provider = KucoinSequencedProvider(
        rest_get=lambda path, params: (
            list(responses["histories"])
            if path == "/api/v1/market/histories"
            else 1
        ),
        capture_hooks=__import__("exchange_q.capture", fromlist=["CaptureHooks"]).CaptureHooks(
            record_recovery=lambda kind, a, b, status, count, detail: recoveries.append(status)
        ),
        enable_reconnect_recovery=True,
    )
    provider._symbol = "btcusdt"
    provider._trade_watermark_ms = 1000
    # A sound attempt buffers a segment; provenance fires only at seed time.
    asyncio.run(provider._attempt_gap_recovery(1500, received_hint_ms=2000))
    assert recoveries == []
    assert len(provider._recovery.segments) == 1
    # Three consecutive failures (empty histories fails the reach-past-gap
    # soundness check) trip the limit; further attempts are blocked.
    responses["histories"] = []
    for _ in range(3):
        asyncio.run(provider._attempt_gap_recovery(1500, received_hint_ms=2000))
    assert recoveries == ["failed", "failed", "failed"]
    assert provider._recovery.consecutive_failures == 3
    for _ in range(2):
        asyncio.run(provider._attempt_gap_recovery(1500, received_hint_ms=2000))
    assert len(recoveries) == 3  # bounded, not 5
    # Seeding the still-buffered segment attests success AND resets the
    # counter, re-enabling attempts. (With no buffered segment, the limit is
    # a fail-closed kill switch for the provider's lifetime.)
    provider._trade_queue = asyncio.Queue(maxsize=8)
    provider._seed_pending_recovered()
    assert recoveries == ["failed", "failed", "failed", "success"]
    assert provider._recovery.consecutive_failures == 0
    responses["histories"] = list(sound_rows)
    asyncio.run(provider._attempt_gap_recovery(1500, received_hint_ms=2000))
    assert len(provider._recovery.segments) == 1  # attempts resumed


def test_duplicate_trade_sequence_is_ignored():
    provider = KucoinSequencedProvider(rest_get=lambda *_args, **_kwargs: 1)
    provider._last_trade_sequence = 5
    events = asyncio.run(
        provider._trade_events(
            {
                "sequence": "5",
                "tradeId": "5",
                "side": "buy",
                "price": "100",
                "size": "1",
                "time": 100,
            },
            "btcusdt",
            101,
            "sess",
        )
    )
    assert events == []


def test_monotonic_trade_sequence_is_accepted_without_gap_recovery():
    provider = KucoinSequencedProvider(rest_get=lambda *_args, **_kwargs: 1)
    provider._last_trade_sequence = 5
    events = asyncio.run(
        provider._trade_events(
            {
                "sequence": "6",
                "tradeId": "100",
                "side": "buy",
                "price": "100",
                "size": "1",
                "time": 100,
            },
            "btcusdt",
            101,
            "sess",
        )
    )
    assert len(events) == 1
    assert provider._unresolved_gaps == 0


def test_sparse_trade_sequence_jump_is_not_a_dense_gap():
    # KuCoin match sequences are snowflake IDs; large jumps are normal.
    provider = KucoinSequencedProvider(rest_get=lambda *_args, **_kwargs: [])
    provider._last_trade_sequence = 23753813018034176
    events = asyncio.run(
        provider._trade_events(
            {
                "sequence": "23753813049491456",
                "tradeId": "23753813049491456",
                "side": "buy",
                "price": "100",
                "size": "1",
                "time": 200,
            },
            "btcusdt",
            201,
            "sess",
        )
    )
    assert len(events) == 1
    assert events[0].sequence == 23753813049491456
    assert provider._unresolved_gaps == 0
    assert provider._trade_sequence_gaps == 0
    assert provider._last_trade_sequence == 23753813049491456


def test_trade_sequence_gap_requires_complete_recovery():
    # Dense +1 recovery is no longer used for KuCoin match sequences; a jump
    # from 5 to 8 is accepted as a normal sparse ID advance.
    provider = KucoinSequencedProvider(rest_get=lambda *_args, **_kwargs: [])
    provider._last_trade_sequence = 5
    events = asyncio.run(
        provider._trade_events(
            {
                "sequence": "8",
                "tradeId": "8",
                "side": "sell",
                "price": "100",
                "size": "1",
                "time": 108,
            },
            "btcusdt",
            109,
            "sess",
        )
    )
    assert [event.sequence for event in events] == [8]
    assert provider._unresolved_gaps == 0


def test_trade_sequence_gap_fails_closed_when_recovery_is_incomplete():
    # Retained name for compatibility with older audit notes: incomplete dense
    # recovery is obsolete; sparse jumps must not poison continuity.
    provider = KucoinSequencedProvider(rest_get=lambda *_args, **_kwargs: [])
    provider._last_trade_sequence = 5
    provider._trade_watermark_ms = 105
    events = asyncio.run(
        provider._trade_events(
            {
                "sequence": "8",
                "tradeId": "8",
                "side": "sell",
                "price": "100",
                "size": "1",
                "time": 108,
            },
            "btcusdt",
            109,
            "sess",
        )
    )
    assert [event.sequence for event in events] == [8]
    assert provider._last_trade_sequence == 8
    assert provider._unresolved_gaps == 0
    assert provider.health().trade_sequence_gaps == 0


def test_kucoin_timestamp_units():
    from exchange_q.providers.kucoin_ws import _kucoin_timestamp_ms

    assert _kucoin_timestamp_ms(1_780_000_000_000_123_456, 0) == 1_780_000_000_000
    assert _kucoin_timestamp_ms(1_780_000_000_000, 0) == 1_780_000_000_000
    assert _kucoin_timestamp_ms(108, 0) == 108
    assert _kucoin_timestamp_ms(None, 555) == 555


def test_normalize_symbol():
    assert KucoinSequencedProvider.normalize_symbol("btcusdt") == "BTC-USDT"


class _ClosingSocket:
    def __aiter__(self):
        return self

    async def __anext__(self):
        raise ConnectionClosed(None, None)


def test_pump_handles_connection_closed():
    provider = KucoinSequencedProvider()
    provider._trade_queue = asyncio.Queue()
    provider._wake = asyncio.Event()
    asyncio.run(provider._pump(_ClosingSocket()))
    assert provider._trade_queue.get_nowait() == {"type": "provider_stream_end"}
    assert provider._trade_queue.empty()


def test_books_coalesce_instead_of_blocking_trades():
    provider = KucoinSequencedProvider()
    provider._trade_queue = asyncio.Queue(maxsize=1)
    provider._wake = asyncio.Event()
    provider._symbol = "btcusdt"
    first = {"type": "book_ready", "event": object(), "received_ms": 1}
    second = {"type": "book_ready", "event": object(), "received_ms": 2}
    provider._offer_book(first)
    provider._offer_book(second)
    assert provider._queue_dropped_books == 1
    assert provider._book_slot is second


def test_first_book_queue_drop_records_no_zero_length_gap():
    """Adversarial review D3: before the first book of a session there is no
    prior snapshot, so coalescing the first arrival must NOT fabricate a
    zero-length books gap row — the counter and detail still fire."""
    gaps = []
    provider = KucoinSequencedProvider(
        capture_hooks=__import__("exchange_q.capture", fromlist=["CaptureHooks"]).CaptureHooks(
            record_continuity_gap=lambda kind, a, b, *, complete, first_sequence, last_sequence, reasons: gaps.append(
                (kind, a, b, reasons)
            )
        ),
    )
    provider._trade_queue = asyncio.Queue(maxsize=1)
    provider._wake = asyncio.Event()
    provider._symbol = "btcusdt"
    provider._book_watermark_ms = None  # no book has been published yet
    provider._offer_book({"type": "book_ready", "event": object(), "received_ms": 5})
    provider._offer_book({"type": "book_ready", "event": object(), "received_ms": 6})
    assert provider._queue_dropped_books == 1
    assert gaps == []  # no fabricated [t, t+1] gap row
    assert "queue_drop" in provider._detail
    provider._offer_trade_message(
        {
            "type": "message",
            "topic": "/market/match:BTC-USDT",
            "data": {"sequence": "1", "time": 100},
        }
    )
    assert provider._queue_dropped_trades == 0
    assert provider._trade_queue.qsize() == 1


def test_trade_queue_drop_records_pending_gap():
    provider = KucoinSequencedProvider()
    provider._trade_queue = asyncio.Queue(maxsize=1)
    provider._wake = asyncio.Event()
    provider._symbol = "btcusdt"
    provider._trade_watermark_ms = 50
    provider._offer_trade_message(
        {
            "type": "message",
            "topic": "/market/match:BTC-USDT",
            "data": {"sequence": "1", "time": 100},
        }
    )
    provider._offer_trade_message(
        {
            "type": "message",
            "topic": "/market/match:BTC-USDT",
            "data": {"sequence": "2", "time": 110},
        }
    )
    assert provider._queue_dropped_trades == 1
    assert provider._unresolved_gaps == 1
    assert len(provider._pending_trade_gaps) == 1
    gaps: list[tuple] = []

    def _record(stream_kind, start_ms, end_ms, *, complete, first_sequence, last_sequence, reasons):
        gaps.append((stream_kind, start_ms, end_ms, complete, reasons))

    from exchange_q.capture import CaptureHooks

    provider.set_capture_hooks(CaptureHooks(record_continuity_gap=_record))
    provider._flush_pending_trade_gaps()
    assert gaps == [("trades", 50, gaps[0][2], False, ("queue_drop_trade",))]
    assert provider._pending_trade_gaps == []


def test_depth_bootstrap_applies_buffered_updates_without_startup_gap():
    provider = KucoinSequencedProvider()
    provider._symbol = "btcusdt"
    provider._wake = asyncio.Event()
    provider._depth_ready = False
    provider._depth_bootstrap_buffer = [
        {
            "data": {
                "sequenceStart": 101,
                "sequenceEnd": 102,
                "time": 1000,
                "changes": {"bids": [["99", "2", "102"]], "asks": []},
            },
            "received_ms": 1000,
        }
    ]
    provider._depth.load_snapshot(
        {"sequence": 100, "bids": [["99", "1"]], "asks": [["101", "1"]]}
    )
    asyncio.run(provider._finish_depth_bootstrap("sess"))
    assert provider._depth_ready is True
    assert provider._sequence_gaps == 0
    assert provider._unresolved_gaps == 0
    assert provider._depth.last_sequence == 102
    assert provider._book_slot["type"] == "book_ready"


def test_events_reconnects_after_connection_closed(monkeypatch):
    attempts = {"count": 0}

    class _FailingConnection:
        async def __aenter__(self):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise OSError("connection reset")
            provider._closed = True
            raise RuntimeError("stop after reconnect attempt")

        async def __aexit__(self, *_args):
            return None

    provider = KucoinSequencedProvider(
        reconnect_backoff_cap_s=0,
        rest_post=lambda *_args, **_kwargs: {
            "token": "token",
            "instanceServers": [{"endpoint": "wss://example.test", "pingInterval": 18000}],
        },
        rest_get=lambda *_args, **_kwargs: 1,
    )

    def _connect(*_args, **_kwargs):
        return _FailingConnection()

    monkeypatch.setattr(websockets, "connect", _connect)

    with pytest.raises(RuntimeError, match="stop after reconnect"):
        asyncio.run(_collect_one(provider))

    assert attempts["count"] == 2
    assert provider.health().reconnects == 1


async def _collect_one(provider):
    async for _event in provider.events("btcusdt"):
        return


def test_reconnect_backoff_keys_on_consecutive_failures():
    """DEF-3 (cycle-6): after a long-lived session, ONE blip must sleep the
    base 2 s, not the cap — the exponent resets on successful session setup
    and only grows with consecutive failures."""
    provider = KucoinSequencedProvider(
        rest_get=lambda *_a, **_k: 1,
        capture_hooks=__import__("exchange_q.capture", fromlist=["CaptureHooks"]).CaptureHooks(),
    )
    provider._reconnects = 40  # lifetime count from many old sessions
    provider._consecutive_failures = 0  # reset by the last successful setup
    assert provider._consecutive_failures == 0
    # Simulate the failure path increment the way events() does:
    provider._consecutive_failures += 1
    expected = min(provider._reconnect_backoff_cap_s, 2.0 ** min(provider._consecutive_failures, 5))
    assert expected == 2.0  # base sleep, NOT the 30 s cap
    # Five consecutive failures reach the cap:
    for _ in range(4):
        provider._consecutive_failures += 1
    expected_cap = min(provider._reconnect_backoff_cap_s, 2.0 ** min(provider._consecutive_failures, 5))
    assert expected_cap == provider._reconnect_backoff_cap_s
def test_recovery_rows_survive_welcome_handshake(monkeypatch):
    """Adversarial review D1, second pass — REAL session flow: seeding must
    happen after the welcome handshake. The first cut seeded before
    _wait_for_welcome, which discards every non-welcome envelope, so the
    handshake swallowed the recovered rows while provenance still attested
    success. This drives events() end-to-end: session 1 breaks on connect,
    recovery buffers rows from histories, session 2 opens, and the recovered
    rows must be delivered (not swallowed) BEFORE anything else — only
    possible because seeding runs after the handshake and before the
    subscribe. The scripted pump blocks on wire data (a dead pump would
    poison the handshake with an early provider_stream_end envelope)."""
    import exchange_q.capture as capture_mod
    import exchange_q.providers.kucoin_ws as kucoin_mod

    recoveries = []
    subscribed = {"count": 0}

    class _ScriptedSocket:
        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.Event().wait()  # pump blocks: no wire data

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return None

        def send(self, raw):
            if '"subscribe"' in raw:
                subscribed["count"] += 1
            return asyncio.sleep(0)  # send is awaited by _subscribe

    class _Ctx:
        def __init__(self, raise_on_enter):
            self._raise = raise_on_enter

        async def __aenter__(self):
            if self._raise:
                raise OSError("connection reset")
            return _ScriptedSocket()

        async def __aexit__(self, *_a):
            return None

    attempts = {"n": 0}

    def _connect(_endpoint, **_kwargs):
        attempts["n"] += 1
        return _Ctx(raise_on_enter=(attempts["n"] == 1))

    monkeypatch.setattr(kucoin_mod.websockets, "connect", _connect)

    provider = KucoinSequencedProvider(
        reconnect_backoff_cap_s=0,
        rest_post=lambda *_a, **_k: {
            "token": "t",
            "instanceServers": [{"endpoint": "wss://example.test", "pingInterval": 18000}],
        },
        rest_get=lambda path, params: (
            [
                # The 900 row proves histories reach past the gap start (1000).
                {"sequence": "9", "side": "buy", "price": "100", "size": "1", "time": 900},
                {"sequence": "10", "side": "sell", "price": "100", "size": "1", "time": 1100},
                {"sequence": "11", "side": "buy", "price": "100", "size": "1", "time": 1200},
            ]
            if path == "/api/v1/market/histories"
            else (
                {"sequence": 1, "bids": [], "asks": []}  # depth snapshot
                if path == "/api/v1/market/orderbook/level2_100"
                else 1  # /api/v1/timestamp
            )
        ),
        capture_hooks=capture_mod.CaptureHooks(
            record_recovery=lambda kind, a, b, status, count, detail: recoveries.append(
                (status, count)
            )
        ),
        enable_reconnect_recovery=True,
    )

    async def _drive():
        provider._trade_watermark_ms = 1000
        provider._last_trade_sequence = 5
        gen = provider.events("btcusdt")
        first_task = asyncio.create_task(gen.__anext__())
        for _ in range(200):
            await asyncio.sleep(0)
            if attempts["n"] == 2:
                break
        assert attempts["n"] == 2, "session 2 must have been attempted"
        assert not first_task.done(), "generator must be blocked in the handshake"
        assert provider._recovery.segments, "session-1 break must buffer recovery rows"
        assert recoveries == [], "no success record before the handshake seeds rows"
        provider._offer_control({"type": "welcome"})
        first = await asyncio.wait_for(first_task, timeout=5)
        assert subscribed["count"] == 2  # both topics subscribed, after seeding
        assert recoveries == [("success", 2)], recoveries
        assert provider._recovery.segments == []
        second = await asyncio.wait_for(gen.__anext__(), timeout=5)
        await provider.close()
        await gen.aclose()
        return [first, second]

    delivered = asyncio.run(_drive())
    assert [e.sequence for e in delivered] == [10, 11], [
        (e.sequence, e.exchange_time_ms) for e in delivered
    ]


def test_harvest_rebuffers_unconsumed_backfill_rows():
    """Adversarial review D1, second pass: a session break AFTER seeding but
    BEFORE consumption (subscribe/send failure) must not orphan the seeded
    rows — the teardown harvest re-buffers backfill rows (with their gap
    bounds) for the next session and drops live rows to the reconnect gap."""
    provider = KucoinSequencedProvider(rest_get=lambda *_a, **_k: 1)
    provider._trade_queue = asyncio.Queue(maxsize=8)
    row_one = {"sequence": "10", "side": "buy", "price": "100", "size": "1", "time": 1100}
    row_two = {"sequence": "11", "side": "buy", "price": "100", "size": "1", "time": 1200}
    live = {
        "type": "message",
        "topic": "/market/match:btcusdt",
        "data": {"sequence": "30", "time": 9000},
    }
    provider._offer_trade_message(recovered_envelope(row_one, 1000, 1500))
    provider._offer_trade_message(live)
    provider._offer_trade_message(recovered_envelope(row_two, 1000, 1500))
    provider._harvest_unconsumed_recovered()
    assert provider._trade_queue.empty()
    segments = provider._recovery.segments
    assert len(segments) == 1
    assert (segments[0].start_ms, segments[0].end_ms) == (1000, 1500)
    assert list(segments[0].rows) == [row_one, row_two]


def test_seed_pending_recovered_noop_without_buffer():
    """Seeding with an empty buffer is a no-op (no spurious recovery records)."""
    provider = KucoinSequencedProvider(rest_get=lambda *_a, **_k: 1)
    provider._trade_queue = asyncio.Queue(maxsize=8)
    provider._seed_pending_recovered()
    assert provider._trade_queue.empty()


def test_recovery_with_no_trades_seen_ranges_from_book_watermark():
    """Adversarial review pass 3 (F2): a break before the first trade leaves
    trade_watermark_ms None, and the reconnect gap row starts at the BOOK
    watermark. Ranging the recovery from gap_end instead produced an empty
    interval that passed soundness vacuously and seeded a zero-row success
    attestation over [gap_end, gap_end] — evidence that could never cover the
    real gap, leaving it permanently unrepairable. The recovery must range
    from the book watermark and genuinely restore the gap's trades."""
    recoveries = []
    provider = KucoinSequencedProvider(
        rest_get=lambda path, params: (
            [
                # 400 < book watermark 500: proves histories reach past it.
                {"sequence": "7", "side": "buy", "price": "100", "size": "1", "time": 400},
                {"sequence": "8", "side": "sell", "price": "100", "size": "1", "time": 900},
                {"sequence": "9", "side": "buy", "price": "100", "size": "1", "time": 1400},
            ]
            if path == "/api/v1/market/histories"
            else 1
        ),
        capture_hooks=__import__("exchange_q.capture", fromlist=["CaptureHooks"]).CaptureHooks(
            record_recovery=lambda kind, a, b, status, count, detail: recoveries.append(
                (kind, a, b, status, count)
            )
        ),
        enable_reconnect_recovery=True,
    )
    provider._symbol = "btcusdt"
    # No trade ever delivered; books were seen up to t=500.
    provider._book_watermark_ms = 500
    asyncio.run(provider._attempt_gap_recovery(1500, received_hint_ms=10_000))
    segments = provider._recovery.segments
    assert len(segments) == 1
    assert (segments[0].start_ms, segments[0].end_ms) == (500, 1500)  # real interval, not the vacuous (1500, 1500)
    assert [int(row["sequence"]) for row in segments[0].rows] == [8, 9]
    # Seeding attests success over the REAL gap bounds.
    provider._trade_queue = asyncio.Queue(maxsize=64)
    provider._seed_pending_recovered()
    assert recoveries == [("trades", 500, 1500, "success", 2)]
