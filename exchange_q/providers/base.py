from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol, TypeAlias

from exchange_q.capture import CaptureHooks
from exchange_q.domain import BookEvent, TradeEvent

ProviderEvent: TypeAlias = TradeEvent | BookEvent


class ClockSanityGuard:
    """Cycle-2 audit (Anomaly A): fail-loud guard against silently trusting a
    poisoned exchange timestamp.

    Cycle-1's live run measured HTX received-vs-exchange lag spiking to 63 s;
    a skewed timestamp that lands a trade in the wrong 60 s slot silently
    corrupts features/labels — exactly the silent-evidence-corruption class
    the runbook forbids. Events whose exchange timestamp drifts from the
    local receive time by more than the tolerance are refused (the caller
    records a clock_skew continuity gap), so only conservative,
    evidence-disqualifying behavior is possible.
    """

    DEFAULT_TOLERANCE_MS = 15_000.0

    def __init__(self, tolerance_ms: float = DEFAULT_TOLERANCE_MS):
        self._tolerance_ms = tolerance_ms
        self.skew_events = 0
        self.max_observed_skew_ms = 0.0
        self.last_skew_detail = ""

    def check(self, exchange_time_ms: int, received_ms: int) -> bool:
        """True when the timestamp is sane; False when it must be refused."""
        skew_ms = abs(received_ms - exchange_time_ms)
        if skew_ms > self.max_observed_skew_ms:
            self.max_observed_skew_ms = float(skew_ms)
        if skew_ms <= self._tolerance_ms:
            return True
        self.skew_events += 1
        self.last_skew_detail = (
            f"clock_skew exchange_ms={exchange_time_ms} received_ms={received_ms} "
            f"skew_ms={int(skew_ms)} tolerance_ms={int(self._tolerance_ms)}"
        )
        return False

    def refuse_and_record(
        self,
        exchange_time_ms: int,
        received_ms: int,
        *,
        hooks: CaptureHooks,
        symbol: str,
        stream_kind: str,
        first_sequence: int | None = None,
        last_sequence: int | None = None,
    ) -> bool:
        """Refusal policy in one place: True when the timestamp must be
        refused, and the refusal is recorded as a clock_skew continuity gap
        on the event's OWN stream (wrong-stream evidence was audit finding
        D2) with the caller's sequence attribution. The skew counter is
        owned by this guard — providers must not keep a duplicate.
        """
        if self.check(exchange_time_ms, received_ms):
            return False
        if hooks.record_continuity_gap is not None:
            hooks.record_continuity_gap(
                stream_kind,
                exchange_time_ms,
                max(exchange_time_ms + 1, received_ms),
                complete=False,
                first_sequence=first_sequence,
                last_sequence=last_sequence,
                reasons=("clock_skew",),
            )
        return True

    def reset_session(self) -> None:
        """Clear the observed-skew watermark on a fresh socket session; the
        refusal counters survive so lifetime evidence is never erased."""
        self.max_observed_skew_ms = 0.0


@dataclass(frozen=True)
class ProviderHealth:
    connected: bool
    last_event_received_ms: int | None
    reconnects: int
    sequence_gaps: int
    coverage_certifiable: bool
    detail: str = ""
    last_trade_sequence: int | None = None
    last_book_sequence: int | None = None
    unresolved_gaps: int = 0
    trade_sequence_gaps: int = 0
    book_sequence_gaps: int = 0
    pending_events: int = 0
    clock_offset_ms: float | None = None
    clock_uncertainty_ms: float | None = None
    trade_watermark_ms: int | None = None
    book_watermark_ms: int | None = None
    last_ws_received_ms: int | None = None
    queue_dropped_trades: int = 0
    queue_dropped_books: int = 0
    clock_skew_events: int = 0
    max_observed_skew_ms: float = 0.0
    stream_gap_reasons: tuple[str, ...] = field(default_factory=tuple)


class MarketDataProvider(Protocol):
    name: str

    async def events(self, symbol: str) -> AsyncIterator[ProviderEvent]: ...

    async def close(self) -> None: ...

    def health(self) -> ProviderHealth: ...
