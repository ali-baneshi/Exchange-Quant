"""Certification gate parity between `doctor --profile primary` and `run`.

Cycle-4 hardening: doctor applies the SAME certification defect list as the
run command (validity, provider/symbol match, adapter-revision match, policy
declarations, section passes, soak duration) — so `ready: true` can never
bless a document the run would refuse at startup. Also pins clean, fail-closed
run-path errors for corrupt certification JSON and non-dict section reports.
"""

import asyncio
import json
import time

import pytest

from exchange_q.artifacts import save_artifact
from exchange_q.cli import _PROVIDER_CLASSES, _doctor, _parser, main
from exchange_q.models import ModelArtifact


def _write_artifact(tmp_path):
    save_artifact(
        str(tmp_path / "artifact.json"),
        ModelArtifact(
            "normalized_born_v1",
            (0.1, -0.2, 0.05, 0.01, 0.3),
            400,
            purpose="primary",
            calibration_status="fitted",
            calibration_rows=100,
            calibration_intercept=0.0,
            calibration_slope=1.0,
        ),
    )


def _certification():
    return {
        "provider": "kucoin-sequenced",
        "symbol": "btcusdt",
        # Pin to the LIVE runtime revision so this suite keeps depicting a
        # currently-valid certification across adapter bumps (the doctor and
        # run gates both refuse a revision mismatch by design).
        "adapter_revision": _PROVIDER_CLASSES["kucoin-sequenced"].adapter_revision,
        "valid": True,
        "issued_at_ms": int(time.time() * 1000),
        "replay_results": {"passed": True},
        "fault_results": {"passed": True},
        "live_soak": {"passed": True, "duration_s": 300},
    }


def _study_path(tmp_path, cert_document):
    _write_artifact(tmp_path)
    (tmp_path / "cert.json").write_text(json.dumps(cert_document), encoding="utf-8")
    study = {
        "artifact": str(tmp_path / "artifact.json"),
        "provider_certification": str(tmp_path / "cert.json"),
        "provider": "kucoin-sequenced",
        "symbol": "btcusdt",
        "target_eligible": 5,
    }
    study_path = tmp_path / "study.json"
    study_path.write_text(json.dumps(study), encoding="utf-8")
    return study_path


def _run_doctor(tmp_path, study_path, capsys):
    parser = _parser()
    args = parser.parse_args(
        ["doctor", "--profile", "primary", "--study", str(study_path)]
    )
    exit_code = asyncio.run(_doctor(parser, args))
    raw = capsys.readouterr().out
    checks = json.loads(raw[raw.index("{") :])
    return exit_code, checks


def _mutated(tmp_path, mutation, policy=None):
    cert = mutation(_certification())
    study_path = _study_path(tmp_path, cert)
    if policy is not None:
        study = json.loads(study_path.read_text(encoding="utf-8"))
        study.update(policy)
        study_path.write_text(json.dumps(study), encoding="utf-8")
    return study_path


def test_doctor_blocks_revision_mismatch(tmp_path, capsys):
    study_path = _mutated(
        tmp_path, lambda c: {**c, "adapter_revision": "kucoin-spot-sequenced-v0-stale"}
    )
    exit_code, checks = _run_doctor(tmp_path, study_path, capsys)
    assert exit_code == 2 and checks["ready"] is False
    assert any("adapter revision" in d for d in checks["certification_defects"])


def test_doctor_blocks_provider_mismatch(tmp_path, capsys):
    study_path = _mutated(tmp_path, lambda c: {**c, "provider": "binance-sequenced"})
    exit_code, checks = _run_doctor(tmp_path, study_path, capsys)
    assert exit_code == 2 and checks["ready"] is False
    assert any("primary provider" in d for d in checks["certification_defects"])


def test_doctor_blocks_failed_section(tmp_path, capsys):
    study_path = _mutated(
        tmp_path, lambda c: {**c, "fault_results": {"passed": False}}
    )
    exit_code, checks = _run_doctor(tmp_path, study_path, capsys)
    assert exit_code == 2 and checks["ready"] is False
    assert any(
        "section failed: fault_results" in d for d in checks["certification_defects"]
    )


def test_doctor_blocks_non_dict_section_without_crashing(tmp_path, capsys):
    study_path = _mutated(tmp_path, lambda c: {**c, "live_soak": "yes"})
    exit_code, checks = _run_doctor(tmp_path, study_path, capsys)
    assert exit_code == 2 and checks["ready"] is False
    assert any("section failed: live_soak" in d for d in checks["certification_defects"])


def test_doctor_blocks_short_soak(tmp_path, capsys):
    study_path = _mutated(
        tmp_path, lambda c: {**c, "live_soak": {"passed": True, "duration_s": 30}}
    )
    exit_code, checks = _run_doctor(tmp_path, study_path, capsys)
    assert exit_code == 2 and checks["ready"] is False
    assert any("shorter than 60 seconds" in d for d in checks["certification_defects"])


def test_doctor_blocks_policy_declaration_mismatch(tmp_path, capsys):
    study_path = _mutated(
        tmp_path,
        lambda c: c,
        policy={"clock_policy": "some_other_clock_policy_v1"},
    )
    exit_code, checks = _run_doctor(tmp_path, study_path, capsys)
    assert exit_code == 2 and checks["ready"] is False
    assert any("clock_policy" in d for d in checks["certification_defects"])


def test_doctor_blocks_invalid_issue_time(tmp_path, capsys):
    study_path = _mutated(tmp_path, lambda c: {**c, "issued_at_ms": "not-a-number"})
    exit_code, checks = _run_doctor(tmp_path, study_path, capsys)
    assert exit_code == 2 and checks["ready"] is False
    assert any("invalid issue time" in d for d in checks["certification_defects"])


def test_doctor_blocks_study_timing_drift(tmp_path, capsys):
    """R-1 (pre-registration red team): a study that declares a timing field
    different from the frozen runtime policy is a defect — window definitions
    cannot drift between dataset build and the soak."""
    study_path = _mutated(tmp_path, lambda c: c, policy={"cadence_s": 30})
    exit_code, checks = _run_doctor(tmp_path, study_path, capsys)
    assert exit_code == 2 and checks["ready"] is False
    assert any(
        "cadence_s" in d and "frozen runtime policy" in d
        for d in checks["certification_defects"]
    )


def test_healthy_certification_still_passes_doctor(tmp_path, capsys):
    study_path = _mutated(tmp_path, lambda c: c)
    exit_code, checks = _run_doctor(tmp_path, study_path, capsys)
    assert exit_code == 0
    assert checks["ready"] is True
    assert checks["certification_defects"] == []


def test_run_rejects_short_soak_with_clean_error(tmp_path, capsys):
    study_path = _mutated(
        tmp_path, lambda c: {**c, "live_soak": {"passed": True, "duration_s": 10}}
    )
    with pytest.raises(SystemExit) as excinfo:
        main(["run", "--profile", "primary", "--study", str(study_path)])
    assert excinfo.value.code == 2
    assert "shorter than 60 seconds" in capsys.readouterr().err


def test_run_rejects_study_timing_drift(tmp_path, capsys):
    study_path = _mutated(tmp_path, lambda c: c, policy={"lookback_s": 600})
    with pytest.raises(SystemExit) as excinfo:
        main(["run", "--profile", "primary", "--study", str(study_path)])
    assert excinfo.value.code == 2
    assert "frozen runtime policy" in capsys.readouterr().err


def test_primary_fit_refuses_undocumented_dataset(tmp_path):
    """R-4 (pre-registration red team, hardening-23): `fit --purpose primary`
    must refuse datasets that cannot trace their rows to an integrity-
    validated sequenced capture — a bare JSON list, a validated-but-
    undocumented build, or a diagnostic capture masquerading as primary."""
    import hashlib

    from exchange_q.cli import _fit_artifact

    # Deterministic pseudo-random labels (seeded LCG): real signal + noise so
    # both logistic and Born fits converge on normally-conditioned data.
    seed = 7
    rows = []
    for i in range(500):
        seed = (seed * 1103515245 + 12345) % (2**31)
        u = seed / (2**31)
        buy = 15 + int(u * 11)  # 15..25 buys of 40
        rows.append(
            {
                "feature": {
                    "start_ms": 1_000_000 + i * 60_000,
                    "end_ms": 1_030_000 + i * 60_000,
                    "trade_count": 40,
                    "buy_count": buy,
                    "sell_count": 40 - buy,
                    "buy_ratio": buy / 40,
                    "signed_imbalance": 0.1,
                    "spread": 0.001,
                    "volatility": 0.0001,
                },
                "buy_count": buy,
                "total_count": 40,
            }
        )

    def _write_dataset(name, payload):
        path = tmp_path / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return str(path)

    bare_list = _write_dataset("bare-list.json", rows)
    with pytest.raises(ValueError, match="integrity_validated"):
        _fit_artifact(bare_list, str(tmp_path / "out1.json"), purpose="primary")

    documented = {
        "dataset_hash": hashlib.sha256(
            json.dumps(rows, sort_keys=True).encode()
        ).hexdigest(),
        "source": {
            "capture_database": "runs/x.sqlite3",
            "provider": "kucoin-sequenced",
            "symbol": "btcusdt",
            "runs": [{"run_id": "r", "mode": "diagnostic", "provider": "kucoin-sequenced"}],
            "integrity_validated": True,
        },
        "stream_gap_veto": {},
        "rows": rows,
    }
    documented_path = _write_dataset("documented.json", documented)
    artifact, _row_count = _fit_artifact(
        documented_path, str(tmp_path / "out2.json"), purpose="primary"
    )
    assert artifact.purpose == "primary"

    masquerade = {
        **documented,
        "source": {
            **documented["source"],
            "runs": [
                {
                    "run_id": "r",
                    "mode": "primary",
                    "provider": "kucoin-sequenced",
                    "integrity_fully_valid": False,
                }
            ],
        },
    }
    masquerade_path = _write_dataset("masquerade.json", masquerade)
    with pytest.raises(ValueError, match="integrity_fully_valid"):
        _fit_artifact(masquerade_path, str(tmp_path / "out3.json"), purpose="primary")


def test_run_rejects_corrupt_certification_json_cleanly(tmp_path, capsys):
    _write_artifact(tmp_path)
    (tmp_path / "cert.json").write_text("{not json", encoding="utf-8")
    study = {
        "artifact": str(tmp_path / "artifact.json"),
        "provider_certification": str(tmp_path / "cert.json"),
        "provider": "kucoin-sequenced",
        "symbol": "btcusdt",
        "target_eligible": 5,
    }
    study_path = tmp_path / "study.json"
    study_path.write_text(json.dumps(study), encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo:
        main(["run", "--profile", "primary", "--study", str(study_path)])
    assert excinfo.value.code == 2
    assert "not valid JSON" in capsys.readouterr().err
