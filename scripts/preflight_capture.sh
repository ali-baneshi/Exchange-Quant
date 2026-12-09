#!/usr/bin/env sh
# Pre-launch flow gate for the next artifact-grade capture (attempt 9f).
#
# Written 2026-09-26, BEFORE 9f runs, to encode the standing condition logged
# in ITERATION_LOG.md after the day's four disqualifications: do NOT launch a
# ~9h capture until a probe shows SUSTAINED trade flow comfortably above the
# 30-trades/60s label minimum, with a stable control channel.
#
#   ./scripts/preflight_capture.sh BTC-USDT
#
# What it measures (read-only; never launches a run, never places an order):
#   - Trade flow: repeatedly polls the public /api/v1/market/histories page,
#     deduplicates rows by tradeId, and buckets them into trades per
#     BUCKET_S (default 60s — the label window). PASS requires the newest
#     MIN_BUCKETS complete buckets to each hold >= MIN_TPM trades
#     (default 60 = 2x the 30/60s label minimum). Newest-bucket semantics,
#     not a historical max: a feed that DIES mid-window (attempt 9e) must
#     refuse, not coast on an old burst.
#   - Control plane: each sample also fetches /api/v1/market/stats and
#     requires its server `time` to strictly advance — catches a host/REST
#     path that has gone stale even when pages still return.
#   - Host clock (NWD-2): each sample compares the LOCAL clock against the
#     exchange — primary reference is the HTTP `Date` header (stable edge
#     clock, ±500 ms quantization); the payload `time` is logged too but
#     NOT decision-bearing, because live sampling proved it wobbles
#     ±1.5-6 s (cached ticker clock — a wobble that could otherwise mask a
#     real 12-15 s local offset). Refuses if |skew| > MAX_CLOCK_SKEW_MS.
#
# Honest limitation (documented, not hidden): REST polling proves the
# host->KuCoin path and the trade tape rate; it cannot prove the WebSocket
# books flow. Only the live run itself can. This gate is necessary, not
# sufficient.
#
# Exit codes (fail closed):
#   0 gate passed   1 refused: flow below minimum
#   2 refused: control plane unstable   3 probe/config error
#   4 refused: host clock unstable vs the exchange clock (NWD-2: 9i died
#     2 minutes in when the local RTC lunged ~60s; the same class of
#     disturbance likely produced 5aef720f's 20.9s skew disqualification)
#   5 refused: host under resource pressure (9j: the runner's event loop
#     starved ~30s under memory/IO pressure and the clock detector —
#     since corrected — misread it; a pressure-heavy launch window is the
#     same stall risk, so the gate refuses before burning an attempt)
#
# Test seam: PREFLIGHT_FETCHER=/path/to.py injects fetch_histories() and
# fetch_stats_time() (used by tests/test_v8_preflight_gate.py). Real probes
# are an explicit operator opt-in: EXQ_PREFLIGHT_LIVE=1 (unset, the script
# refuses rather than silently touching the network). BUCKET_S/MIN_BUCKETS/
# MIN_TPM/WATCH_S/SAMPLE_S are env knobs.
#
# Second seam: PREFLIGHT_PRESSURE_READER=/path/to.py injects read_pressure()
# -> (io_some_psi_pct, swap_used_mb) or None when signals are missing
# (deterministic tests; the default reader parses /proc/pressure/io and
# /proc/meminfo). MAX_IO_PSI_PCT/MAX_SWAP_USED_MB are env knobs (0 disables
# the respective check).
set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

SYMBOL="${1:-BTC-USDT}"

python3 - "$SYMBOL" <<'PYEOF'
import email.utils
import importlib.util
import json
import os
import sys
import time
import urllib.parse
import urllib.request

SYMBOL = sys.argv[1]
REST_ENDPOINT = "https://api.kucoin.com"
MIN_TPM = int(os.environ.get("MIN_TPM", "60"))
MIN_BUCKETS = int(os.environ.get("MIN_BUCKETS", "2"))
BUCKET_S = int(os.environ.get("BUCKET_S", "60"))
WATCH_S = int(os.environ.get("WATCH_S", "300"))
SAMPLE_S = int(os.environ.get("SAMPLE_S", "30"))
FETCHER = os.environ.get("PREFLIGHT_FETCHER", "")
BUCKET_MS = BUCKET_S * 1000
# NWD-2: local-vs-exchange tolerance, matching the provider's 15 s
# per-event skew guard. A local clock off by more than this poisons every
# received_time stamp the capture would write.
MAX_CLOCK_SKEW_MS = int(os.environ.get("MAX_CLOCK_SKEW_MS", "15000"))
# 9j hardening: resource-pressure ceilings for the launch window. A ~30 s
# event-loop starvation under memory/IO pressure killed 9j; pressure near
# these levels at launch time is the same stall risk. PSI "some" avg10 is
# a percentage of time ANY task stalled on IO; the swap floor is MiB.
MAX_IO_PSI_PCT = float(os.environ.get("MAX_IO_PSI_PCT", "25.0"))
MAX_SWAP_USED_MB = float(os.environ.get("MAX_SWAP_USED_MB", "4096.0"))
PRESSURE_READER = os.environ.get("PREFLIGHT_PRESSURE_READER", "")


def _default_read_pressure():
    """(io_some_avg10_pct, swap_used_mb) from /proc, or None when the
    kernel lacks the signals (old kernels: no PSI; containers: no swap)."""
    try:
        with open("/proc/pressure/io", encoding="ascii") as handle:
            psi = {
                part.split("=")[0]: float(part.split("=")[1])
                for part in next(
                    line for line in handle if line.startswith("some")
                ).split()[1:]
            }
        swap_used_mb = None
        with open("/proc/meminfo", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("SwapTotal:"):
                    swap_total_kb = float(line.split()[1])
                elif line.startswith("SwapFree:"):
                    swap_free_kb = float(line.split()[1])
            swap_used_mb = max(0.0, (swap_total_kb - swap_free_kb) / 1024.0)
    except (OSError, StopIteration, ValueError, IndexError, UnboundLocalError):
        return None
    return psi["avg10"], swap_used_mb


def _load_pressure_reader():
    if not PRESSURE_READER:
        return _default_read_pressure
    spec = importlib.util.spec_from_file_location("preflight_pressure", PRESSURE_READER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    log(f"injected pressure reader: {PRESSURE_READER} (test seam)")
    return module.read_pressure


def log(message: str) -> None:
    print(f"[preflight] {time.strftime('%H:%M:%S')} {message}", flush=True)


class LiveFetcher:
    """Default probe: public KuCoin REST, same contract as the provider's
    _http_get_json (code == '200000', data payload)."""

    def fetch_histories(self, symbol):
        url = (
            f"{REST_ENDPOINT}/api/v1/market/histories?"
            + urllib.parse.urlencode({"symbol": symbol})
        )
        with urllib.request.urlopen(url, timeout=10) as response:
            payload = json.load(response)
        if payload.get("code") != "200000":
            raise RuntimeError(f"KuCoin API error: {payload}")
        return payload["data"]

    def fetch_stats_time(self, symbol):
        url = (
            f"{REST_ENDPOINT}/api/v1/market/stats?"
            + urllib.parse.urlencode({"symbol": symbol})
        )
        with urllib.request.urlopen(url, timeout=10) as response:
            payload = json.load(response)
        if payload.get("code") != "200000":
            raise RuntimeError(f"KuCoin API error: {payload}")
        return int(payload["data"]["time"])

    def fetch_stats_date(self, symbol):
        """NWD-2 primary clock reference: the HTTP Date header — stable
        edge-server clock (±500 ms quantization), unlike the payload time
        which wobbles ±1.5-6 s."""
        url = (
            f"{REST_ENDPOINT}/api/v1/market/stats?"
            + urllib.parse.urlencode({"symbol": symbol})
        )
        with urllib.request.urlopen(url, timeout=10) as response:
            date_hdr = response.headers.get("Date")
        if not date_hdr:
            raise RuntimeError("no Date header in KuCoin response")
        return int(email.utils.parsedate_to_datetime(date_hdr).timestamp() * 1000)


if FETCHER:
    spec = importlib.util.spec_from_file_location("preflight_fetcher", FETCHER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fetcher = module
    log(f"injected fetcher: {FETCHER} (test seam; not a live probe)")
elif os.environ.get("EXQ_PREFLIGHT_LIVE") != "1":
    log(
        "refusing: no PREFLIGHT_FETCHER and EXQ_PREFLIGHT_LIVE != 1 — "
        "real network probes are an explicit operator opt-in"
    )
    sys.exit(3)
else:
    fetcher = LiveFetcher()
    log("live probe enabled (EXQ_PREFLIGHT_LIVE=1)")


def to_exchange_ms(raw) -> int:
    """Same scale semantics as the provider's _kucoin_timestamp_ms:
    KuCoin histories/stats payloads are nanosecond-scale; already-ms values
    pass through (seconds-scale also handled for robustness)."""
    value = int(raw)
    if value > 1_000_000_000_000_000:  # nanoseconds
        return value // 1_000_000
    if value < 1_000_000_000_000:  # seconds
        return value * 1000
    return value  # milliseconds


samples = 0
last_stats_time = None
consecutive_empty_pages = 0
clock_ref_note_logged = False
pressure_note_logged = False
read_pressure = _load_pressure_reader()
bucket_trade_ids: dict[int, set] = {}
deadline = time.monotonic() + WATCH_S

while time.monotonic() < deadline:
    try:
        rows = fetcher.fetch_histories(SYMBOL)
        stats_time = fetcher.fetch_stats_time(SYMBOL)
    except Exception as exc:  # fail closed: a probe that cannot see refuses
        log(f"PROBE ERROR on sample {samples + 1}: {exc!r}")
        sys.exit(3)
    samples += 1

    # NWD-2: fail the launch if the LOCAL clock disagrees with the exchange
    # by more than the tolerance — either direction. PRIMARY reference is
    # the HTTP Date header (stable); the payload time is informational
    # only (proven ±1.5-6 s wobble). Injected fixtures without
    # fetch_stats_date fall back to the payload time with a logged note.
    local_now_ms = int(time.time() * 1000)
    skew_payload_ms = local_now_ms - to_exchange_ms(stats_time)
    date_fetcher = getattr(fetcher, "fetch_stats_date", None)
    if date_fetcher is not None:
        ref_ms = int(date_fetcher(SYMBOL))
        skew_ms = local_now_ms - ref_ms
        ref_name = "Date"
    else:
        if not clock_ref_note_logged:
            log(
                "note: fetcher has no fetch_stats_date; host-clock check "
                "falls back to payload time (less stable reference)"
            )
            clock_ref_note_logged = True
        skew_ms = skew_payload_ms
        ref_name = "payload"
    if abs(skew_ms) > MAX_CLOCK_SKEW_MS:
        log(
            f"HOST CLOCK UNSTABLE: local clock {skew_ms:+d}ms off the "
            f"exchange {ref_name} clock (max {MAX_CLOCK_SKEW_MS}ms; "
            f"payload skew {skew_payload_ms:+d}ms) — evidence timestamps "
            "would be poisoned; refusing"
        )
        sys.exit(4)

    # 9j hardening: refuse a launch window whose host is under heavy
    # memory/IO pressure — the runner's event loop stalled ~30 s under
    # exactly these conditions. Degrade open when the kernel lacks the
    # signals; 0 disables a limit.
    reading = read_pressure()
    if reading is None:
        if not pressure_note_logged:
            log("note: resource-pressure signals unavailable; skipping host-pressure check")
            pressure_note_logged = True
    else:
        io_psi, swap_used_mb = reading
        if MAX_IO_PSI_PCT > 0 and io_psi >= MAX_IO_PSI_PCT:
            log(
                "HOST UNDER RESOURCE PRESSURE: io PSI some avg10 "
                f"{io_psi:.1f}% >= {MAX_IO_PSI_PCT:.1f}% limit (swap "
                f"{swap_used_mb:.0f} MiB) — the runner's event loop stalled "
                "30 s under this class of pressure (9j); refusing"
            )
            sys.exit(5)
        if MAX_SWAP_USED_MB > 0 and swap_used_mb >= MAX_SWAP_USED_MB:
            log(
                "HOST UNDER RESOURCE PRESSURE: swap in use "
                f"{swap_used_mb:.0f} MiB >= {MAX_SWAP_USED_MB:.0f} MiB limit "
                f"(io PSI {io_psi:.1f}%) — 9j launched with ~2.5 GiB swapped; "
                "refusing"
            )
            sys.exit(5)

    if last_stats_time is not None and int(stats_time) <= last_stats_time:
        log(
            "CONTROL PLANE STALLED: server time did not advance "
            f"({stats_time} <= {last_stats_time})"
        )
        sys.exit(2)
    last_stats_time = int(stats_time)

    fresh = 0
    for row in rows or []:
        trade_id = row.get("tradeId", row.get("sequence"))
        raw_time = row.get("time")
        if trade_id is None or raw_time is None:
            continue
        exchange_ms = to_exchange_ms(raw_time)
        bucket = exchange_ms - (exchange_ms % BUCKET_MS)
        ids = bucket_trade_ids.setdefault(bucket, set())
        if trade_id not in ids:
            ids.add(trade_id)
            fresh += 1
    if not rows:
        consecutive_empty_pages += 1
        if consecutive_empty_pages >= 2:
            log(
                "CONTROL PLANE STALLED: histories page empty on "
                f"{consecutive_empty_pages} consecutive samples"
            )
            sys.exit(2)
    else:
        consecutive_empty_pages = 0

    log(
        f"sample {samples}: page_rows={len(rows or [])} fresh={fresh} "
        f"stats_time={stats_time} "
        f"clock_skew_{ref_name.lower()}={skew_ms:+d}ms"
    )
    remaining = deadline - time.monotonic()
    if remaining > 0:
        time.sleep(min(SAMPLE_S, remaining))

if samples < 2:
    log(f"insufficient samples ({samples}) for WATCH_S={WATCH_S}; refusing")
    sys.exit(3)

now_ms = int(time.time() * 1000)
complete_buckets = sorted(
    start for start in bucket_trade_ids if start + BUCKET_MS <= now_ms
)
required = complete_buckets[-MIN_BUCKETS:]
if len(required) < MIN_BUCKETS:
    log(
        f"only {len(required)} complete observed bucket(s) "
        f"(need {MIN_BUCKETS}); window too short or feed silent — refusing"
    )
    sys.exit(3)

counts = {start: len(bucket_trade_ids[start]) for start in required}
log(
    "newest "
    f"{MIN_BUCKETS} complete {BUCKET_S}s buckets: "
    + ", ".join(
        f"{time.strftime('%H:%M:%S', time.localtime(start / 1000))}={count}"
        for start, count in counts.items()
    )
)

worst = min(counts.values())
if worst < MIN_TPM:
    all_counts = sorted(
        (start, len(ids)) for start, ids in bucket_trade_ids.items()
    )
    log(
        f"GATE REFUSED: sustained flow below minimum — worst complete "
        f"bucket={worst} < MIN_TPM={MIN_TPM} "
        f"(full window, trades per {BUCKET_S}s: "
        + ", ".join(f"{count}" for _, count in all_counts)
        + ")"
    )
    log("Do NOT launch the capture. Re-run this gate later.")
    sys.exit(1)

log(
    f"GATE PASS: newest {MIN_BUCKETS} complete buckets all >= {MIN_TPM} "
    f"trades (worst={worst}, samples={samples}); control plane advanced "
    f"throughout; final host-vs-exchange ({ref_name}) clock skew "
    f"{skew_ms:+d}ms"
)
log("Suggested next steps (operator decision — nothing is launched):")
log(
    "  Launch the supervised capture per the runbook transient-unit "
    "pattern (setsid+nohup detachments died twice on 2026-09-27):"
)
log(
    "  systemd-run --user --unit=exq-supervisor-<tag> --collect "
    "/bin/sh -c 'exec systemd-inhibit --what=sleep:idle "
    "--mode=block scripts/supervised_capture.sh <tag>'"
)
sys.exit(0)
PYEOF
