import pytest

from exchange_q.domain import FeatureWindow, ForecastStatus, RunManifest
from exchange_q.store import V7Store


def _manifest(run_id="v8-run"):
    return RunManifest(
        run_id=run_id,
        symbol="btcusdt",
        provider="replay",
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


def test_cancel_open_slots_on_stop(tmp_path):
    store = V7Store(str(tmp_path / "run.sqlite3"))
    try:
        store.create_run(_manifest())
        store.schedule_slot("v8-run", 1000, 2000)
        store.schedule_slot("v8-run", 2000, 3000)
        cancelled = store.cancel_open_slots("v8-run", "operator_stop")
        assert cancelled == 2
        counts = store.status("v8-run")["forecast_counts"]
        assert counts.get(ForecastStatus.CANCELLED.value) == 2
    finally:
        store.close()


def test_capture_ledger_writes(tmp_path):
    store = V7Store(str(tmp_path / "run.sqlite3"))
    try:
        store.start_capture_session("sess-trades", "replay", "btcusdt", "trades")
        assert store.checkpoint_capture("replay", "btcusdt", "trades", 1, 100, 101, "sess-trades")
        store.record_recovery("replay", "btcusdt", "trades", 2, 3, "success", 2)
        store.record_clock_sample("replay", 100, 120, 110)
        store.record_continuity_gap(
            "replay",
            "btcusdt",
            "trades",
            100,
            200,
            complete=False,
            reasons=("test_gap",),
        )
        assert store.unresolved_gap_count("replay", "btcusdt") == 1
    finally:
        store.close()


def test_interval_gap_query_uses_ms_bounds_and_stream_kind(tmp_path):
    store = V7Store(str(tmp_path / "run.sqlite3"))
    try:
        store.record_continuity_gap(
            "kucoin-sequenced",
            "btcusdt",
            "trades",
            105,
            108,
            complete=False,
            first_sequence=6,
            last_sequence=7,
            reasons=("unrecovered_trade_gap",),
        )
        store.record_continuity_gap(
            "kucoin-sequenced",
            "btcusdt",
            "trades",
            5000,
            6000,
            complete=False,
            reasons=("late_trade_event",),
        )
        store.record_continuity_gap(
            "kucoin-sequenced",
            "btcusdt",
            "books",
            105,
            108,
            complete=True,
            reasons=("recovered_depth",),
        )
        assert store.interval_has_unresolved_gap("kucoin-sequenced", "btcusdt", 100, 200) is True
        assert store.interval_has_unresolved_gap("kucoin-sequenced", "btcusdt", 108, 200) is False
        assert store.interval_has_unresolved_gap("kucoin-sequenced", "btcusdt", 200, 300) is False
        assert store.interval_has_unresolved_gap("kucoin-sequenced", "btcusdt", 5500, 6500) is True
        assert (
            store.interval_has_unresolved_gap(
                "kucoin-sequenced", "btcusdt", 100, 200, stream_kind="books"
            )
            is False
        )
        assert (
            store.interval_has_unresolved_gap(
                "kucoin-sequenced", "btcusdt", 100, 200, stream_kind="trades"
            )
            is True
        )
    finally:
        store.close()


def test_status_includes_evidence_axes(tmp_path):
    store = V7Store(str(tmp_path / "run.sqlite3"))
    try:
        store.create_run(_manifest())
        store.set_run_status("v8-run", "running")
        evidence = store.status("v8-run")["evidence"]
        assert evidence["integrity_state"] == "valid_so_far"
        assert evidence["capture_quality"] == "uncertified"
        assert evidence["evidence_status"] == "diagnostic"
    finally:
        store.close()


def test_terminal_run_rejects_open_slots(tmp_path):
    store = V7Store(str(tmp_path / "run.sqlite3"))
    try:
        store.create_run(_manifest())
        store.schedule_slot("v8-run", 1000, 2000)
        store.set_run_status("v8-run", "stopped")
        integrity = store.status("v8-run")["integrity"]
        assert integrity["valid"] is False
        assert integrity["error_codes"]["terminal_run_has_open_slots"] == 1
    finally:
        store.close()


def test_database_is_single_run(tmp_path):
    store = V7Store(str(tmp_path / "run.sqlite3"))
    try:
        store.create_run(_manifest("first"))
        with pytest.raises(RuntimeError, match="single-run"):
            store.create_run(_manifest("second"))
    finally:
        store.close()


def test_feature_export_canonical_names():
    feature = FeatureWindow(0, 1000, 2, 1, 1, 0.5, 0.1, 0.001, 0.0)
    record = feature.to_record()
    assert record["historical_aggressor_buy_share"] == 0.5
    assert record["closing_book_depth_imbalance"] == 0.1


def test_integrity_timing_uses_decision_domain_and_lead(tmp_path):
    from dataclasses import replace

    from exchange_q.domain import Forecast

    manifest = replace(_manifest("timing-run"), decision_lead_ms=100)
    store = V7Store(str(tmp_path / "timing.sqlite3"))
    try:
        store.create_run(manifest)
        features = FeatureWindow(0, 900, 2, 1, 1, 0.5, 0.0, 0.001, 0.0)
        store.schedule_slot("timing-run", 1000, 2000)
        store.create_forecast(
            "timing-run",
            1000,
            features,
            Forecast("model", 0.5, 0.5),
            "hash",
            observed_decision_ms=899,
        )
        store.schedule_slot("timing-run", 2000, 3000)
        store.create_forecast(
            "timing-run",
            2000,
            features,
            Forecast("model", 0.5, 0.5),
            "hash",
            observed_decision_ms=1900,
        )
        label = store.build_label("replay", "btcusdt", 2000, 3000)
        store.resolve_slot("timing-run", 2000, label, 1, observed_decision_ms=2999)
        store.schedule_slot("timing-run", 3000, 4000)
        store.create_forecast(
            "timing-run",
            3000,
            features,
            Forecast("model", 0.5, 0.5),
            "hash",
            observed_decision_ms=2900,
        )
        label = store.build_label("replay", "btcusdt", 3000, 4000)
        store.resolve_slot("timing-run", 3000, label, 1, observed_decision_ms=4000)
        store.cancel_open_slots("timing-run", "test_complete")

        integrity = store.run_integrity("timing-run")
        assert integrity["valid"] is False
        assert integrity["error_codes"] == {
            "forecast_created_early": 1,
            "label_resolved_early": 1,
        }
        flagged = {error["slot_start_ms"] for error in integrity["errors"]}
        assert flagged == {1000, 2000}
    finally:
        store.close()


def test_export_includes_capture_ledger_and_raw_stream_summary(tmp_path):
    from decimal import Decimal

    from exchange_q.domain import BookEvent, TradeEvent

    store = V7Store(str(tmp_path / "run.sqlite3"))
    try:
        store.create_run(_manifest())
        store.save_trade(
            TradeEvent(
                provider="replay",
                symbol="btcusdt",
                exchange_trade_id="t1",
                exchange_time_ms=100,
                received_time_ms=101,
                aggressor_side="buy",
                price=Decimal(100),
                quantity=Decimal(1),
            )
        )
        store.save_book(
            BookEvent(
                provider="replay",
                symbol="btcusdt",
                exchange_time_ms=100,
                received_time_ms=101,
                best_bid=Decimal(99),
                best_ask=Decimal(101),
                bid_quantity=Decimal(6),
                ask_quantity=Decimal(4),
            )
        )
        store.mark_coverage("replay", "btcusdt", 1000, 2000, False, ("test_gap",))
        store.start_capture_session("sess-trades", "replay", "btcusdt", "trades")
        store.checkpoint_capture("replay", "btcusdt", "trades", 1, 100, 101, "sess-trades")
        store.record_recovery("replay", "btcusdt", "trades", 2, 3, "success", 2)
        store.record_clock_sample("replay", 100, 120, 110)
        store.record_continuity_gap(
            "replay",
            "btcusdt",
            "trades",
            105,
            108,
            complete=False,
            first_sequence=6,
            last_sequence=7,
            reasons=("unrecovered_trade_gap",),
        )
        store.save_provider_certification(
            "cert-1",
            "replay",
            "btcusdt",
            "replay-adapter-v1",
            True,
            {"valid": True},
        )

        document = store.export_run("v8-run")

        ledger = document["capture_ledger"]
        intervals = ledger["continuity_intervals"]
        assert len(intervals) == 1
        assert intervals[0]["start_ms"] == 105
        assert intervals[0]["end_ms"] == 108
        assert intervals[0]["complete"] == 0
        assert intervals[0]["first_sequence"] == 6
        assert intervals[0]["last_sequence"] == 7
        assert intervals[0]["reasons"] == ["unrecovered_trade_gap"]
        assert "reasons_json" not in intervals[0]

        coverage = ledger["coverage"]
        assert len(coverage) == 1
        assert coverage[0]["start_ms"] == 1000
        assert coverage[0]["complete"] == 0
        assert coverage[0]["reasons"] == ["test_gap"]

        sessions = ledger["capture_sessions"]
        assert [session["session_id"] for session in sessions] == ["sess-trades"]
        assert sessions[0]["detail"] == {}

        checkpoints = ledger["capture_checkpoints"]
        assert len(checkpoints) == 1
        assert checkpoints[0]["sequence_no"] == 1

        recoveries = ledger["recovery_attempts"]
        assert len(recoveries) == 1
        assert recoveries[0]["status"] == "success"

        assert len(ledger["clock_samples"]) == 1

        certifications = ledger["provider_certifications"]
        assert len(certifications) == 1
        assert certifications[0]["certification_id"] == "cert-1"
        assert certifications[0]["report"] == {"valid": True}

        raw = document["raw_streams"]
        assert raw["trades"]["count"] == 1
        assert raw["trades"]["first_exchange_time_ms"] == 100
        assert raw["trades"]["last_exchange_time_ms"] == 100
        assert raw["books"]["count"] == 1
    finally:
        store.close()


def test_websocket_reconnect_gaps_coalesce_per_episode(tmp_path):
    # v6 failure mode: one KuCoin outage was reported by four consecutive
    # handshake attempts, stacking four unresolved rows with identical starts
    # and growing ends. The open episode must widen, not duplicate.
    store = V7Store(str(tmp_path / "coalesce.sqlite3"))
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 1100,
            complete=False, first_sequence=10, last_sequence=10,
            reasons=("websocket_reconnect",),
        )
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 1400,
            complete=False, first_sequence=10, last_sequence=10,
            reasons=("websocket_reconnect",),
        )
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 1700,
            complete=False, first_sequence=10, last_sequence=10,
            reasons=("websocket_reconnect",),
        )
        rows = store.connection.execute(
            """
            SELECT start_ms, end_ms, first_sequence, last_sequence
            FROM continuity_intervals WHERE stream_kind = 'trades'
            """
        ).fetchall()
        assert len(rows) == 1
        assert rows[0][0] == 1000
        assert rows[0][1] == 1700
        assert rows[0][2] == 10 and rows[0][3] == 10
        assert store.unresolved_gap_count("kucoin-sequenced", "btcusdt") == 1
    finally:
        store.close()


def test_distinct_outages_and_other_reasons_do_not_coalesce(tmp_path):
    store = V7Store(str(tmp_path / "separate.sqlite3"))
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 1100,
            complete=False, reasons=("websocket_reconnect",),
        )
        # Disjoint episode later in the run: must be its own row.
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 5000, 5200,
            complete=False, reasons=("websocket_reconnect",),
        )
        # Drop-type evidence keeps per-event granularity even when overlapping.
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1050, 1150,
            complete=False, first_sequence=11, last_sequence=11,
            reasons=("queue_drop_trade",),
        )
        rows = store.connection.execute(
            "SELECT start_ms, end_ms, reasons_json FROM continuity_intervals ORDER BY start_ms"
        ).fetchall()
        assert [(r[0], r[1]) for r in rows] == [(1000, 1100), (1050, 1150), (5000, 5200)]
        assert store.unresolved_gap_count("kucoin-sequenced", "btcusdt") == 3
    finally:
        store.close()


def test_coalesced_episode_never_reduces_unresolved_window(tmp_path):
    # A retry reporting a window that starts later must not clip the episode:
    # the union of the reported intervals stays covered.
    store = V7Store(str(tmp_path / "union.sqlite3"))
    try:
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1000, 2000,
            complete=False, reasons=("websocket_reconnect",),
        )
        store.record_continuity_gap(
            "kucoin-sequenced", "btcusdt", "trades", 1500, 1800,
            complete=False, reasons=("websocket_reconnect",),
        )
        rows = store.connection.execute(
            "SELECT start_ms, end_ms FROM continuity_intervals"
        ).fetchall()
        assert [(r[0], r[1]) for r in rows] == [(1000, 2000)]
        assert store.interval_has_unresolved_gap("kucoin-sequenced", "btcusdt", 1000, 2000)
        assert store.interval_has_unresolved_gap("kucoin-sequenced", "btcusdt", 1600, 1900)
    finally:
        store.close()


def _save_trade(store, trade_id, exchange_time_ms, side="buy"):
    from decimal import Decimal

    from exchange_q.domain import TradeEvent

    store.save_trade(
        TradeEvent(
            provider="replay",
            symbol="btcusdt",
            exchange_trade_id=str(trade_id),
            exchange_time_ms=exchange_time_ms,
            received_time_ms=exchange_time_ms + 10,
            aggressor_side=side,
            price=Decimal("100"),
            quantity=Decimal("1"),
        )
    )


def test_build_label_requires_full_coverage_intersection(tmp_path):
    """LOG-1 (cycle-2): a wide incomplete row overlapping the label window
    must disqualify it even when a narrow complete row also overlaps — the
    old narrowest-overlap rule let the complete row shadow real gaps."""
    store = V7Store(str(tmp_path / "run.sqlite3"))
    try:
        store.create_run(_manifest())
        _save_trade(store, 1, 1200)
        store.mark_coverage("replay", "btcusdt", 1000, 1500, True)
        store.mark_coverage("replay", "btcusdt", 0, 2100, False, ("test_gap",))
        label = store.build_label("replay", "btcusdt", 1000, 2000)
        assert label.coverage_complete is False
        assert "test_gap" in label.exclusion_reasons
    finally:
        store.close()


def test_build_label_complete_when_all_overlapping_rows_complete(tmp_path):
    store = V7Store(str(tmp_path / "run.sqlite3"))
    try:
        store.create_run(_manifest())
        _save_trade(store, 1, 1200)
        store.mark_coverage("replay", "btcusdt", 1000, 1500, True)
        store.mark_coverage("replay", "btcusdt", 0, 2100, True)
        label = store.build_label("replay", "btcusdt", 1000, 2000)
        assert label.coverage_complete is True
        assert label.exclusion_reasons == ()
    finally:
        store.close()


def test_build_label_missing_coverage_when_no_rows_overlap(tmp_path):
    store = V7Store(str(tmp_path / "run.sqlite3"))
    try:
        store.create_run(_manifest())
        _save_trade(store, 1, 1200)
        label = store.build_label("replay", "btcusdt", 1000, 2000)
        assert label.coverage_complete is False
        assert label.exclusion_reasons == ("missing_coverage",)
    finally:
        store.close()


def test_status_surfaces_stream_gap_reasons(tmp_path):
    """GAP-2 (cycle-2): status must name and count every unresolved gap
    reason class so silent queue drops / clock skew are visible to operators
    and to the monitor."""
    store = V7Store(str(tmp_path / "run.sqlite3"))
    try:
        store.create_run(_manifest())
        store.record_continuity_gap(
            "replay", "btcusdt", "trades", 1000, 2000,
            complete=False, reasons=("queue_drop_trade",),
        )
        store.record_continuity_gap(
            "replay", "btcusdt", "trades", 5000, 6000,
            complete=False, reasons=("clock_skew",),
        )
        reasons = store.status("v8-run")["stream"]["unresolved_gap_reasons"]
        assert reasons == {"queue_drop_trade": 1, "clock_skew": 1}
    finally:
        store.close()
