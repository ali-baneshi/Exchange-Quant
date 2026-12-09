#!/usr/bin/env sh
# Clock-drift characterization monitor (NWD-2, 2026-09-27).
#
# WHY: attempt 9i died 2 minutes in when the host RTC lunged ~64.5 s with
# no suspend and no NTP step; `timedatectl show-timesync` reported
# Frequency=1,965,070 ppm (~7 s/hour drift). This monitor MEASURES the
# pathology so the operator can decide (before/after reboot, hardware
# investigation, or host move) whether this machine is fit for
# evidence-grade capture. Read-only: probes public KuCoin REST only, never
# touches the exchange_q code path, never launches a capture, never
# adjusts the clock.
#
#   ./scripts/clock_drift_monitor.sh                     # 30 min window
#   DURATION_S=3600 ./scripts/clock_drift_monitor.sh     # 1 h characterization
#   systemd-run --user --unit=exq-clock-drift --collect \
#     /bin/sh -c "exec $PWD/scripts/clock_drift_monitor.sh >> $PWD/logs/clock-drift.log 2>&1"
#
# Three signals, because no single reference is trustworthy:
#   1. local_rate_ppm — NETWORK-FREE ground truth: regression of
#      (CLOCK_REALTIME - CLOCK_MONOTONIC) over the window. The kernel
#      disciplines realtime against monotonic at exactly the frequency
#      timesyncd requests, so this directly measures the drift being
#      compensated. Matches `timedatectl show-timesync` Frequency.
#   2. skew vs the HTTP Date header — stable edge-server clock, but
#      second-level quantization (~±500 ms) and possible CDN node rotation.
#   3. skew vs the stats payload `time` — reported but NOT used for
#      verdicts: live evidence shows it wobbles ±1.5-3 s (cached ticker
#      clock), too unstable as a reference (the same wobble would have
#      polluted 9h's skew picture).
# Lunges: consecutive-sample jumps >= LUNGE_MS against ANY reference —
# a step, not drift (7 s/hour drift moves ~7 ms per 60 s sample gap).
#
# Output (human + machine-greppable):
#   [clockmon] HH:MM:SS sample N: skew_date=+312ms skew_payload=+988ms
#   [clockmon] summary: samples=30 local_rate_ppm=+1962 median_skew_date=+700ms
#                       median_skew_payload=+1900ms max_lunge=0
#   [clockmon] VERDICT: UNFIT (local clock discipline +1962ppm > 250ppm limit)
#
# Exit codes:
#   0 FIT   (|local_rate_ppm| <= MAX_DRIFT_PPM, no lunge, |median Date skew|
#            <= MAX_SKEW_MS)
#   5 UNFIT: drift rate or median skew exceeds limits
#   6 UNFIT: an uncontrolled lunge (>= LUNGE_MS between consecutive samples)
#            was observed during the window
#   3 probe error (network down, etc. — inconclusive, not unfit)
#
# Env knobs: DURATION_S (default 1800), SAMPLE_S (default 60),
# MAX_SKEW_MS (default 15000 — the provider skew-guard budget),
# MAX_DRIFT_PPM (default 250 — normal crystal drift is <50 ppm; 250 is
# generous), LUNGE_MS (default 10000).
#
# Run the FULL window before trusting a verdict: 3 samples prove nothing
# about drift (the smoke test proved that the hard way).
set -u

DURATION_S="${DURATION_S:-1800}"
SAMPLE_S="${SAMPLE_S:-60}"
MAX_SKEW_MS="${MAX_SKEW_MS:-15000}"
MAX_DRIFT_PPM="${MAX_DRIFT_PPM:-250}"
LUNGE_MS="${LUNGE_MS:-10000}"

python3 - <<'PYEOF'
import email.utils
import json
import os
import statistics
import sys
import time
import urllib.request

DURATION_S = int(os.environ.get("DURATION_S", "1800"))
SAMPLE_S = int(os.environ.get("SAMPLE_S", "60"))
MAX_SKEW_MS = int(os.environ.get("MAX_SKEW_MS", "15000"))
MAX_DRIFT_PPM = int(os.environ.get("MAX_DRIFT_PPM", "250"))
LUNGE_MS = int(os.environ.get("LUNGE_MS", "10000"))


def log(message: str) -> None:
    print(f"[clockmon] {time.strftime('%H:%M:%S')} {message}", flush=True)


def probe():
    """Returns (local_ms, exchange_payload_ms, exchange_datehdr_ms)."""
    url = "https://api.kucoin.com/api/v1/market/stats?symbol=BTC-USDT"
    with urllib.request.urlopen(url, timeout=10) as response:
        payload = json.load(response)
        date_hdr = response.headers.get("Date")
    if payload.get("code") != "200000":
        raise RuntimeError(f"KuCoin API error: {payload}")
    raw = int(payload["data"]["time"])
    # KuCoin stats time is nanosecond-scale (proven by the 9i fixture fix).
    if raw > 1_000_000_000_000_000:
        payload_ms = raw // 1_000_000
    elif raw < 1_000_000_000_000:
        payload_ms = raw * 1000
    else:
        payload_ms = raw
    hdr_ms = int(email.utils.parsedate_to_datetime(date_hdr).timestamp() * 1000)
    local_ms = int(time.time() * 1000)
    return local_ms, payload_ms, hdr_ms


# samples: (mono_s, realtime_minus_monotonic_ms, skew_date_ms, skew_payload_ms)
samples = []
deadline = time.monotonic() + DURATION_S
probe_errors = 0
n = 0
while time.monotonic() < deadline:
    try:
        mono = time.monotonic()
        real_ms = int(time.time() * 1000)
        local_ms, payload_ms, hdr_ms = probe()
    except Exception as exc:
        probe_errors += 1
        if probe_errors >= 3 and not samples:
            log(f"PROBE ERROR x{probe_errors}: {exc!r} — inconclusive")
            sys.exit(3)
        log(f"probe error ({exc!r}); retrying next sample")
        time.sleep(min(SAMPLE_S, max(1, deadline - time.monotonic())))
        continue
    n += 1
    rmm = real_ms - int(mono * 1000)
    samples.append((mono, rmm, local_ms - hdr_ms, local_ms - payload_ms))
    s_date, s_payload = samples[-1][2], samples[-1][3]
    log(f"sample {n}: skew_date={s_date:+d}ms skew_payload={s_payload:+d}ms")
    remaining = deadline - time.monotonic()
    if remaining > 0:
        time.sleep(min(SAMPLE_S, remaining))

if len(samples) < 5:
    log(f"insufficient samples ({n}) for DURATION_S={DURATION_S}; inconclusive")
    sys.exit(3)

# --- Signal 1: local realtime-vs-monotonic discipline rate (no network) ---
t0 = samples[0][0]
xs = [t - t0 for t, _, _, _ in samples]
rmm = [v for _, v, _, _ in samples]
x_mean = statistics.fmean(xs)
r_mean = statistics.fmean(rmm)
denom = sum((x - x_mean) ** 2 for x in xs)
slope = (
    sum((x - x_mean) * (v - r_mean) for x, v in zip(xs, rmm)) / denom
    if denom
    else 0.0
)
local_rate_ppm = int(round(slope * 1000))  # ms per second of true time

# --- Signal 2: Date-header skew (stable reference, ±500 ms quantized) ---
skews_date = [s for _, _, s, _ in samples]
median_date = int(statistics.median(skews_date))

# --- Signal 3: payload skew (informational; unstable reference) ---
skews_payload = [s for _, _, _, s in samples]
median_payload = int(statistics.median(skews_payload))

# --- Lunges against any reference ---
date_jumps = [skews_date[i + 1] - skews_date[i] for i in range(len(skews_date) - 1)]
payload_jumps = [
    skews_payload[i + 1] - skews_payload[i] for i in range(len(skews_payload) - 1)
]
rmm_jumps = [rmm[i + 1] - rmm[i] for i in range(len(rmm) - 1)]
lunges = [j for j in date_jumps + payload_jumps + rmm_jumps if abs(j) >= LUNGE_MS]
max_lunge = max((abs(j) for j in lunges), default=0)

log(
    f"summary: samples={n} local_rate_ppm={local_rate_ppm:+d} "
    f"median_skew_date={median_date:+d}ms "
    f"median_skew_payload={median_payload:+d}ms (unstable reference, "
    f"informational) max_lunge={max_lunge}ms probe_errors={probe_errors}"
)

if lunges:
    log(
        "VERDICT: UNFIT — uncontrolled clock lunge(s) observed "
        f"(max {max_lunge}ms); this is the 9i killer signature"
    )
    sys.exit(6)
if abs(local_rate_ppm) > MAX_DRIFT_PPM:
    log(
        f"VERDICT: UNFIT — local clock discipline {local_rate_ppm:+d}ppm "
        f"exceeds {MAX_DRIFT_PPM}ppm limit "
        f"(~{abs(local_rate_ppm) * 3.6 / 1000:.1f} s/hour); a 9 h capture "
        "would trip the 15 s guard mid-run"
    )
    sys.exit(5)
if abs(median_date) > MAX_SKEW_MS:
    log(
        f"VERDICT: UNFIT — median skew vs exchange Date clock "
        f"{median_date:+d}ms exceeds {MAX_SKEW_MS}ms tolerance"
    )
    sys.exit(5)
log(
    "VERDICT: FIT — clock stable enough for evidence-grade capture "
    "(re-run after any suspend/reboot before launching)"
)
sys.exit(0)
PYEOF
