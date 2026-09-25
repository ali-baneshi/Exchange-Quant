"""Cycle-4 hardening regressions (2026-09-25 audit: A5, A7).

A5: runner.stop() must keep a strong reference to the provider-close task
    (CPython keeps only weak refs to tasks; an unreferenced task can be
    garbage-collected before completion, leaving teardown to the run()'s
    finally-block close alone).
A7: `run` against a database that already holds a DIFFERENT run id must fail
    with a clean CLI error (parser.error), not a raw RuntimeError traceback.
"""

import asyncio
from decimal import Decimal

import pytest

from exchange_q.cli import _fit_artifact, main
from exchange_q.domain import RunManifest, TradeEvent
from exchange_q.models import ModelArtifact, NormalizedBornModel
from exchange_q.providers.replay import ReplayProvider
from exchange_q.runner import LiveRunner
from exchange_q.store import V7Store


def _manifest(run_id: str, artifact_hash: str) -> RunManifest:
    return RunManifest(
        run_id=run_id,
        symbol="btcusdt",
        provider="replay",
        model_artifact_hash=artifact_hash,
        feature_policy="causal_trade_book_v1",
        label_policy="half_open_streamed_trades_v1",
        primary_metric="per_trade_negative_log_likelihood",
        horizon_ms=60_000,
        lookback_ms=300_000,
        cadence_ms=60_000,
        minimum_label_trades=30,
        target_eligible=1,
    )


def _artifact():
    model = NormalizedBornModel()
    return ModelArtifact(model.model_id, (0.0, 0.5, 1.0, 0.0, 1.0), 10)


def test_stop_inside_running_loop_retains_close_task(tmp_path):
    """stop() called from a running loop (the signal-handler context) must
    retain the provider-close task as a strong reference and the task must
    actually complete the provider close."""
    close_calls = []

    class CloseTrackingProvider(ReplayProvider):
        async def close(self):
            close_calls.append(True)
            await super().close()

    artifact = _artifact()
    store = V7Store(str(tmp_path / "stop-ref.sqlite3"))
    try:
        manifest = _manifest("stop-ref-run", artifact.artifact_hash)
        store.create_run(manifest)

        async def scenario():
            runner = LiveRunner(
                store, CloseTrackingProvider([]), manifest, artifact
            )
            runner.stop()
            assert isinstance(runner._close_task, asyncio.Task), (
                "stop() must retain the provider-close task as a strong reference"
            )
            await runner._close_task

        asyncio.run(scenario())
        assert close_calls == [True]
    finally:
        store.close()


def test_stop_outside_running_loop_does_not_crash(tmp_path):
    """Without a running loop, stop() must be a no-op (never raise) — the
    finally-block close in run() remains the safety net."""

    class QuietProvider(ReplayProvider):
        async def close(self):
            return None

    artifact = _artifact()
    store = V7Store(str(tmp_path / "stop-noop.sqlite3"))
    try:
        manifest = _manifest("stop-noop-run", artifact.artifact_hash)
        store.create_run(manifest)
        runner = LiveRunner(store, QuietProvider([]), manifest, artifact)
        runner.stop()
        assert runner._close_task is None
        assert runner._stopping.is_set()
    finally:
        store.close()


def test_run_resolves_and_stop_awaits_provider_close(tmp_path):
    """Full-loop sanity: a live run with stop() invoked mid-flight completes,
    retains the close-task reference, and the provider close actually ran.
    Two close calls total are expected by design: the stop()-spawned task and
    the finally-block close in run(); provider close is idempotent."""

    class CloseTrackingReplay(ReplayProvider):
        def __init__(self, events):
            super().__init__(events)
            self.close_calls = 0

        async def close(self):
            self.close_calls += 1
            await super().close()

    artifact = _artifact()
    events = [
        TradeEvent(
            provider="replay",
            symbol="btcusdt",
            exchange_trade_id=f"t{i}",
            exchange_time_ms=1_000 + i * 500,
            received_time_ms=1_001 + i * 500,
            aggressor_side="buy" if i % 2 else "sell",
            price=Decimal(100),
            quantity=Decimal(1),
        )
        for i in range(200)
    ]
    store = V7Store(str(tmp_path / "stop-live.sqlite3"))
    try:
        manifest = _manifest("stop-live-run", artifact.artifact_hash)
        store.create_run(manifest)
        provider = CloseTrackingReplay(events)

        async def scenario():
            runner = LiveRunner(store, provider, manifest, artifact)
            task = asyncio.create_task(runner.run())
            await asyncio.sleep(0.3)
            runner.stop()
            await task
            assert isinstance(runner._close_task, asyncio.Task)

        asyncio.run(scenario())
        assert provider.close_calls == 2  # stop() task + run() finally; idempotent
        assert store.status(manifest.run_id)["status"] in {
            "stopped",
            "completed",
            "diagnostic_limit",
        }
    finally:
        store.close()


def test_run_against_database_of_different_run_fails_cleanly(tmp_path, capsys):
    """A7: the single-run RuntimeError from create_run must surface as a clean
    CLI error (SystemExit 2), not a raw traceback."""
    database = tmp_path / "occupied.sqlite3"
    artifact = _artifact()
    store = V7Store(str(database))
    try:
        store.create_run(_manifest("the-other-run", artifact.artifact_hash))
    finally:
        store.close()

    # A diagnostic artifact under tmp_path so the CLI never touches repo
    # artifacts and never auto-fits from repo-relative fixture paths.
    diagnostic_artifact = tmp_path / "diag-fixture.json"
    _fit_artifact(
        "tests/fixtures/development-minimal.json",
        str(diagnostic_artifact),
        purpose="diagnostic_fixture",
    )

    with pytest.raises(SystemExit) as excinfo:
        main(
            [
                "run",
                "--profile",
                "diagnostic",
                "--database",
                str(database),
                "--artifact",
                str(diagnostic_artifact),
                "--run-id",
                "a-different-run",
            ]
        )
    assert excinfo.value.code == 2
    captured = capsys.readouterr()
    assert "single-run" in (captured.err + captured.out)
