from __future__ import annotations

import asyncio
import gzip
import json
import time
import uuid
from decimal import Decimal

import websockets

from exchange_q.capture import CaptureHooks
from exchange_q.domain import BookEvent, TradeEvent
from exchange_q.providers.base import ClockSanityGuard, ProviderHealth


class HtxWebSocketProvider:
    """HTX public stream adapter.

    The public trade stream is useful for diagnostics, but this adapter deliberately
    reports coverage_certifiable=False because the consumed messages do not provide
    a continuity token that proves no trade was missed across reconnects.
    """

    name = "htx-ws"
    endpoint = "wss://api.huobi.pro/ws"

    def __init__(self, reconnect_limit: int = 20, capture_hooks: CaptureHooks | None = None):
        self._closed = False
        self._connected = False
        self._last_event_received_ms: int | None = None
        self._reconnects = 0
        self._sequence_gaps = 0
        self._detail = ""
        self._reconnect_limit = reconnect_limit
        self._socket = None
        self._capture_hooks = capture_hooks or CaptureHooks()
        self._clock = ClockSanityGuard()
        self._skew_gaps = 0
        self._symbol = ""
        # Cycle-6 audit DEF-3: backoff keys on CONSECUTIVE failures.
        self._consecutive_failures = 0

    def set_capture_hooks(self, hooks: CaptureHooks) -> None:
        """Runner contract parity: LiveRunner._install_capture_hooks calls
        set_capture_hooks and silently skips providers without it, so its
        absence meant every HTX gap/clock-sample/recovery record was silently
        dropped in live runs (found by the D2 regression test)."""
        self._capture_hooks = hooks

    async def events(self, symbol: str):
        symbol = symbol.lower()
        trade_channel = f"market.{symbol}.trade.detail"
        book_channel = f"market.{symbol}.depth.step0"
        while not self._closed:
            if self._reconnects > self._reconnect_limit:
                raise RuntimeError("HTX reconnect limit exceeded")
            session_id = uuid.uuid4().hex
            try:
                async with websockets.connect(
                    self.endpoint,
                    open_timeout=10,
                    close_timeout=5,
                    ping_interval=None,
                    max_size=4_000_000,
                ) as socket:
                    self._socket = socket
                    self._connected = True
                    self._consecutive_failures = 0  # successful session setup
                    await socket.send(
                        json.dumps({"sub": trade_channel, "id": session_id + "-trades"})
                    )
                    await socket.send(json.dumps({"sub": book_channel, "id": session_id + "-book"}))
                    async for raw_message in socket:
                        received_ms = int(time.time() * 1000)
                        message = self._decode(raw_message)
                        if "ping" in message:
                            await socket.send(json.dumps({"pong": message["ping"]}))
                            continue
                        channel = message.get("ch")
                        tick = message.get("tick")
                        if not channel or not isinstance(tick, dict):
                            continue
                        self._last_event_received_ms = received_ms
                        if channel == trade_channel:
                            for trade in tick.get("data", []):
                                event = self._parse_trade(trade, symbol, received_ms, session_id)
                                if event is not None:
                                    if self._refuse_skewed(event.exchange_time_ms, received_ms):
                                        continue
                                    yield event
                        elif channel == book_channel:
                            bids = tick.get("bids") or []
                            asks = tick.get("asks") or []
                            if bids and asks:
                                book_time_ms = int(message.get("ts") or received_ms)
                                # Adversarial review D2: a refused BOOK
                                # timestamp is a books-stream gap, not trades.
                                if self._refuse_skewed(book_time_ms, received_ms, "books"):
                                    continue
                                try:
                                    yield BookEvent(
                                        provider=self.name,
                                        symbol=symbol,
                                        exchange_time_ms=book_time_ms,
                                        received_time_ms=received_ms,
                                        best_bid=Decimal(str(bids[0][0])),
                                        best_ask=Decimal(str(asks[0][0])),
                                        bid_quantity=sum(
                                            (Decimal(str(level[1])) for level in bids),
                                            Decimal(0),
                                        ),
                                        ask_quantity=sum(
                                            (Decimal(str(level[1])) for level in asks),
                                            Decimal(0),
                                        ),
                                        session_id=session_id,
                                    )
                                except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
                                    self._sequence_gaps += 1
                                    self._detail = f"malformed book event: {exc}"
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self._detail = f"{type(exc).__name__}: {exc}"
                self._connected = False
                self._reconnects += 1
                self._consecutive_failures += 1
                if not self._closed:
                    await asyncio.sleep(
                        min(30.0, 2.0 ** min(self._consecutive_failures, 5))
                    )
            finally:
                self._socket = None
        self._connected = False

    async def close(self) -> None:
        self._closed = True
        self._connected = False
        if self._socket is not None:
            # B4 (cycle-5 audit): bound teardown like the other adapters so a
            # hung socket close cannot stall the runner's finally block.
            try:
                await asyncio.wait_for(self._socket.close(), timeout=5.0)
            except Exception:  # noqa: BLE001 — teardown must never raise
                pass
            self._socket = None

    def _refuse_skewed(self, exchange_time_ms: int, received_ms: int, stream_kind: str = "trades") -> bool:
        """True when the event timestamp must be refused (clock-skew guard).
        A refusal records a clock_skew continuity gap on the event's own
        stream — conservative, evidence-disqualifying, never silent."""
        if self._clock.check(exchange_time_ms, received_ms):
            return False
        self._skew_gaps += 1
        self._detail = self._clock.last_skew_detail
        self._record_gap(
            self._symbol or "unknown",
            exchange_time_ms,
            received_ms,
            stream_kind=stream_kind,
        )
        return True

    def _record_gap(
        self, symbol: str, start_ms: int, end_ms: int, *, stream_kind: str = "trades"
    ) -> None:
        if self._capture_hooks.record_continuity_gap:
            self._capture_hooks.record_continuity_gap(
                stream_kind,
                start_ms,
                max(start_ms + 1, end_ms),
                complete=False,
                first_sequence=None,
                last_sequence=None,
                reasons=("clock_skew",),
            )

    def health(self) -> ProviderHealth:
        return ProviderHealth(
            connected=self._connected,
            last_event_received_ms=self._last_event_received_ms,
            reconnects=self._reconnects,
            sequence_gaps=self._sequence_gaps,
            coverage_certifiable=False,
            detail=self._detail,
            clock_skew_events=self._clock.skew_events,
            max_observed_skew_ms=self._clock.max_observed_skew_ms,
            stream_gap_reasons=("clock_skew",) if self._skew_gaps else (),
        )

    @staticmethod
    def _decode(raw_message):
        if isinstance(raw_message, bytes):
            raw_message = gzip.decompress(raw_message).decode()
        return json.loads(raw_message)

    def _parse_trade(self, trade, symbol, received_ms, session_id):
        trade_id = trade.get("tradeId") or trade.get("id")
        if trade_id is None:
            self._sequence_gaps += 1
            self._detail = "malformed trade event: missing trade id"
            return None
        try:
            return TradeEvent(
                provider=self.name,
                symbol=symbol,
                exchange_trade_id=str(trade_id),
                exchange_time_ms=int(trade["ts"]),
                received_time_ms=received_ms,
                aggressor_side=str(trade["direction"]).lower(),
                price=Decimal(str(trade["price"])),
                quantity=Decimal(str(trade["amount"])),
                session_id=session_id,
            )
        except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
            self._sequence_gaps += 1
            self._detail = f"malformed trade event: {exc}"
            return None
