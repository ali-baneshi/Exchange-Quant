"""Bootstrap-pipeline gate pinning (H6 control, 2026-09-25).

`scripts/bootstrap-pipeline.sh` stage 1 must refuse a capture with
unresolved continuity gaps, and must refuse a repaired capture (overlay
present) unless ALLOW_REPAIRED_CAPTURE=1 is explicitly set. These tests run
the REAL script against small fixture databases so the gates cannot be
silently removed or reordered. Only the `dataset` stage is exercised: gate
refusals exit before `dataset build` runs, and the clean/opt-in paths stop
at the 500-row floor (fixtures are far below it). Nothing here touches the
network or places orders.
"""

import os
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from exchange_q.domain import BookEvent, RunManifest, TradeEvent
from exchange_q.store import V7Store

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "bootstrap-pipeline.sh"


def _manifest(run_id):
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
        minimum_label_trades=1,
        target_eligible=1,
    )


def _write_capture(database: Path, *, with_gap: bool, rows: int = 40, close_ts: int | None = None) -> None:
    """Minimal schema-v8 capture: trades/books every 500ms, optionally one
    open websocket_reconnect gap at [10_000, 12_500)."""
    store = V7Store(str(database))
    try:
        store.create_run(_manifest("capture-run"))
        lost = set(range(20, 24)) if with_gap else set()
        for index in range(rows):
            if index in lost:
                continue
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
        if with_gap:
            store.record_continuity_gap(
                "kucoin-sequenced", "btcusdt", "trades", 10_000, 12_500,
                complete=False, reasons=("websocket_reconnect",),
            )
        store.mark_coverage("kucoin-sequenced", "btcusdt", 0, close_ts or (rows * 500 + 1), True)
        store.set_run_status("capture-run", "stopped")
    finally:
        store.close()


def _run_pipeline(database: Path, tag: str, *, allow_repaired: bool = False):
    env = dict(os.environ)
    if allow_repaired:
        env["ALLOW_REPAIRED_CAPTURE"] = "1"
    return subprocess.run(
        ["bash", str(SCRIPT), str(database), tag, "dataset"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
    )


def test_pipeline_refuses_capture_with_unresolved_gap(tmp_path):
    database = tmp_path / "gapped.sqlite3"
    _write_capture(database, with_gap=True)
    result = _run_pipeline(database, "gatetest-gap")
    assert result.returncode == 2
    combined = result.stdout + result.stderr
    # Cycle-7: the H6 gate is trades-scoped (books are snapshots), and the
    # message names the stream explicitly.
    assert "uncovered trades-stream gap(s)" in combined
    assert "continuity repair" in combined  # remedy is named
    # The refusal happens BEFORE any dataset is written.
    assert not (REPO_ROOT / "datasets" / "btcusdt-development-gatetest-gap.json").exists()


def test_bootstrap_smoke_database_gate(tmp_path):
    """A8: the smoke stage must refuse a pre-existing smoke database before
    launching any run — the single-run rule cannot depend on operator memory.
    (Terminal-status gating of the run itself is checked by inspection of the
    script; this pins the offline-safe refusal path end-to-end.)"""
    smoke_db = REPO_ROOT / "runs" / "btcusdt-primary-gatetest-smoke-smoke.sqlite3"
    smoke_db.parent.mkdir(exist_ok=True)
    smoke_db.write_bytes(b"")  # pre-existing smoke DB -> stage 5 must refuse
    try:
        result = subprocess.run(
            ["bash", str(SCRIPT), "no-such-capture.sqlite3", "gatetest-smoke", "smoke"],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 2
        combined = result.stdout + result.stderr
        assert "smoke database" in combined
        assert "already exists" in combined
    finally:
        smoke_db.unlink(missing_ok=True)


def test_pipeline_refuses_repaired_capture_without_opt_in(tmp_path):
    database = tmp_path / "repaired.sqlite3"
    _write_capture(database, with_gap=False)
    overlay = Path(str(database) + ".overlay.sqlite3")
    overlay.write_bytes(b"")  # marker only; the gate checks existence
    result = _run_pipeline(database, "gatetest-overlay")
    assert result.returncode == 2
    combined = result.stdout + result.stderr
    assert "repaired capture detected" in combined
    assert "ALLOW_REPAIRED_CAPTURE=1" in combined


def test_pipeline_accepts_repaired_corpus_with_explicit_opt_in(tmp_path):
    """Full repaired-corpus path: a real repair (open gap row KEPT as
    provenance + successful recovery_attempt + real overlay) must pass the
    gap gate under ALLOW_REPAIRED_CAPTURE=1 — the opt-in is what makes a
    repaired corpus eligible, per the design's H6."""
    from exchange_q import repair

    # Production defaults are lookback 300s + horizon 60s at 60s cadence, so
    # the fixture must span > ~7 minutes of exchange time for dataset build
    # to produce any row at all (40-row fixtures yield zero windows there).
    database = tmp_path / "repaired-ok.sqlite3"
    _write_capture(database, with_gap=True, rows=900)
    store = V7Store(str(database))
    try:
        history = [
            {"sequence": "7", "tradeId": "t18", "time": 9_500,
             "side": "sell", "price": "100", "size": "1"},  # coverage proof
            {"sequence": "30", "tradeId": "g20", "time": 10_500,
             "side": "sell", "price": "100", "size": "1"},
            {"sequence": "31", "tradeId": "g21", "time": 11_000,
             "side": "buy", "price": "100", "size": "1"},
        ]
        result = repair.repair_gap(
            store, "capture-run",
            rest_get=lambda path, params: history,
            exchange_time_ms=100_000,
        )
        assert result["status"] == "repaired"
    finally:
        store.close()
    dataset = REPO_ROOT / "datasets" / "btcusdt-development-gatetest-optin.json"
    try:
        result = _run_pipeline(database, "gatetest-optin", allow_repaired=True)
        # Gates passed; the run proceeds to dataset build and then stops at
        # the 500-row floor (fixture corpus is tiny) — never reaching fit.
        assert result.returncode == 2
        combined = result.stdout + result.stderr
        assert "uncovered trades-stream gaps: 0" in combined
        assert "need >= 500" in combined
        assert dataset.exists()  # dataset built, then floor-gated
        payload_rows = __import__("json").loads(dataset.read_text(encoding="utf-8"))["rows"]
        assert payload_rows  # real rows were constructed
    finally:
        dataset.unlink(missing_ok=True)


@pytest.mark.parametrize("missing_arg", [True])
def test_pipeline_usage_is_fail_closed(missing_arg):
    result = subprocess.run(
        ["bash", str(SCRIPT)] if missing_arg else ["bash", str(SCRIPT), "x", "y"],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
