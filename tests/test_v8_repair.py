"""Acceptance tests for the offline continuity repair overlay.

Design: code_audit_v2/2026-09-24_backfill_activation_design.md, with the
read-only-overlay revision found during pre-implementation review: the base
capture database is NEVER mutated (AUDIT_REPORT.md principle). No test in
this file touches the network or a live capture.
"""

import json
import os
import sqlite3

import pytest

from exchange_q import repair
from exchange_q.domain import RunManifest
from exchange_q.store import V7Store


def _manifest(run_id="repair-run"):
    return RunManifest(
        run_id=run_id,
        symbol="btcusdt",
        provider="kucoin-sequenced",
        model_artifact_hash="hash",
        feature_policy="causal_trade_book_v1",
        label_policy="half_open_streamed_trades_v1",
        primary_metric="per_trade_negative_log_likelihood",
        horizon_ms=1000,
        lookback_ms=1000,
        cadence_ms=1000,
        minimum_label_trades=2,
        target_eligible=2,
    )


def _history_row(seq, time_ms, side="buy", trade_id=None):
    return {
        "sequence": str(seq),
        "tradeId": str(trade_id if trade_id is not None else seq),
        "time": time_ms,
        "side": side,
        "price": "100",
        "size": "1",
    }


def _setup(tmp_path, name="repair.sqlite3"):
    store = V7Store(str(tmp_path / name))
    store.create_run(_manifest())
    return store


def test_repair_success_inserts_rows_idempotently(tmp_path):
    store = _setup(tmp_path)
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 2000,
            complete=False, first_sequence=10, last_sequence=10,
            reasons=("websocket_reconnect",),
        )
        # History covers past the gap start: oldest trade at 500 < 1000.
        history = [
            _history_row(8, 500),
            _history_row(11, 1100),
            _history_row(12, 1500),
            _history_row(20, 9000),  # outside window, must not be inserted
        ]
        result = repair.repair_gap(
            store, "repair-run",
            rest_get=lambda path, params: history,
            exchange_time_ms=100_000,
        )
        assert result["status"] == "repaired"
        assert result["recovered_count"] == 2
        assert result["base_database_modified"] is False

        overlay = sqlite3.connect(result["overlay_path"])
        try:
            rows = overlay.execute(
                "SELECT exchange_trade_id, session_id FROM trades"
                " ORDER BY exchange_time_ms"
            ).fetchall()
            assert [r[0] for r in rows] == ["11", "12"]
            assert rows[0][1].startswith("backfill-")
        finally:
            overlay.close()

        # Idempotent: second run inserts nothing new.
        result2 = repair.repair_gap(
            store, "repair-run",
            rest_get=lambda path, params: history,
            exchange_time_ms=100_000,
        )
        assert result2["recovered_count"] == 0
    finally:
        store.close()


def _capture_with_gap(tmp_path):
    """A 20s capture with trades every 500ms except a websocket_reconnect
    outage at [10_000, 12_500): indices 20-23 are lost. One trade inside the
    gap window (`late1` @ 11_000) reached the base ledger anyway via delayed
    delivery — a repaired overlay must not double-count it."""
    from decimal import Decimal

    from exchange_q.domain import BookEvent, RunManifest, TradeEvent

    database = tmp_path / "capture.sqlite3"
    store = V7Store(str(database))
    try:
        store.create_run(
            RunManifest(
                run_id="capture-run",
                symbol="btcusdt",
                provider="kucoin-sequenced",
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
        )
        for index in range(40):
            if 20 <= index <= 23:
                continue  # lost in the outage
            timestamp = (index + 1) * 500
            store.save_book(
                BookEvent(
                    provider="kucoin-sequenced",
                    symbol="btcusdt",
                    exchange_time_ms=timestamp,
                    received_time_ms=timestamp + 1,
                    best_bid=Decimal(99),
                    best_ask=Decimal(101),
                    bid_quantity=Decimal(6),
                    ask_quantity=Decimal(4),
                )
            )
            store.save_trade(
                TradeEvent(
                    provider="kucoin-sequenced",
                    symbol="btcusdt",
                    exchange_trade_id=f"t{index}",
                    exchange_time_ms=timestamp,
                    received_time_ms=timestamp + 1,
                    aggressor_side="buy" if index % 2 else "sell",
                    price=Decimal(100),
                    quantity=Decimal(1),
                )
            )
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 10_000, 12_500,
            complete=False, reasons=("websocket_reconnect",),
        )
        store.save_trade(
            TradeEvent(
                provider="kucoin-sequenced",
                symbol="btcusdt",
                exchange_trade_id="late1",
                exchange_time_ms=11_000,
                received_time_ms=13_000,
                aggressor_side="buy",
                price=Decimal(100),
                quantity=Decimal(1),
            )
        )
        store.mark_coverage("kucoin-sequenced", "btcusdt", 0, 20_000, True)
        store.set_run_status("capture-run", "stopped")
    finally:
        store.close()
    return database


def _build_dataset(database, output):
    from exchange_q import cli

    return cli.main(
        [
            "dataset", "build",
            "--capture-database", str(database),
            "--provider", "kucoin-sequenced",
            "--symbol", "btcusdt",
            "--lookback-s", "1",
            "--horizon-s", "1",
            "--cadence-s", "1",
            "--output", str(output),
        ]
    )


def test_dataset_includes_repaired_windows_without_double_counting(tmp_path):
    """End-to-end: gap excludes dataset windows; a proven repair puts them
    back via the overlay view — and a late-delivered base trade inside the
    gap (present in BOTH base and overlay) must be counted exactly once."""
    database = _capture_with_gap(tmp_path)

    # Build 1, no overlay: windows overlapping the outage are excluded.
    out1 = tmp_path / "dataset-before.json"
    assert _build_dataset(database, out1) == 0
    before = json.loads(out1.read_text(encoding="utf-8"))
    assert before["continuity_repair"]["overlay_used"] is False
    before_starts = {row["feature"]["start_ms"] for row in before["rows"]}
    # Rows are keyed by feature start; label = feature + 1000. Windows whose
    # label or lookback touches the outage are excluded pending repair:
    # labels [10_000..12_000) and lookback [10_000..12_000) are gone.
    assert 8_000 in before_starts  # label [9_000, 10_000) untouched
    assert 9_000 not in before_starts  # label [10_000, 11_000) overlaps gap
    assert 10_000 not in before_starts  # label [11_000, 12_000) overlaps gap
    assert 11_000 not in before_starts  # label [12_000, 13_000) overlaps gap
    assert 12_000 not in before_starts  # lookback [12_000, 13_000) overlaps gap
    assert 13_000 in before_starts  # first fully clear row

    # Repair with a history that provably covers the outage. `late1` appears
    # in the response too (the exchange DID execute it) — the overlay now
    # holds a copy of a trade the base also holds.
    store = V7Store(str(database))
    try:
        history = [
            _history_row(7, 9_500, trade_id="t18"),    # coverage proof, pre-gap
            _history_row(30, 10_500, side="sell", trade_id="g20"),
            _history_row(31, 11_000, side="buy", trade_id="g21"),
            _history_row(32, 11_000, side="buy", trade_id="late1"),
            _history_row(33, 11_500, side="sell", trade_id="g22"),
            _history_row(34, 12_000, side="buy", trade_id="g23"),
            _history_row(40, 13_000, trade_id="post"),  # outside window
        ]
        result = repair.repair_gap(
            store, "capture-run",
            rest_get=lambda path, params: history,
            exchange_time_ms=100_000,
        )
        assert result["status"] == "repaired"
        assert result["recovered_count"] == 5
    finally:
        store.close()

    # Build 2, overlay present: the previously excluded windows return.
    out2 = tmp_path / "dataset-after.json"
    assert _build_dataset(database, out2) == 0
    after = json.loads(out2.read_text(encoding="utf-8"))
    assert after["continuity_repair"]["overlay_used"] is True
    assert after["continuity_repair"]["overlay_path"].endswith(".overlay.sqlite3")
    after_starts = {row["feature"]["start_ms"] for row in after["rows"]}
    assert {9_000, 10_000, 11_000} <= after_starts
    assert after["dataset_hash"] != before["dataset_hash"]

    # Label [11_000, 12_000): base late1 + overlay g21@11_000 (buy) and
    # overlay g22@11_500 (sell). late1 exists in BOTH tables — the union
    # must dedupe by PK, so buy=2/total=3, not buy=3/total=4.
    row = next(r for r in after["rows"] if r["feature"]["start_ms"] == 10_000)
    assert row["buy_count"] == 2
    assert row["total_count"] == 3

    # Label [10_000, 11_000): base t19@10_000 (captured before the stall,
    # index odd -> buy) + recovered g20 (sell).
    row = next(r for r in after["rows"] if r["feature"]["start_ms"] == 9_000)
    assert row["total_count"] == 2
    assert row["buy_count"] == 1


def test_history_nanosecond_timestamps_normalized(tmp_path):
    """KuCoin /market/histories `time` is ns-scale; the WS match stream is ms.
    Regression for the first live repair attempt, where ns-scale rows reached
    the coverage test (it failed closed, but repair would have been wrong had
    the scales happened to line up)."""
    store = _setup(tmp_path)
    try:
        # Realistic epoch scales: gap at ~1.79e12 ms, history rows at ns
        # scale (~1.79e18) exactly as KuCoin /market/histories returns them.
        gap_start, gap_end = 1_790_259_440_000, 1_790_259_440_042
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", gap_start, gap_end,
            complete=False, first_sequence=10, last_sequence=10,
            reasons=("websocket_reconnect",),
        )
        history = [
            _history_row(8, 1_790_259_439_500 * 1_000_000),  # 500ms before gap
            _history_row(11, 1_790_259_440_020 * 1_000_000),  # inside gap
            _history_row(12, 1_790_259_440_030 * 1_000_000),  # inside gap
            _history_row(20, 1_790_259_440_060 * 1_000_000),  # after gap
        ]
        result = repair.repair_gap(
            store, "repair-run",
            rest_get=lambda path, params: history,
            exchange_time_ms=1_790_259_500_000,
        )
        assert result["status"] == "repaired"
        assert result["recovered_count"] == 2
        overlay = sqlite3.connect(result["overlay_path"])
        try:
            rows = overlay.execute(
                "SELECT exchange_trade_id, exchange_time_ms FROM trades"
                " ORDER BY exchange_time_ms"
            ).fetchall()
            # Timestamps landed at ms scale, not ns.
            assert rows == [
                ("11", 1_790_259_440_020),
                ("12", 1_790_259_440_030),
            ]
        finally:
            overlay.close()
    finally:
        store.close()


def test_partial_history_fails_closed_without_insert(tmp_path):
    store = _setup(tmp_path)
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 2000,
            complete=False, reasons=("websocket_reconnect",),
        )
        # Oldest trade INSIDE the window -> coverage unprovable.
        history = [_history_row(11, 1500), _history_row(12, 1800)]
        result = repair.repair_gap(
            store, "repair-run",
            rest_get=lambda path, params: history,
            exchange_time_ms=100_000,
        )
        assert result["status"] == "failed"
        assert result["recovered_count"] == 0
        assert not os.path.exists(repair.overlay_path_for(str(tmp_path / "repair.sqlite3")))
        assert store.unresolved_gap_count("kucoin-sequenced", "btcusdt") == 1
        recovery = store.connection.execute(
            "SELECT status FROM recovery_attempts ORDER BY attempt_id DESC LIMIT 1"
        ).fetchone()
        assert recovery["status"] == "failed"
    finally:
        store.close()


def test_too_soon_gap_end_in_future_fails_closed(tmp_path):
    store = _setup(tmp_path)
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 2000,
            complete=False, reasons=("websocket_reconnect",),
        )
        result = repair.repair_gap(
            store, "repair-run",
            rest_get=lambda path, params: [],
            exchange_time_ms=1500,  # before gap end 2000
        )
        assert result["status"] == "too_soon"
    finally:
        store.close()


def test_dataset_skips_repaired_window_only_when_proven(tmp_path):
    store = _setup(tmp_path)
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 2000,
            complete=False, reasons=("websocket_reconnect",),
        )
        provider, symbol = "kucoin-sequenced", "btcusdt"
        # No repair yet: window stays excluded.
        assert store.interval_has_unresolved_gap(provider, symbol, 1000, 2000)
        assert not store.window_fully_repaired(provider, symbol, 1000, 2000)
        # Successful repair provenance recorded...
        repair.repair_gap(
            store, "repair-run",
            rest_get=lambda path, params: [_history_row(8, 500), _history_row(11, 1500)],
            exchange_time_ms=100_000,
        )
        # ...and now the exact window counts as repaired.
        assert store.window_fully_repaired(provider, symbol, 1000, 2000)
        # A window only partially inside the episode is ALSO proven: its
        # gap-overlap was repaired (overlay restores the missing trades) and
        # the rest was continuously captured — the flag is about the
        # overlapping gaps, not the caller's window bounds.
        assert store.window_fully_repaired(provider, symbol, 500, 1500)
    finally:
        store.close()


def test_non_reconnect_defects_block_window_repair_flag(tmp_path):
    store = _setup(tmp_path)
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 1100,
            complete=False, reasons=("websocket_reconnect",),
        )
        repair.repair_gap(
            store, "repair-run",
            rest_get=lambda path, params: [_history_row(8, 500)],
            exchange_time_ms=100_000,
        )
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1050, 1150,
            complete=False, first_sequence=11, last_sequence=11,
            reasons=("queue_drop_trade",),
        )
        provider, symbol = "kucoin-sequenced", "btcusdt"
        # The queue-drop gap overlaps the same window and is not repairable:
        # the flag must stay False (gate never widens beyond proven coverage).
        assert not store.window_fully_repaired(provider, symbol, 1000, 1150)
    finally:
        store.close()


def test_lease_or_running_run_refused(tmp_path, capsys):
    db_path = tmp_path / "lease.sqlite3"
    store = _setup(tmp_path, "lease.sqlite3")
    try:
        store.acquire_lease("repair-run", "owner", 12345, ttl_ms=60_000)
    finally:
        store.close()
    from exchange_q.cli import _continuity_command

    class Args:
        database = str(db_path)
        run_id = "repair-run"
        action = "repair"

    class Parser:
        def error(self, message):
            raise SystemExit(message)

    with pytest.raises(SystemExit, match="writer lease"):
        _continuity_command(Parser(), Args())


def test_cli_repair_passes_bound_rest_get(tmp_path, monkeypatch):
    """The CLI must wire a BOUND _http_get_json (instance method) into
    repair_gap. Regression for the live TypeError when the unbound function
    was passed: repair would crash at fetch time instead of failing closed."""
    db_path = tmp_path / "wiring.sqlite3"
    store = _setup(tmp_path, "wiring.sqlite3")
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 2000,
            complete=False, reasons=("websocket_reconnect",),
        )
    finally:
        store.close()

    from exchange_q.cli import _continuity_command
    from exchange_q.providers.kucoin_ws import KucoinSequencedProvider

    seen = {}

    def fake_repair_gap(store, run_id, *, rest_get, exchange_time_ms):
        seen["rest_get"] = rest_get
        seen["is_bound"] = getattr(rest_get, "__self__", None) is not None
        seen["owner_type"] = type(getattr(rest_get, "__self__", None))
        seen["exchange_time_ms"] = exchange_time_ms
        return {"status": "nothing_to_repair"}

    monkeypatch.setattr(repair, "repair_gap", fake_repair_gap)

    class Args:
        database = str(db_path)
        run_id = "repair-run"
        action = "repair"

    class Parser:
        def error(self, message):
            raise SystemExit(message)

    exit_code = _continuity_command(Parser(), Args())
    assert exit_code == 2  # nothing_to_repair maps to non-zero
    assert seen["is_bound"] is True
    assert seen["owner_type"] is KucoinSequencedProvider
    assert seen["exchange_time_ms"] > 0


def test_multiple_episodes_repaired_one_per_invocation(tmp_path):
    store = _setup(tmp_path)
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 1100,
            complete=False, reasons=("websocket_reconnect",),
        )
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 5000, 5200,
            complete=False, reasons=("websocket_reconnect",),
        )
        history = [
            _history_row(8, 500),
            _history_row(11, 1050),
            _history_row(21, 5050),
        ]
        first = repair.repair_gap(
            store, "repair-run",
            rest_get=lambda path, params: history,
            exchange_time_ms=100_000,
        )
        assert first["status"] == "repaired"
        assert first["gap_start_ms"] == 1000
        assert first["remaining_open_gaps"] == 1
        second = repair.repair_gap(
            store, "repair-run",
            rest_get=lambda path, params: history,
            exchange_time_ms=100_000,
        )
        assert second["status"] == "repaired"
        assert second["gap_start_ms"] == 5000
        assert second["remaining_open_gaps"] == 0
        assert store.unresolved_gap_count("kucoin-sequenced", "btcusdt") == 2
        # Evidence rows for both repairs exist; interval rows untouched.
        attempts = store.connection.execute(
            "SELECT COUNT(*) FROM recovery_attempts WHERE status='success'"
        ).fetchone()[0]
        assert attempts == 2
    finally:
        store.close()


def test_base_database_untouched_after_repair(tmp_path):
    store = _setup(tmp_path)
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 2000,
            complete=False, reasons=("websocket_reconnect",),
        )
        db_path = str(tmp_path / "repair.sqlite3")
        before = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        trades_before = before.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
        intervals_before = before.execute(
            "SELECT interval_id, start_ms, end_ms, complete FROM continuity_intervals"
            " ORDER BY interval_id"
        ).fetchall()
        before.close()

        repair.repair_gap(
            store, "repair-run",
            rest_get=lambda path, params: [_history_row(8, 500), _history_row(11, 1500)],
            exchange_time_ms=100_000,
        )

        after = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        trades_after = after.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
        intervals_after = after.execute(
            "SELECT interval_id, start_ms, end_ms, complete FROM continuity_intervals"
            " ORDER BY interval_id"
        ).fetchall()
        after.close()
        assert trades_after == trades_before == 0
        assert intervals_after == [
            (r[0], r[1], r[2], r[3]) for r in intervals_before
        ]
    finally:
        store.close()


def test_dataset_windows_survive_book_only_gaps(tmp_path):
    """F4 (cycle-4): books-stream gaps (queue_drop_book) must NOT veto dataset
    windows — books are state snapshots, so a coalesced snapshot never
    corrupts an accumulated trade count. The defect class is declared in the
    payload's stream_gap_veto instead, for fit-time transparency."""
    database = _capture_with_gap(tmp_path)
    store = V7Store(str(database))
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "books", 10_000, 12_500,
            complete=False, reasons=("queue_drop_book",),
        )
    finally:
        store.close()
    out = tmp_path / "dataset-book-gaps.json"
    assert _build_dataset(database, out) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    # The fixture also carries an unrepaird websocket_reconnect trades gap;
    # it is declared (and its windows excluded) alongside the book gap.
    assert payload["stream_gap_veto"] == {
        "books": {"queue_drop_book": 1},
        "trades": {"websocket_reconnect": 1},
    }
    starts = {row["feature"]["start_ms"] for row in payload["rows"]}
    # The trades outage window is still excluded (real trades gap, unrepaird).
    assert 9_000 not in starts
    assert 8_000 in starts


def test_dataset_trades_queue_drop_gap_excludes_overlapping_windows(tmp_path):
    """F4 counterpart: a trades-stream queue_drop_trade gap keeps vetoing
    overlapping windows (trades accumulate into labels; only proven
    websocket_reconnect repairs restore them)."""
    database = _capture_with_gap(tmp_path)
    store = V7Store(str(database))
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 10_000, 11_500,
            complete=False, first_sequence=20, last_sequence=23,
            reasons=("queue_drop_trade",),
        )
    finally:
        store.close()
    out = tmp_path / "dataset-trade-qdrop.json"
    assert _build_dataset(database, out) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    # Both defect classes are declared: the queue drop AND the fixture's
    # unrepaird reconnect episode.
    assert payload["stream_gap_veto"] == {
        "trades": {"queue_drop_trade": 1, "websocket_reconnect": 1},
    }
    starts = {row["feature"]["start_ms"] for row in payload["rows"]}
    assert 9_000 not in starts  # label [10_000, 11_000) overlaps the gap
    assert 12_000 not in starts  # lookback [11_000, 12_000) overlaps it
    assert 8_000 in starts  # label [9_000, 10_000) untouched


def test_fit_purpose_primary_refuses_stream_gap_veto(tmp_path):
    """F4 end-to-end: dataset declares the defect class; the primary fit gate
    refuses the capture outright when the TRADES stream has unresolved gaps —
    ALLOW_REPAIRED_CAPTURE cannot override a non-repairable defect class."""
    from exchange_q import cli

    database = _capture_with_gap(tmp_path)
    store = V7Store(str(database))
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 10_000, 11_500,
            complete=False, first_sequence=20, last_sequence=23,
            reasons=("queue_drop_trade",),
        )
    finally:
        store.close()
    out = tmp_path / "dataset-veto.json"
    assert _build_dataset(database, out) == 0
    with pytest.raises(ValueError, match="unresolved trades-stream gaps"):
        cli._fit_artifact(
            str(out), str(tmp_path / "artifact.json"), purpose="primary"
        )


def test_fit_purpose_primary_accepts_book_only_veto(tmp_path):
    """F4 consistency (cycle-5): books-stream gap classes are declared for
    transparency but do NOT refuse a primary fit — books are snapshots, not
    accumulating counters, so they cannot corrupt labels. The trades outage
    in the shared fixture is what would refuse; with it repaired-and-exempted
    the book veto alone passes the gate."""
    from exchange_q import cli
    from exchange_q import repair as repair_mod

    database = _capture_with_gap(tmp_path)
    store = V7Store(str(database))
    try:
        # Prove the fixture's trades reconnect episode so the veto only
        # carries the books class. (_capture_with_gap's run is "capture-run".)
        repair_mod.repair_gap(
            store, "capture-run",
            rest_get=lambda path, params: [
                # Soundness: histories must reach back PAST the gap start
                # (10_000) — the @9_900 row proves coverage.
                _history_row(19, 9_900),
                _history_row(20, 10_100),
                _history_row(21, 10_600),
                _history_row(22, 11_100),
                _history_row(23, 11_600),
            ],
            exchange_time_ms=100_000,
        )
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "books", 10_000, 12_500,
            complete=False, reasons=("queue_drop_book",),
        )
    finally:
        store.close()
    out = tmp_path / "dataset-bookonly.json"
    assert _build_dataset(database, out) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["stream_gap_veto"] == {"books": {"queue_drop_book": 1}}
    # The gate must NOT raise on a books-only veto (row-count gates still
    # apply afterwards and are expected to fail at n≈38).
    with pytest.raises(ValueError, match="certified development rows"):
        cli._fit_artifact(
            str(out), str(tmp_path / "artifact.json"), purpose="primary"
        )


def test_fit_purpose_primary_refuses_dataset_without_veto_declaration(tmp_path):
    """Adversarial review D4: the stream_gap_veto declaration is part of the
    primary provenance contract. A dataset built before the veto existed (or
    with the key stripped) predates the trades-gap gate and must be refused —
    otherwise the F4 veto is bypassed by provenance that merely looks old."""
    from exchange_q import cli

    database = _capture_with_gap(tmp_path)
    store = V7Store(str(database))
    try:
        # Prove the fixture's reconnect gap so the builder emits an EMPTY
        # (gapless) veto — the refusal below must come from the missing key,
        # not from a declared defect.
        repair.repair_gap(
            store, "capture-run",
            rest_get=lambda path, params: [
                _history_row(19, 9_900),
                _history_row(20, 10_100),
                _history_row(21, 10_600),
                _history_row(22, 11_100),
                _history_row(23, 11_600),
            ],
            exchange_time_ms=100_000,
        )
    finally:
        store.close()
    out = tmp_path / "dataset-gapless.json"
    assert _build_dataset(database, out) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert "stream_gap_veto" in payload
    del payload["stream_gap_veto"]  # simulate a pre-veto dataset
    stripped = tmp_path / "dataset-no-veto.json"
    stripped.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="stream_gap_veto"):
        cli._fit_artifact(str(stripped), str(tmp_path / "artifact.json"), purpose="primary")


def test_fit_purpose_primary_refuses_null_veto_declaration(tmp_path):
    """Adversarial review D4, second pass: a dataset whose stream_gap_veto is
    null (or any non-mapping) must be refused like a missing declaration — a
    JSON null would otherwise bypass the trades-veto check entirely."""
    from exchange_q import cli

    database = _capture_with_gap(tmp_path)
    store = V7Store(str(database))
    try:
        repair.repair_gap(
            store, "capture-run",
            rest_get=lambda path, params: [
                _history_row(19, 9_900),
                _history_row(20, 10_100),
                _history_row(21, 10_600),
                _history_row(22, 11_100),
                _history_row(23, 11_600),
            ],
            exchange_time_ms=100_000,
        )
    finally:
        store.close()
    out = tmp_path / "dataset-gapless.json"
    assert _build_dataset(database, out) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    payload["stream_gap_veto"] = None
    nulled = tmp_path / "dataset-null-veto.json"
    nulled.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="stream_gap_veto"):
        cli._fit_artifact(str(nulled), str(tmp_path / "artifact.json"), purpose="primary")
