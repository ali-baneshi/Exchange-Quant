"""Pre-launch flow gate pinning (2026-09-26, written before attempt 9f).

`scripts/preflight_capture.sh` encodes the standing condition logged in
ITERATION_LOG.md after the day's four capture disqualifications: no ~9h
capture launch until a probe shows SUSTAINED trade flow (newest complete
buckets above the 30-trades/60s label minimum) with a control plane that
keeps advancing. These tests run the REAL script with an injected fetcher
module (the PREFLIGHT_FETCHER seam); without that variable the script
refuses rather than silently touching the network, so no test here can hit
the network or place an order.
"""

import os
import subprocess
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "preflight_capture.sh"

BUCKET_MS = 60_000


def _bucket_starts():
    """(newest_complete, current) bucket starts in ms, computed against the
    real clock so fixture rows always land where the gate will look."""
    now = int(time.time() * 1000)
    newest_complete = now - (now % BUCKET_MS) - BUCKET_MS
    return newest_complete, newest_complete + BUCKET_MS


def _rows(bucket_start_ms: int, count: int, *, now_ms: int | None = None):
    rows = []
    for index in range(count):
        exchange_ms = bucket_start_ms + 500 * index + 1
        if now_ms is not None:
            exchange_ms = min(exchange_ms, now_ms - 2_000)
        rows.append(
            {
                "tradeId": f"t{bucket_start_ms}-{index}",
                "time": exchange_ms * 1_000_000,  # KuCoin: nanosecond scale
                "price": "43000.1",
                "size": "0.01",
                "side": "buy" if index % 2 == 0 else "sell",
            }
        )
    return rows


def _healthy_page():
    """Rows in the three newest complete buckets AND the current bucket, all
    above the 60-trade minimum — stable even if a bucket boundary crosses
    while the gate runs."""
    newest, current = _bucket_starts()
    now_ms = int(time.time() * 1000)
    return (
        _rows(newest - 2 * BUCKET_MS, 70)
        + _rows(newest - BUCKET_MS, 65)
        + _rows(newest, 72)
        + _rows(current, 61, now_ms=now_ms)
    )


def _write_fetcher(tmp_path: Path, pages: list, stats_times: list, date_times: list | None = None) -> Path:
    module = tmp_path / "fixture_fetcher.py"
    date_block = ""
    if date_times is not None:
        date_block = (
            f"DATE_TIMES = {date_times!r}\n"
            "_date_calls = {'n': 0}\n"
            "def fetch_stats_date(symbol):\n"
            "    index = min(_date_calls['n'], len(DATE_TIMES) - 1)\n"
            "    _date_calls['n'] += 1\n"
            "    return DATE_TIMES[index]\n"
        )
    module.write_text(
        f"PAGES = {pages!r}\n"
        f"STATS_TIMES = {stats_times!r}\n"
        "_calls = {'histories': 0, 'stats': 0}\n"
        "def fetch_histories(symbol):\n"
        "    index = min(_calls['histories'], len(PAGES) - 1)\n"
        "    _calls['histories'] += 1\n"
        "    return PAGES[index]\n"
        "def fetch_stats_time(symbol):\n"
        "    index = min(_calls['stats'], len(STATS_TIMES) - 1)\n"
        "    _calls['stats'] += 1\n"
        "    return STATS_TIMES[index]\n"
        + date_block
    )
    return module


def _run_gate(
    fetcher: Path | None, *, pressure_reader: Path | None = None
) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update(
        WATCH_S="4",
        SAMPLE_S="1",
        BUCKET_S="60",
        MIN_BUCKETS="2",
        MIN_TPM="60",
        MAX_CLOCK_SKEW_MS="15000",
        MAX_IO_PSI_PCT="25.0",
        MAX_SWAP_USED_MB="4096.0",
    )
    env.pop("EXQ_PREFLIGHT_LIVE", None)
    if fetcher is None:
        env.pop("PREFLIGHT_FETCHER", None)
    else:
        env["PREFLIGHT_FETCHER"] = str(fetcher)
        if pressure_reader is None:
            pressure_reader = _write_pressure_reader(fetcher.parent, [(0.5, 0.0)])
    if pressure_reader is None:
        env.pop("PREFLIGHT_PRESSURE_READER", None)
    else:
        env["PREFLIGHT_PRESSURE_READER"] = str(pressure_reader)
    return subprocess.run(
        ["sh", str(SCRIPT)],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _stats_series(count: int = 8):
    """Strictly advancing stats times (NANOSECOND scale, like real KuCoin
    /market/stats payloads — the absolute scale matters now that the gate
    also compares them against the local clock); the gate samples
    ~WATCH_S/SAMPLE_S times, so the series must outlast the watch window."""
    base = int(time.time() * 1000) * 1_000_000
    return [base + step * 1_000_000_000 for step in range(count)]


def test_gate_passes_on_sustained_flow(tmp_path):
    fetcher = _write_fetcher(
        tmp_path,
        pages=[_healthy_page()],
        stats_times=_stats_series(),
    )
    proc = _run_gate(fetcher)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "GATE PASS" in proc.stdout


def test_gate_refuses_when_newest_complete_bucket_dies(tmp_path):
    """The attempt-9e shape: the tape fills older buckets, then dies — the
    newest complete bucket is nearly empty, so the gate must refuse."""
    newest, _ = _bucket_starts()
    dying_page = (
        _rows(newest - 2 * BUCKET_MS, 70)
        + _rows(newest - BUCKET_MS, 65)
        + _rows(newest, 5)
    )
    stats_base = _stats_series()
    fetcher = _write_fetcher(
        tmp_path,
        pages=[dying_page],
        stats_times=stats_base,
    )
    proc = _run_gate(fetcher)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "GATE REFUSED" in proc.stdout
    assert "Do NOT launch" in proc.stdout


def test_gate_refuses_when_control_plane_stalls(tmp_path):
    now = int(time.time() * 1000) * 1_000_000  # ns scale, like real payloads
    fetcher = _write_fetcher(
        tmp_path,
        pages=[_healthy_page()],
        stats_times=[now, now],  # server time stops advancing
    )
    proc = _run_gate(fetcher)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "CONTROL PLANE STALLED" in proc.stdout


def test_gate_refuses_on_repeated_empty_pages(tmp_path):
    stats_base = int(time.time() * 1000) * 1_000_000
    fetcher = _write_fetcher(
        tmp_path,
        pages=[_healthy_page(), [], []],
        stats_times=[stats_base, stats_base + 1_000_000_000, stats_base + 2_000_000_000],
    )
    proc = _run_gate(fetcher)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "CONTROL PLANE STALLED" in proc.stdout


def test_gate_fails_closed_on_probe_error(tmp_path):
    module = tmp_path / "broken_fetcher.py"
    module.write_text(
        "def fetch_histories(symbol):\n"
        "    raise RuntimeError('kucoin unreachable')\n"
        "def fetch_stats_time(symbol):\n"
        "    return 0\n"
    )
    proc = _run_gate(module)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "PROBE ERROR" in proc.stdout


def test_default_fetcher_refuses_instead_of_touching_network(tmp_path):
    """Without PREFLIGHT_FETCHER the gate must fail loudly — a bare test or
    CI run can never silently probe the real exchange."""
    proc = _run_gate(None)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "real network" in proc.stdout


def test_gate_refuses_when_host_clock_diverges_from_exchange(tmp_path):
    """NWD-2: the local-vs-exchange clock check must refuse a launch when
    the host clock is off by more than MAX_CLOCK_SKEW_MS (9i died 2 minutes
    in on a ~60s RTC lunge), measured against the PRIMARY reference: the
    HTTP Date header."""
    now_ms = int(time.time() * 1000)
    stats = [now_ms * 1_000_000 + step * 1_000_000_000 for step in range(8)]
    dates = [now_ms - 60_000 + step * 1_000 for step in range(8)]
    fetcher = _write_fetcher(
        tmp_path, pages=[_healthy_page()], stats_times=stats, date_times=dates
    )
    proc = _run_gate(fetcher)
    assert proc.returncode == 4, proc.stdout + proc.stderr
    assert "HOST CLOCK UNSTABLE" in proc.stdout
    assert "Date" in proc.stdout


def test_gate_clock_check_falls_back_to_payload_without_date_fetcher(tmp_path):
    """Fixtures (and any fetcher) without fetch_stats_date fall back to the
    payload-time reference with a logged note — still refuses on a 60s
    offset, still fails closed."""
    now_ms = int(time.time() * 1000)
    skewed = (now_ms - 60_000) * 1_000_000  # exchange 60s behind local (ns)
    stats = [skewed + step * 1_000_000_000 for step in range(8)]
    fetcher = _write_fetcher(tmp_path, pages=[_healthy_page()], stats_times=stats)
    proc = _run_gate(fetcher)
    assert proc.returncode == 4, proc.stdout + proc.stderr
    assert "HOST CLOCK UNSTABLE" in proc.stdout
    assert "payload" in proc.stdout


def test_gate_passes_with_small_clock_skew(tmp_path):
    """A healthy local clock (skew well under the tolerance) must still
    pass — the NWD-2 check must not add false refusals on ordinary NTP
    offsets."""
    now_ms = int(time.time() * 1000)
    close = (now_ms - 300) * 1_000_000  # 300ms-scale offset (ns scale)
    stats = [close + step * 1_000_000_000 for step in range(8)]
    fetcher = _write_fetcher(tmp_path, pages=[_healthy_page()], stats_times=stats)
    proc = _run_gate(fetcher)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "GATE PASS" in proc.stdout


def test_gate_ignores_payload_wobble_when_date_clock_is_stable(tmp_path):
    """NWD-2 wobble immunity: KuCoin's stats payload time provably wobbles
    ±1.5-6 s (cached ticker clock). A 60 s payload reading must NOT cause
    a refusal when the stable Date-header reference says the local clock
    is fine — the payload is informational only."""
    now_ms = int(time.time() * 1000)
    wobbling = (now_ms - 60_000) * 1_000_000  # payload says 60s behind
    stats = [wobbling + step * 1_000_000_000 for step in range(8)]
    dates = [now_ms - 300 + step * 1_000 for step in range(8)]  # Date says fine
    fetcher = _write_fetcher(
        tmp_path, pages=[_healthy_page()], stats_times=stats, date_times=dates
    )
    proc = _run_gate(fetcher)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _write_pressure_reader(tmp_path: Path, readings: list) -> Path:
    """Fixture for the PREFLIGHT_PRESSURE_READER seam: read_pressure()
    returns (io_some_psi_pct, swap_used_mb) per call, or None when the
    kernel lacks the signals."""
    module = tmp_path / "fixture_pressure_reader.py"
    module.write_text(
        f"READINGS = {readings!r}\n"
        "_calls = {'n': 0}\n"
        "def read_pressure():\n"
        "    index = min(_calls['n'], len(READINGS) - 1)\n"
        "    _calls['n'] += 1\n"
        "    return READINGS[index]\n"
    )
    return module


def test_gate_refuses_when_io_pressure_exceeds_limit(tmp_path):
    """9j hardening: the runner died on a ~30 s event-loop stall under host
    memory/IO pressure (12/15 GiB used, 2.5 GiB swap). A launch window with
    heavy pressure is the same stall risk — the gate must refuse."""
    fetcher = _write_fetcher(tmp_path, pages=[_healthy_page()], stats_times=_stats_series())
    reader = _write_pressure_reader(tmp_path, [(55.0, 0.0)])
    proc = _run_gate(fetcher, pressure_reader=reader)
    assert proc.returncode == 5, proc.stdout + proc.stderr
    assert "HOST UNDER RESOURCE PRESSURE" in proc.stdout
    assert "PSI" in proc.stdout


def test_gate_refuses_when_swap_pressure_exceeds_limit(tmp_path):
    """Swap alone must trip the check too: 9j's launch context was ~2.5 GiB
    swapped — the stall signature without any IO spike."""
    fetcher = _write_fetcher(tmp_path, pages=[_healthy_page()], stats_times=_stats_series())
    reader = _write_pressure_reader(tmp_path, [(0.5, 9000.0)])
    proc = _run_gate(fetcher, pressure_reader=reader)
    assert proc.returncode == 5, proc.stdout + proc.stderr
    assert "swap" in proc.stdout


def test_gate_passes_with_healthy_host_pressure(tmp_path):
    """A healthy-pressure window (single-digit PSI, modest swap) must not
    add false refusals — the check protects, it does not gate-keep idleness."""
    fetcher = _write_fetcher(tmp_path, pages=[_healthy_page()], stats_times=_stats_series())
    reader = _write_pressure_reader(tmp_path, [(1.5, 300.0)])
    proc = _run_gate(fetcher, pressure_reader=reader)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "GATE PASS" in proc.stdout


def test_gate_skips_pressure_check_when_signals_unavailable(tmp_path):
    """Kernels without PSI (read_pressure() -> None) degrade open with a
    logged note — the sensor's absence must not block launches, and the
    other checks still run to their normal verdict."""
    fetcher = _write_fetcher(tmp_path, pages=[_healthy_page()], stats_times=_stats_series())
    reader = _write_pressure_reader(tmp_path, [None])
    proc = _run_gate(fetcher, pressure_reader=reader)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "resource-pressure signals unavailable" in proc.stdout
    assert "GATE PASS" in proc.stdout
    assert "GATE PASS" in proc.stdout
