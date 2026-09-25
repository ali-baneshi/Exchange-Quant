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
