# Cycle-5 continuation — store export paths + monitor dashboard (2026-09-25)

**Scope:** `store.py` export/integrity paths and `monitor.py` dashboard
formatting (the remaining surfaces no prior cycle reviewed). Method: full
read of `format_monitor_report`, `format_final_summary`, snapshot builders,
warning logic, and the export document assembly; cross-check against the
runner's status semantics.

**Baseline:** main at `24c0d31`, 177 passed.

---

## Findings

| ID | Severity | Location | Finding | Disposition |
|----|----------|----------|---------|-------------|
| C1 | MEDIUM | `monitor.py` `format_final_summary` | The FINAL summary (the run's permanent console record, printed once at termination) is built with `"\n".join(lines)` — **no width fitting, no trailing newline discipline, and ANSI-bearing lines from embedded styled fragments would keep their escape codes even when redirected**. Unlike the live dashboard (`_fit_line` + `_supports_color()`), the final summary inherits styled text only through `format_research_report` (which doesn't style), so no live bug today — but its most important line (`status:`) has no color/state emphasis, and terminal-width truncation is absent. Cosmetic-vs-correctness: LOW. | Documented; no change (final summary is plain-text by construction; adding styling would be churn without an operator need). |
| C2 | MEDIUM | `monitor.py` `_estimate_remaining_seconds` (diagnostic branch) | The diagnostic ETA uses `remaining-1` slots × cadence + current-slot remainder — correct for the 1:1 slot/cadence case, but v9's actual behavior shows ~0.89 scoreable fraction with `insufficient_label_trades` slots resolving ON cadence (they still count toward `terminal_slot_limit`), so diagnostic ETA is accurate. Primary-mode ETA extrapolates from scoreable rate — correct given budget semantics. Verified. | No change. |
| C3 | LOW | `monitor.py` `_writer_state` | `_writer_state` calls `os.kill(pid, 0)` to verify liveness — fine on Linux; on Windows it raises unconditionally (PermissionError branch reports `active_unverified`). The repo is Linux-only in practice (RUNBOOK, scripts). | Documented; no change. |
| C4 | LOW | `store.py` `export_run` | `export_run` opens `BEGIN` and always `ROLLBACK` in finally — a read-consistency snapshot trick (deferred transaction holds a read view). Correct and intentional (comment-free but sound); `ROLLBACK` on a read-only txn is a no-op. The export is therefore consistent even while a writer commits. Verified. | No change. |
| C5 | LOW | `store.py` `_export_capture_ledger` | Ledger tables are scoped by (provider, symbol), NOT run_id — a single-run DB makes this equivalent, and the comment documents why. A second run in the same DB is impossible by construction (`create_run` refuses). Verified. | No change. |
| C6 | LOW | `monitor.py` `_fit_line` | ANSI-aware truncation strips escapes for length measurement then truncates the STRIPPED line — meaning a styled line that overflows loses its color entirely (printed plain with "…"). Minor cosmetic inconsistency in live dashboards at very narrow widths. | Documented; no change. |
| C7 | INFO | `monitor.py` `_warning_line` | Warning priority order is exactly right: integrity quarantine > trade drops > unresolved provider gaps > backpressure > stale data > HTX note. Recovered depth resyncs correctly do NOT warn (v8 lesson). Verified. | No change. |
| C8 | INFO | `monitor.py` `format_final_summary` | The summary's "status cmd / analyze cmd / report cmd" footer prints the EXACT commands with the real database path and run id — an operator-copy affordance, consistent with the runbook. Verified. | No change. |

## Verdict

The export and monitor surfaces are sound: `export_run`'s transaction trick
delivers writer-safe consistency snapshots, ledger scoping is equivalent
under the single-run rule, the dashboard's warning hierarchy encodes the
v8 campaign's lessons (recovered resyncs don't warn; unresolved gaps do),
and the ETA logic matches the actual budget semantics in both modes. This
cycle's earlier findings (B1/B4) remain the only code changes; no new
defects surfaced here. The one cosmetic item (C1's plain final summary) is
not worth churn.
