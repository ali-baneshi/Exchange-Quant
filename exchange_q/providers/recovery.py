"""In-provider reconnect-gap recovery: policy in one place, I/O at the edge.

Structure note (architecture pass, hardening-26): this module is the single
owner of the recovery state machine that hardening-26 wired into
KucoinSequencedProvider. The provider keeps only I/O — the REST fetch, the
queue offer, the queue drain, and parsing a recovered exchange row into a
TradeEvent at accept time. Everything policy-shaped lives here:

- **Segments span socket sessions.** A recovered segment is buffered at
  break time (never offered into the dying session's queue — events()
  rebinds the queue per session), seeded into the fresh session after its
  welcome handshake and before the subscribe request (no market data can
  exist in between, so recovered rows parse before any live trade), and
  re-buffered at teardown if the session broke before consuming them.
- **Provenance timing.** A failed attempt records "failed" immediately. A
  successful attempt records nothing until seed_into() hands its rows to a
  consuming session — an operator stop before the next session leaves the
  gap unresolved and un-attested (fail-closed).
- **Bounds policy (adversarial-review pass 3).** The recovery ranges from
  the trade watermark, falling back to the BOOK watermark when no trade was
  ever seen (that is the start the reconnect gap row records), and is
  boundary-inclusive: the watermark millisecond is truncated from the
  exchange's finer clock, so same-ms trades can be genuinely missing, and
  re-delivery of the watermark trade itself is absorbed by sequence dedup.
- **Soundness.** The histories response must reach back to (or past) the
  gap start; a partial fetch proves nothing about the pre-gap trades and
  fails closed.
- **Attempt limit.** Consecutive failures are bounded (reset only by a
  successful seed); the gap row itself is never deleted or completed —
  dataset gating reads recovery_attempt provenance.

Envelopes are the shared vocabulary between this module and the provider's
queue: recovered_envelope() builds them, recovered_bounds() inspects them.
They never appear on the wire — they exist only inside the provider process.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from exchange_q.capture import CaptureHooks

# Session tag carried by every recovered row so evidence provenance stays
# explicit in the trades table.
BACKFILL_SESSION_ID = "backfill-reconnect"

RECOVERY_SUCCESS_DETAIL = "in-provider reconnect recovery (v8r3 candidate)"

# Adversarial review D1/D5: consecutive failed recovery attempts are bounded
# (reset on success) so a persistently failing endpoint cannot hammer the
# exchange after every reconnect.
DEFAULT_ATTEMPT_LIMIT = 3


@dataclass(frozen=True)
class RecoveredSegment:
    """Gap-bounded batch of exchange-native rows recovered from REST.

    Rows are stored in the exchange's own format; the owning provider parses
    them at accept time so received_time_ms reflects the consuming session.
    """

    start_ms: int
    end_ms: int
    rows: tuple[dict[str, Any], ...]


def recovered_envelope(
    row: dict[str, Any], gap_start_ms: int, gap_end_ms: int
) -> dict[str, Any]:
    """Build the queue envelope for one recovered row.

    Deliberately NOT shaped like a live /market/match message: recovered rows
    carry their real exchange identity and skip the live clock-skew guard at
    accept time, so smuggling them through the wire format would need fake
    payload keys and post-parse identity surgery. The envelope states its
    provenance directly.
    """
    return {
        "type": "recovered_trade",
        "row": row,
        "gap_start_ms": int(gap_start_ms),
        "gap_end_ms": int(gap_end_ms),
    }


def recovered_bounds(message: Any) -> tuple[int, int] | None:
    """(gap_start_ms, gap_end_ms) for a recovered envelope, else None."""
    if not isinstance(message, dict) or message.get("type") != "recovered_trade":
        return None
    start = message.get("gap_start_ms")
    end = message.get("gap_end_ms")
    if start is None or end is None:
        return None
    return (int(start), int(end))


class RecoveryCoordinator:
    """Owns the buffered segments, the attempt limit, and the provenance
    policy for in-provider reconnect recovery.

    ``hooks_getter`` is late-binding on purpose: the runner installs capture
    hooks after the provider is constructed (set_capture_hooks), so the
    coordinator must read the CURRENT hooks at call time, never a snapshot.
    """

    def __init__(
        self,
        *,
        hooks_getter: Callable[[], CaptureHooks],
        attempt_limit: int = DEFAULT_ATTEMPT_LIMIT,
    ):
        self._hooks_getter = hooks_getter
        self._attempt_limit = attempt_limit
        self._consecutive_failures = 0
        self._segments: list[RecoveredSegment] = []

    @property
    def segments(self) -> list[RecoveredSegment]:
        return list(self._segments)

    @property
    def consecutive_failures(self) -> int:
        return self._consecutive_failures

    async def attempt(
        self,
        *,
        gap_end_ms: int,
        trade_watermark_ms: int | None,
        book_watermark_ms: int | None,
        received_hint_ms: int,
        fetch: Callable[[], Awaitable[Any]],
        row_time_ms: Callable[[Any, int], int],
    ) -> None:
        """Best-effort recovery of the most recent reconnect gap.

        ``fetch`` performs the provider's REST call (I/O at the edge);
        ``row_time_ms`` converts a row's raw timestamp field to milliseconds
        (exchange-format knowledge stays with the provider).
        """
        hooks = self._hooks_getter()
        if hooks.record_recovery is None:
            return
        if self._consecutive_failures >= self._attempt_limit:
            return
        start_ms = trade_watermark_ms
        if start_ms is None:
            start_ms = (
                book_watermark_ms if book_watermark_ms is not None else gap_end_ms
            )
        try:
            rows = await fetch() or []
            oldest_exchange_ms: int | None = None
            kept: list[dict[str, Any]] = []
            for row in rows:
                exchange_ms = row_time_ms(row.get("time"), received_hint_ms)
                if oldest_exchange_ms is None or exchange_ms < oldest_exchange_ms:
                    oldest_exchange_ms = exchange_ms
                if exchange_ms < start_ms or exchange_ms > gap_end_ms:
                    continue
                kept.append(row)
            if oldest_exchange_ms is None or oldest_exchange_ms > start_ms:
                self.record_failed(
                    start_ms,
                    gap_end_ms,
                    "histories response does not reach past the gap start",
                )
                return
            kept.sort(key=lambda row: int(row["sequence"]))
            self._segments.append(
                RecoveredSegment(start_ms, gap_end_ms, tuple(kept))
            )
        except (OSError, TimeoutError, ValueError, KeyError, json.JSONDecodeError) as exc:
            self.record_failed(
                start_ms,
                gap_end_ms,
                f"recovery error: {type(exc).__name__}: {exc}",
            )

    def seed_into(self, offer: Callable[[dict[str, Any]], None]) -> None:
        """Hand buffered segments to a consuming session's queue and record
        success provenance — only now, when the rows will actually be
        consumed. Resets the consecutive-failure counter on success.
        """
        if not self._segments:
            return
        segments, self._segments = self._segments, []
        hooks = self._hooks_getter()
        for segment in segments:
            for row in segment.rows:
                offer(recovered_envelope(row, segment.start_ms, segment.end_ms))
            if hooks.record_recovery:
                hooks.record_recovery(
                    "trades",
                    segment.start_ms,
                    segment.end_ms,
                    "success",
                    len(segment.rows),
                    RECOVERY_SUCCESS_DETAIL,
                )
        self._consecutive_failures = 0

    def harvest(self, drain: Callable[[], Any]) -> None:
        """Re-buffer seeded-but-unconsumed recovered rows at session teardown
        so a break between seeding and consumption re-seeds them next session
        instead of orphaning them while success provenance stands. Non-
        recovered queue items are left to the reconnect gap the break itself
        records. Sequence dedup at accept time makes a double delivery
        (harvested segment + a re-fetch covering the same range) harmless.
        """
        harvested: dict[tuple[int, int], list[dict[str, Any]]] = {}
        while True:
            message = drain()
            if message is None:
                break
            bounds = recovered_bounds(message)
            if bounds is None:
                continue
            harvested.setdefault(bounds, []).append(message["row"])
        for (start_ms, end_ms), rows in harvested.items():
            self._segments.append(RecoveredSegment(start_ms, end_ms, tuple(rows)))

    def record_failed(self, start_ms: int, end_ms: int, detail: str) -> None:
        """Record a failed attempt immediately and count it toward the limit."""
        self._consecutive_failures += 1
        hooks = self._hooks_getter()
        if hooks.record_recovery:
            hooks.record_recovery(
                "trades",
                start_ms,
                end_ms,
                "failed",
                0,
                detail,
            )
