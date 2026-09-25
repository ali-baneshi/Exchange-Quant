"""Offline continuity repair via a read-only overlay database.

Implements the design in code_audit_v2/2026-09-24_backfill_activation_design.md
with one architectural revision discovered during pre-implementation review:
the base capture database is NEVER mutated (AUDIT_REPORT.md: "databases are
immutable audit evidence and must not be repaired in place"). Instead the
recovered trades are written to a small overlay database and attached to the
base read-only at query time, so ``build_label`` sees a repaired view while
every integrity signature of the original run stays untouched.

Soundness rule: a gap window [start, end] is repairable only if the history
response's oldest trade is OLDER than the window start — then every exchange
trade in the window is provably present in the response and the set
difference against stored sequences is exact. Partial fetches fail closed:
no insert, gap stays unresolved.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from decimal import Decimal
from typing import Any

from exchange_q.domain import TradeEvent
from exchange_q.providers.kucoin_ws import KucoinSequencedProvider, _kucoin_timestamp_ms
from exchange_q.store import V7Store

OVERLAY_SESSION_PREFIX = "backfill-"
OVERLAY_SUFFIX = ".overlay.sqlite3"


def overlay_path_for(database_path: str) -> str:
    root, ext = os.path.splitext(database_path)
    suffix = ext if ext else ".sqlite3"
    return f"{root}{suffix}{OVERLAY_SUFFIX}"


def overlay_is_valid(overlay_path: str) -> bool:
    """True iff the overlay is a readable SQLite database holding a trades
    table with the expected columns. Guards dataset build against truncated
    or corrupt overlay files (fail closed rather than a raw ATTACH error
    mid-build)."""
    try:
        connection = sqlite3.connect(f"file:{overlay_path}?mode=ro", uri=True)
        try:
            connection.execute("SELECT COUNT(*) FROM trades").fetchone()
            columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(trades)").fetchall()
            }
        finally:
            connection.close()
    except sqlite3.Error:
        return False
    return columns >= {
        "provider",
        "symbol",
        "exchange_trade_id",
        "exchange_time_ms",
        "aggressor_side",
        "price",
        "quantity",
    }


def _fetch_history_rows(rest_get, provider_name: str, symbol: str) -> list[dict[str, Any]]:
    if provider_name != KucoinSequencedProvider.name:
        raise ValueError(
            f"continuity repair supports provider '{KucoinSequencedProvider.name}' only, "
            f"not '{provider_name}'"
        )
    market_symbol = KucoinSequencedProvider.normalize_symbol(symbol)
    return rest_get("/api/v1/market/histories", {"symbol": market_symbol}) or []


def _history_row_to_event(row: dict[str, Any], symbol: str, received_ms: int) -> TradeEvent:
    sequence = int(row["sequence"])
    return TradeEvent(
        provider=KucoinSequencedProvider.name,
        symbol=symbol,
        exchange_trade_id=str(row.get("tradeId", sequence)),
        # KuCoin /market/histories reports `time` at NANOSECOND scale (the WS
        # match stream uses ms-scale already); apply the same normalization as
        # the live adapter so repaired rows carry ms timestamps. Regression:
        # the first live repair attempt exposed ns-scale values flowing into
        # the coverage test (caught fail-closed by luck of scale mismatch).
        exchange_time_ms=_kucoin_timestamp_ms(row.get("time"), received_ms),
        received_time_ms=received_ms,
        aggressor_side=str(row["side"]).lower(),
        price=Decimal(str(row["price"])),
        quantity=Decimal(str(row["size"])),
        sequence=sequence,
        session_id=f"{OVERLAY_SESSION_PREFIX}repair",
    )


def repair_gap(
    store: V7Store,
    run_id: str,
    *,
    rest_get,
    exchange_time_ms: int,
) -> dict[str, Any]:
    """Attempt overlay repair of one unresolved websocket_reconnect trades gap.

    Returns a result document; the base database is never written.
    """
    manifest = store.run_manifest(run_id)
    provider_name = manifest["provider"]
    symbol = manifest["symbol"]

    open_rows = store.connection.execute(
        """
        SELECT interval_id, start_ms, end_ms FROM continuity_intervals
        WHERE provider = ? AND symbol = ? AND stream_kind = 'trades'
          AND complete = 0 AND reasons_json = ?
        ORDER BY start_ms
        """,
        (provider_name, symbol, json.dumps(["websocket_reconnect"])),
    ).fetchall()
    if not open_rows:
        return {
            "run_id": run_id,
            "status": "nothing_to_repair",
            "open_reconnect_gaps": 0,
            "recovered_count": 0,
        }

    def _has_covering_success(start: int, end: int) -> bool:
        row = store.connection.execute(
            """
            SELECT 1 FROM recovery_attempts
            WHERE provider = ? AND symbol = ? AND stream_kind = 'trades'
              AND status = 'success'
              AND missing_from <= ? AND missing_to >= ?
            LIMIT 1
            """,
            (provider_name, symbol, start, end),
        ).fetchone()
        return row is not None

    # One episode per invocation, in chronological order: skip episodes that
    # already have a covering successful recovery_attempt (their overlay rows
    # are idempotent, so re-repairing them would only inflate provenance),
    # then repair the first episode that is not proven covered yet.
    candidates = [row for row in open_rows if not _has_covering_success(int(row["start_ms"]), int(row["end_ms"]))]
    remaining_after = len(candidates) - 1
    if not candidates:
        return {
            "run_id": run_id,
            "status": "nothing_to_repair",
            "open_reconnect_gaps": len(open_rows),
            "recovered_count": 0,
            "already_repaired": len(open_rows),
            "detail": (
                "every open reconnect episode already has a covering successful "
                "repair; re-running would be a no-op"
            ),
        }
    gap = candidates[0]
    gap_start = int(gap["start_ms"])
    gap_end = int(gap["end_ms"])

    # Wait until the exchange history can possibly cover the whole window:
    # KuCoin serves recent trades, so a repair attempted while the window's
    # end is still in the future cannot pass the coverage test.
    if gap_end > exchange_time_ms:
        return {
            "run_id": run_id,
            "gap_start_ms": gap_start,
            "gap_end_ms": gap_end,
            "status": "too_soon",
            "recovered_count": 0,
            "detail": (
                "gap end is in the future relative to the requested repair time; "
                "retry later (KuCoin histories only cover recent trades)"
            ),
        }

    received_ms = int(time.time() * 1000)
    rows = _fetch_history_rows(rest_get, provider_name, symbol)
    events = [_history_row_to_event(row, symbol, received_ms) for row in rows]
    if not events:
        store.record_recovery(
            provider_name,
            symbol,
            "trades",
            gap_start,
            gap_end,
            "failed",
            0,
            "continuity repair: empty histories response",
        )
        return {
            "run_id": run_id,
            "gap_start_ms": gap_start,
            "gap_end_ms": gap_end,
            "status": "failed",
            "recovered_count": 0,
            "detail": "histories response was empty; gap left unresolved",
        }

    # Coverage test: oldest fetched trade must predate the gap start, else the
    # response provably does not cover the window (fail closed, no insert).
    oldest = min(event.exchange_time_ms for event in events)
    if oldest > gap_start:
        store.record_recovery(
            provider_name,
            symbol,
            "trades",
            gap_start,
            gap_end,
            "failed",
            0,
            (
                "continuity repair: histories oldest trade "
                f"{oldest} is inside the gap window [{gap_start}, {gap_end}]; "
                "coverage is partial"
            ),
        )
        return {
            "run_id": run_id,
            "gap_start_ms": gap_start,
            "gap_end_ms": gap_end,
            "status": "failed",
            "recovered_count": 0,
            "oldest_history_ms": oldest,
            "detail": (
                "histories response does not reach back past the gap start; "
                "gap left unresolved"
            ),
        }

    in_window = [
        event
        for event in events
        if gap_start <= event.exchange_time_ms < gap_end
    ]
    in_window.sort(key=lambda event: (event.exchange_time_ms, event.sequence or 0))

    overlay_path = overlay_path_for(store.path)
    overlay = sqlite3.connect(overlay_path)
    try:
        overlay.execute(
            """
            CREATE TABLE IF NOT EXISTS trades (
                provider TEXT NOT NULL,
                symbol TEXT NOT NULL,
                exchange_trade_id TEXT NOT NULL,
                exchange_time_ms INTEGER NOT NULL,
                received_time_ms INTEGER NOT NULL,
                aggressor_side TEXT NOT NULL,
                price TEXT NOT NULL,
                quantity TEXT NOT NULL,
                sequence_no INTEGER,
                session_id TEXT,
                PRIMARY KEY(provider, symbol, exchange_trade_id)
            )
            """
        )
        inserted = 0
        for event in in_window:
            cursor = overlay.execute(
                """
                INSERT OR IGNORE INTO trades(
                    provider, symbol, exchange_trade_id, exchange_time_ms,
                    received_time_ms, aggressor_side, price, quantity,
                    sequence_no, session_id
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.provider,
                    event.symbol,
                    event.exchange_trade_id,
                    event.exchange_time_ms,
                    event.received_time_ms,
                    event.aggressor_side,
                    str(event.price),
                    str(event.quantity),
                    event.sequence,
                    event.session_id,
                ),
            )
            inserted += cursor.rowcount
        overlay.commit()
    finally:
        overlay.close()

    store.record_recovery(
        provider_name,
        symbol,
        "trades",
        gap_start,
        gap_end,
        "success",
        inserted,
        (
            f"continuity repair: overlay {overlay_path} holds {inserted} recovered "
            f"trade(s) for window [{gap_start}, {gap_end}]; base database unchanged"
        ),
    )
    return {
        "run_id": run_id,
        "gap_start_ms": gap_start,
        "gap_end_ms": gap_end,
        "status": "repaired",
        "recovered_count": inserted,
        "overlay_path": overlay_path,
        "base_database": store.path,
        "base_database_modified": False,
        "remaining_open_gaps": remaining_after,
        "note": (
            "re-run to repair further open episodes"
            if remaining_after
            else "all open reconnect episodes repaired"
        ),
    }
