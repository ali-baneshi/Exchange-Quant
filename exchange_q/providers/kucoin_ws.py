from __future__ import annotations

import asyncio
import json
import time
import urllib.parse
import urllib.request
import uuid
from decimal import Decimal
from typing import Any

import websockets
from websockets.exceptions import ConnectionClosed, InvalidStatus

from exchange_q.capture import CaptureHooks
from exchange_q.domain import BookEvent, TradeEvent
from exchange_q.providers.base import ClockSanityGuard, ProviderHealth

# KuCoin /market/match and /api/v1/market/histories payload times are
# nanoseconds; values that are already millisecond-scale are passed through.
_NANOSECOND_THRESHOLD_MS = 1_000_000_000_000_000


def _kucoin_timestamp_ms(value, fallback_ms: int) -> int:
    raw = int(value) if value is not None else int(fallback_ms)
    if raw > _NANOSECOND_THRESHOLD_MS:
        return raw // 1_000_000
    return raw


class KucoinSequencedProvider:
    name = "kucoin-sequenced"
    adapter_revision = "kucoin-spot-sequenced-v2"
    rest_endpoint = "https://api.kucoin.com"

    def __init__(
        self,
        *,
        reconnect_limit: int = 20,
        reconnect_backoff_cap_s: float = 30.0,
        max_clock_uncertainty_ms: float = 500.0,
        depth_resync_limit: int = 3,
        rest_get=None,
        rest_post=None,
        capture_hooks: CaptureHooks | None = None,
        enable_reconnect_recovery: bool = False,
    ):
        self._closed = False
        self._connected = False
        self._socket = None
        self._trade_queue: asyncio.Queue | None = None
        self._book_slot: dict[str, Any] | None = None
        self._wake: asyncio.Event | None = None
        self._stream_end_pending = False
        self._last_event_received_ms: int | None = None
        self._last_ws_received_ms: int | None = None
        self._reconnects = 0
        self._sequence_gaps = 0
        self._trade_sequence_gaps = 0
        self._book_sequence_gaps = 0
        self._unresolved_gaps = 0
        self._detail = ""
        self._reconnect_limit = reconnect_limit
        self._reconnect_backoff_cap_s = reconnect_backoff_cap_s
        # Cycle-6 audit DEF-3: backoff must key on CONSECUTIVE failures, not
        # the lifetime reconnect counter — otherwise a long-lived session
        # followed by one blip sleeps the cap immediately.
        self._consecutive_failures = 0
        self._max_clock_uncertainty_ms = max_clock_uncertainty_ms
        self._depth_resync_limit = depth_resync_limit
        self._rest_get = rest_get or self._http_get_json
        self._rest_post = rest_post or self._http_post_json
        self._custom_rest_get = rest_get is not None
        self._custom_rest_post = rest_post is not None
        self._capture_hooks = capture_hooks or CaptureHooks()
        self._last_trade_sequence: int | None = None
        self._last_depth_sequence: int | None = None
        self._trade_watermark_ms: int | None = None
        self._book_watermark_ms: int | None = None
        self._clock_offset_ms: float | None = None
        self._clock_uncertainty_ms: float | None = None
        self._depth = KucoinDepthBook()
        self._symbol = ""
        self._last_published_book: tuple[Decimal, Decimal, Decimal, Decimal] | None = None
        self._queue_dropped_trades = 0
        self._queue_dropped_books = 0
        self._pending_trade_gaps: list[dict[str, Any]] = []
        # GAP-3 wiring (v8r3 candidate): in-provider recovery of reconnect
        # gaps via /market/histories. Disabled by default; enabled per-run
        # with enable_reconnect_recovery=True. A recovery attempt is recorded
        # through the capture hooks either way, and success clears the
        # gap's unresolved status ONLY via the recorded recovery_attempt
        # provenance (see V7Store.window_fully_repaired) — the gap row
        # itself stays as evidence.
        self._enable_reconnect_recovery = enable_reconnect_recovery
        # Cycle-6 audit DEF-3 follow-up / adversarial review D1: recovered
        # rows must be consumed by the NEXT socket session, so they are
        # buffered here as (gap_start_ms, gap_end_ms, messages) segments and
        # seeded into the fresh session's queue after its welcome handshake —
        # offering them into the dying session's queue orphaned them (events()
        # rebinds _trade_queue per session).
        self._pending_recovered: list[tuple[int, int, list[dict[str, Any]]]] = []
        self._recovery_attempt_limit = 3
        self._consecutive_failed_recoveries = 0
        self._depth_ready = False
        self._depth_bootstrap_buffer: list[dict[str, Any]] = []
        self._depth_bootstrap_limit = 2_000
        self._trade_queue_maxsize = 4096
        self._session_id = ""
        self._clock = ClockSanityGuard()
        self._skew_gaps = 0

    def set_capture_hooks(self, hooks: CaptureHooks) -> None:
        self._capture_hooks = hooks

    async def _get(self, path: str, parameters: dict[str, Any]):
        if self._custom_rest_get:
            return self._rest_get(path, parameters)
        return await asyncio.to_thread(self._rest_get, path, parameters)

    async def _post(self, path: str, body: dict[str, Any] | None = None):
        if self._custom_rest_post:
            return self._rest_post(path, body or {})
        return await asyncio.to_thread(self._rest_post, path, body or {})

    @staticmethod
    def normalize_symbol(symbol: str) -> str:
        symbol = symbol.upper().replace("-", "")
        if symbol.endswith("USDT") and len(symbol) > 4:
            base = symbol[:-4]
            return f"{base}-USDT"
        return symbol

    async def events(self, symbol: str):
        symbol = symbol.lower()
        self._symbol = symbol
        market_symbol = self.normalize_symbol(symbol)
        while not self._closed:
            if self._reconnects > self._reconnect_limit:
                raise RuntimeError("KuCoin reconnect limit exceeded")
            session_id = uuid.uuid4().hex
            self._session_id = session_id
            try:
                endpoint, ping_interval_s = await self._bullet_endpoint()
                async with websockets.connect(
                    endpoint,
                    open_timeout=10,
                    close_timeout=5,
                    ping_interval=None,
                    max_size=4_000_000,
                ) as socket:
                    self._socket = socket
                    self._connected = True
                    self._consecutive_failures = 0  # successful session setup
                    self._last_published_book = None
                    self._depth_ready = False
                    self._depth_bootstrap_buffer = []
                    self._stream_end_pending = False
                    self._book_slot = None
                    self._wake = asyncio.Event()
                    self._clock.reset_session()
                    trade_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(
                        maxsize=self._trade_queue_maxsize
                    )
                    self._trade_queue = trade_queue
                    pump = asyncio.create_task(self._pump(socket))
                    ping = asyncio.create_task(self._ping_loop(socket, ping_interval_s))
                    try:
                        await self._wait_for_welcome()
                        # Adversarial review D1 (second pass): seed buffered
                        # recovery rows AFTER the welcome handshake and BEFORE
                        # the subscribe request. Seeding earlier let
                        # _wait_for_welcome swallow the rows (it discards every
                        # non-welcome envelope, and the real welcome queues
                        # behind them); seeding later risks live trades
                        # landing first and the sequence-dedup dropping the
                        # older recovered rows. At this point no market data
                        # can exist — the subscription has not been sent — so
                        # recovered rows are parsed first, then live trades.
                        self._seed_pending_recovered()
                        await self._subscribe(
                            socket,
                            (
                                f"/market/match:{market_symbol}",
                                f"/market/level2:{market_symbol}",
                            ),
                        )
                        await self._sample_clock()
                        await self._load_depth_snapshot(market_symbol)
                        await self._finish_depth_bootstrap(session_id)
                        while not self._closed:
                            self._flush_pending_trade_gaps()
                            message = await self._next_envelope()
                            received_ms = int(time.time() * 1000)
                            message_type = message.get("type")
                            if message_type in {"provider_close", "provider_stream_end"}:
                                if message_type == "provider_stream_end" and not self._closed:
                                    raise OSError("KuCoin websocket stream ended")
                                break
                            if message_type == "book_ready":
                                self._last_event_received_ms = int(
                                    message.get("received_ms") or received_ms
                                )
                                yield message["event"]
                                continue
                            if message_type == "message":
                                self._last_event_received_ms = received_ms
                                topic = message.get("topic", "")
                                data = message.get("data") or {}
                                if topic.startswith("/market/match:"):
                                    for event in await self._trade_events(
                                        data,
                                        symbol,
                                        received_ms,
                                        session_id,
                                    ):
                                        yield event
                    finally:
                        # Adversarial review D1, second pass: harvest any
                        # unconsumed seeded recovery rows from the dying
                        # session's queue so a break between seeding and
                        # consumption (e.g. a subscribe/send failure after
                        # seeding) cannot orphan them while success provenance
                        # already stands.
                        self._harvest_unconsumed_recovered()
                        ping.cancel()
                        pump.cancel()
                        await self._drain_background_tasks(ping, pump)
            except asyncio.CancelledError:
                raise
            except InvalidStatus as exc:
                self._detail = f"websocket rejected: {exc}"
                self._connected = False
                raise RuntimeError(
                    "KuCoin websocket rejected the connection; "
                    "check network access or use a permitted endpoint"
                ) from exc
            except (
                ConnectionClosed,
                OSError,
                TimeoutError,
                asyncio.TimeoutError,
                ValueError,
                json.JSONDecodeError,
            ) as exc:
                self._detail = f"{type(exc).__name__}: {exc}"
                self._connected = False
                self._reconnects += 1
                self._consecutive_failures += 1
                if self._symbol and (
                    self._trade_watermark_ms is not None or self._book_watermark_ms is not None
                ):
                    # Session break is the certifiable continuity defect once
                    # trade sequences are known to be non-dense snowflake IDs.
                    watermark = max(
                        value
                        for value in (self._trade_watermark_ms, self._book_watermark_ms)
                        if value is not None
                    )
                    end_ms = max(watermark, int(time.time() * 1000))
                    self._unresolved_gaps += 1
                    self._record_gap(
                        self._symbol,
                        "trades",
                        watermark,
                        end_ms,
                        complete=False,
                        first_sequence=self._last_trade_sequence,
                        last_sequence=self._last_trade_sequence,
                        reasons=("websocket_reconnect",),
                    )
                    if self._enable_reconnect_recovery:
                        await self._attempt_gap_recovery(
                            end_ms,
                            received_hint_ms=int(time.time() * 1000),
                        )
                if not self._closed:
                    await asyncio.sleep(
                        min(
                            self._reconnect_backoff_cap_s,
                            2.0 ** min(self._consecutive_failures, 5),
                        )
                    )
            finally:
                self._socket = None
        self._trade_queue = None
        self._book_slot = None
        self._wake = None
        self._connected = False

    async def close(self) -> None:
        self._closed = True
        self._connected = False
        self._offer_control({"type": "provider_close"})
        if self._socket is not None:
            try:
                await asyncio.wait_for(self._socket.close(), timeout=5.0)
            except Exception:  # noqa: BLE001, S110
                pass
            self._socket = None

    def health(self) -> ProviderHealth:
        depth_ready = self._depth.synchronized
        clock_ready = (
            self._clock_uncertainty_ms is not None
            and self._clock_uncertainty_ms <= self._max_clock_uncertainty_ms
        )
        pending = 0
        if self._trade_queue is not None:
            pending += self._trade_queue.qsize()
        if self._book_slot is not None:
            pending += 1
        return ProviderHealth(
            connected=self._connected,
            last_event_received_ms=self._last_event_received_ms,
            reconnects=self._reconnects,
            sequence_gaps=self._sequence_gaps,
            coverage_certifiable=(
                self._connected
                and depth_ready
                and clock_ready
                # Fail-closed eligibility gating (cycle-5 audit DEF-1): a
                # provider that dropped queued trades or still holds
                # unresolved gap rows cannot certify capture continuity,
                # even while it currently looks healthy.
                and self._unresolved_gaps == 0
                and self._queue_dropped_trades == 0
            ),
            detail=self._detail,
            last_trade_sequence=self._last_trade_sequence,
            last_book_sequence=self._last_depth_sequence,
            unresolved_gaps=self._unresolved_gaps,
            trade_sequence_gaps=self._trade_sequence_gaps,
            book_sequence_gaps=self._book_sequence_gaps,
            pending_events=pending,
            clock_offset_ms=self._clock_offset_ms,
            clock_uncertainty_ms=self._clock_uncertainty_ms,
            trade_watermark_ms=self._trade_watermark_ms,
            book_watermark_ms=self._book_watermark_ms,
            last_ws_received_ms=self._last_ws_received_ms,
            queue_dropped_trades=self._queue_dropped_trades,
            queue_dropped_books=self._queue_dropped_books,
            clock_skew_events=self._clock.skew_events,
            max_observed_skew_ms=self._clock.max_observed_skew_ms,
            stream_gap_reasons=("clock_skew",) if self._skew_gaps else (),
        )

    async def _bullet_endpoint(self) -> tuple[str, float]:
        payload = await self._post("/api/v1/bullet-public", {})
        token = payload["token"]
        server = payload["instanceServers"][0]
        endpoint = server["endpoint"].rstrip("/")
        ping_interval_s = float(server.get("pingInterval", 18_000)) / 1000.0
        connect_id = uuid.uuid4().hex
        return f"{endpoint}?token={token}&connectId={connect_id}", ping_interval_s

    async def _wait_for_welcome(self) -> None:
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            message = await asyncio.wait_for(self._next_envelope(), timeout=remaining)
            if message.get("type") == "welcome":
                return
        raise TimeoutError("KuCoin websocket welcome timeout")

    async def _drain_background_tasks(self, *tasks: asyncio.Task) -> None:
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
            except ConnectionClosed:
                pass

    async def _subscribe(self, socket, topics: tuple[str, ...]) -> None:
        for topic in topics:
            message = {
                "id": uuid.uuid4().hex,
                "type": "subscribe",
                "topic": topic,
                "privateChannel": False,
                "response": True,
            }
            await socket.send(json.dumps(message))

    def _signal_wake(self) -> None:
        wake = self._wake
        if wake is not None:
            wake.set()

    def _offer_control(self, item: dict[str, Any]) -> None:
        queue = self._trade_queue
        if queue is None:
            self._signal_wake()
            return
        try:
            queue.put_nowait(item)
        except asyncio.QueueFull:
            if item.get("type") in {"provider_stream_end", "provider_close"}:
                self._stream_end_pending = True
                if item.get("type") == "provider_close":
                    self._closed = True
        self._signal_wake()

    def _offer_book(self, item: dict[str, Any]) -> None:
        if self._book_slot is not None:
            self._queue_dropped_books += 1
            # Cycle-2 audit AF-2: a coalesced book snapshot never reached the
            # capture ledger. Record it as a books continuity gap so the
            # evidence surface shows the outage instead of silently
            # under-counting the raw stream. Adversarial review D3: before
            # the first book of a session there is no prior snapshot, so
            # there is nothing provably missing — count the coalescing in the
            # health counter and detail only, and skip the fabricated
            # zero-length gap row.
            received_ms = int(item.get("received_ms") or time.time() * 1000)
            if self._book_watermark_ms is not None:
                self._record_gap(
                    self._symbol,
                    "books",
                    self._book_watermark_ms,
                    max(self._book_watermark_ms + 1, received_ms),
                    complete=False,
                    first_sequence=self._last_depth_sequence,
                    last_sequence=self._last_depth_sequence,
                    reasons=("queue_drop_book",),
                )
            pending = 1 + (self._trade_queue.qsize() if self._trade_queue is not None else 0)
            self._detail = (
                f"queue_drop books={self._queue_dropped_books} "
                f"trades={self._queue_dropped_trades} pending={pending}"
            )
        self._book_slot = item
        self._signal_wake()

    def _offer_trade_message(self, message: dict[str, Any]) -> None:
        queue = self._trade_queue
        if queue is None:
            return
        try:
            queue.put_nowait(message)
            self._signal_wake()
            return
        except asyncio.QueueFull:
            pass
        self._queue_dropped_trades += 1
        self._unresolved_gaps += 1
        received_ms = int(time.time() * 1000)
        data = message.get("data") or {}
        trade_ms = _kucoin_timestamp_ms(data.get("time"), received_ms)
        start_ms = self._trade_watermark_ms if self._trade_watermark_ms is not None else trade_ms
        end_ms = max(start_ms + 1, trade_ms, received_ms)
        self._pending_trade_gaps.append(
            {
                "start_ms": start_ms,
                "end_ms": end_ms,
                "first_sequence": self._last_trade_sequence,
                "last_sequence": int(data["sequence"]) if data.get("sequence") is not None else None,
            }
        )
        self._detail = (
            f"queue_drop_trade count={self._queue_dropped_trades} "
            f"books_coalesced={self._queue_dropped_books} pending={queue.qsize()}"
        )
        self._signal_wake()

    def _flush_pending_trade_gaps(self) -> None:
        if not self._pending_trade_gaps or not self._symbol:
            return
        pending = self._pending_trade_gaps
        self._pending_trade_gaps = []
        for gap in pending:
            self._record_gap(
                self._symbol,
                "trades",
                int(gap["start_ms"]),
                int(gap["end_ms"]),
                complete=False,
                first_sequence=gap.get("first_sequence"),
                last_sequence=gap.get("last_sequence"),
                reasons=("queue_drop_trade",),
            )

    async def _next_envelope(self) -> dict[str, Any]:
        while True:
            if self._stream_end_pending:
                self._stream_end_pending = False
                return {"type": "provider_stream_end"}
            queue = self._trade_queue
            if queue is not None:
                try:
                    return queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            if self._book_slot is not None:
                item = self._book_slot
                self._book_slot = None
                return item
            wake = self._wake
            if wake is None:
                await asyncio.sleep(0.01)
                continue
            wake.clear()
            if self._stream_end_pending:
                self._stream_end_pending = False
                return {"type": "provider_stream_end"}
            if queue is not None:
                try:
                    return queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            if self._book_slot is not None:
                item = self._book_slot
                self._book_slot = None
                return item
            await wake.wait()

    async def _pump(self, socket) -> None:
        try:
            async for raw_message in socket:
                received_ms = int(time.time() * 1000)
                self._last_ws_received_ms = received_ms
                if isinstance(raw_message, bytes):
                    raw_message = raw_message.decode()
                message = json.loads(raw_message)
                if message.get("type") == "ping":
                    try:
                        await socket.send(json.dumps({"id": message.get("id"), "type": "pong"}))
                    except (ConnectionClosed, OSError):
                        break
                    continue
                if message.get("type") == "welcome":
                    self._offer_control(message)
                    continue
                if message.get("type") in {"pong", "error"}:
                    # Protocol acknowledgements and server errors carry no
                    # market data; dropping them here keeps them from
                    # displacing trades from a saturated queue (M2).
                    continue
                if message.get("type") == "message":
                    topic = message.get("topic", "")
                    data = message.get("data") or {}
                    if topic.startswith("/market/level2:"):
                        if not self._depth_ready:
                            if len(self._depth_bootstrap_buffer) < self._depth_bootstrap_limit:
                                self._depth_bootstrap_buffer.append(
                                    {"data": data, "received_ms": received_ms}
                                )
                            continue
                        event = await self._depth_event(
                            data,
                            self._symbol,
                            received_ms,
                            getattr(self, "_session_id", "") or "",
                        )
                        if event is None:
                            continue
                        tob = (
                            event.best_bid,
                            event.bid_quantity,
                            event.best_ask,
                            event.ask_quantity,
                        )
                        if tob == self._last_published_book:
                            continue
                        self._last_published_book = tob
                        self._offer_book(
                            {
                                "type": "book_ready",
                                "event": event,
                                "received_ms": received_ms,
                            }
                        )
                        continue
                    if topic.startswith("/market/match:"):
                        self._offer_trade_message(message)
                        continue
                self._offer_control(message)
        except ConnectionClosed:
            pass
        finally:
            self._offer_control({"type": "provider_stream_end"})

    async def _finish_depth_bootstrap(self, session_id: str) -> None:
        buffered = self._depth_bootstrap_buffer
        self._depth_bootstrap_buffer = []
        for item in buffered:
            event = await self._depth_event(
                item["data"],
                self._symbol,
                int(item["received_ms"]),
                session_id,
            )
            if event is None:
                continue
            tob = (
                event.best_bid,
                event.bid_quantity,
                event.best_ask,
                event.ask_quantity,
            )
            if tob == self._last_published_book:
                continue
            self._last_published_book = tob
            self._offer_book(
                {
                    "type": "book_ready",
                    "event": event,
                    "received_ms": int(item["received_ms"]),
                }
            )
        self._depth_ready = True

    async def _ping_loop(self, socket, interval_s: float) -> None:
        while True:
            await asyncio.sleep(max(1.0, interval_s * 0.8))
            try:
                await socket.send(json.dumps({"id": uuid.uuid4().hex, "type": "ping"}))
            except (ConnectionClosed, OSError):
                return

    async def _load_depth_snapshot(self, market_symbol: str) -> None:
        snapshot = await self._get(
            "/api/v1/market/orderbook/level2_100",
            {"symbol": market_symbol},
        )
        self._depth.load_snapshot(snapshot)

    async def _trade_events(
        self,
        payload: dict[str, Any],
        symbol: str,
        received_ms: int,
        session_id: str,
    ) -> list[TradeEvent]:
        sequence = int(payload["sequence"])
        # KuCoin match/history "sequence" values are sparse matching-engine IDs
        # (snowflake-like), not dense counters. Contiguity is NOT sequence+1;
        # treat only duplicates / regressions as defects.
        if self._last_trade_sequence is not None and sequence <= self._last_trade_sequence:
            return []
        backfill_trade_id = payload.get("backfill_trade_id")
        event = self._parse_trade(payload, symbol, received_ms, session_id)
        if backfill_trade_id is not None:
            # Adversarial review D1: backfill rows were fetched from the REST
            # histories endpoint; their historical exchange timestamps are
            # authoritative and comparing them to the recovery fetch time is
            # meaningless (the live guard would refuse any gap worth
            # recovering). Identity is restored explicitly: _parse_trade
            # rebuilds exchange_trade_id from the sequence, which would break
            # the trades-table PK against the real ws tradeId.
            object.__setattr__(event, "exchange_trade_id", str(backfill_trade_id))
            object.__setattr__(event, "session_id", str(payload.get("backfill_session") or session_id))
        elif not self._clock.check(event.exchange_time_ms, received_ms):
            # Cycle-2 clock-skew guard: refuse the poisoned timestamp loudly
            # (gap row) instead of silently slotting it into the wrong window.
            self._skew_gaps += 1
            self._detail = self._clock.last_skew_detail
            self._record_gap(
                symbol,
                "trades",
                event.exchange_time_ms,
                max(event.exchange_time_ms + 1, received_ms),
                complete=False,
                first_sequence=sequence,
                last_sequence=sequence,
                reasons=("clock_skew",),
            )
            return []
        self._last_trade_sequence = sequence
        self._trade_watermark_ms = event.exchange_time_ms
        return [event]

    async def _attempt_gap_recovery(self, gap_end_ms: int, *, received_hint_ms: int) -> None:
        """GAP-3 wiring (v8r3 candidate): best-effort recovery of the most
        recent reconnect gap via /market/histories. Recovery is soundness-
        conservative: the REST histories response must reach back PAST the
        gap start (proven by an oldest row strictly before the gap's
        recorded first_sequence watermark interval), partial coverage fails
        closed, and recovered rows carry a backfill- session tag so evidence
        provenance stays explicit. The gap row itself is never deleted or
        marked complete — dataset gating reads recovery_attempt provenance.
        """
        if self._capture_hooks.record_recovery is None:
            return
        # Adversarial review D1/D5: recovery attempts are bounded by the
        # declared consecutive-failure limit (reset on success), and the
        # most recent reconnect gap is recovered from the PRE-gap watermark.
        if self._consecutive_failed_recoveries >= self._recovery_attempt_limit:
            return
        start_ms = self._trade_watermark_ms if self._trade_watermark_ms is not None else gap_end_ms
        try:
            rows = await self._get(
                "/api/v1/market/histories",
                {"symbol": self.normalize_symbol(self._symbol)},
            )
            recovered: list[TradeEvent] = []
            messages: list[dict[str, Any]] = []
            oldest_exchange_ms: int | None = None
            for row in rows or []:
                exchange_ms = _kucoin_timestamp_ms(row.get("time"), received_hint_ms)
                if oldest_exchange_ms is None or exchange_ms < oldest_exchange_ms:
                    oldest_exchange_ms = exchange_ms
                if exchange_ms <= start_ms:
                    continue
                if exchange_ms > gap_end_ms:
                    continue
                recovered.append(
                    TradeEvent(
                        provider=self.name,
                        symbol=self._symbol,
                        exchange_trade_id=str(row.get("tradeId", row.get("sequence"))),
                        exchange_time_ms=exchange_ms,
                        received_time_ms=received_hint_ms,
                        aggressor_side=str(row["side"]).lower(),
                        price=Decimal(str(row["price"])),
                        quantity=Decimal(str(row["size"])),
                        sequence=int(row["sequence"]),
                        session_id="backfill-reconnect",
                    )
                )
            # Soundness: histories must reach back past the gap start; a
            # partial fetch (oldest row inside the gap) proves nothing about
            # the pre-gap trades and fails closed.
            if oldest_exchange_ms is None or oldest_exchange_ms > start_ms:
                self._record_failed_recovery(
                    start_ms,
                    gap_end_ms,
                    "histories response does not reach past the gap start",
                )
                return
            # Adversarial review D1: recovered rows carry a backfill marker
            # and buffer for the NEXT session. Live _trade_events parsing is
            # deliberately NOT reused: the guard would refuse every historical
            # timestamp (fetched now, fetched at gap time), the dying session
            # would drop them on teardown, and _parse_trade rebuilds the
            # exchange_trade_id from the sequence, breaking the trades-table
            # PK (save_trade is INSERT OR IGNORE) for real tradeIds.
            for event in sorted(recovered, key=lambda e: int(e.sequence or 0)):
                messages.append(
                    {
                        "type": "message",
                        "topic": f"/market/match:{self._symbol}",
                        "data": {
                            "sequence": str(event.sequence),
                            "tradeId": event.exchange_trade_id,
                            "side": event.aggressor_side,
                            "price": str(event.price),
                            "size": str(event.quantity),
                            "time": event.exchange_time_ms,
                            "backfill": True,
                            "backfill_trade_id": event.exchange_trade_id,
                            "backfill_session": event.session_id,
                            "_gap_start_ms": start_ms,
                            "_gap_end_ms": gap_end_ms,
                        },
                    }
                )
            # Success provenance is NOT recorded here: it is recorded when the
            # rows are actually seeded into a consuming session (see
            # _seed_pending_recovered). If the run ends before the next
            # session, the gap stays unresolved and un-attested — fail-closed.
            self._pending_recovered.append((start_ms, gap_end_ms, messages))
        except (OSError, TimeoutError, ValueError, KeyError, json.JSONDecodeError) as exc:
            self._record_failed_recovery(
                start_ms,
                gap_end_ms,
                f"recovery error: {type(exc).__name__}: {exc}",
            )

    def _seed_pending_recovered(self) -> None:
        """Adversarial review D1: hand buffered recovery segments to the fresh
        session's queue after its welcome handshake and before the subscribe
        request — at that point no market data can exist, so recovered rows
        are parsed before any live trade and the sequence-dedup cannot drop
        them. Success provenance is recorded only now, when the rows are
        actually handed to a session that will consume them."""
        if not self._pending_recovered:
            return
        pending = self._pending_recovered
        self._pending_recovered = []
        for start_ms, gap_end_ms, messages in pending:
            for message in messages:
                self._offer_trade_message(message)
            if self._capture_hooks.record_recovery:
                self._capture_hooks.record_recovery(
                    "trades",
                    start_ms,
                    gap_end_ms,
                    "success",
                    len(messages),
                    "in-provider reconnect recovery (v8r3 candidate)",
                )
        self._consecutive_failed_recoveries = 0

    def _harvest_unconsumed_recovered(self) -> None:
        """Re-buffer seeded-but-unconsumed backfill rows at session teardown so
        they are re-seeded into the next session instead of being orphaned in
        the abandoned queue. Live rows in the queue are left to the reconnect
        gap that the break itself records; rows without gap bounds (never
        provider-seeded) are ignored. Sequence dedup in _trade_events makes a
        double delivery (harvested segment + a re-fetch covering the same
        range) harmless."""
        queue = self._trade_queue
        if queue is None:
            return
        harvested: dict[tuple[int, int], list[dict[str, Any]]] = {}
        while True:
            try:
                message = queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            data = message.get("data") or {}
            start_bound = data.get("_gap_start_ms")
            end_bound = data.get("_gap_end_ms")
            if not data.get("backfill") or start_bound is None or end_bound is None:
                continue
            harvested.setdefault((int(start_bound), int(end_bound)), []).append(message)
        for (start_ms, end_ms), messages in harvested.items():
            self._pending_recovered.append((start_ms, end_ms, messages))

    def _record_failed_recovery(self, start_ms: int, end_ms: int, detail: str) -> None:
        self._consecutive_failed_recoveries += 1
        if self._capture_hooks.record_recovery:
            self._capture_hooks.record_recovery(
                "trades",
                start_ms,
                end_ms,
                "failed",
                0,
                detail,
            )

    async def _recover_trades(
        self,
        symbol: str,
        missing_from: int,
        missing_to: int,
        received_ms: int,
        session_id: str,
    ) -> list[TradeEvent]:
        market_symbol = self.normalize_symbol(symbol)
        rows = await self._get(
            "/api/v1/market/histories",
            {"symbol": market_symbol},
        )
        recovered: list[TradeEvent] = []
        for row in rows or []:
            sequence = int(row["sequence"])
            if sequence < missing_from:
                continue
            if sequence > missing_to:
                break
            exchange_time_ms = _kucoin_timestamp_ms(row.get("time"), received_ms)
            recovered.append(
                TradeEvent(
                    provider=self.name,
                    symbol=symbol,
                    exchange_trade_id=str(row.get("tradeId", sequence)),
                    exchange_time_ms=exchange_time_ms,
                    received_time_ms=received_ms,
                    aggressor_side=str(row["side"]).lower(),
                    price=Decimal(str(row["price"])),
                    quantity=Decimal(str(row["size"])),
                    sequence=sequence,
                    session_id=session_id,
                )
            )
            if sequence >= missing_to:
                break
        recovered.sort(key=lambda event: int(event.sequence or 0))
        return recovered

    def _parse_trade(
        self,
        payload: dict[str, Any],
        symbol: str,
        received_ms: int,
        session_id: str,
    ) -> TradeEvent:
        sequence = int(payload["sequence"])
        exchange_time_ms = _kucoin_timestamp_ms(payload.get("time"), received_ms)
        return TradeEvent(
            provider=self.name,
            symbol=symbol,
            exchange_trade_id=str(payload.get("tradeId", sequence)),
            exchange_time_ms=exchange_time_ms,
            received_time_ms=received_ms,
            aggressor_side=str(payload["side"]).lower(),
            price=Decimal(str(payload["price"])),
            quantity=Decimal(str(payload["size"])),
            sequence=sequence,
            session_id=session_id,
        )

    async def _depth_event(
        self,
        payload: dict[str, Any],
        symbol: str,
        received_ms: int,
        session_id: str,
    ) -> BookEvent | None:
        try:
            applied = self._depth.apply(payload)
        except ValueError as exc:
            self._sequence_gaps += 1
            self._book_sequence_gaps += 1
            market_symbol = self.normalize_symbol(symbol)
            resynced = await self._resync_depth(market_symbol, str(exc))
            if not resynced:
                self._unresolved_gaps += 1
                self._detail = str(exc)
                event_time_ms = int(payload.get("time", received_ms))
                self._record_gap(
                    symbol,
                    "books",
                    (
                        self._book_watermark_ms
                        if self._book_watermark_ms is not None
                        else event_time_ms
                    ),
                    event_time_ms,
                    complete=False,
                    first_sequence=int(payload.get("sequenceStart", 0)),
                    last_sequence=int(payload.get("sequenceEnd", 0)),
                    reasons=("depth_sequence_gap",),
                )
            return None
        if not applied:
            return None
        self._last_depth_sequence = int(payload["sequenceEnd"])
        exchange_time_ms = int(payload.get("time", received_ms))
        if not self._clock.check(exchange_time_ms, received_ms):
            self._skew_gaps += 1
            self._detail = self._clock.last_skew_detail
            self._record_gap(
                symbol,
                "books",
                exchange_time_ms,
                max(exchange_time_ms + 1, received_ms),
                complete=False,
                first_sequence=self._last_depth_sequence,
                last_sequence=self._last_depth_sequence,
                reasons=("clock_skew",),
            )
            return None
        self._book_watermark_ms = exchange_time_ms
        best = self._depth.best()
        if best is None:
            return None
        best_bid, bid_quantity, best_ask, ask_quantity = best
        return BookEvent(
            provider=self.name,
            symbol=symbol,
            exchange_time_ms=exchange_time_ms,
            received_time_ms=received_ms,
            best_bid=best_bid,
            best_ask=best_ask,
            bid_quantity=bid_quantity,
            ask_quantity=ask_quantity,
            sequence=self._last_depth_sequence,
            session_id=session_id,
        )

    async def _resync_depth(self, market_symbol: str, detail: str) -> bool:
        for attempt in range(self._depth_resync_limit):
            try:
                await self._load_depth_snapshot(market_symbol)
                if self._capture_hooks.record_recovery:
                    self._capture_hooks.record_recovery(
                        "books",
                        0,
                        0,
                        "success",
                        0,
                        f"depth_resync attempt {attempt + 1}: {detail}",
                    )
                return True
            except (OSError, TimeoutError, ValueError, json.JSONDecodeError):
                await asyncio.sleep(0.5 * (attempt + 1))
        if self._capture_hooks.record_recovery:
            self._capture_hooks.record_recovery(
                "books",
                0,
                0,
                "failed",
                0,
                detail,
            )
        return False

    async def _sample_clock(self) -> None:
        sent = int(time.time() * 1000)
        exchange = int(await self._get("/api/v1/timestamp", {}))
        received = int(time.time() * 1000)
        midpoint = (sent + received) / 2
        self._clock_offset_ms = exchange - midpoint
        self._clock_uncertainty_ms = (received - sent) / 2
        if self._capture_hooks.record_clock_sample:
            self._capture_hooks.record_clock_sample(sent, received, exchange)

    def _record_gap(
        self,
        symbol: str,
        stream_kind: str,
        start_ms: int,
        end_ms: int,
        *,
        complete: bool,
        first_sequence: int | None = None,
        last_sequence: int | None = None,
        reasons: tuple[str, ...],
    ) -> None:
        if self._capture_hooks.record_continuity_gap:
            self._capture_hooks.record_continuity_gap(
                stream_kind,
                start_ms,
                end_ms,
                complete=complete,
                first_sequence=first_sequence,
                last_sequence=last_sequence,
                reasons=reasons,
            )

    def _http_get_json(self, path: str, parameters: dict[str, Any]):
        query = urllib.parse.urlencode(parameters)
        url = f"{self.rest_endpoint}{path}"
        if query:
            url += f"?{query}"
        with urllib.request.urlopen(url, timeout=10) as response:
            payload = json.load(response)
        if payload.get("code") != "200000":
            raise ValueError(f"KuCoin API error: {payload}")
        return payload["data"]

    def _http_post_json(self, path: str, body: dict[str, Any] | None = None):
        request = urllib.request.Request(
            f"{self.rest_endpoint}{path}",
            data=json.dumps(body or {}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.load(response)
        if payload.get("code") != "200000":
            raise ValueError(f"KuCoin API error: {payload}")
        return payload["data"]


class KucoinDepthBook:
    def __init__(self):
        self.bids: dict[Decimal, Decimal] = {}
        self.asks: dict[Decimal, Decimal] = {}
        self.last_sequence: int | None = None
        self.synchronized = False

    def load_snapshot(self, payload: dict[str, Any]) -> None:
        self.last_sequence = int(payload["sequence"])
        self.bids = {
            Decimal(str(price)): Decimal(str(quantity))
            for price, quantity in payload.get("bids", [])
            if Decimal(str(quantity)) > 0
        }
        self.asks = {
            Decimal(str(price)): Decimal(str(quantity))
            for price, quantity in payload.get("asks", [])
            if Decimal(str(quantity)) > 0
        }
        self.synchronized = False

    def apply(self, payload: dict[str, Any]) -> bool:
        if self.last_sequence is None:
            return False
        sequence_start = int(payload["sequenceStart"])
        sequence_end = int(payload["sequenceEnd"])
        if sequence_end <= self.last_sequence:
            return False
        expected = self.last_sequence + 1
        if not (sequence_start <= expected <= sequence_end):
            self.synchronized = False
            raise ValueError(
                f"depth sequence gap: expected {expected}, received {sequence_start}-{sequence_end}"
            )
        changes = payload.get("changes") or {}
        self._apply_side(self.bids, changes.get("bids") or [])
        self._apply_side(self.asks, changes.get("asks") or [])
        self.last_sequence = sequence_end
        self.synchronized = True
        return True

    def best(self) -> tuple[Decimal, Decimal, Decimal, Decimal] | None:
        if not self.bids or not self.asks:
            return None
        best_bid = max(self.bids)
        best_ask = min(self.asks)
        return best_bid, self.bids[best_bid], best_ask, self.asks[best_ask]

    @staticmethod
    def _apply_side(
        side: dict[Decimal, Decimal],
        updates: list[list[str]],
    ) -> None:
        for raw_price, raw_quantity, *_rest in updates:
            price = Decimal(str(raw_price))
            quantity = Decimal(str(raw_quantity))
            if quantity == 0:
                side.pop(price, None)
            else:
                side[price] = quantity
