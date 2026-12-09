"""Supervisor wiring pinning (2026-09-26).

`scripts/supervised_capture.sh` must run the preflight flow gate BEFORE
every launch attempt, must refuse to launch when the gate refuses (exit 6),
and must treat restart-after-failure as an explicit operator opt-in
(ALLOW_RESTART=1) per the 2026-09-26 standing rule — never an automatic
restart. These tests run the REAL script with fixture seams: EXQ_BIN is a
stub `exchange-q`, PREFLIGHT_BIN a stub gate, and RUNS_DIR points at
tmp_path. Nothing here touches the network.
"""

import os
import stat
import subprocess
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "supervised_capture.sh"


def _make_executable(path: Path) -> Path:
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _stub_exq(tmp_path: Path, behavior: str) -> Path:
    """Stub exchange-q: writes a minimal runs schema, sleeps until SIGTERM
    (so the supervisor polls a live child), then records terminal status."""
    stub = tmp_path / "stub_exq.py"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import os, sqlite3, sys, time\n"
        "args = sys.argv[1:]\n"
        f"BEHAVIOR = {behavior!r}\n"
        "def get(arg, flag):\n"
        "    return args[args.index(flag) + 1] if flag in args else None\n"
        "if 'run' in args:\n"
        "    db = get(None, '--database')\n"
        "    c = sqlite3.connect(db)\n"
        "    c.execute('CREATE TABLE IF NOT EXISTS runs (status TEXT)')\n"
        "    c.execute(\"INSERT INTO runs VALUES ('running')\")\n"
        "    c.commit()\n"
        "    if BEHAVIOR == 'fail_fast':\n"
        "        c.execute(\"UPDATE runs SET status='failed'\")\n"
        "        c.commit()\n"
        "        raise SystemExit(9)\n"
        "    while True:\n"
        "        time.sleep(0.2)\n"
        "        if c.execute('SELECT status FROM runs').fetchone()[0] != 'running':\n"
        "            raise SystemExit(0)\n"
        "if 'stop' in args:\n"
        "    db = get(None, '--database')\n"
        "    c = sqlite3.connect(db)\n"
        "    c.execute(\"UPDATE runs SET status='stopped'\")\n"
        "    c.commit()\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(2)\n"
    )
    return _make_executable(stub)


def _stub_gate(tmp_path: Path, exit_code: int, calls_log: Path) -> Path:
    stub = tmp_path / "stub_gate.py"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        f"calls = {str(calls_log)!r}\n"
        "with open(calls, 'a') as f:\n"
        "    f.write('gate\\n')\n"
        f"raise SystemExit({exit_code})\n"
    )
    return _make_executable(stub)


def _run_supervisor(tmp_path: Path, exq: Path, gate: Path, *, extra_env: dict) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update(
        RUNS_DIR=str(tmp_path / "runs"),
        EXQ_BIN=f"python3 {exq}",
        PREFLIGHT_BIN=str(gate),
        POLL_S="1",
        MAX_ATTEMPTS="3",
    )
    env.update(extra_env)
    return subprocess.run(
        ["sh", str(SCRIPT), "v8"],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )


def test_gate_runs_before_launch_and_refusal_blocks(tmp_path):
    calls = tmp_path / "calls.txt"
    exq = _stub_exq(tmp_path, "hang")
    gate = _stub_gate(tmp_path, 1, calls)  # gate refuses
    proc = _run_supervisor(tmp_path, exq, gate, extra_env={})
    assert proc.returncode == 6, proc.stdout + proc.stderr
    assert "PREFLIGHT GATE REFUSED" in proc.stdout
    assert calls.read_text() == "gate\n"  # exactly one gate run, no launch


def test_gate_pass_then_failure_restarts_only_with_opt_in(tmp_path):
    calls = tmp_path / "calls.txt"
    exq = _stub_exq(tmp_path, "fail_fast")
    gate = _stub_gate(tmp_path, 0, calls)
    proc = _run_supervisor(tmp_path, exq, gate, extra_env={})
    assert proc.returncode == 7, proc.stdout + proc.stderr
    assert "ALLOW_RESTART!=1" in proc.stdout
    assert calls.read_text() == "gate\n"  # one attempt, one gate run


def test_gate_pass_and_opt_in_restarts_rerun_gate_each_attempt(tmp_path):
    calls = tmp_path / "calls.txt"
    exq = _stub_exq(tmp_path, "fail_fast")
    gate = _stub_gate(tmp_path, 0, calls)
    proc = _run_supervisor(tmp_path, exq, gate, extra_env={"ALLOW_RESTART": "1"})
    assert proc.returncode == 4, proc.stdout + proc.stderr  # attempts exhausted
    assert calls.read_text() == "gate\n" * 3  # gate before EVERY attempt


def test_gap_disqualification_still_stops_clean_without_restart(tmp_path):
    """Unresolved TRADES-stream gap clean-stop path keeps exit 3 and never
    restarts, even with ALLOW_RESTART=1 — gap disqualification is not a
    restartable failure."""
    calls = tmp_path / "calls.txt"
    stub = tmp_path / "gap_exq.py"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import sqlite3, sys, time\n"
        "args = sys.argv[1:]\n"
        "db = args[args.index('--database') + 1]\n"
        "c = sqlite3.connect(db)\n"
        "if 'stop' in args:\n"
        "    c.execute(\"UPDATE runs SET status='stopped'\")\n"
        "    c.commit()\n"
        "    raise SystemExit(0)\n"
        "c.execute('CREATE TABLE IF NOT EXISTS runs (status TEXT)')\n"
        "c.execute('CREATE TABLE IF NOT EXISTS continuity_intervals "
        "(complete INTEGER, stream_kind TEXT)')\n"
        "c.execute(\"INSERT INTO runs VALUES ('running')\")\n"
        "c.execute(\"INSERT INTO continuity_intervals VALUES (0, 'trades')\")\n"
        "c.commit()\n"
        "while True:\n"
        "    time.sleep(0.2)\n"
        "    if c.execute('SELECT status FROM runs').fetchone()[0] != 'running':\n"
        "        raise SystemExit(0)\n"
    )
    _make_executable(stub)
    gate = _stub_gate(tmp_path, 0, calls)
    env = dict(os.environ)
    env.update(
        RUNS_DIR=str(tmp_path / "runs"),
        EXQ_BIN=f"python3 {stub}",
        PREFLIGHT_BIN=str(gate),
        POLL_S="1",
        MAX_ATTEMPTS="3",
        ALLOW_RESTART="1",
    )
    proc = subprocess.run(
        ["sh", str(SCRIPT), "v8"],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "disqualified by continuity gap" in proc.stdout
    assert calls.read_text() == "gate\n"  # one attempt, no restart


def _stateful_gate(tmp_path: Path, refuse_first: int) -> Path:
    """Gate stub that refuses the first `refuse_first` calls, then passes,
    recording every call to EXQ_CALLS_PATH (inherited via the environment)."""
    stub = tmp_path / "stateful_gate.py"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import os, sys\n"
        "calls = os.environ['EXQ_CALLS_PATH']\n"
        "n = 0\n"
        "if os.path.exists(calls):\n"
        "    n = sum(1 for line in open(calls) if line.strip())\n"
        "with open(calls, 'a') as f:\n"
        "    f.write('gate\\n')\n"
        f"raise SystemExit(1 if n < {refuse_first} else 0)\n"
    )
    return _make_executable(stub)


def test_gate_retry_launches_after_eventual_pass(tmp_path):
    """MAX_GATE_RETRIES: gate-retry-until-open (NOT restart-after-failure).
    Refuse, refuse, pass -> exactly one launch on the genuine pass."""
    calls = tmp_path / "calls.txt"
    exq = _stub_exq(tmp_path, "fail_fast")
    gate = _stateful_gate(tmp_path, refuse_first=2)
    proc = _run_supervisor(
        tmp_path,
        exq,
        gate,
        extra_env={
            "MAX_GATE_RETRIES": "3",
            "RETRY_GATE_S": "1",
            "EXQ_CALLS_PATH": str(calls),
        },
    )
    # fail_fast child -> status=failed -> no ALLOW_RESTART -> exit 7, one launch
    assert proc.returncode == 7, proc.stdout + proc.stderr
    assert proc.stdout.count("attempt 1/3: starting") == 1
    assert calls.read_text() == "gate\n" * 3


def test_gate_retry_budget_exhausted_refuses(tmp_path):
    calls = tmp_path / "calls.txt"
    exq = _stub_exq(tmp_path, "hang")
    gate = _stateful_gate(tmp_path, refuse_first=99)
    proc = _run_supervisor(
        tmp_path,
        exq,
        gate,
        extra_env={
            "MAX_GATE_RETRIES": "2",
            "RETRY_GATE_S": "1",
            "EXQ_CALLS_PATH": str(calls),
        },
    )
    assert proc.returncode == 6, proc.stdout + proc.stderr
    assert "after 3 probe(s)" in proc.stdout
    assert "starting" not in proc.stdout  # nothing ever launched
    assert calls.read_text() == "gate\n" * 3


def test_books_only_gaps_do_not_disqualify(tmp_path):
    """Live-validated failure from 2026-09-26 16:44: the stream-blind poll
    killed a healthy capture on 42 books-stream queue_drop_book rows.
    Books coalescing (AF-2) is declared, non-vetoing evidence — only
    trades-stream gaps may clean-stop a run (F4/H6 semantics)."""
    calls = tmp_path / "calls.txt"
    stub = tmp_path / "books_only_exq.py"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import sqlite3, sys, time\n"
        "args = sys.argv[1:]\n"
        "db = args[args.index('--database') + 1]\n"
        "c = sqlite3.connect(db)\n"
        "if 'stop' in args:\n"
        "    c.execute(\"UPDATE runs SET status='stopped'\")\n"
        "    c.commit()\n"
        "    raise SystemExit(0)\n"
        "c.execute('CREATE TABLE IF NOT EXISTS runs (status TEXT)')\n"
        "c.execute('CREATE TABLE IF NOT EXISTS continuity_intervals "
        "(complete INTEGER, stream_kind TEXT)')\n"
        "c.execute(\"INSERT INTO runs VALUES ('running')\")\n"
        "c.executemany(\"INSERT INTO continuity_intervals VALUES (?, ?)\", "
        "              [(0, 'books') for i in range(42)])\n"
        "c.commit()\n"
        "time.sleep(4)\n"
        "c.execute(\"UPDATE runs SET status='diagnostic_limit'\")\n"
        "c.commit()\n"
    )
    _make_executable(stub)
    gate = _stub_gate(tmp_path, 0, calls)
    env = dict(os.environ)
    env.update(
        RUNS_DIR=str(tmp_path / "runs"),
        EXQ_BIN=f"python3 {stub}",
        PREFLIGHT_BIN=str(gate),
        POLL_S="1",
        MAX_ATTEMPTS="3",
    )
    proc = subprocess.run(
        ["sh", str(SCRIPT), "v8"],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "capture completed" in proc.stdout
    assert "UNRESOLVED GAP" not in proc.stdout


def test_second_supervisor_with_same_tag_refuses(tmp_path):
    """TOCTOU guard: two supervisors with the same tag must not race the
    DB-existence check. The second instance must refuse via the lifetime
    flock (exit 8) while the first keeps running."""
    exq = _stub_exq(tmp_path, "hang")  # child hangs until DB status flips
    gate = _stub_gate(tmp_path, 0, tmp_path / "calls.txt")
    runs_dir = tmp_path / "runs"

    first = subprocess.Popen(
        ["sh", str(SCRIPT), "v8"],
        env={
            **os.environ,
            "RUNS_DIR": str(runs_dir),
            "EXQ_BIN": f"python3 {exq}",
            "PREFLIGHT_BIN": str(gate),
            "POLL_S": "1",
            "MAX_ATTEMPTS": "1",
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        # Wait until the first supervisor has launched its child (DB exists).
        deadline = time.time() + 30
        while time.time() < deadline:
            if (runs_dir / "btcusdt-capture-dev-v8.sqlite3").exists():
                break
            time.sleep(0.1)
        assert (runs_dir / "btcusdt-capture-dev-v8.sqlite3").exists()

        second = subprocess.run(
            ["sh", str(SCRIPT), "v8"],
            check=False,
            env={
                **os.environ,
                "RUNS_DIR": str(runs_dir),
                "EXQ_BIN": f"python3 {exq}",
                "PREFLIGHT_BIN": str(gate),
                "POLL_S": "1",
                "MAX_ATTEMPTS": "1",
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert second.returncode == 8, second.stdout + second.stderr
        assert "already supervised" in second.stdout
        # The first supervisor must still be running its child.
        assert first.poll() is None
    finally:
        # Flip DB status so the first child exits 0 and the supervisor wraps up.
        import sqlite3

        db = runs_dir / "btcusdt-capture-dev-v8.sqlite3"
        if db.exists():
            conn = sqlite3.connect(db)
            conn.execute("UPDATE runs SET status='completed'")
            conn.commit()
            conn.close()
        try:
            first.wait(timeout=30)
        except subprocess.TimeoutExpired:
            first.kill()
            first.wait(timeout=10)
