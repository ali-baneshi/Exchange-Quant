"""M2/M3 hardening regressions (cycle 2).

M2: KuCoin protocol acknowledgements (pong/error) must not enter the trade
queue, where they would displace trades under saturation.

M3: lease operations on legacy (schema-v7, query_only) databases must fail
with the clear read-only error instead of raw sqlite errors.
"""

import asyncio
import json

import pytest
from websockets.exceptions import ConnectionClosed

from exchange_q.providers.kucoin_ws import KucoinSequencedProvider
from exchange_q.store import V7Store


class _EnvelopeSocket:
    """Socket that delivers one pong and one error envelope, then closes."""

    def __init__(self, messages):
        self._messages = list(messages)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._messages:
            raise ConnectionClosed(None, None)
        return json.dumps(self._messages.pop(0))


def test_pump_drops_pong_and_error_envelopes():
    provider = KucoinSequencedProvider()
    provider._trade_queue = asyncio.Queue(maxsize=4)
    provider._wake = asyncio.Event()
    asyncio.run(
        provider._pump(
            _EnvelopeSocket(
                [
                    {"type": "pong", "id": "1"},
                    {"type": "error", "data": {"message": "boom"}},
                ]
            )
        )
    )
    # Only the stream-end marker from the pump's finally-block remains: the
    # pong/error envelopes were dropped instead of queued (M2).
    assert provider._trade_queue.qsize() == 1
    assert provider._trade_queue.get_nowait() == {"type": "provider_stream_end"}
    assert provider._book_slot is None


def test_lease_operations_fail_cleanly_on_legacy_database(tmp_path):
    import sqlite3


    legacy = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(legacy)
    connection.execute("PRAGMA user_version=7")
    connection.commit()
    connection.execute(
        """
        CREATE TABLE runs (
            run_id TEXT PRIMARY KEY,
            manifest_json TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at_ms INTEGER NOT NULL,
            updated_at_ms INTEGER NOT NULL
        )
        """
    )
    connection.commit()
    connection.close()

    store = V7Store(str(legacy))
    try:
        assert store.legacy_read_only is True
        with pytest.raises(RuntimeError, match="read-only"):
            store.heartbeat("some-run", "owner")
        with pytest.raises(RuntimeError, match="read-only"):
            store.release_lease("some-run", "owner")
    finally:
        store.close()


def test_lease_operations_work_on_v8_database(tmp_path):
    from exchange_q.domain import RunManifest

    store = V7Store(str(tmp_path / "v8.sqlite3"))
    manifest = RunManifest(
        run_id="lease-run",
        symbol="btcusdt",
        provider="replay",
        model_artifact_hash="hash",
        feature_policy="causal_trade_book_v1",
        label_policy="half_open_streamed_trades_v1",
        primary_metric="per_trade_negative_log_likelihood",
        horizon_ms=1000,
        lookback_ms=1000,
        cadence_ms=1000,
        minimum_label_trades=1,
        target_eligible=1,
    )
    store.create_run(manifest)
    try:
        store.acquire_lease("lease-run", "owner-1", 424242)
        store.heartbeat("lease-run", "owner-1")
        store.release_lease("lease-run", "owner-1")
        assert store.status("lease-run")["lease"] is None
    finally:
        store.close()
